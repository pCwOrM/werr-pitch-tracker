"""
WERR Pitch Tracker Unified FastAPI + WebSocket Server
=====================================================
Runs on 127.0.0.1:8765 behind Cloudflare Tunnel (`tracker-ws.werr.io`).
Provides:
  - Public read-only endpoints: /health, /fixtures, /cv/status
  - Membership workflow: POST /v1/auth/register, GET /v1/admin/decision, GET /v1/auth/me
  - Pro HDD Video Library: GET /v1/videos, POST /v1/videos/upload, DELETE /v1/videos/{filename}
  - Internal zero-port pull endpoint: GET /v1/internal/stage/{stage_token}
  - WebSockets: /ws, /ws/ingest, /ws/cv-control
"""

from __future__ import annotations

import asyncio
import html
import json
import math
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Header, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from backend.adapters.kloppy_adapter import load_pitchstream_json
from backend.adapters.live_feed_adapter import (
    fetch_apifootball_live,
    fetch_sportmonks_ball_coordinates,
    generate_synthetic_frame,
    synthesize_tactical_players,
)
from backend.mailer import send_application_emails, send_decision_email
from backend.membership import MAX_USER_VIDEOS, MAX_VIDEO_BYTES, SHARED_VIDEOS, MembershipStore
from backend.werr_pitch_kernel import (
    FeedIntegrityFilter,
    MatchStateMachine,
    evaluate_pitch_telemetry,
)
from backend.ws_server import (
    _CV_LIVE_STATE,
    _CV_STATUS,
    _SAFE_VIDEO_RE_CHECK,
    MAX_INGEST_BYTES,
    ROOT,
    SAMPLE_REPLAY,
    _mask_stream_url,
    cv_status_payload,
    get_cached_fixtures,
    health_payload,
    load_dotenv_file,
    validate_cv_config,
    verify_ingest_bearer,
)

load_dotenv_file(ROOT / ".env")

PUBLIC_API_ORIGIN = os.getenv("PUBLIC_API_ORIGIN", "https://tracker-ws.werr.io").rstrip("/")
STAGE_DIR = Path(os.getenv("WERR_STAGE_DIR", "/tmp/werr_stage"))
STAGE_DIR.mkdir(parents=True, exist_ok=True)
if os.name == "posix":
    try:
        os.chmod(STAGE_DIR, 0o700)
    except OSError:
        pass

app = FastAPI(title="WERR Pitch Tracker API", version="2.0.0", docs_url=None, redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next: Any):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


store = MembershipStore()
_CV_PUBLISHER_WS: Optional[WebSocket] = None
_VIDEO_OP_FUTURES: Dict[str, asyncio.Future[Any]] = {}
_STAGE_FILES: Dict[str, Dict[str, Any]] = {}
_REGISTER_RATE: Dict[str, List[float]] = {}


class RegisterRequest(BaseModel):
    name: str
    email: str
    use_case: str
    lang: str = "tr"


def _extract_bearer(authorization: Optional[str]) -> str:
    if not authorization:
        return ""
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return ""


def _require_pro(authorization: Optional[str]) -> Dict[str, Any]:
    tok = _extract_bearer(authorization)
    principal = store.verify_api_key(tok)
    if not principal:
        raise HTTPException(status_code=401, detail="Valid Pro API key required")
    return principal


def _sync_cv_connected() -> Dict[str, Any]:
    data = cv_status_payload()
    now = time.time()
    recent = _CV_LIVE_STATE["frame"] is not None and (now - _CV_LIVE_STATE["updated_at"]) <= 5.0
    data["connected"] = bool(_CV_PUBLISHER_WS is not None or recent)
    return data


@app.get("/health")
def get_health() -> Dict[str, Any]:
    return health_payload()


@app.get("/fixtures")
def get_fixtures(provider: str = Query("all")) -> Dict[str, Any]:
    return get_cached_fixtures(provider.lower())


@app.get("/cv/status")
def get_cv_status() -> Dict[str, Any]:
    return _sync_cv_connected()


