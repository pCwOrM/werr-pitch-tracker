"""
WERR Pitch Tracker WebSocket Server (Python)
Streams PitchStream v1.0 frames enriched with WERR Z/9Z telemetry,
Paper 16 FeedIntegrityFilter, and MatchRV state machine.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Set

import websockets

from backend.adapters.kloppy_adapter import load_pitchstream_json
from backend.werr_pitch_kernel import (
    FeedIntegrityFilter,
    MatchStateMachine,
    evaluate_pitch_telemetry,
)

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_REPLAY = ROOT / "data" / "sample_match_replay.json"


async def stream_handler(websocket: websockets.WebSocketServerProtocol) -> None:
    frames = load_pitchstream_json(SAMPLE_REPLAY)
    integrity = FeedIntegrityFilter()
    match_rv = MatchStateMachine()
    prev_mom = 0.0

    try:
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
                    "ball": {**frame["ball"], "x": clean["x"], "y": clean["y"]},
                    "score": snap["score"],
                    "players_on_pitch": snap["players_on_pitch"],
                    "werr": werr,
                }
                await websocket.send(json.dumps(payload, separators=(",", ":")))
                await asyncio.sleep(0.1)
    except websockets.ConnectionClosed:
        return


async def main() -> None:
    host = os.getenv("WS_HOST", "127.0.0.1")
    port = int(os.getenv("WS_PORT", "8765"))
    print(f"[WERR-WS] Listening on ws://{host}:{port}/ws")
    async with websockets.serve(stream_handler, host, port):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
