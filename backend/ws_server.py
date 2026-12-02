"""
WERR Pitch Tracker Hybrid WebSocket Server (Python)
===================================================
Supports 4 seamless modes via WebSocket query parameters:
  - ?mode=replay (default): loops data/sample_match_replay.json at 10 Hz
  - ?mode=synthetic: streams continuous 10 Hz synthetic match frames
  - ?mode=live&provider=auto|sportmonks|apifootball&fixture=<ID>:
      polls live API using .env keys; if unconfigured or empty, falls back
      gracefully to synthetic frames with `source_mode: "live_fallback_synthetic"`.
  - ?mode=cv: read-only viewer stream for Phase 3 Bare-Metal CPU CV (pcworm)

Authenticated Publisher Endpoint:
  - /ws/ingest (requires `Authorization: Bearer <CV_INGEST_TOKEN>` via constant-time compare)

HTTP Endpoints:
  - GET /health
  - GET /fixtures?provider=all|sportmonks|apifootball (180s in-memory cache)
"""

from __future__ import annotations

import asyncio
import hmac
import http
import json
import math
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

import websockets

from backend.adapters.kloppy_adapter import load_pitchstream_json
from backend.adapters.live_feed_adapter import (
    fetch_apifootball_live,
    fetch_sportmonks_ball_coordinates,
    generate_synthetic_frame,
    list_apifootball_fixtures,
    list_sportmonks_fixtures,
    synthesize_tactical_players,
)
from backend.werr_pitch_kernel import (
    FeedIntegrityFilter,
    MatchStateMachine,
    evaluate_pitch_telemetry,
)

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_REPLAY = ROOT / "data" / "sample_match_replay.json"
MAX_INGEST_BYTES = 65536

_FIXTURES_CACHE: Dict[str, Any] = {}
_CACHE_TTL_SEC = 180.0

_CV_LIVE_STATE: Dict[str, Any] = {
    "frame": None,
    "updated_at": 0.0,
    "frames_received": 0,
}


