"""
Live Sports Data Feed Adapters (Sportmonks & API-Football)
Supports optional dual-provider configuration from .env, real-time inplay + today
fixture discovery, Free-tier graceful degradation, and 22-player tactical synthesis.
"""

from __future__ import annotations

import datetime
import math
import os
import time
from typing import Any, Dict, List, Optional

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

HOME_433_BASE = [
    (5, 50),
    (20, 18), (18, 39), (18, 61), (20, 82),
    (38, 25), (36, 50), (38, 75),
    (56, 20), (62, 50), (56, 80),
]

AWAY_433_BASE = [
    (95, 50),
    (80, 18), (82, 39), (82, 61), (80, 82),
    (62, 25), (64, 50), (62, 75),
    (44, 20), (38, 50), (44, 80),
]


def synthesize_tactical_players(
    bx: float, by: float, t_sec: float = 0.0, home_count: int = 11, away_count: int = 11
) -> List[Dict[str, Any]]:
    shift_x = (bx - 50.0) * 0.34
    shift_y = (by - 50.0) * 0.22
    players: List[Dict[str, Any]] = []

    for i in range(max(7, min(11, home_count))):
        px, py = HOME_433_BASE[i]
        is_gk = i == 0
        x = px if is_gk else max(4.0, min(96.0, px + shift_x + math.sin(t_sec * 1.1 + i) * 1.8))
        y = max(38.0, min(62.0, py + (by - 50.0) * 0.2)) if is_gk else max(5.0, min(95.0, py + shift_y + math.cos(t_sec * 0.9 + i) * 2.0))
        players.append({"id": f"H{i+1}", "team": "home", "num": i + 1, "x": round(x, 2), "y": round(y, 2)})

    for i in range(max(7, min(11, away_count))):
        px, py = AWAY_433_BASE[i]
        is_gk = i == 0
        x = px if is_gk else max(4.0, min(96.0, px + shift_x + math.sin(t_sec * 1.05 + i + 3) * 1.8))
        y = max(38.0, min(62.0, py + (by - 50.0) * 0.2)) if is_gk else max(5.0, min(95.0, py + shift_y + math.cos(t_sec * 0.95 + i + 3) * 2.0))
        players.append({"id": f"A{i+1}", "team": "away", "num": i + 1, "x": round(x, 2), "y": round(y, 2)})

    return players


def _map_event_to_pitch(event_type: str, is_home: bool, t_sec: float) -> tuple[float, float]:
    """Maps a match event + team direction to realistic normalized [0..100] coordinates."""
    drift = 6.0 * math.sin(t_sec * 0.55)
    y_drift = 50.0 + 18.0 * math.cos(t_sec * 0.7)
    if event_type in ("goal", "shot", "penalty"):
        return (94.0 if is_home else 6.0, 46.0 + 8.0 * math.sin(t_sec))
    if event_type in ("corner", "dangerous_attack"):
        return (86.0 if is_home else 14.0, 16.0 if int(t_sec) % 2 == 0 else 84.0)
    return (max(12.0, min(88.0, (60.0 if is_home else 40.0) + drift)), y_drift)


def _extract_sm_scores_and_minute(fx: Dict[str, Any]) -> tuple[int, int, int, str]:
    home_goals = 0
    away_goals = 0
    for sc in fx.get("scores") or []:
        if sc.get("description") in ("CURRENT", "2ND_HALF", "1ST_HALF", "FT"):
            part = sc.get("score", {}).get("participant")
            goals_val = int(sc.get("score", {}).get("goals") or 0)
            if part == "home":
                home_goals = max(home_goals, goals_val)
            elif part == "away":
                away_goals = max(away_goals, goals_val)

    minute = 0
    period = "1H"
    periods = fx.get("periods") or []
    if periods:
        ticking = [p for p in periods if p.get("ticking")]
        active_p = ticking[-1] if ticking else periods[-1]
        minute = int(active_p.get("minutes") or 0)
        desc = str(active_p.get("description") or "").lower()
        if "2nd" in desc or minute > 45:
            period = "2H"
        elif "half" in desc and "break" in desc:
            period = "HT"
    return home_goals, away_goals, minute, period