@app.post("/v1/auth/register")
def register_member(req: RegisterRequest, request: Request) -> JSONResponse:
    client_ip = (
        request.headers.get("cf-connecting-ip")
        or (request.client.host if request.client else "unknown")
    ).strip()
    now = time.time()
    recent = [ts for ts in _REGISTER_RATE.get(client_ip, []) if now - ts < 600.0]
    if len(recent) >= 5:
        _REGISTER_RATE[client_ip] = recent
        return JSONResponse(status_code=429, content={"ok": False, "error": "Too many applications. Please try again later."})
    recent.append(now)
    _REGISTER_RATE[client_ip] = recent

    ok, user_or_err, dec_token = store.register_applicant(req.name, req.email, req.use_case, req.lang)
    if not ok or not dec_token:
        return JSONResponse(status_code=400, content={"ok": False, "error": user_or_err.get("error", "Invalid input")})

    approve_url = f"{PUBLIC_API_ORIGIN}/v1/admin/decision?token={dec_token}&action=approve"
    reject_url = f"{PUBLIC_API_ORIGIN}/v1/admin/decision?token={dec_token}&action=reject"

    threading.Thread(
        target=send_application_emails,
        args=(user_or_err, approve_url, reject_url),
        daemon=True,
    ).start()

    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "status": "pending",
            "message": "Application received and sent for admin review.",
        },
    )


@app.get("/v1/admin/decision", response_class=HTMLResponse)
def admin_decision(token: str = Query(...), action: str = Query(...)) -> HTMLResponse:
    act = action.strip().lower()
    if act not in ("approve", "reject"):
        return HTMLResponse("<h3>Invalid action</h3>", status_code=400)

    approve = act == "approve"
    ok, user_or_err, raw_api_key = store.apply_decision(token, approve=approve)
    if not ok:
        err = html.escape(str(user_or_err.get("error", "Invalid token")), quote=True)
        return HTMLResponse(
            f"<html><body style='font-family:sans-serif;background:#070b12;color:#fda4af;padding:32px;'><h2>Decision Error</h2><p>{err}</p></body></html>",
            status_code=400,
        )

    threading.Thread(
        target=send_decision_email,
        args=(user_or_err, approve, raw_api_key),
        daemon=True,
    ).start()

    title = "Onaylandı &amp; API Key Gönderildi" if approve else "Başvuru Reddedildi"
    color = "#10b981" if approve else "#f43f5e"
    safe_name = html.escape(str(user_or_err["name"]), quote=True)
    safe_email = html.escape(str(user_or_err["email"]), quote=True)
    safe_status = html.escape(str(user_or_err["status"]), quote=True)
    return HTMLResponse(
        f"""<!DOCTYPE html><html><body style="font-family:Inter,sans-serif;background:#070b12;color:#e6edf7;padding:40px;">
        <div style="max-width:520px;margin:0 auto;background:#0d1422;border:1px solid #1e2c45;border-radius:12px;padding:24px;">
          <h2 style="color:{color};margin-top:0;">{title}</h2>
          <p><strong>Başvuru Sahibi:</strong> {safe_name} ({safe_email})</p>
          <p><strong>Durum:</strong> {safe_status}</p>
          <p style="color:#8a9bb8;font-size:13px;">Başvuru sahibine bilgilendirme e-postası gönderildi.</p>
        </div></body></html>""",
        status_code=200,
    )


