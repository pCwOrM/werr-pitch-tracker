"""
WERR Phase 3 Hybrid CPU Computer Vision Pipeline
================================================
Combines OpenVINO YOLOv8n (or built-in fast OpenCV HSV/contour detector)
+ OpenCV Homography with the WERR Hybrid Keyframe Scheduler:
  - Runs full detector inference on keyframes (every N frames) OR whenever
    the Z/9Z Modular Residue Chassis hits bifurcation (tau=6) or rupture (tau=0).
  - Uses O(1) kinematic/procedural interpolation during laminar (tau=3) frames,
    reducing bare-metal CPU inference load without requiring a GPU.
  - Receives authenticated hot-swap control commands over its outbound
    WebSocket connection (zero inbound ports required).

Modes:
  - `--dry-run`: zero-dependency synthetic 25 Hz scheduler benchmark
  - `--generate-test-video <path.mp4>`: generate perspective broadcast test clip
  - `--video <path.mp4> [--loop] [--push-ws wss://tracker-ws.werr.io/ws/ingest]`
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.werr_pitch_kernel import evaluate_pitch_telemetry

DEFAULT_SRC_CORNERS: List[List[float]] = [[110.0, 68.0], [530.0, 68.0], [610.0, 332.0], [30.0, 332.0]]
DST_CORNERS: List[List[float]] = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]
_SAFE_VIDEO_RE = re.compile(r"^[A-Za-z0-9._-]+\.(mp4|mkv|mov|avi)$", re.IGNORECASE)


def _load_env_if_present() -> None:
    for candidate in (ROOT / ".env", Path.cwd() / ".env"):
        if candidate.exists():
            for raw in candidate.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v


class WerrHybridKeyframeScheduler:
    """Schedules heavy detection using Z/9Z tactical regimes."""

    def __init__(self, base_keyframe_interval: int = 5) -> None:
        self.base_interval = max(1, min(15, int(base_keyframe_interval)))
        self.prev_momentum = 0.0
        self.total_frames = 0
        self.detector_calls = 0

    def should_run_detector(self, frame_idx: int, ball: Dict[str, Any]) -> Tuple[bool, int]:
        self.total_frames += 1
        tel = evaluate_pitch_telemetry(ball, [], self.prev_momentum)
        self.prev_momentum = tel["pressure_home"] - tel["pressure_away"]
        regime = tel["regime_mod9"]

        if regime in (0, 6) or (frame_idx % self.base_interval == 0):
            self.detector_calls += 1
            return True, regime
        return False, regime

    def summary(self) -> Dict[str, Any]:
        skipped = self.total_frames - self.detector_calls
        savings_pct = (skipped / self.total_frames * 100.0) if self.total_frames else 0.0
        speedup = (self.total_frames / self.detector_calls) if self.detector_calls else 1.0
        return {
            "total_frames": self.total_frames,
            "detector_calls": self.detector_calls,
            "interpolated_frames": skipped,
            "cpu_savings_pct": round(savings_pct, 2),
            "effective_speedup_x": round(speedup, 2),
        }


def run_dry_benchmark(num_frames: int = 300) -> Dict[str, Any]:
    scheduler = WerrHybridKeyframeScheduler(base_keyframe_interval=5)
    for i in range(num_frames):
        t = i * 0.04
        bx = 50.0 + 22.0 * math.sin(t * 0.45) + 14.0 * math.sin(t * 0.13)
        by = 50.0 + 24.0 * math.cos(t * 0.65)
        scheduler.should_run_detector(i, {"x": bx, "y": by})
    return scheduler.summary()


def list_local_videos(videos_dir: Path) -> List[str]:
    if not videos_dir.exists() or not videos_dir.is_dir():
        return []
    items = [
        p.name
        for p in sorted(videos_dir.iterdir(), key=lambda x: x.name.lower())
        if p.is_file() and _SAFE_VIDEO_RE.match(p.name)
    ]
    return items


def generate_test_video(out_path: str, num_frames: int = 250, fps: int = 25, tempo: float = 1.0) -> None:
    import cv2
    import numpy as np

    w, h = 640, 360
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(out_path, fourcc, fps, (w, h))
    if not writer.isOpened():
        raise RuntimeError(f"Could not open VideoWriter for {out_path}")

    H_inv = cv2.getPerspectiveTransform(
        np.array(DST_CORNERS, dtype=np.float32),
        np.array(DEFAULT_SRC_CORNERS, dtype=np.float32),
    )

    def to_px(nx: float, ny: float) -> Tuple[int, int]:
        pt = cv2.perspectiveTransform(np.array([[[nx, ny]]], dtype=np.float32), H_inv)[0][0]
        return int(round(pt[0])), int(round(pt[1]))

    home_base = [(8, 50), (22, 20), (20, 40), (20, 60), (22, 80), (40, 28), (38, 50), (40, 72), (58, 24), (62, 50), (58, 76)]
    away_base = [(92, 50), (78, 20), (80, 40), (80, 60), (78, 80), (60, 28), (62, 50), (60, 72), (42, 24), (38, 50), (42, 76)]
    poly = np.array([to_px(0, 0), to_px(100, 0), to_px(100, 100), to_px(0, 100)], dtype=np.int32)

    for i in range(num_frames):
        t = (i / float(fps)) * tempo
        frame = np.full((h, w, 3), (18, 24, 34), dtype=np.uint8)
        cv2.fillPoly(frame, [poly], (28, 105, 58))
        cv2.polylines(frame, [poly], True, (230, 240, 235), 2)
        cv2.line(frame, to_px(50, 0), to_px(50, 100), (230, 240, 235), 2)

        bx = 50.0 + 26.0 * math.sin(t * 0.7) + 10.0 * math.sin(t * 0.25)
        by = 50.0 + 24.0 * math.cos(t * 0.9)

        for idx, (px, py) in enumerate(home_base):
            sx = px if idx == 0 else max(4.0, min(96.0, px + (bx - 50.0) * 0.28))
            sy = py if idx == 0 else max(5.0, min(95.0, py + (by - 50.0) * 0.20))
            cx_p, cy_p = to_px(sx, sy)
            cv2.circle(frame, (cx_p, cy_p), 6, (240, 110, 40), -1)

        for idx, (px, py) in enumerate(away_base):
            sx = px if idx == 0 else max(4.0, min(96.0, px + (bx - 50.0) * 0.28))
            sy = py if idx == 0 else max(5.0, min(95.0, py + (by - 50.0) * 0.20))
            cx_p, cy_p = to_px(sx, sy)
            cv2.circle(frame, (cx_p, cy_p), 6, (50, 60, 235), -1)

        bpx, bpy = to_px(bx, by)
        cv2.circle(frame, (bpx, bpy), 5, (255, 255, 255), -1)
        writer.write(frame)

    writer.release()
    print(f"[WERR-CV] Generated synthetic broadcast test video: {out_path} ({num_frames} frames @ {fps}fps)")


def _map_pt(px: float, py: float, H: Any) -> Tuple[float, float]:
    import cv2
    import numpy as np

    pt = cv2.perspectiveTransform(np.array([[[px, py]]], dtype=np.float32), H)[0][0]
    return (
        round(max(0.0, min(100.0, float(pt[0]))), 2),
        round(max(0.0, min(100.0, float(pt[1]))), 2),
    )


def _detect_objects_opencv(
    frame_640: Any, H: Any, prev_ball: Optional[Tuple[float, float]] = None
) -> Tuple[Tuple[float, float], List[Dict[str, Any]]]:
    import cv2
    import numpy as np

    hsv = cv2.cvtColor(frame_640, cv2.COLOR_BGR2HSV)

    ball_mask = cv2.inRange(hsv, np.array([0, 0, 200], dtype=np.uint8), np.array([180, 55, 255], dtype=np.uint8))
    cnts_b, _ = cv2.findContours(ball_mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    ball_px: Optional[Tuple[float, float]] = None
    best_score = 0.0
    for c in cnts_b:
        area = cv2.contourArea(c)
        if 12.0 <= area <= 220.0:
            x, y, bw, bh = cv2.boundingRect(c)
            ratio = min(bw, bh) / max(1.0, max(bw, bh))
            fill = area / max(1.0, float(bw * bh))
            if ratio > 0.65 and fill >= 0.45 and area > best_score:
                best_score = area
                m = cv2.moments(c)
                if m["m00"] > 0:
                    ball_px = (m["m10"] / m["m00"], m["m01"] / m["m00"])
                else:
                    ball_px = (x + bw * 0.5, y + bh * 0.5)

    ball_xy = _map_pt(*ball_px, H) if ball_px else (prev_ball if prev_ball is not None else (50.0, 50.0))

    players: List[Dict[str, Any]] = []
    blue_mask = cv2.inRange(hsv, np.array([95, 100, 80]), np.array([130, 255, 255]))
    cnts_h, _ = cv2.findContours(blue_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for idx, c in enumerate(cnts_h[:11]):
        if cv2.contourArea(c) >= 15.0:
            x, y, bw, bh = cv2.boundingRect(c)
            m = cv2.moments(c)
            cx_sub = (m["m10"] / m["m00"]) if m["m00"] > 0 else (x + bw * 0.5)
            px, py = _map_pt(cx_sub, y + bh, H)
            players.append({"id": f"H{idx+1}", "team": "home", "num": idx + 1, "x": px, "y": py})

    red1 = cv2.inRange(hsv, np.array([0, 120, 80]), np.array([12, 255, 255]))
    red2 = cv2.inRange(hsv, np.array([168, 120, 80]), np.array([180, 255, 255]))
    cnts_a, _ = cv2.findContours(cv2.bitwise_or(red1, red2), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for idx, c in enumerate(cnts_a[:11]):
        if cv2.contourArea(c) >= 15.0:
            x, y, bw, bh = cv2.boundingRect(c)
            m = cv2.moments(c)
            cx_sub = (m["m10"] / m["m00"]) if m["m00"] > 0 else (x + bw * 0.5)
            px, py = _map_pt(cx_sub, y + bh, H)
            players.append({"id": f"A{idx+1}", "team": "away", "num": idx + 1, "x": px, "y": py})

    return ball_xy, players


def _detect_objects_openvino_yolo(
    frame_640: Any, H: Any, yolo_model: Any
) -> Tuple[Tuple[float, float], List[Dict[str, Any]], int]:
    """Run OpenVINO YOLOv8n (COCO person=0, sports ball=32) + HSV jersey team clustering."""
    import cv2
    import numpy as np

    result = yolo_model.predict(frame_640, imgsz=640, conf=0.25, classes=[0, 32], verbose=False)[0]
    boxes = getattr(result, "boxes", None)
    raw_count = int(len(boxes)) if boxes is not None else 0

    ball_xy: Optional[Tuple[float, float]] = None
    best_ball_conf = -1.0
    person_crops: List[Tuple[float, float, float]] = []

    if boxes is not None and raw_count > 0:
        hsv = cv2.cvtColor(frame_640, cv2.COLOR_BGR2HSV)
        xyxy_arr = boxes.xyxy.cpu().numpy()
        cls_arr = boxes.cls.cpu().numpy()
        conf_arr = boxes.conf.cpu().numpy()

        for (x1, y1, x2, y2), cls_id, conf in zip(xyxy_arr, cls_arr, conf_arr):
            cid = int(cls_id)
            if cid == 32 and float(conf) > best_ball_conf:
                best_ball_conf = float(conf)
                ball_xy = _map_pt((x1 + x2) * 0.5, (y1 + y2) * 0.5, H)
            elif cid == 0 and len(person_crops) < 24:
                tx1, tx2 = max(0, int(x1 + (x2 - x1) * 0.2)), min(frame_640.shape[1], int(x2 - (x2 - x1) * 0.2))
                ty1, ty2 = max(0, int(y1 + (y2 - y1) * 0.2)), min(frame_640.shape[0], int(y1 + (y2 - y1) * 0.6))
                hue = 90.0
                if tx2 > tx1 and ty2 > ty1:
                    patch = hsv[ty1:ty2, tx1:tx2, 0]
                    if patch.size > 0:
                        hue = float(np.median(patch))
                px, py = _map_pt((x1 + x2) * 0.5, float(y2), H)
                person_crops.append((px, py, hue))

    players: List[Dict[str, Any]] = []
    if person_crops:
        hues = sorted(p[2] for p in person_crops)
        split_hue = hues[len(hues) // 2] if len(hues) >= 2 else 90.0
        h_idx = 1
        a_idx = 1
        for px, py, hue in person_crops:
            if hue <= split_hue and h_idx <= 11:
                players.append({"id": f"H{h_idx}", "team": "home", "num": h_idx, "x": px, "y": py})
                h_idx += 1
            elif a_idx <= 11:
                players.append({"id": f"A{a_idx}", "team": "away", "num": a_idx, "x": px, "y": py})
                a_idx += 1

    # Fallback to fast OpenCV blob detection on synthetic dot-circle test clips where YOLO finds 0 human silhouettes
    if ball_xy is None or not players:
        cv_ball, cv_players = _detect_objects_opencv(frame_640, H)
        if ball_xy is None:
            ball_xy = cv_ball
        if not players:
            players = cv_players

    return ball_xy, players, raw_count


def _assign_persistent_ids(
    prev_players: List[Dict[str, Any]],
    new_players: List[Dict[str, Any]],
    prev_vel: Dict[str, Tuple[float, float]],
) -> Tuple[List[Dict[str, Any]], Dict[str, Tuple[float, float]]]:
    """Maintain stable player IDs across frames via nearest-neighbor matching."""
    if not prev_players:
        return new_players, {p["id"]: (0.0, 0.0) for p in new_players}

    assigned: List[Dict[str, Any]] = []
    next_vel: Dict[str, Tuple[float, float]] = {}

    for team in ("home", "away"):
        prev_team = [p for p in prev_players if p.get("team") == team]
        new_team = [p for p in new_players if p.get("team") == team]
        used_prev = set()
        used_ids = set()

        # First pass: match nearest previous player within 25.0 pitch units
        for np_obj in new_team:
            best_idx = -1
            best_d = 25.0
            for idx, pp in enumerate(prev_team):
                if idx in used_prev:
                    continue
                d = math.hypot(np_obj["x"] - pp["x"], np_obj["y"] - pp["y"])
                if d < best_d:
                    best_d = d
                    best_idx = idx
            if best_idx >= 0:
                used_prev.add(best_idx)
                pp = prev_team[best_idx]
                pid = str(pp["id"])
                used_ids.add(pid)
                dx = max(-2.5, min(2.5, np_obj["x"] - pp["x"]))
                dy = max(-2.5, min(2.5, np_obj["y"] - pp["y"]))
                ovx, ovy = prev_vel.get(pid, (0.0, 0.0))
                next_vel[pid] = (0.65 * dx + 0.35 * ovx, 0.65 * dy + 0.35 * ovy)
                assigned.append({**np_obj, "id": pid, "num": pp.get("num", np_obj.get("num", 1))})
            else:
                assigned.append({**np_obj, "_unmatched": True})

        prefix = "H" if team == "home" else "A"
        free_num = 1
        for item in assigned:
            if item.get("team") == team and item.pop("_unmatched", False):
                while f"{prefix}{free_num}" in used_ids:
                    free_num += 1
                pid = f"{prefix}{free_num}"
                used_ids.add(pid)
                item["id"] = pid
                item["num"] = free_num
                next_vel[pid] = (0.0, 0.0)

    return assigned, next_vel


def _compute_homography(src_corners: List[List[float]]) -> Any:
    import cv2
    import numpy as np

    return cv2.getPerspectiveTransform(
        np.array(src_corners, dtype=np.float32),
        np.array(DST_CORNERS, dtype=np.float32),
    )


_SAFE_USER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,48}$")


def _safe_user_video_path(user_videos_root: Path, user_id: str, filename: str) -> Optional[Path]:
    uid = str(user_id or "").strip()
    fname = Path(str(filename or "")).name
    if not _SAFE_USER_ID_RE.match(uid) or not _SAFE_VIDEO_RE.match(fname) or ".." in fname:
        return None
    root_res = user_videos_root.resolve()
    target = (root_res / uid / fname).resolve()
    if not str(target).startswith(str(root_res)):
        return None
    return target


def _pull_and_validate_video(pull_url: str, dest_path: Path, token: str) -> Tuple[bool, str]:
    import urllib.request
    import cv2

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    try:
        req = urllib.request.Request(
            pull_url,
            headers={"Authorization": f"Bearer {token}", "User-Agent": "WERR-CV-Worker/1.0"},
        )
        with urllib.request.urlopen(req, timeout=25) as resp, open(tmp_path, "wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        cap = cv2.VideoCapture(str(tmp_path))
        ok = cap.isOpened()
        ret, _ = cap.read() if ok else (False, None)
        cap.release()
        if not ok or not ret:
            tmp_path.unlink(missing_ok=True)
            return False, "Uploaded file is not a readable video"
        tmp_path.replace(dest_path)
        return True, "ok"
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        return False, f"Pull failed: {exc}"


def _resolve_video_source(
    cfg: Dict[str, Any], default_video: Path, videos_dir: Path, user_videos_root: Path
) -> Tuple[str, str]:
    src_type = str(cfg.get("source_type", "sample"))
    if src_type == "rtsp":
        url = str(cfg.get("stream_url", "")).strip()
        if url:
            return url, ""
    if src_type == "user_video":
        uid = str(cfg.get("owner_user_id", "")).strip()
        vname = str(cfg.get("video_name", "")).strip()
        target = _safe_user_video_path(user_videos_root, uid, vname)
        if target is not None and target.is_file():
            return str(target), ""
        return str(default_video), f"User video not found: {vname}"
    if src_type == "local_file":
        vname = Path(str(cfg.get("video_name", ""))).name
        if _SAFE_VIDEO_RE.match(vname):
            candidate = (videos_dir / vname).resolve()
            base_dir = videos_dir.resolve()
            if str(candidate).startswith(str(base_dir)) and candidate.is_file():
                return str(candidate), ""
        return str(default_video), f"Video not found: {vname}"
    return str(default_video), ""


async def run_video_pipeline(
    video_path: str,
    push_ws: Optional[str] = None,
    loop: bool = False,
    model_path: Optional[str] = None,
    videos_dir: Optional[str] = None,
    user_videos_root: Optional[str] = None,
    config_path: Optional[str] = None,
) -> None:
    import cv2

    _load_env_if_present()
    token = os.getenv("CV_INGEST_TOKEN", "").strip()
    if push_ws and not token:
        raise RuntimeError("CV_INGEST_TOKEN must be set when using --push-ws")

    default_video = Path(video_path).resolve()
    vdir = Path(videos_dir).resolve() if videos_dir else default_video.parent
    uvroot = Path(user_videos_root).resolve() if user_videos_root else (vdir.parent / "users").resolve()
    uvroot.mkdir(parents=True, exist_ok=True)
    cfg_file = Path(config_path).resolve() if config_path else (ROOT / "cv_runtime_config.json")

    state: Dict[str, Any] = {
        "detector": "opencv_fast",
        "source_type": "sample",
        "video_name": default_video.name,
        "owner_user_id": "",
        "stream_url": "",
        "loop": bool(loop),
        "keyframe_interval": 5,
        "src_corners": [list(pt) for pt in DEFAULT_SRC_CORNERS],
        "home_name": "CV HOME",
        "away_name": "CV AWAY",
        "last_error": "",
    }
    if cfg_file.exists():
        try:
            loaded = json.loads(cfg_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state.update({k: loaded[k] for k in state if k in loaded and k != "last_error"})
        except Exception:
            pass

    yolo_model = None
    if model_path and Path(model_path).exists():
        try:
            from ultralytics import YOLO  # type: ignore
            yolo_model = YOLO(model_path, task="detect")
        except Exception as exc:
            state["last_error"] = f"YOLO load failed: {exc}"
            yolo_model = None

    if state["detector"] == "openvino_yolo" and yolo_model is None:
        state["detector"] = "opencv_fast"

    scheduler = WerrHybridKeyframeScheduler(base_keyframe_interval=state["keyframe_interval"])
    H = _compute_homography(state["src_corners"])
    ws_conn = None
    listen_task: Optional[asyncio.Task[Any]] = None
    reload_event = asyncio.Event()
    last_proc_ms = 0.0

    def build_status_msg() -> Dict[str, Any]:
        return {
            "type": "cv_status",
            "active_detector": state["detector"],
            "yolo_ready": yolo_model is not None,
            "source_type": state["source_type"],
            "video_name": state["video_name"],
            "stream_url": state["stream_url"],
            "loop": state["loop"],
            "keyframe_interval": state["keyframe_interval"],
            "src_corners": state["src_corners"],
            "available_videos": list_local_videos(vdir) or [default_video.name],
            "home_name": state["home_name"],
            "away_name": state["away_name"],
            "proc_ms": round(last_proc_ms, 2),
            "cpu_savings_pct": scheduler.summary()["cpu_savings_pct"],
            "last_error": state["last_error"],
        }

    def save_config() -> None:
        try:
            persisted = {k: state[k] for k in state if k != "last_error"}
            cfg_file.write_text(json.dumps(persisted, indent=2), encoding="utf-8")
        except Exception:
            pass

    async def control_listener(conn: Any) -> None:
        nonlocal H
        try:
            async for raw in conn:
                text = raw if isinstance(raw, str) else raw.decode("utf-8", errors="ignore")
                try:
                    msg = json.loads(text)
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                cmd = msg.get("cmd")
                if cmd == "update_config" and isinstance(msg.get("config"), dict):
                    nc = msg["config"]
                    det = str(nc.get("detector", state["detector"]))
                    if det == "openvino_yolo" and yolo_model is None:
                        state["last_error"] = "OpenVINO YOLO model not available on worker"
                    else:
                        state["detector"] = det
                        state["last_error"] = ""
                    for key in ("source_type", "video_name", "owner_user_id", "stream_url", "loop", "keyframe_interval", "src_corners", "home_name", "away_name"):
                        if key in nc:
                            state[key] = nc[key]
                    scheduler.base_interval = max(1, min(15, int(state["keyframe_interval"])))
                    H = _compute_homography(state["src_corners"])
                    save_config()
                    reload_event.set()
                    await conn.send(json.dumps(build_status_msg(), separators=(",", ":")))
                elif cmd == "restart_stream":
                    reload_event.set()
                    await conn.send(json.dumps(build_status_msg(), separators=(",", ":")))
                elif cmd == "fetch_user_video":
                    op_id = str(msg.get("op_id", ""))
                    target = _safe_user_video_path(uvroot, str(msg.get("user_id", "")), str(msg.get("filename", "")))
                    pull_url = str(msg.get("pull_url", ""))
                    if target is None or not pull_url.startswith("https://"):
                        await conn.send(json.dumps({"type": "video_op_result", "op_id": op_id, "ok": False, "error": "Invalid user video target"}))
                    else:
                        ok_pull, pull_err = await asyncio.to_thread(_pull_and_validate_video, pull_url, target, token)
                        await conn.send(json.dumps({"type": "video_op_result", "op_id": op_id, "ok": ok_pull, "error": pull_err}))
                elif cmd == "delete_user_video":
                    op_id = str(msg.get("op_id", ""))
                    target = _safe_user_video_path(uvroot, str(msg.get("user_id", "")), str(msg.get("filename", "")))
                    if target is not None and target.is_file():
                        target.unlink(missing_ok=True)
                    await conn.send(json.dumps({"type": "video_op_result", "op_id": op_id, "ok": True}))
        except Exception:
            return

    async def ensure_ws():
        nonlocal ws_conn, listen_task
        if not push_ws:
            return None
        if ws_conn is None:
            import websockets
            ws_conn = await websockets.connect(
                push_ws,
                additional_headers={"Authorization": f"Bearer {token}"},
                ping_interval=20,
                ping_timeout=20,
            )
            await ws_conn.send(json.dumps(build_status_msg(), separators=(",", ":")))
            if listen_task is None or listen_task.done():
                listen_task = asyncio.create_task(control_listener(ws_conn))
        return ws_conn

    last_ball = (50.0, 50.0)
    vel = (0.0, 0.0)
    last_players: List[Dict[str, Any]] = []
    player_vel: Dict[str, Tuple[float, float]] = {}
    t_sec = 0.0

    while True:
        reload_event.clear()
        resolved_src, err_msg = _resolve_video_source(state, default_video, vdir, uvroot)
        if err_msg:
            state["last_error"] = err_msg

        cap = cv2.VideoCapture(resolved_src)
        if not cap.isOpened():
            state["last_error"] = f"Cannot open source ({state['source_type']})"
            if push_ws:
                try:
                    ws = await ensure_ws()
                    if ws is not None:
                        await ws.send(json.dumps(build_status_msg(), separators=(",", ":")))
                except Exception:
                    ws_conn = None
            await asyncio.sleep(2.0)
            if state["source_type"] == "rtsp":
                state["source_type"] = "sample"
                state["video_name"] = default_video.name
            continue

        frame_idx = 0
        while cap.isOpened() and not reload_event.is_set():
            ret, frame = cap.read()
            if not ret:
                break

            t0 = time.perf_counter()
            h, w, _ = frame.shape
            if w != 640:
                frame = cv2.resize(frame, (640, max(1, int(h * (640.0 / w)))))

            run_det, regime = scheduler.should_run_detector(
                frame_idx, {"x": last_ball[0], "y": last_ball[1]}
            )

            raw_yolo_dets = 0
            if run_det:
                if state["detector"] == "openvino_yolo" and yolo_model is not None:
                    new_ball, new_players, raw_yolo_dets = await asyncio.to_thread(
                        _detect_objects_openvino_yolo, frame, H, yolo_model
                    )
                else:
                    new_ball, new_players = _detect_objects_opencv(frame, H, prev_ball=last_ball)
                vel = (new_ball[0] - last_ball[0], new_ball[1] - last_ball[1])
                last_ball = new_ball
                if new_players:
                    last_players, player_vel = _assign_persistent_ids(last_players, new_players, player_vel)
            else:
                last_ball = (
                    round(max(0.0, min(100.0, last_ball[0] + vel[0] * 0.85)), 2),
                    round(max(0.0, min(100.0, last_ball[1] + vel[1] * 0.85)), 2),
                )
                if last_players:
                    moved: List[Dict[str, Any]] = []
                    for p in last_players:
                        pvx, pvy = player_vel.get(str(p["id"]), (0.0, 0.0))
                        pvx *= 0.85
                        pvy *= 0.85
                        player_vel[str(p["id"])] = (pvx, pvy)
                        moved.append({
                            **p,
                            "x": round(max(1.0, min(99.0, p["x"] + pvx)), 2),
                            "y": round(max(1.0, min(99.0, p["y"] + pvy)), 2),
                        })
                    last_players = moved

            last_proc_ms = (time.perf_counter() - t0) * 1000.0
            summary = scheduler.summary()
            payload = {
                "version": "1.0",
                "match_id": "WERR-CV-LIVE",
                "home_name": state["home_name"],
                "away_name": state["away_name"],
                "t_sec": round(t_sec, 3),
                "is_reset": (frame_idx == 0),
                "period": "1H",
                "minute": int(t_sec // 60),
                "second": int(t_sec) % 60,
                "ball": {"x": last_ball[0], "y": last_ball[1], "z": 0.0, "vx": round(vel[0] * 10, 2), "vy": round(vel[1] * 10, 2)},
                "players": last_players,
                "events": [],
                "cv_meta": {
                    "detector_ran": run_det,
                    "detector_engine": state["detector"],
                    "yolo_raw_detections": raw_yolo_dets,
                    "regime": regime,
                    "proc_ms": round(last_proc_ms, 2),
                    "cpu_savings_pct": summary["cpu_savings_pct"],
                },
            }

            if push_ws:
                try:
                    ws = await ensure_ws()
                    if ws is not None:
                        await ws.send(json.dumps(payload, separators=(",", ":")))
                        if frame_idx % 20 == 0:
                            await ws.send(json.dumps(build_status_msg(), separators=(",", ":")))
                except Exception:
                    ws_conn = None
                    if listen_task is not None:
                        listen_task.cancel()
                        listen_task = None
                    await asyncio.sleep(1.0)

            frame_idx += 1
            t_sec = round(t_sec + 0.1, 3)
            await asyncio.sleep(0.1)

        cap.release()
        if reload_event.is_set():
            continue
        if not state["loop"]:
            break

    if listen_task is not None:
        listen_task.cancel()
    if ws_conn is not None:
        await ws_conn.close()
    print("[WERR-CV Video Summary]", scheduler.summary())


def main() -> None:
    parser = argparse.ArgumentParser(description="WERR Hybrid CPU CV Tracker (Phase 3)")
    parser.add_argument("--dry-run", action="store_true", help="Run synthetic 25 Hz CPU keyframe benchmark")
    parser.add_argument("--frames", type=int, default=300, help="Number of frames for dry-run or generated video")
    parser.add_argument("--generate-test-video", type=str, help="Generate a perspective test broadcast MP4")
    parser.add_argument("--tempo", type=float, default=1.0, help="Tempo multiplier for generated test video")
    parser.add_argument("--video", type=str, help="Input video file path")
    parser.add_argument("--videos-dir", type=str, default=None, help="Safe directory of registered local videos")
    parser.add_argument("--user-videos-root", type=str, default=None, help="HDD root directory for per-user uploaded videos")
    parser.add_argument("--config", type=str, default=None, help="Path to persisted runtime JSON config")
    parser.add_argument("--model", type=str, default=None, help="Optional OpenVINO/ONNX YOLO model path")
    parser.add_argument("--push-ws", type=str, default=None, help="Authenticated WSS ingest URL")
    parser.add_argument("--loop", action="store_true", help="Loop video continuously")
    args = parser.parse_args()

    if args.dry_run:
        stats = run_dry_benchmark(args.frames)
        print("[WERR-CV Dry-Run Benchmark]")
        for k, v in stats.items():
            print(f"  {k}: {v}")
        return

    if args.generate_test_video:
        generate_test_video(args.generate_test_video, num_frames=args.frames, tempo=args.tempo)
        return

    if args.video:
        asyncio.run(
            run_video_pipeline(
                args.video,
                push_ws=args.push_ws,
                loop=args.loop,
                model_path=args.model,
                videos_dir=args.videos_dir,
                user_videos_root=args.user_videos_root,
                config_path=args.config,
            )
        )
        return

    print("Use --dry-run, --generate-test-video <out.mp4>, or --video <in.mp4> [--push-ws ...]")


if __name__ == "__main__":
    main()
