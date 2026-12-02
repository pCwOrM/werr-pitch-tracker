"""
WERR Pitch Tracker Hybrid WebSocket Server (Python)
===================================================
Supports 3 seamless modes via WebSocket query parameters:
  - ?mode=replay (default): loops data/sample_match_replay.json at 10 Hz
  - ?mode=synthetic: streams continuous 10 Hz synthetic match frames
  - ?mode=live&provider=sportmonks|apifootball&fixture=<ID>:
      polls live API using .env keys; if unconfigured or empty, falls back
      gracefully to synthetic frames with `source_mode: "live_fallback_synthetic"`.

Also responds to HTTP GET /health with JSON status.
"""

from __future__ import annotations

import asyncio
import http
import json
import os
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

import websockets

from backend.adapters.kloppy_adapter import load_pitchstream_json
from backend.adapters.live_feed_adapter import (
    fetch_apifootball_live,
    fetch_sportmonks_ball_coordinates,
    generate_synthetic_frame,
)
from backend.werr_pitch_kernel import (
    FeedIntegrityFilter,
    MatchStateMachine,
    evaluate_pitch_telemetry,
)

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_REPLAY = ROOT / "data" / "sample_match_replay.json"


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


def health_payload() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "werr-pitch-tracker-ws",
        "providers": {
            "sportmonks": bool(os.getenv("SPORTMONKS_API_TOKEN", "").strip()),
            "apifootball": bool(os.getenv("APIFOOTBALL_KEY", "").strip()),
        },
        "modes": ["replay", "synthetic", "live"],
    }


def _extract_request_path(ws_or_conn: Any, legacy_path: Optional[str] = None) -> str:
    if legacy_path is not None:
        return legacy_path
    req = getattr(ws_or_conn, "request", None)
    if req is not None and hasattr(req, "path"):
        return str(req.path)
    return getattr(ws_or_conn, "path", "/ws")


def _process_request_v12(path: str, request_headers: Any):
    if urlparse(path).path == "/health":
        body = json.dumps(health_payload()).encode("utf-8")
        return (http.HTTPStatus.OK, [("Content-Type", "application/json")], body)
    return None


def _process_request_v14(connection: Any, request: Any):
    if urlparse(request.path).path == "/health":
        body = json.dumps(health_payload()).encode("utf-8")
        return connection.respond(http.HTTPStatus.OK, body.decode("utf-8"))
    return None


async def stream_handler(websocket: Any, legacy_path: Optional[str] = None) -> None:
    raw_path = _extract_request_path(websocket, legacy_path)
    parsed = urlparse(raw_path)
    qs = parse_qs(parsed.query)

    mode = (qs.get("mode", [os.getenv("DEFAULT_MODE", "replay")])[0] or "replay").lower()
    provider = (qs.get("provider", ["sportmonks"])[0] or "sportmonks").lower()
    fixture_raw = qs.get("fixture", ["0"])[0]
    try:
        fixture_id = int(fixture_raw)
    except ValueError:
        fixture_id = 0

    integrity = FeedIntegrityFilter()
    match_rv = MatchStateMachine()
    prev_mom = 0.0

    try:
        if mode == "replay":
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
            poll_tick = 0
            cached_live_frame: Optional[Dict[str, Any]] = None
            while True:
                source_mode = mode
                frame: Optional[Dict[str, Any]] = None

                if mode == "live" and fixture_id > 0:
                    # Poll external REST API every 5s (50 ticks at 10Hz) to respect rate limits
                    if poll_tick % 50 == 0:
                        try:
                            if provider == "apifootball":
                                cached_live_frame = await asyncio.to_thread(fetch_apifootball_live, fixture_id)
                            else:
                                cached_live_frame = await asyncio.to_thread(fetch_sportmonks_ball_coordinates, fixture_id)
                        except Exception:
                            cached_live_frame = None
                    if cached_live_frame is not None:
                        frame = dict(cached_live_frame)
                        frame["t_sec"] = max(t_sec, float(frame.get("t_sec", t_sec)))
                        source_mode = f"live:{provider}"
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
                werr = evaluate_pitch_telemetry(
                    {"x": clean["x"], "y": clean["y"]},
                    frame.get("players", []),
                    prev_mom,
                )
                werr["integrity_ok"] = clean["integrity_ok"]
                prev_mom = werr["pressure_home"] - werr["pressure_away"]

                snap = match_rv.snapshot()
                payload = {
                    **frame,
                    "source_mode": source_mode,
                    "ball": {**frame["ball"], "x": clean["x"], "y": clean["y"]},
                    "score": snap["score"],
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
    async with websockets.serve(stream_handler, host, port, process_request=proc_req):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
