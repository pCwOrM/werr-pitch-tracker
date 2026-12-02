"""
Live Sports Data Feed Adapters (Sportmonks ballCoordinates & API-Football)
Reads API keys from environment; gracefully falls back to synthetic frames if unconfigured.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Optional

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None


def fetch_sportmonks_ball_coordinates(fixture_id: int, api_token: Optional[str] = None) -> Optional[Dict[str, Any]]:
    token = api_token or os.getenv("SPORTMONKS_API_TOKEN", "").strip()
    if not token or requests is None:
        return None
    url = f"https://api.sportmonks.com/v3/football/fixtures/{fixture_id}"
    resp = requests.get(url, params={"api_token": token, "include": "ballCoordinates"}, timeout=5)
    resp.raise_for_status()
    data = resp.json().get("data", {})
    coords = data.get("ballcoordinates") or data.get("ballCoordinates") or []
    if not coords:
        return None
    latest = coords[-1]
    return {
        "version": "1.0",
        "match_id": f"SM-{fixture_id}",
        "t_sec": float(latest.get("timer", 0)) * 60.0,
        "period": "1H" if int(latest.get("period_id", 1)) == 1 else "2H",
        "minute": int(float(latest.get("timer", 0))),
        "second": 0,
        "ball": {
            "x": max(0.0, min(100.0, float(latest.get("x", 50.0)))),
            "y": max(0.0, min(100.0, float(latest.get("y", 50.0)))),
            "z": 0.0,
            "vx": 0.0,
            "vy": 0.0,
        },
        "players": [],
        "events": [],
    }


def fetch_apifootball_live(fixture_id: int, api_key: Optional[str] = None) -> Optional[Dict[str, Any]]:
    key = api_key or os.getenv("APIFOOTBALL_KEY", "").strip()
    if not key or requests is None:
        return None
    url = "https://v3.football.api-sports.io/fixtures"
    resp = requests.get(url, headers={"x-apisports-key": key}, params={"id": fixture_id}, timeout=5)
    resp.raise_for_status()
    items = resp.json().get("response", [])
    if not items:
        return None
    fix = items[0]
    elapsed = int(fix.get("fixture", {}).get("status", {}).get("elapsed") or 0)
    return {
        "version": "1.0",
        "match_id": f"APIFB-{fixture_id}",
        "t_sec": float(elapsed * 60),
        "period": "1H" if elapsed <= 45 else "2H",
        "minute": elapsed,
        "second": 0,
        "ball": {"x": 50.0, "y": 50.0, "z": 0.0, "vx": 0.0, "vy": 0.0},
        "players": [],
        "events": [],
    }


def generate_synthetic_frame(t_sec: float) -> Dict[str, Any]:
    bx = 50.0 + 36.0 * math.sin(t_sec * 0.5)
    by = 50.0 + 22.0 * math.cos(t_sec * 0.75)
    return {
        "version": "1.0",
        "match_id": "WERR-LIVE-FALLBACK",
        "t_sec": round(t_sec, 3),
        "period": "1H",
        "minute": int(t_sec // 60),
        "second": int(t_sec) % 60,
        "ball": {"x": round(bx, 3), "y": round(by, 3), "z": 0.0, "vx": 0.0, "vy": 0.0},
        "players": [],
        "events": [],
    }