def _parse_sm_participants(fx: Dict[str, Any]) -> tuple[str, str]:
    parts = fx.get("participants") or []
    home = next((p.get("name") for p in parts if p.get("meta", {}).get("location") == "home"), None)
    away = next((p.get("name") for p in parts if p.get("meta", {}).get("location") == "away"), None)
    if not home or not away:
        name = fx.get("name") or "Home vs Away"
        if " vs " in name:
            home, away = name.split(" vs ", 1)
        else:
            home, away = name, "Away"
    return str(home), str(away)


def list_sportmonks_fixtures(limit: int = 12, api_token: Optional[str] = None) -> List[Dict[str, Any]]:
    token = (api_token or os.getenv("SPORTMONKS_API_TOKEN", "")).strip()
    if not token or requests is None:
        return []

    out: List[Dict[str, Any]] = []
    seen_ids = set()
    hdrs = {"Accept": "application/json", "User-Agent": "werr-pitch-tracker"}

    # 1. Real-time LIVE in-play matches
    try:
        resp = requests.get(
            "https://api.sportmonks.com/v3/football/livescores/inplay",
            params={"api_token": token, "include": "league;participants;scores;periods"},
            headers=hdrs,
            timeout=8,
        )
        if resp.status_code == 200:
            for fx in resp.json().get("data", [])[:limit]:
                fid = str(fx.get("id"))
                seen_ids.add(fid)
                home, away = _parse_sm_participants(fx)
                hg, ag, minute, _ = _extract_sm_scores_and_minute(fx)
                out.append(
                    {
                        "id": fid,
                        "provider": "sportmonks",
                        "home": home,
                        "away": away,
                        "league": (fx.get("league") or {}).get("name", "Sportmonks"),
                        "status": "LIVE",
                        "is_live": True,
                        "minute": minute,
                        "score": f"{hg}-{ag}",
                    }
                )
    except Exception:
        pass

    # 2. Today's scheduled/finished matches (UTC today + tomorrow window)
    if len(out) < limit:
        today = datetime.date.today().isoformat()
        try:
            resp2 = requests.get(
                f"https://api.sportmonks.com/v3/football/fixtures/date/{today}",
                params={"api_token": token, "include": "league;participants;scores"},
                headers=hdrs,
                timeout=8,
            )
            if resp2.status_code == 200:
                for fx in resp2.json().get("data", []):
                    fid = str(fx.get("id"))
                    if fid in seen_ids or len(out) >= limit:
                        continue
                    seen_ids.add(fid)
                    home, away = _parse_sm_participants(fx)
                    hg, ag, _, _ = _extract_sm_scores_and_minute(fx)
                    start_str = str(fx.get("starting_at") or "")
                    hhmm = start_str[11:16] if len(start_str) >= 16 else "TODAY"
                    out.append(
                        {
                            "id": fid,
                            "provider": "sportmonks",
                            "home": home,
                            "away": away,
                            "league": (fx.get("league") or {}).get("name", "Sportmonks"),
                            "status": hhmm,
                            "is_live": False,
                            "minute": 0,
                            "score": f"{hg}-{ag}",
                        }
                    )
        except Exception:
            pass

    return out


