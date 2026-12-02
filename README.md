# WERR Pitch Tracker (`tracker.werr.io`)

**Zero-Dependency 2D/2.5D Live Match Tracker · Procedural Boundary Dynamics · $\mathbb{Z}/9\mathbb{Z}$ Modular Residue Chassis · Lean 4 Verified Match State Machine**

WERR Pitch Tracker is an open, zero-cost-start live sports visualization and tactical telemetry engine designed for **GitHub Pages (`tracker.werr.io`) + `mechsrv` (Live WebSocket/Adapters) + `pcworm` (Phase 3 Bare-Metal CPU CV)**.

- **Live Portal:** [`https://tracker.werr.io/`](https://tracker.werr.io/)
- **Live Health / Dual-API Status:** [`https://tracker-ws.werr.io/health`](https://tracker-ws.werr.io/health)
- **Master Architecture & Value Dossier (TR):** [`docs/WERR_PITCH_TRACKER_MASTER_DOSSIER_TR.html`](https://tracker.werr.io/docs/WERR_PITCH_TRACKER_MASTER_DOSSIER_TR.html) · [`Markdown`](docs/WERR_PITCH_TRACKER_MASTER_DOSSIER_TR.md)

---

## Architecture

```
+-------------------------------------------------------------------+
|  Phase 1-2: Edge UI (GitHub Pages + Cloudflare: tracker.werr.io)  |
|  - 60fps HTML5 Canvas2D (2D Tactical & 2.5D Isometric)            |
|  - In-Browser O(1) WERR Z/9Z Radar (< 1 ms, 0 VRAM)               |
|  - Embeddable Shadow DOM Widget (<werr-pitch-tracker>)            |
+-------------------------------------------------------------------+
                                ^
                                | wss://tracker.werr.io/ws (PitchStream v1.0)
+-------------------------------------------------------------------+
|  Phase 2: Live Feed & Fan-Out (mechsrv · 4 vCPU, 5.1 GiB Free)    |
|  - kloppy / SkillCorner / Metrica / StatsBomb Open-Data Replay    |
|  - Sportmonks (ballCoordinates) & API-Football Live Adapters      |
|  - Paper 16 FeedIntegrityFilter + Node/Python WS Fan-Out          |
+-------------------------------------------------------------------+
                                ^
                                | Keyframe / Z/9Z Triggered Telemetry
+-------------------------------------------------------------------+
|  Phase 3: Bare-Metal CPU CV (pcworm Dedicated)                    |
|  - OpenVINO FP16/INT8 YOLO + ByteTrack + OpenCV Homography        |
|  - WERR Hybrid Keyframe Scheduler (3x-5x CPU savings)              |
+-------------------------------------------------------------------+
```

## Core Differentiators (WERR-STD-2026-REV3)

1. **Zero-Storage $O(1)$ Procedural Boundary Dynamics ($z_{n+1} = z_n^2 + c$):** Derives real-time spatial danger and pressure weights from a 24-byte coordinate seed `(cx, cy, zoom)` in `< 1 ms` with zero GPU/VRAM overhead.
2. **$\mathbb{Z}/9\mathbb{Z}$ Modular Residue Chassis ($\mathcal{I}_3 = \{0, 3, 6\}$):**
   - `τ ≡ 3 (mod 9)` **LAMINAR:** Balanced build-up, stable defensive block.
   - `τ ≡ 6 (mod 9)` **BIFURCATION:** High press, transition, line-breaking threshold.
   - `τ ≡ 0 (mod 9)` **RUPTURE:** High-xG shot, box penetration, penalty, or goal.
3. **Paper 16 Deterministic Feed Integrity Filter:** Rejects/clamps physically impossible ball teleports (`> 45 m/s`), out-of-bounds spikes, and non-monotonic timestamps.
4. **Formal Verification (`formal/MatchRV.lean`, `0 sorry`):** Machine-checked Lean 4 proofs guaranteeing $\mathcal{I}_3$ closure, exact VAR goal rollback, red-card player lower bounds (`7 <= players <= 11`), and monotonic match clocks.

## Quick Start

### 1. Run Frontend Locally (Zero Build Step)
```bash
python -m http.server 8080
# Open http://localhost:8080/ (Main Tracker)
# Open http://localhost:8080/widget/demo-embed.html (B2B Embed Widget)
```

### 2. Run Live WebSocket Server (Python)
```bash
pip install -r backend/requirements.txt
python -m backend.ws_server
# Connect UI to ws://127.0.0.1:8765/ws
```

### 3. Run Verification Suite
```bash
lean formal/MatchRV.lean
python -m unittest discover -s tests -v
node tests/test_js_kernel.mjs
python cv_pipeline/werr_hybrid_tracker.py --dry-run
```

## License
MIT License — Copyright (c) 2026 Volkan Dagli / ITouch Systems Research Group.