@app.get("/v1/auth/me")
def auth_me(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    principal = _require_pro(authorization)
    return {
        "ok": True,
        "user": principal,
        "entitlements": {
            "oed_bridge": True,
            "cv_studio_pro": True,
            "openvino_yolo": True,
            "rtsp": True,
            "max_videos": MAX_USER_VIDEOS,
            "max_video_mb": MAX_VIDEO_BYTES // (1024 * 1024),
        },
    }


@app.get("/v1/videos")
def list_videos(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    principal = _require_pro(authorization)
    mine = store.list_user_videos(principal["user_id"])
    return {
        "ok": True,
        "shared": list(SHARED_VIDEOS),
        "mine": mine,
        "count": len(mine),
        "max_videos": MAX_USER_VIDEOS,
        "max_video_mb": MAX_VIDEO_BYTES // (1024 * 1024),
    }


@app.post("/v1/videos/upload")
async def upload_video(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    principal = _require_pro(authorization)
    uid = principal["user_id"]

    if _CV_PUBLISHER_WS is None:
        raise HTTPException(status_code=503, detail="CV worker is currently offline")

    raw_name = Path(file.filename or "upload.mp4").name
    safe_name = raw_name.replace(" ", "_")
    if not _SAFE_VIDEO_RE_CHECK(safe_name) or safe_name in SHARED_VIDEOS:
        raise HTTPException(
            status_code=400,
            detail="Invalid filename (allowed: letters, digits, ._- ending in .mp4/.mkv/.mov/.avi; cannot use shared names)",
        )

    if not store.has_user_video(uid, safe_name) and store.count_user_videos(uid) >= MAX_USER_VIDEOS:
        raise HTTPException(
            status_code=400,
            detail=f"Video limit reached ({MAX_USER_VIDEOS}/{MAX_USER_VIDEOS}). Delete a video first.",
        )

    stage_token = secrets.token_urlsafe(24)
    stage_path = STAGE_DIR / f"{stage_token}_{safe_name}"
    total_bytes = 0
    try:
        with open(stage_path, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_VIDEO_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds {MAX_VIDEO_BYTES // (1024 * 1024)} MB limit",
                    )
                out.write(chunk)

        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")

        _STAGE_FILES[stage_token] = {
            "path": stage_path,
            "expires_at": time.time() + 60.0,
            "user_id": uid,
            "filename": safe_name,
        }

        op_id = secrets.token_hex(8)
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        _VIDEO_OP_FUTURES[op_id] = fut

        await _CV_PUBLISHER_WS.send_text(
            json.dumps(
                {
                    "cmd": "fetch_user_video",
                    "op_id": op_id,
                    "user_id": uid,
                    "filename": safe_name,
                    "pull_url": f"{PUBLIC_API_ORIGIN}/v1/internal/stage/{stage_token}",
                },
                separators=(",", ":"),
            )
        )

        try:
            op_res = await asyncio.wait_for(fut, timeout=30.0)
        finally:
            _VIDEO_OP_FUTURES.pop(op_id, None)

        if not isinstance(op_res, dict) or not op_res.get("ok"):
            raise HTTPException(status_code=400, detail=op_res.get("error", "Video validation failed on CV worker"))

        ok_db, db_msg = store.add_user_video(uid, safe_name, total_bytes)
        if not ok_db:
            raise HTTPException(status_code=400, detail=db_msg)

        return {
            "ok": True,
            "filename": safe_name,
            "size_bytes": total_bytes,
            "mine": store.list_user_videos(uid),
            "max_videos": MAX_USER_VIDEOS,
        }
    finally:
        _STAGE_FILES.pop(stage_token, None)
        try:
            if stage_path.exists():
                stage_path.unlink()
        except Exception:
            pass


@app.delete("/v1/videos/{filename}")
async def delete_video(
    filename: str,
    authorization: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    principal = _require_pro(authorization)
    uid = principal["user_id"]
    clean_name = Path(filename).name
    if clean_name in SHARED_VIDEOS:
        raise HTTPException(status_code=403, detail="Shared demo videos cannot be deleted")
    if not _SAFE_VIDEO_RE_CHECK(clean_name):
        raise HTTPException(status_code=400, detail="Invalid filename")

    ok_db, msg = store.delete_user_video(uid, clean_name)
    if not ok_db:
        raise HTTPException(status_code=404, detail=msg)

    if _CV_PUBLISHER_WS is not None:
        op_id = secrets.token_hex(8)
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        _VIDEO_OP_FUTURES[op_id] = fut
        try:
            await _CV_PUBLISHER_WS.send_text(
                json.dumps(
                    {
                        "cmd": "delete_user_video",
                        "op_id": op_id,
                        "user_id": uid,
                        "filename": clean_name,
                    },
                    separators=(",", ":"),
                )
            )
            await asyncio.wait_for(fut, timeout=10.0)
        except Exception:
            pass
        finally:
            _VIDEO_OP_FUTURES.pop(op_id, None)

    return {"ok": True, "deleted": clean_name, "mine": store.list_user_videos(uid)}


@app.get("/v1/internal/stage/{stage_token}")
def pull_staged_video(stage_token: str, authorization: Optional[str] = Header(default=None)) -> FileResponse:
    if not verify_ingest_bearer(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized")
    meta = _STAGE_FILES.get(stage_token)
    if not meta or time.time() > float(meta["expires_at"]):
        raise HTTPException(status_code=404, detail="Stage token expired or invalid")
    p: Path = meta["path"]
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Staged file missing")
    return FileResponse(path=str(p), filename=meta["filename"], media_type="application/octet-stream")


@app.websocket("/ws/ingest")
async def ws_ingest(websocket: WebSocket) -> None:
    global _CV_PUBLISHER_WS
    auth_hdr = websocket.headers.get("authorization")
    if not verify_ingest_bearer(auth_hdr):
        await websocket.close(code=4001, reason="Unauthorized")
        return

    await websocket.accept()
    _CV_PUBLISHER_WS = websocket
    _CV_STATUS["connected"] = True
    _CV_STATUS["updated_at"] = time.time()

    integrity = FeedIntegrityFilter()
    match_rv = MatchStateMachine()
    prev_mom = 0.0

    try:
        while True:
            raw_text = await websocket.receive_text()
            if len(raw_text) > MAX_INGEST_BYTES:
                continue
            try:
                data = json.loads(raw_text)
            except Exception:
                continue
            if not isinstance(data, dict):
                continue

            msg_type = data.get("type")
            if msg_type == "video_op_result":
                op_id = str(data.get("op_id", ""))
                fut = _VIDEO_OP_FUTURES.get(op_id)
                if fut and not fut.done():
                    fut.set_result(data)
                continue

            if msg_type == "cv_status":
                vids = data.get("available_videos", [])
                safe_vids = (
                    [Path(str(v)).name for v in vids if _SAFE_VIDEO_RE_CHECK(Path(str(v)).name)][:50]
                    if isinstance(vids, list)
                    else list(SHARED_VIDEOS)
                )
                _CV_STATUS.update(
                    {
                        "connected": True,
                        "active_detector": str(data.get("active_detector", _CV_STATUS["active_detector"])),
                        "yolo_ready": bool(data.get("yolo_ready", _CV_STATUS["yolo_ready"])),
                        "source_type": str(data.get("source_type", _CV_STATUS["source_type"])),
                        "video_name": Path(str(data.get("video_name", _CV_STATUS["video_name"]))).name,
                        "stream_url_masked": _mask_stream_url(str(data.get("stream_url", ""))),
                        "loop": bool(data.get("loop", _CV_STATUS["loop"])),
                        "keyframe_interval": int(data.get("keyframe_interval", _CV_STATUS["keyframe_interval"])),
                        "src_corners": data.get("src_corners", _CV_STATUS["src_corners"]),
                        "available_videos": safe_vids or list(SHARED_VIDEOS),
                        "home_name": str(data.get("home_name", _CV_STATUS["home_name"]))[:24],
                        "away_name": str(data.get("away_name", _CV_STATUS["away_name"]))[:24],
                        "proc_ms": float(data.get("proc_ms", _CV_STATUS["proc_ms"])),
                        "cpu_savings_pct": float(data.get("cpu_savings_pct", _CV_STATUS["cpu_savings_pct"])),
                        "last_error": str(data.get("last_error", ""))[:200],
                        "updated_at": time.time(),
                    }
                )
                continue

            if not isinstance(data.get("ball"), dict):
                continue

            t_sec = float(data.get("t_sec", time.time()))
            bx = float(data["ball"].get("x", 50.0))
            by = float(data["ball"].get("y", 50.0))
            players = data.get("players") if isinstance(data.get("players"), list) else []

            clean = integrity.filter(
                t_sec,
                bx,
                by,
                is_reset=(_CV_LIVE_STATE["frames_received"] == 0 or bool(data.get("is_reset"))),
            )
            match_rv.advance_clock(clean["t_sec"])
            werr = evaluate_pitch_telemetry({"x": clean["x"], "y": clean["y"]}, players, prev_mom)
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
    except WebSocketDisconnect:
        return
    finally:
        if _CV_PUBLISHER_WS is websocket:
            _CV_PUBLISHER_WS = None
            _CV_STATUS["connected"] = False


@app.websocket("/ws/cv-control")
async def ws_cv_control(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
        auth_msg = json.loads(raw_auth)
    except Exception:
        await websocket.send_text(json.dumps({"ok": False, "code": 401, "error": "Auth timeout or invalid JSON"}))
        await websocket.close(code=4001)
        return

    token = str(auth_msg.get("token", "")).strip() if isinstance(auth_msg, dict) else ""
    principal = store.verify_api_key(token) if isinstance(auth_msg, dict) and auth_msg.get("type") == "auth" else None
    if not principal:
        await websocket.send_text(json.dumps({"ok": False, "code": 401, "error": "Unauthorized"}))
        await websocket.close(code=4001)
        return

    await websocket.send_text(
        json.dumps({"ok": True, "authenticated": True, "user": principal, "status": _sync_cv_connected()})
    )

    try:
        while True:
            text = await websocket.receive_text()
            try:
                msg = json.loads(text)
            except Exception:
                await websocket.send_text(json.dumps({"ok": False, "code": 400, "error": "Invalid JSON"}))
                continue

            if not isinstance(msg, dict):
                await websocket.send_text(json.dumps({"ok": False, "code": 400, "error": "Payload must be an object"}))
                continue

            cmd = str(msg.get("cmd", "")).strip()
            if cmd == "get_status":
                await websocket.send_text(json.dumps({"ok": True, "status": _sync_cv_connected()}))
            elif cmd == "update_config":
                ok, result = validate_cv_config(msg.get("config"))
                if not ok:
                    await websocket.send_text(json.dumps({"ok": False, "code": 400, "error": result}))
                    continue
                if result["source_type"] == "user_video":
                    if principal["role"] != "admin" and not store.has_user_video(principal["user_id"], result["video_name"]):
                        await websocket.send_text(
                            json.dumps({"ok": False, "code": 403, "error": "Video not found in your personal library"})
                        )
                        continue
                    result["owner_user_id"] = principal["user_id"]

                if _CV_PUBLISHER_WS is None:
                    await websocket.send_text(json.dumps({"ok": False, "code": 503, "error": "CV worker offline"}))
                    continue

                await _CV_PUBLISHER_WS.send_text(
                    json.dumps({"cmd": "update_config", "config": result}, separators=(",", ":"))
                )
                await asyncio.sleep(0.4)
                await websocket.send_text(json.dumps({"ok": True, "applied": result, "status": _sync_cv_connected()}))
            elif cmd == "restart_stream":
                if _CV_PUBLISHER_WS is None:
                    await websocket.send_text(json.dumps({"ok": False, "code": 503, "error": "CV worker offline"}))
                    continue
                await _CV_PUBLISHER_WS.send_text(json.dumps({"cmd": "restart_stream"}, separators=(",", ":")))
                await asyncio.sleep(0.3)
                await websocket.send_text(json.dumps({"ok": True, "restarted": True, "status": _sync_cv_connected()}))
            else:
                await websocket.send_text(json.dumps({"ok": False, "code": 400, "error": "Unknown command"}))
    except WebSocketDisconnect:
        return


@app.websocket("/ws")
async def ws_stream(websocket: WebSocket) -> None:
    await websocket.accept()
    qs = websocket.query_params
    mode = (qs.get("mode") or os.getenv("DEFAULT_MODE", "replay")).lower()
    provider = (qs.get("provider") or "auto").lower()
    try:
        fixture_id = int(qs.get("fixture") or "0")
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
                        await websocket.send_text(json.dumps(cv_frame, separators=(",", ":")))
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
                    await websocket.send_text(json.dumps(payload, separators=(",", ":")))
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
                    await websocket.send_text(json.dumps(payload, separators=(",", ":")))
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

                        anchor_x = float(frame["ball"]["x"])
                        anchor_y = float(frame["ball"]["y"])
                        target_x = max(5.0, min(95.0, anchor_x + 14.0 * math.sin(stream_t * 0.55) + 6.0 * math.cos(stream_t * 0.23)))
                        target_y = max(6.0, min(94.0, anchor_y + 12.0 * math.cos(stream_t * 0.72)))
                        live_bx += (target_x - live_bx) * 0.18
                        live_by += (target_y - live_by) * 0.18

                        frame["ball"] = {**frame["ball"], "x": round(live_bx, 3), "y": round(live_by, 3)}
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
                await websocket.send_text(json.dumps(payload, separators=(",", ":")))
                t_sec = round(t_sec + 0.1, 3)
                poll_tick += 1
                await asyncio.sleep(0.1)
    except WebSocketDisconnect:
        return
