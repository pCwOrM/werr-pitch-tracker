"""
WERR Pitch Kernel (Python)
==========================
Zero-dependency Procedural Boundary Dynamics (z_{n+1} = z_n^2 + c),
Z/9Z Modular Residue Chassis (I_3 = {0, 3, 6}), Paper 16 Feed Integrity Filter,
and Deterministic Match State Machine (MatchRV).

Parity-verified against src/werr_pitch_kernel.js.
"""

from __future__ import annotations

import hmac
import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

FIFA_LENGTH_M = 105.0
FIFA_WIDTH_M = 68.0
MAX_BALL_SPEED_MPS = 45.0


def compute_procedural_weights(
    cx: float, cy: float, zoom: float, res: int = 16, max_iter: int = 24
) -> Dict[str, Any]:
    """
    Computes 4 quadrant procedural weights (w1, w2, w3, bias) from a 24-byte
    coordinate seed (cx, cy, zoom) via the quadratic boundary map z_{n+1} = z_n^2 + c.
    """
    scale = 1.0 / zoom
    escape_iters: List[int] = [max_iter] * (res * res)
    black_total = 0
    escape_sum = 0

    for i in range(res):
        ci = cy - scale + (2.0 * scale * i) / (res - 1)
        for j in range(res):
            cr = cx - scale + (2.0 * scale * j) / (res - 1)
            zr = 0.0
            zi = 0.0
            it = max_iter
            for k in range(max_iter):
                zr2 = zr * zr
                zi2 = zi * zi
                if zr2 + zi2 > 4.0:
                    it = k
                    break
                zi = 2.0 * zr * zi + ci
                zr = zr2 - zi2 + cr
            escape_iters[i * res + j] = it
            if it == max_iter:
                black_total += 1
            escape_sum += it

    mid_h = res // 2
    mid_w = res // 2
    quad_bounds = [
        (0, mid_h, 0, mid_w),
        (0, mid_h, mid_w, res),
        (mid_h, res, 0, mid_w),
        (mid_h, res, mid_w, res),
    ]

    weights: List[float] = []
    ratios: List[float] = []
    for r0, r1, c0, c1 in quad_bounds:
        dark = 0
        count = 0
        for i in range(r0, r1):
            for j in range(c0, c1):
                if escape_iters[i * res + j] == max_iter:
                    dark += 1
                count += 1
        ratio = dark / count
        ratios.append(ratio)
        weights.append((ratio - 0.5) * 6.0)

    return {
        "w1": weights[0],
        "w2": weights[1],
        "w3": weights[2],
        "bias": weights[3],
        "ratios": ratios,
        "black_ratio": black_total / (res * res),
        "avg_escape": escape_sum / (res * res * max_iter),
    }


