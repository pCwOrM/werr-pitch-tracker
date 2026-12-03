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
  - GET /cv/status (OPSEC-safe Phase 3 CV status)

Authenticated Control Endpoint:
  - /ws/cv-control (first-frame Bearer token auth, relays validated config to CV worker)
"""

from __future__ import annotations

import asyncio
import hmac
import http
import ipaddress
import json
import math
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

try:
    import websockets
    _WS_CLOSED_EXC: Any = websockets.ConnectionClosed
except ImportError:
    websockets = None  # type: ignore
    _WS_CLOSED_EXC = tuple()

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

_CV_PUBLISHER_WS: Optional[Any] = None

DEFAULT_SRC_CORNERS = [[110.0, 68.0], [530.0, 68.0], [610.0, 332.0], [30.0, 332.0]]

_CV_STATUS: Dict[str, Any] = {
    "connected": False,
    "active_detector": "opencv_fast",
    "yolo_ready": False,
    "source_type": "sample",
    "video_name": "sample_broadcast.mp4",
    "stream_url_masked": "",
    "loop": True,
    "keyframe_interval": 5,
    "src_corners": DEFAULT_SRC_CORNERS,
    "available_videos": ["sample_broadcast.mp4"],
    "home_name": "CV HOME",
    "away_name": "CV AWAY",
    "proc_ms": 0.0,
    "cpu_savings_pct": 0.0,
    "players_detected": 0,
    "last_error": "",
    "updated_at": 0.0,
}

_SAFE_VIDEO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.(mp4|mkv|mov|avi)$", re.IGNORECASE)
_ALLOWED_STREAM_SCHEMES = ("rtsp", "rtsps", "https", "http")


def _SAFE_VIDEO_RE_CHECK(name: str) -> bool:
    return bool(name) and ".." not in name and bool(_SAFE_VIDEO_NAME_RE.match(name))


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


def _mask_stream_url(url: str) -> str:
    if not url:
        return ""
    try:
        p = urlparse(url)
        host = p.hostname or ""
        port = f":{p.port}" if p.port else ""
        auth = "***@" if (p.username or p.password) else ""
        return f"{p.scheme}://{auth}{host}{port}{p.path or ''}"
    except Exception:
        return ""


def _is_forbidden_host(host: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    if not h or h in ("localhost", "0.0.0.0", "::", "::1") or h.endswith(".local") or h.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
    except ValueError:
        return False


def validate_cv_config(cfg: Any) -> Tuple[bool, Any]:
    """Validate and sanitize CV studio configuration against SSRF and path traversal."""
    if not isinstance(cfg, dict):
        return False, "Config must be a JSON object"

    detector = str(cfg.get("detector", "opencv_fast")).strip().lower()
    if detector not in ("opencv_fast", "openvino_yolo"):
        return False, "detector must be 'opencv_fast' or 'openvino_yolo'"

    source_type = str(cfg.get("source_type", "sample")).strip().lower()
    if source_type not in ("sample", "local_file", "user_video", "rtsp"):
        return False, "source_type must be 'sample', 'local_file', 'user_video', or 'rtsp'"

    video_name = str(cfg.get("video_name", "sample_broadcast.mp4")).strip()
    if source_type == "sample":
        video_name = "sample_broadcast.mp4"
    elif source_type in ("local_file", "user_video"):
        if not _SAFE_VIDEO_RE_CHECK(video_name):
            return False, "Invalid video_name (must match ^[A-Za-z0-9._-]+\\.(mp4|mkv|mov|avi)$)"

    stream_url = str(cfg.get("stream_url", "")).strip()
    if source_type == "rtsp":
        if not stream_url or len(stream_url) > 512:
            return False, "stream_url is required (max 512 chars) for rtsp source_type"
        if any(ch.isspace() or ord(ch) < 32 for ch in stream_url):
            return False, "stream_url contains invalid whitespace or control characters"
        parsed = urlparse(stream_url)
        if parsed.scheme.lower() not in _ALLOWED_STREAM_SCHEMES:
            return False, "stream_url scheme must be rtsp, rtsps, https, or http"
        if not parsed.hostname or _is_forbidden_host(parsed.hostname):
            return False, "stream_url points to a forbidden/private/loopback host"
    else:
        stream_url = ""

    loop_val = cfg.get("loop", True)
    if not isinstance(loop_val, bool):
        return False, "loop must be a boolean"

    try:
        kf = int(cfg.get("keyframe_interval", 5))
    except (TypeError, ValueError):
        return False, "keyframe_interval must be an integer"
    if not (1 <= kf <= 15):
        return False, "keyframe_interval must be between 1 and 15"

    raw_corners = cfg.get("src_corners", DEFAULT_SRC_CORNERS)
    if not isinstance(raw_corners, list) or len(raw_corners) != 4:
        return False, "src_corners must be a list of 4 [x, y] pairs"
    clean_corners: List[List[float]] = []
    for pt in raw_corners:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            return False, "Each corner in src_corners must be [x, y]"
        try:
            cx = float(pt[0])
            cy = float(pt[1])
        except (TypeError, ValueError):
            return False, "Corner coordinates must be numeric"
        if not (math.isfinite(cx) and math.isfinite(cy) and 0.0 <= cx <= 640.0 and 0.0 <= cy <= 360.0):
            return False, "Corner coordinates must be within [0..640, 0..360]"
        clean_corners.append([round(cx, 1), round(cy, 1)])

    home_name = re.sub(r"[\x00-\x1f<>]", "", str(cfg.get("home_name", "CV HOME")).strip())[:24] or "CV HOME"
    away_name = re.sub(r"[\x00-\x1f<>]", "", str(cfg.get("away_name", "CV AWAY")).strip())[:24] or "CV AWAY"

    return True, {
        "detector": detector,
        "source_type": source_type,
        "video_name": video_name,
        "stream_url": stream_url,
        "loop": loop_val,
        "keyframe_interval": kf,
        "src_corners": clean_corners,
        "home_name": home_name,
        "away_name": away_name,
    }


def cv_status_payload() -> Dict[str, Any]:
    now = time.time()
    recent_frame = _CV_LIVE_STATE["frame"] is not None and (now - _CV_LIVE_STATE["updated_at"]) <= 5.0
    connected = bool(_CV_PUBLISHER_WS is not None or recent_frame)
    return {
        "connected": connected,
        "active_detector": _CV_STATUS["active_detector"],
        "yolo_ready": bool(_CV_STATUS["yolo_ready"]),
        "source_type": _CV_STATUS["source_type"],
        "video_name": _CV_STATUS["video_name"],
        "stream_url_masked": _CV_STATUS["stream_url_masked"],
        "loop": bool(_CV_STATUS["loop"]),
        "keyframe_interval": int(_CV_STATUS["keyframe_interval"]),
        "src_corners": _CV_STATUS["src_corners"],
        "available_videos": list(_CV_STATUS["available_videos"]),
        "home_name": _CV_STATUS["home_name"],
        "away_name": _CV_STATUS["away_name"],
        "proc_ms": round(float(_CV_STATUS["proc_ms"]), 2),
        "cpu_savings_pct": round(float(_CV_STATUS["cpu_savings_pct"]), 2),
        "players_detected": int(_CV_STATUS["players_detected"]),
        "frames_received": int(_CV_LIVE_STATE["frames_received"]),
        "last_error": _CV_STATUS["last_error"],
        "updated_at": round(float(_CV_STATUS["updated_at"]), 3),
    }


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
    if parsed.path == "/cv/status":
        return _http_json_response_v12(cv_status_payload())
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
    if parsed.path == "/cv/status":
        resp = connection.respond(http.HTTPStatus.OK, json.dumps(cv_status_payload()))
        resp.headers["Content-Type"] = "application/json"
        resp.headers["Access-Control-Allow-Origin"] = "*"
        return resp
    return None


async def handle_cv_ingest(websocket: Any) -> None:
    global _CV_PUBLISHER_WS
    auth_hdr = _extract_auth_header(websocket)
    if not verify_ingest_bearer(auth_hdr):
        await websocket.close(code=4001, reason="Unauthorized")
        return

    _CV_PUBLISHER_WS = websocket
    _CV_STATUS["connected"] = True
    _CV_STATUS["updated_at"] = time.time()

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

            if not isinstance(data, dict):
                continue

            if data.get("type") == "cv_status":
                vids = data.get("available_videos", [])
                safe_vids = [Path(str(v)).name for v in vids if _SAFE_VIDEO_NAME_RE.match(Path(str(v)).name)][:50] if isinstance(vids, list) else ["sample_broadcast.mp4"]
                _CV_STATUS.update({
                    "connected": True,
                    "active_detector": str(data.get("active_detector", _CV_STATUS["active_detector"])),
                    "yolo_ready": bool(data.get("yolo_ready", _CV_STATUS["yolo_ready"])),
                    "source_type": str(data.get("source_type", _CV_STATUS["source_type"])),
                    "video_name": Path(str(data.get("video_name", _CV_STATUS["video_name"]))).name,
                    "stream_url_masked": _mask_stream_url(str(data.get("stream_url", ""))),
                    "loop": bool(data.get("loop", _CV_STATUS["loop"])),
                    "keyframe_interval": int(data.get("keyframe_interval", _CV_STATUS["keyframe_interval"])),
                    "src_corners": data.get("src_corners", _CV_STATUS["src_corners"]),
                    "available_videos": safe_vids or ["sample_broadcast.mp4"],
                    "home_name": str(data.get("home_name", _CV_STATUS["home_name"]))[:24],
                    "away_name": str(data.get("away_name", _CV_STATUS["away_name"]))[:24],
                    "proc_ms": float(data.get("proc_ms", _CV_STATUS["proc_ms"])),
                    "cpu_savings_pct": float(data.get("cpu_savings_pct", _CV_STATUS["cpu_savings_pct"])),
                    "last_error": str(data.get("last_error", ""))[:200],
                    "updated_at": time.time(),
                })
                continue

            if not isinstance(data.get("ball"), dict):
                continue

            t_sec = float(data.get("t_sec", time.time()))
            bx = float(data["ball"].get("x", 50.0))
            by = float(data["ball"].get("y", 50.0))
            players = data.get("players") if isinstance(data.get("players"), list) else []

            clean = integrity.filter(t_sec, bx, by, is_reset=(_CV_LIVE_STATE["frames_received"] == 0 or bool(data.get("is_reset"))))
            match_rv.advance_clock(clean["t_sec"])
            werr = evaluate_pitch_telemetry(
                {"x": clean["x"], "y": clean["y"]},
                players,
                prev_mom,
            )
            werr["integrity_ok"] = clean["integrity_ok"]
            prev_mom = werr["pressure_home"] - werr["pressure_away"]

            cv_meta = data.get("cv_meta", {}) if isinstance(data.get("cv_meta"), dict) else {}
            if cv_meta:
                if "detector_engine" in cv_meta:
                    _CV_STATUS["active_detector"] = str(cv_meta["detector_engine"])
                if "proc_ms" in cv_meta:
                    _CV_STATUS["proc_ms"] = float(cv_meta["proc_ms"])
                if "cpu_savings_pct" in cv_meta:
                    _CV_STATUS["cpu_savings_pct"] = float(cv_meta["cpu_savings_pct"])
            _CV_STATUS["players_detected"] = len(players[:24])
            _CV_STATUS["updated_at"] = time.time()

            snap = match_rv.snapshot()
            _CV_LIVE_STATE["frame"] = {
                "version": "1.0",
                "match_id": str(data.get("match_id", "WERR-CV-LIVE")),
                "home_name": str(data.get("home_name", "CV HOME")),
                "away_name": str(data.get("away_name", "CV AWAY")),
                "source_mode": "cv:vision",
                "t_sec": clean["t_sec"],
                "is_reset": bool(data.get("is_reset")),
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
                "cv_meta": cv_meta,
                "werr": werr,
            }
            _CV_LIVE_STATE["updated_at"] = time.time()
            _CV_LIVE_STATE["frames_received"] += 1
    except _WS_CLOSED_EXC:
        return
    finally:
        if _CV_PUBLISHER_WS is websocket:
            _CV_PUBLISHER_WS = None
            _CV_STATUS["connected"] = False


async def handle_cv_control(websocket: Any) -> None:
    """Authenticated WebSocket admin control channel for Phase 3 CV Vision Studio."""
    try:
        raw_auth = await asyncio.wait_for(websocket.recv(), timeout=5.0)
        auth_msg = json.loads(raw_auth if isinstance(raw_auth, str) else raw_auth.decode("utf-8", errors="ignore"))
    except Exception:
        await websocket.send(json.dumps({"ok": False, "code": 401, "error": "Auth timeout or invalid JSON"}))
        await websocket.close(code=4001, reason="Unauthorized")
        return

    token = str(auth_msg.get("token", "")).strip() if isinstance(auth_msg, dict) else ""
    if not isinstance(auth_msg, dict) or auth_msg.get("type") != "auth" or not verify_ingest_bearer(f"Bearer {token}"):
        await websocket.send(json.dumps({"ok": False, "code": 401, "error": "Unauthorized"}))
        await websocket.close(code=4001, reason="Unauthorized")
        return

    await websocket.send(json.dumps({"ok": True, "authenticated": True, "status": cv_status_payload()}))

    try:
        async for raw_msg in websocket:
            text = raw_msg if isinstance(raw_msg, str) else raw_msg.decode("utf-8", errors="ignore")
            try:
                msg = json.loads(text)
            except Exception:
                await websocket.send(json.dumps({"ok": False, "code": 400, "error": "Invalid JSON"}))
                continue

            if not isinstance(msg, dict):
                await websocket.send(json.dumps({"ok": False, "code": 400, "error": "Payload must be an object"}))
                continue

            cmd = str(msg.get("cmd", "")).strip()
            if cmd == "get_status":
                await websocket.send(json.dumps({"ok": True, "status": cv_status_payload()}))
            elif cmd == "update_config":
                ok, result = validate_cv_config(msg.get("config"))
                if not ok:
                    await websocket.send(json.dumps({"ok": False, "code": 400, "error": result}))
                    continue
                if _CV_PUBLISHER_WS is None:
                    await websocket.send(json.dumps({"ok": False, "code": 503, "error": "CV worker offline"}))
                    continue
                try:
                    await _CV_PUBLISHER_WS.send(json.dumps({"cmd": "update_config", "config": result}, separators=(",", ":")))
                except Exception:
                    await websocket.send(json.dumps({"ok": False, "code": 503, "error": "CV worker disconnected"}))
                    continue
                await asyncio.sleep(0.4)
                await websocket.send(json.dumps({"ok": True, "applied": result, "status": cv_status_payload()}))
            elif cmd == "restart_stream":
                if _CV_PUBLISHER_WS is None:
                    await websocket.send(json.dumps({"ok": False, "code": 503, "error": "CV worker offline"}))
                    continue
                try:
                    await _CV_PUBLISHER_WS.send(json.dumps({"cmd": "restart_stream"}, separators=(",", ":")))
                except Exception:
                    await websocket.send(json.dumps({"ok": False, "code": 503, "error": "CV worker disconnected"}))
                    continue
                await asyncio.sleep(0.3)
                await websocket.send(json.dumps({"ok": True, "restarted": True, "status": cv_status_payload()}))
            else:
                await websocket.send(json.dumps({"ok": False, "code": 400, "error": "Unknown command"}))
    except _WS_CLOSED_EXC:
        return


async def stream_handler(websocket: Any, legacy_path: Optional[str] = None) -> None:
    raw_path = _extract_request_path(websocket, legacy_path)
    parsed = urlparse(raw_path)

    if parsed.path == "/ws/ingest":
        await handle_cv_ingest(websocket)
        return
    if parsed.path == "/ws/cv-control":
        await handle_cv_control(websocket)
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
            last_sent_ts = -1.0
            while True:
                now = time.time()
                cv_frame = _CV_LIVE_STATE["frame"]
                upd = _CV_LIVE_STATE["updated_at"]
                if cv_frame is not None and (now - upd) <= 5.0:
                    if upd != last_sent_ts:
                        last_sent_ts = upd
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
                        "away_name": "CV READY",
                        "source_mode": "cv_standby_synthetic",
                        "score": {"home": 0, "away": 0},
                        "players_on_pitch": {"home": 11, "away": 11},
                        "werr": werr,
                    }
                    await websocket.send(json.dumps(payload, separators=(",", ":")))
                    t_sec = round(t_sec + 0.1, 3)
                await asyncio.sleep(0.05)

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

    except _WS_CLOSED_EXC:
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