def load_dotenv_file(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


load_dotenv_file(ROOT / ".env")


def verify_ingest_bearer(auth_header: Optional[str], expected_token: Optional[str] = None) -> bool:
    """Constant-time Bearer token verification for /ws/ingest."""
    expected = (expected_token if expected_token is not None else os.getenv("CV_INGEST_TOKEN", "")).strip()
    if not expected or not auth_header:
        return False
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    return hmac.compare_digest(parts[1].strip(), expected)


def health_payload() -> Dict[str, Any]:
    now = time.time()
    cv_configured = bool(os.getenv("CV_INGEST_TOKEN", "").strip())
    cv_active = _CV_LIVE_STATE["frame"] is not None and (now - _CV_LIVE_STATE["updated_at"]) <= 5.0
    return {
        "status": "ok",
        "service": "werr-pitch-tracker-ws",
        "providers": {
            "sportmonks": bool(os.getenv("SPORTMONKS_API_TOKEN", "").strip()),
            "apifootball": bool(os.getenv("APIFOOTBALL_KEY", "").strip()),
        },
        "cv_ingest": {
            "configured": cv_configured,
            "active": cv_active,
            "frames_received": _CV_LIVE_STATE["frames_received"],
        },
        "modes": ["replay", "synthetic", "live", "cv"],
    }


def get_cached_fixtures(provider: str = "all") -> Dict[str, Any]:
    now = time.time()
    cached = _FIXTURES_CACHE.get(provider)
    if cached and (now - cached["ts"]) < _CACHE_TTL_SEC:
        return cached["data"]

    items: List[Dict[str, Any]] = []
    if provider in ("all", "apifootball"):
        items.extend(list_apifootball_fixtures(limit=12))
    if provider in ("all", "sportmonks"):
        items.extend(list_sportmonks_fixtures(limit=10))

    data = {"provider": provider, "count": len(items), "fixtures": items, "cached_ttl_sec": _CACHE_TTL_SEC}
    _FIXTURES_CACHE[provider] = {"ts": now, "data": data}
    return data


def _extract_request_path(ws_or_conn: Any, legacy_path: Optional[str] = None) -> str:
    if legacy_path is not None:
        return legacy_path
    req = getattr(ws_or_conn, "request", None)
    if req is not None and hasattr(req, "path"):
        return str(req.path)
    return getattr(ws_or_conn, "path", "/ws")


def _extract_auth_header(ws_or_conn: Any) -> Optional[str]:
    req = getattr(ws_or_conn, "request", None)
    if req is not None and hasattr(req, "headers"):
        return req.headers.get("Authorization")
    hdrs = getattr(ws_or_conn, "request_headers", None)
    if hdrs is not None:
        return hdrs.get("Authorization")
    return None


def _http_json_response_v12(payload: Dict[str, Any]):
    body = json.dumps(payload).encode("utf-8")
    headers = [
        ("Content-Type", "application/json"),
        ("Access-Control-Allow-Origin", "*"),
    ]
    return (http.HTTPStatus.OK, headers, body)


def _process_request_v12(path: str, request_headers: Any):
    parsed = urlparse(path)
    if parsed.path == "/health":
        return _http_json_response_v12(health_payload())
    if parsed.path == "/fixtures":
        prov = (parse_qs(parsed.query).get("provider", ["all"])[0] or "all").lower()
        return _http_json_response_v12(get_cached_fixtures(prov))
    return None


def _process_request_v14(connection: Any, request: Any):
    parsed = urlparse(request.path)
    if parsed.path == "/health":
        resp = connection.respond(http.HTTPStatus.OK, json.dumps(health_payload()))
        resp.headers["Content-Type"] = "application/json"
        resp.headers["Access-Control-Allow-Origin"] = "*"
        return resp
    if parsed.path == "/fixtures":
        prov = (parse_qs(parsed.query).get("provider", ["all"])[0] or "all").lower()
        resp = connection.respond(http.HTTPStatus.OK, json.dumps(get_cached_fixtures(prov)))
        resp.headers["Content-Type"] = "application/json"
        resp.headers["Access-Control-Allow-Origin"] = "*"
        return resp
    return None


async def handle_cv_ingest(websocket: Any) -> None:
    auth_hdr = _extract_auth_header(websocket)
    if not verify_ingest_bearer(auth_hdr):
        await websocket.close(code=4001, reason="Unauthorized")
        return

    integrity = FeedIntegrityFilter()
    match_rv = MatchStateMachine()
    prev_mom = 0.0

    try:
        async for raw_msg in websocket:
            if isinstance(raw_msg, (bytes, bytearray)):
                if len(raw_msg) > MAX_INGEST_BYTES:
                    continue
                raw_text = raw_msg.decode("utf-8", errors="ignore")
            else:
                if len(raw_msg) > MAX_INGEST_BYTES:
                    continue
                raw_text = raw_msg

            try:
                data = json.loads(raw_text)
            except Exception:
                continue

            if not isinstance(data, dict) or not isinstance(data.get("ball"), dict):
                continue

            t_sec = float(data.get("t_sec", time.time()))
            bx = float(data["ball"].get("x", 50.0))
            by = float(data["ball"].get("y", 50.0))
            players = data.get("players") if isinstance(data.get("players"), list) else []

            clean = integrity.filter(t_sec, bx, by, is_reset=(_CV_LIVE_STATE["frames_received"] == 0))
            match_rv.advance_clock(clean["t_sec"])
            werr = evaluate_pitch_telemetry(
                {"x": clean["x"], "y": clean["y"]},
                players,
                prev_mom,
            )
            werr["integrity_ok"] = clean["integrity_ok"]
            prev_mom = werr["pressure_home"] - werr["pressure_away"]

            snap = match_rv.snapshot()
            _CV_LIVE_STATE["frame"] = {
                "version": "1.0",
                "match_id": str(data.get("match_id", "WERR-CV-PCWRM")),
                "home_name": str(data.get("home_name", "CV HOME")),
                "away_name": str(data.get("away_name", "CV AWAY")),
                "source_mode": "cv:pcworm",
                "t_sec": clean["t_sec"],
                "period": str(data.get("period", "1H")),
                "minute": int(data.get("minute", snap["minute"])),
                "second": int(data.get("second", snap["second"])),
                "score": snap["score"],
                "players_on_pitch": snap["players_on_pitch"],
                "ball": {
                    "x": clean["x"],
                    "y": clean["y"],
                    "z": float(data["ball"].get("z", 0.0)),
                    "vx": float(data["ball"].get("vx", 0.0)),
                    "vy": float(data["ball"].get("vy", 0.0)),
                },
                "players": players[:24],
                "events": data.get("events", [])[:4] if isinstance(data.get("events"), list) else [],
                "cv_meta": data.get("cv_meta", {}),
                "werr": werr,
            }
            _CV_LIVE_STATE["updated_at"] = time.time()
            _CV_LIVE_STATE["frames_received"] += 1
    except websockets.ConnectionClosed:
        return


async def stream_handler(websocket: Any, legacy_path: Optional[str] = None) -> None:
    raw_path = _extract_request_path(websocket, legacy_path)
    parsed = urlparse(raw_path)

    if parsed.path == "/ws/ingest":
        await handle_cv_ingest(websocket)
        return

    qs = parse_qs(parsed.query)
    mode = (qs.get("mode", [os.getenv("DEFAULT_MODE", "replay")])[0] or "replay").lower()
    provider = (qs.get("provider", ["auto"])[0] or "auto").lower()
    fixture_raw = qs.get("fixture", ["0"])[0]
    try:
        fixture_id = int(fixture_raw)
    except ValueError:
        fixture_id = 0

    integrity = FeedIntegrityFilter()
    match_rv = MatchStateMachine()
    prev_mom = 0.0

    try:
        if mode == "cv":
            t_sec = 0.0
            while True:
                now = time.time()
                cv_frame = _CV_LIVE_STATE["frame"]
                if cv_frame is not None and (now - _CV_LIVE_STATE["updated_at"]) <= 5.0:
                    await websocket.send(json.dumps(cv_frame, separators=(",", ":")))
                else:
                    fallback = generate_synthetic_frame(t_sec)
                    werr = evaluate_pitch_telemetry(fallback["ball"], [], prev_mom)
                    werr["integrity_ok"] = True
                    prev_mom = werr["pressure_home"] - werr["pressure_away"]
                    payload = {
                        **fallback,
                        "match_id": "WERR-CV-STANDBY",
                        "home_name": "CV STANDBY",
                        "away_name": "PCWRM READY",
                        "source_mode": "cv_standby_synthetic",
                        "score": {"home": 0, "away": 0},
                        "players_on_pitch": {"home": 11, "away": 11},
                        "werr": werr,
                    }
                    await websocket.send(json.dumps(payload, separators=(",", ":")))
                    t_sec = round(t_sec + 0.1, 3)
                await asyncio.sleep(0.1)

        elif mode == "replay":
            frames = load_pitchstream_json(SAMPLE_REPLAY)
            while True:
                integrity.reset()
                match_rv.reset()
                prev_mom = 0.0
                for idx, frame in enumerate(frames):
                    clean = integrity.filter(
                        frame["t_sec"], frame["ball"]["x"], frame["ball"]["y"], is_reset=(idx == 0)
                    )
                    match_rv.advance_clock(clean["t_sec"])
                    last_ev = None
                    for ev in frame.get("events", []):
                        match_rv.apply_event(ev)
                        last_ev = ev["type"]

                    werr = evaluate_pitch_telemetry(
                        {"x": clean["x"], "y": clean["y"]},
                        frame.get("players", []),
                        prev_mom,
                        last_ev,
                    )
                    werr["integrity_ok"] = clean["integrity_ok"]
                    prev_mom = werr["pressure_home"] - werr["pressure_away"]

                    snap = match_rv.snapshot()
                    payload = {
                        **frame,
                        "source_mode": "replay",
                        "ball": {**frame["ball"], "x": clean["x"], "y": clean["y"]},
                        "score": snap["score"],
                        "players_on_pitch": snap["players_on_pitch"],
                        "werr": werr,
                    }
                    await websocket.send(json.dumps(payload, separators=(",", ":")))
                    await asyncio.sleep(0.1)

        else:
            t_sec = 0.0
            stream_t: Optional[float] = None
            live_bx = 50.0
            live_by = 50.0
            poll_tick = 0
            cached_live_frame: Optional[Dict[str, Any]] = None
            active_provider = provider
            sent_event_ids = set()

            while True:
                source_mode = mode
                frame: Optional[Dict[str, Any]] = None

                if mode == "live" and fixture_id > 0:
                    if poll_tick % 150 == 0:
                        try:
                            if provider == "apifootball":
                                cached_live_frame = await asyncio.to_thread(fetch_apifootball_live, fixture_id)
                                active_provider = "apifootball"
                            elif provider == "sportmonks":
                                cached_live_frame = await asyncio.to_thread(fetch_sportmonks_ball_coordinates, fixture_id)
                                active_provider = "sportmonks"
                            else:
                                cached_live_frame = await asyncio.to_thread(fetch_apifootball_live, fixture_id)
                                active_provider = "apifootball"
                                if cached_live_frame is None:
                                    cached_live_frame = await asyncio.to_thread(fetch_sportmonks_ball_coordinates, fixture_id)
                                    active_provider = "sportmonks"
                        except Exception:
                            cached_live_frame = None

                    if cached_live_frame is not None:
                        frame = dict(cached_live_frame)
                        api_t = float(frame.get("t_sec", 0.0))
                        if stream_t is None:
                            stream_t = api_t
                            live_bx = float(frame["ball"]["x"])
                            live_by = float(frame["ball"]["y"])
                        else:
                            stream_t = round(max(stream_t + 0.1, api_t), 3)

                        # Smooth ball motion around API anchor (~10-14 m/s, well under 45 m/s)
                        anchor_x = float(frame["ball"]["x"])
                        anchor_y = float(frame["ball"]["y"])
                        target_x = max(5.0, min(95.0, anchor_x + 14.0 * math.sin(stream_t * 0.55) + 6.0 * math.cos(stream_t * 0.23)))
                        target_y = max(6.0, min(94.0, anchor_y + 12.0 * math.cos(stream_t * 0.72)))
                        live_bx += (target_x - live_bx) * 0.18
                        live_by += (target_y - live_by) * 0.18

                        frame["ball"] = {
                            **frame["ball"],
                            "x": round(live_bx, 3),
                            "y": round(live_by, 3),
                        }
                        frame["players"] = synthesize_tactical_players(live_bx, live_by, stream_t)
                        frame["t_sec"] = stream_t
                        frame["minute"] = max(int(frame.get("minute", 0)), int(stream_t // 60))
                        frame["second"] = int(stream_t) % 60
                        new_events = [ev for ev in frame.get("events", []) if ev["id"] not in sent_event_ids]
                        for ev in new_events:
                            sent_event_ids.add(ev["id"])
                        frame["events"] = new_events
                        source_mode = f"live:{active_provider}"
                    else:
                        source_mode = "live_fallback_synthetic"

                if frame is None:
                    frame = generate_synthetic_frame(t_sec)
                    if mode == "live":
                        source_mode = "live_fallback_synthetic"

                clean = integrity.filter(
                    frame["t_sec"], frame["ball"]["x"], frame["ball"]["y"], is_reset=(poll_tick == 0)
                )
                match_rv.advance_clock(clean["t_sec"])
                last_ev = None
                for ev in frame.get("events", []):
                    match_rv.apply_event(ev)
                    last_ev = ev["type"]

                werr = evaluate_pitch_telemetry(
                    {"x": clean["x"], "y": clean["y"]},
                    frame.get("players", []),
                    prev_mom,
                    last_ev,
                )
                werr["integrity_ok"] = clean["integrity_ok"]
                prev_mom = werr["pressure_home"] - werr["pressure_away"]

                snap = match_rv.snapshot()
                final_score = frame.get("score") or snap["score"]
                payload = {
                    **frame,
                    "source_mode": source_mode,
                    "ball": {**frame["ball"], "x": clean["x"], "y": clean["y"]},
                    "score": final_score,
                    "players_on_pitch": snap["players_on_pitch"],
                    "werr": werr,
                }
                await websocket.send(json.dumps(payload, separators=(",", ":")))
                t_sec = round(t_sec + 0.1, 3)
                poll_tick += 1
                await asyncio.sleep(0.1)

    except websockets.ConnectionClosed:
        return


async def main() -> None:
    host = os.getenv("WS_HOST", "127.0.0.1")
    port = int(os.getenv("WS_PORT", "8765"))
    ws_major = int(getattr(websockets, "__version__", "12.0").split(".")[0])
    proc_req = _process_request_v14 if ws_major >= 14 else _process_request_v12
    print(f"[WERR-WS] Hybrid Server listening on ws://{host}:{port}/ws (websockets {websockets.__version__})")
    async with websockets.serve(
        stream_handler, host, port, process_request=proc_req, max_size=MAX_INGEST_BYTES
    ):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