def list_apifootball_fixtures(limit: int = 12, api_key: Optional[str] = None) -> List[Dict[str, Any]]:
    key = (api_key or os.getenv("APIFOOTBALL_KEY", "")).strip()
    if not key or requests is None:
        return []
    try:
        resp = requests.get(
            "https://v3.football.api-sports.io/fixtures",
            headers={"x-apisports-key": key, "Accept": "application/json"},
            params={"live": "all"},
            timeout=8,
        )
        if resp.status_code != 200:
            return []
        out: List[Dict[str, Any]] = []
        for fx in resp.json().get("response", [])[:limit]:
            finfo = fx.get("fixture") or {}
            status = finfo.get("status") or {}
            teams = fx.get("teams") or {}
            goals = fx.get("goals") or {}
            league = fx.get("league") or {}
            hg = goals.get("home") if goals.get("home") is not None else 0
            ag = goals.get("away") if goals.get("away") is not None else 0
            out.append(
                {
                    "id": str(finfo.get("id")),
                    "provider": "apifootball",
                    "home": (teams.get("home") or {}).get("name", "Home"),
                    "away": (teams.get("away") or {}).get("name", "Away"),
                    "league": league.get("name", "Live"),
                    "status": status.get("short", "LIVE"),
                    "is_live": True,
                    "minute": int(status.get("elapsed") or 0),
                    "score": f"{hg}-{ag}",
                }
            )
        return out
    except Exception:
        return []


def fetch_sportmonks_ball_coordinates(fixture_id: int, api_token: Optional[str] = None) -> Optional[Dict[str, Any]]:
    token = (api_token or os.getenv("SPORTMONKS_API_TOKEN", "")).strip()
    if not token or requests is None or fixture_id <= 0:
        return None
    url = f"https://api.sportmonks.com/v3/football/fixtures/{fixture_id}"
    hdrs = {"Accept": "application/json", "User-Agent": "werr-pitch-tracker"}
    resp = requests.get(
        url,
        params={"api_token": token, "include": "ballCoordinates;participants;scores;periods;events"},
        headers=hdrs,
        timeout=6,
    )
    if resp.status_code == 403:
        resp = requests.get(
            url,
            params={"api_token": token, "include": "participants;scores;periods;events"},
            headers=hdrs,
            timeout=6,
        )
    if resp.status_code != 200:
        return None

    data = resp.json().get("data", {})
    if not data:
        return None

    home_name, away_name = _parse_sm_participants(data)
    home_goals, away_goals, minute, period = _extract_sm_scores_and_minute(data)
    parts = data.get("participants") or []
    home_id = next((p.get("id") for p in parts if p.get("meta", {}).get("location") == "home"), None)

    mapped_events: List[Dict[str, Any]] = []
    last_ev_type = "pass"
    last_is_home = True
    for idx, ev in enumerate((data.get("events") or [])[-8:]):
        ev_min = int(ev.get("minute") or minute)
        ev_team = "home" if ev.get("participant_id") == home_id else "away"
        info = str(ev.get("info") or ev.get("addition") or "Event")
        type_id = ev.get("type_id")
        if type_id in (14, 15, 16):
            norm_type = "goal"
        elif type_id == 20:
            norm_type = "red_card"
        elif type_id == 19:
            norm_type = "yellow_card"
        else:
            norm_type = "dangerous_attack"
        last_ev_type = norm_type
        last_is_home = ev_team == "home"
        mapped_events.append(
            {
                "id": f"sm_{fixture_id}_{ev.get('id', idx)}",
                "type": norm_type,
                "team": ev_team,
                "t_sec": float(ev_min * 60),
                "minute": ev_min,
                "label": f"{ev.get('player_name') or ev_team.upper()} ({info})",
            }
        )

    coords = data.get("ballcoordinates") or data.get("ballCoordinates") or []
    now_t = time.time()
    if coords:
        latest = coords[-1]
        bx = max(0.0, min(100.0, float(latest.get("x", 50.0))))
        by = max(0.0, min(100.0, float(latest.get("y", 50.0))))
        minute = int(float(latest.get("timer", minute)))
        period = "1H" if int(latest.get("period_id", 1)) == 1 else "2H"
    else:
        bx, by = _map_event_to_pitch(last_ev_type, last_is_home, now_t)

    return {
        "version": "1.0",
        "match_id": f"SM-{fixture_id}",
        "home_name": home_name,
        "away_name": away_name,
        "t_sec": float(minute * 60),
        "period": period,
        "minute": minute,
        "second": 0,
        "score": {"home": home_goals, "away": away_goals},
        "ball": {"x": round(bx, 3), "y": round(by, 3), "z": 0.0, "vx": 0.0, "vy": 0.0},
        "players": synthesize_tactical_players(bx, by, now_t),
        "events": mapped_events,
    }


