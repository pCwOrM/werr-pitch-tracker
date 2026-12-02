"""
Universal Open-Data Adapter (SkillCorner / Metrica / StatsBomb -> PitchStream v1.0)
Uses PySport/kloppy if installed; otherwise falls back to a zero-dependency JSON/CSV normalizer.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, List


def normalize_point(val: float, max_val: float = 100.0) -> float:
    return max(0.0, min(100.0, (float(val) / max_val) * 100.0))


def load_pitchstream_json(path: str | Path) -> List[Dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    return data.get("frames", [])


def load_csv_tracking(path: str | Path, match_id: str = "CSV-IMPORT-001") -> List[Dict[str, Any]]:
    """
    Zero-dependency fallback normalizer for simple tracking CSVs with columns:
    t_sec,ball_x,ball_y[,ball_z]
    Coordinates are assumed normalized [0..100] unless > 100 (auto-scaled from 105x68 or 120x80).
    """
    frames: List[Dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            t_sec = float(row["t_sec"])
            bx = float(row["ball_x"])
            by = float(row["ball_y"])
            if bx > 100.0:
                bx = normalize_point(bx, 120.0)
            if by > 100.0:
                by = normalize_point(by, 80.0)
            bz = float(row.get("ball_z", 0.0) or 0.0)
            frames.append(
                {
                    "version": "1.0",
                    "match_id": match_id,
                    "t_sec": t_sec,
                    "period": "1H" if t_sec < 2700 else "2H",
                    "minute": int(t_sec // 60),
                    "second": int(t_sec) % 60,
                    "ball": {"x": round(bx, 3), "y": round(by, 3), "z": round(bz, 3), "vx": 0.0, "vy": 0.0},
                    "players": [],
                    "events": [],
                }
            )
    return frames


def load_kloppy_skillcorner(match_id: str) -> List[Dict[str, Any]]:
    """
    Loads SkillCorner open tracking data via PySport/kloppy if installed.
    """
    try:
        from kloppy import skillcorner  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "kloppy is not installed. Run `pip install kloppy` or use load_pitchstream_json/load_csv_tracking."
        ) from exc

    dataset = skillcorner.load_open_data(match_id=match_id)
    frames: List[Dict[str, Any]] = []
    for frame in dataset.records:
        t_sec = float(frame.timestamp.total_seconds())
        ball_coords = frame.ball_coordinates
        bx = normalize_point((ball_coords.x + 52.5) if ball_coords else 52.5, 105.0)
        by = normalize_point((ball_coords.y + 34.0) if ball_coords else 34.0, 68.0)
        players = []
        for player, coords in frame.players_coordinates.items():
            players.append(
                {
                    "id": str(player.player_id),
                    "team": "home" if player.team == dataset.metadata.teams[0] else "away",
                    "num": int(player.jersey_no or 0),
                    "x": round(normalize_point(coords.x + 52.5, 105.0), 2),
                    "y": round(normalize_point(coords.y + 34.0, 68.0), 2),
                }
            )
        frames.append(
            {
                "version": "1.0",
                "match_id": f"SKILLCORNER-{match_id}",
                "t_sec": round(t_sec, 3),
                "period": "1H" if frame.period.id == 1 else "2H",
                "minute": int(t_sec // 60),
                "second": int(t_sec) % 60,
                "ball": {"x": round(bx, 3), "y": round(by, 3), "z": 0.0, "vx": 0.0, "vy": 0.0},
                "players": players,
                "events": [],
            }
        )
    return frames