def constructive_extended_gcd(a: int, b: int) -> Tuple[int, int, int]:
    """Constructive Extended Euclidean Algorithm matching GAP-0331 / Lean 4 Nat.gcdA."""
    if a == 0:
        return b, 0, 1
    gcd, x1, y1 = constructive_extended_gcd(b % a, a)
    x = y1 - (b // a) * x1
    y = x1
    return gcd, x, y


def is_resonant_subideal_i3(a: int) -> bool:
    return (a % 9) in (0, 3, 6)


def is_unit_mod9(a: int) -> bool:
    return (a % 9) in (1, 2, 4, 5, 7, 8)


def constructive_inverse_mod(a: int, n: int = 9) -> int:
    rem = a % n
    if rem == 0:
        raise ValueError(f"GAP-0331 Error: Element 0 has no multiplicative inverse in Z/{n}Z.")
    gcd, x, _ = constructive_extended_gcd(rem, n)
    if gcd != 1:
        raise ValueError(f"GAP-0331 Error: gcd({rem}, {n}) = {gcd} != 1 (resonant sub-ideal I_3).")
    return (x % n + n) % n


def classify_zmod9_regime(
    danger_score: float,
    momentum_delta: float,
    ball_x: float,
    event_type: Optional[str] = None,
) -> int:
    """
    Classifies tactical state into the Z/9Z resonant sub-ideal I_3 = {0, 3, 6}.
      3 -> LAMINAR
      6 -> BIFURCATION
      0 -> RUPTURE
    """
    if (
        event_type in ("goal", "penalty", "red_card", "shot")
        or danger_score >= 0.72
        or (abs(ball_x - 50.0) >= 36.0 and danger_score >= 0.52)
    ):
        return 0
    if (
        event_type in ("dangerous_attack", "corner", "free_kick", "var_check")
        or danger_score >= 0.42
        or abs(momentum_delta) >= 0.18
    ):
        return 6
    return 3


def evaluate_pitch_telemetry(
    ball: Dict[str, Any],
    players: Optional[List[Dict[str, Any]]] = None,
    prev_momentum: float = 0.0,
    event_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Constant-storage (O(1) / 24-byte) procedural danger & momentum evaluator using 24-byte seed."""
    t0 = time.perf_counter()
    bx = max(0.0, min(100.0, float(ball.get("x", 50.0))))
    by = max(0.0, min(100.0, float(ball.get("y", 50.0))))

    cx = -0.745 + ((bx - 50.0) / 50.0) * 0.12
    cy = 0.186 + ((by - 50.0) / 50.0) * 0.12
    zoom = 2.4

    w = compute_procedural_weights(cx, cy, zoom, 12, 20)

    home_near = 0.0
    away_near = 0.0
    for p in players or []:
        dx = (float(p["x"]) - bx) * 1.05
        dy = (float(p["y"]) - by) * 0.68
        d = math.hypot(dx, dy)
        if d < 18.0:
            weight = 1.0 - d / 18.0
            if p.get("team") == "home":
                home_near += weight
            else:
                away_near += weight

    x_norm = (bx - 50.0) / 50.0
    y_center = 1.0 - abs(by - 50.0) / 50.0
    raw_signal = math.tanh(
        0.06 * w["w1"]
        + 0.05 * w["w2"]
        + 0.04 * w["w3"]
        + 0.03 * w["bias"]
        + 1.25 * abs(x_norm)
        + 0.18 * y_center
        + 0.08 * (home_near + away_near)
    )

    danger_index = max(0.0, min(1.0, raw_signal))
    home_attack_share = max(0.0, min(1.0, 0.5 + 0.42 * x_norm + 0.08 * (home_near - away_near)))
    pressure_home = max(0.0, min(1.0, home_attack_share * (0.45 + 0.55 * danger_index)))
    pressure_away = max(0.0, min(1.0, (1.0 - home_attack_share) * (0.45 + 0.55 * danger_index)))
    momentum_delta = pressure_home - pressure_away - prev_momentum
    regime_mod9 = classify_zmod9_regime(danger_index, momentum_delta, bx, event_type)

    latency_ms = max(0.01, (time.perf_counter() - t0) * 1000.0)
    return {
        "regime_mod9": regime_mod9,
        "pressure_home": round(pressure_home, 4),
        "pressure_away": round(pressure_away, 4),
        "danger_index": round(danger_index, 4),
        "latency_ms": round(latency_ms, 3),
    }


def verify_ingest_bearer(auth_header: Optional[str], expected_token: str) -> bool:
    """Constant-time Bearer token verification for /ws/ingest."""
    expected = (expected_token or "").strip()
    if not expected or not auth_header:
        return False
    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return False
    return hmac.compare_digest(parts[1].strip(), expected)


@dataclass
class FeedIntegrityFilter:
    """Paper 16 deterministic spoofing/anomaly filter."""

    max_speed_mps: float = MAX_BALL_SPEED_MPS
    last_t: Optional[float] = None
    last_x: float = 50.0
    last_y: float = 50.0
    anomalies_filtered: int = 0
    last_reason: Optional[str] = None
    _consecutive_spikes: int = 0

    def reset(self) -> None:
        self.last_t = None
        self.last_x = 50.0
        self.last_y = 50.0
        self.anomalies_filtered = 0
        self.last_reason = None
        self._consecutive_spikes = 0

    def filter(
        self, t_sec: float, raw_x: float, raw_y: float, is_reset: bool = False
    ) -> Dict[str, Any]:
        integrity_ok = True
        reason: Optional[str] = None
        x = float(raw_x)
        y = float(raw_y)

        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(t_sec)):
            self.anomalies_filtered += 1
            self.last_reason = "non_finite_input"
            return {
                "x": self.last_x,
                "y": self.last_y,
                "t_sec": self.last_t or 0.0,
                "integrity_ok": False,
                "reason": self.last_reason,
            }

        if self.last_t is not None and t_sec < self.last_t:
            self.anomalies_filtered += 1
            self.last_reason = "non_monotonic_timestamp"
            return {
                "x": self.last_x,
                "y": self.last_y,
                "t_sec": self.last_t,
                "integrity_ok": False,
                "reason": self.last_reason,
            }

        if x < 0.0 or x > 100.0 or y < 0.0 or y > 100.0:
            x = max(0.0, min(100.0, x))
            y = max(0.0, min(100.0, y))
            integrity_ok = False
            reason = "out_of_bounds_spike"
            self.anomalies_filtered += 1

        if self.last_t is not None and not is_reset:
            dt = max(t_sec - self.last_t, 1e-3)
            dx_m = (x - self.last_x) * (FIFA_LENGTH_M / 100.0)
            dy_m = (y - self.last_y) * (FIFA_WIDTH_M / 100.0)
            speed = math.hypot(dx_m, dy_m) / dt
            if speed > self.max_speed_mps:
                self._consecutive_spikes += 1
                if self._consecutive_spikes < 3:
                    self.anomalies_filtered += 1
                    self.last_reason = "ball_teleport_spike"
                    return {
                        "x": self.last_x,
                        "y": self.last_y,
                        "t_sec": t_sec,
                        "integrity_ok": False,
                        "reason": self.last_reason,
                    }
                # Auto-resync after 3 consecutive frames at new position (camera cut / loop wrap)
                self._consecutive_spikes = 0
            else:
                self._consecutive_spikes = 0
        else:
            self._consecutive_spikes = 0

        self.last_t = t_sec
        self.last_x = x
        self.last_y = y
        self.last_reason = reason
        return {"x": x, "y": y, "t_sec": t_sec, "integrity_ok": integrity_ok, "reason": reason}


@dataclass
class MatchStateMachine:
    """Deterministic Match State Machine (MatchRV)."""

    clock_sec: float = 0.0
    minute: int = 0
    second: int = 0
    period: str = "1H"
    home_score: int = 0
    away_score: int = 0
    home_players: int = 11
    away_players: int = 11
    goal_history: List[Dict[str, Any]] = field(default_factory=list)
    event_log: List[Dict[str, Any]] = field(default_factory=list)

    def reset(self) -> None:
        self.clock_sec = 0.0
        self.minute = 0
        self.second = 0
        self.period = "1H"
        self.home_score = 0
        self.away_score = 0
        self.home_players = 11
        self.away_players = 11
        self.goal_history.clear()
        self.event_log.clear()

    def advance_clock(self, t_sec: float) -> bool:
        if t_sec < self.clock_sec:
            return False
        self.clock_sec = t_sec
        total_sec = int(t_sec)
        self.minute = total_sec // 60
        self.second = total_sec % 60
        return True

    def apply_event(self, evt: Dict[str, Any]) -> bool:
        t_sec = float(evt.get("t_sec", self.clock_sec))
        if t_sec < self.clock_sec:
            return False
        self.advance_clock(t_sec)

        ev_type = evt["type"]
        team = evt.get("team", "neutral")

        if ev_type == "goal":
            if team == "home":
                self.home_score += 1
                self.goal_history.append({"team": "home", "t_sec": t_sec, "minute": self.minute})
            elif team == "away":
                self.away_score += 1
                self.goal_history.append({"team": "away", "t_sec": t_sec, "minute": self.minute})
        elif ev_type == "var_rollback":
            idx = -1
            for i in range(len(self.goal_history) - 1, -1, -1):
                if team == "neutral" or self.goal_history[i]["team"] == team:
                    idx = i
                    break
            if idx != -1:
                removed = self.goal_history.pop(idx)
                if removed["team"] == "home" and self.home_score > 0:
                    self.home_score -= 1
                elif removed["team"] == "away" and self.away_score > 0:
                    self.away_score -= 1
        elif ev_type == "red_card":
            if team == "home" and self.home_players > 7:
                self.home_players -= 1
            elif team == "away" and self.away_players > 7:
                self.away_players -= 1
        elif ev_type == "half_time":
            self.period = "HT"
        elif ev_type == "full_time":
            self.period = "FT"
        elif ev_type == "kickoff" and self.period == "HT":
            self.period = "2H"

        self.event_log.append(
            {
                "id": evt.get("id", f"evt_{len(self.event_log) + 1}"),
                "type": ev_type,
                "team": team,
                "t_sec": t_sec,
                "minute": evt.get("minute", self.minute),
                "label": evt.get("label", ev_type.replace("_", " ").upper()),
            }
        )
        return True

    def snapshot(self) -> Dict[str, Any]:
        return {
            "clock_sec": self.clock_sec,
            "minute": self.minute,
            "second": self.second,
            "period": self.period,
            "score": {"home": self.home_score, "away": self.away_score},
            "players_on_pitch": {"home": self.home_players, "away": self.away_players},
        }