def fetch_apifootball_live(fixture_id: int, api_key: Optional[str] = None) -> Optional[Dict[str, Any]]:
    key = (api_key or os.getenv("APIFOOTBALL_KEY", "")).strip()
    if not key or requests is None or fixture_id <= 0:
        return None
    resp = requests.get(
        "https://v3.football.api-sports.io/fixtures",
        headers={"x-apisports-key": key, "Accept": "application/json"},
        params={"id": fixture_id},
        timeout=6,
    )
    if resp.status_code != 200:
        return None
    items = resp.json().get("response", [])
    if not items:
        return None

    fix = items[0]
    finfo = fix.get("fixture") or {}
    status = finfo.get("status") or {}
    teams = fix.get("teams") or {}
    goals = fix.get("goals") or {}

    home_obj = teams.get("home") or {}
    away_obj = teams.get("away") or {}
    home_id = home_obj.get("id")
    home_name = home_obj.get("name", "Home")
    away_name = away_obj.get("name", "Away")

    elapsed = int(status.get("elapsed") or 0)
    short = status.get("short", "1H")
    period = "HT" if short == "HT" else ("FT" if short in ("FT", "AET", "PEN") else ("2H" if elapsed > 45 else "1H"))

    raw_events = fix.get("events") or []
    mapped_events: List[Dict[str, Any]] = []
    last_ev_type = "pass"
    last_is_home = True

    for idx, ev in enumerate(raw_events[-8:]):
        ev_type_raw = (ev.get("type") or "").lower()
        detail = ev.get("detail") or ev_type_raw
        ev_team_id = (ev.get("team") or {}).get("id")
        ev_team = "home" if ev_team_id == home_id else "away"
        ev_min = int((ev.get("time") or {}).get("elapsed") or elapsed)

        if "goal" in ev_type_raw:
            norm_type = "goal"
        elif "card" in ev_type_raw and "red" in detail.lower():
            norm_type = "red_card"
        elif "card" in ev_type_raw:
            norm_type = "yellow_card"
        elif "var" in ev_type_raw:
            norm_type = "var_check"
        else:
            norm_type = "dangerous_attack"

        last_ev_type = norm_type
        last_is_home = ev_team == "home"
        mapped_events.append(
            {
                "id": f"af_{fixture_id}_{idx}_{ev_min}",
                "type": norm_type,
                "team": ev_team,
                "t_sec": float(ev_min * 60),
                "minute": ev_min,
                "label": f"{detail} ({(ev.get('player') or {}).get('name', ev_team)})",
            }
        )

    now_t = time.time()
    bx, by = _map_event_to_pitch(last_ev_type, last_is_home, now_t)
    return {
        "version": "1.0",
        "match_id": f"APIFB-{fixture_id}",
        "home_name": home_name,
        "away_name": away_name,
        "t_sec": float(elapsed * 60),
        "period": period,
        "minute": elapsed,
        "second": 0,
        "score": {
            "home": int(goals.get("home") or 0),
            "away": int(goals.get("away") or 0),
        },
        "ball": {"x": round(bx, 3), "y": round(by, 3), "z": 0.0, "vx": 0.0, "vy": 0.0},
        "players": synthesize_tactical_players(bx, by, now_t),
        "events": mapped_events,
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
        "players": synthesize_tactical_players(bx, by, t_sec),
        "events": [],
    }
