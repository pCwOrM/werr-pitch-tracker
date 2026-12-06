/**
 * WERR Pitch Kernel (JS / ES Module)
 * ===================================
 * Zero-dependency Procedural Boundary Dynamics (z_{n+1} = z_n^2 + c),
 * Z/9Z Modular Residue Chassis (I_3 = {0, 3, 6}), Paper 16 Feed Integrity Filter,
 * and Deterministic Match State Machine (MatchRV).
 *
 * Parity-verified against backend/werr_pitch_kernel.py.
 */

export const FIFA_LENGTH_M = 105.0;
export const FIFA_WIDTH_M = 68.0;
export const MAX_BALL_SPEED_MPS = 45.0;

const HOME_433_BASE = [
  [5, 50],
  [20, 18], [18, 39], [18, 61], [20, 82],
  [38, 25], [36, 50], [38, 75],
  [56, 20], [62, 50], [56, 80],
];

const AWAY_433_BASE = [
  [95, 50],
  [80, 18], [82, 39], [82, 61], [80, 82],
  [62, 25], [64, 50], [62, 75],
  [44, 20], [38, 50], [44, 80],
];

/**
 * Generates ball-reactive 4-3-3 tactical player positions when an event-only
 * or ball-coordinate-only feed (e.g. Sportmonks / API-Football) omits optical players.
 */
export function synthesizeTacticalPlayers(ball, tSec = 0, homeCount = 11, awayCount = 11) {
  const bx = Number(ball?.x ?? 50);
  const by = Number(ball?.y ?? 50);
  const shiftX = (bx - 50) * 0.34;
  const shiftY = (by - 50) * 0.22;
  const players = [];

  const hLimit = Math.max(7, Math.min(11, homeCount));
  for (let i = 0; i < hLimit; i++) {
    const [px, py] = HOME_433_BASE[i];
    const isGK = i === 0;
    const x = isGK ? px : Math.max(4, Math.min(96, px + shiftX + Math.sin(tSec * 1.1 + i) * 1.8));
    const y = isGK ? Math.max(38, Math.min(62, py + (by - 50) * 0.2)) : Math.max(5, Math.min(95, py + shiftY + Math.cos(tSec * 0.9 + i) * 2.0));
    players.push({ id: `H${i + 1}`, team: "home", num: i + 1, x: Number(x.toFixed(2)), y: Number(y.toFixed(2)) });
  }

  const aLimit = Math.max(7, Math.min(11, awayCount));
  for (let i = 0; i < aLimit; i++) {
    const [px, py] = AWAY_433_BASE[i];
    const isGK = i === 0;
    const x = isGK ? px : Math.max(4, Math.min(96, px + shiftX + Math.sin(tSec * 1.05 + i + 3) * 1.8));
    const y = isGK ? Math.max(38, Math.min(62, py + (by - 50) * 0.2)) : Math.max(5, Math.min(95, py + shiftY + Math.cos(tSec * 0.95 + i + 3) * 2.0));
    players.push({ id: `A${i + 1}`, team: "away", num: i + 1, x: Number(x.toFixed(2)), y: Number(y.toFixed(2)) });
  }
  return players;
}

/**
 * Computes 4 quadrant procedural weights (w1, w2, w3, bias) from a 24-byte
 * coordinate seed (cx, cy, zoom) via the quadratic boundary map z_{n+1} = z_n^2 + c.
 */
export function computeProceduralWeights(cx, cy, zoom, res = 16, maxIter = 24) {
  const scale = 1.0 / zoom;
  const escapeIters = new Int32Array(res * res);
  let blackTotal = 0;
  let escapeSum = 0;

  for (let i = 0; i < res; i++) {
    const ci = cy - scale + (2.0 * scale * i) / (res - 1);
    for (let j = 0; j < res; j++) {
      const cr = cx - scale + (2.0 * scale * j) / (res - 1);
      let zr = 0.0;
      let zi = 0.0;
      let iter = maxIter;
      for (let k = 0; k < maxIter; k++) {
        const zr2 = zr * zr;
        const zi2 = zi * zi;
        if (zr2 + zi2 > 4.0) {
          iter = k;
          break;
        }
        zi = 2.0 * zr * zi + ci;
        zr = zr2 - zi2 + cr;
      }
      escapeIters[i * res + j] = iter;
      if (iter === maxIter) blackTotal++;
      escapeSum += iter;
    }
  }

  const midH = Math.floor(res / 2);
  const midW = Math.floor(res / 2);
  const quadBounds = [
    [0, midH, 0, midW],
    [0, midH, midW, res],
    [midH, res, 0, midW],
    [midH, res, midW, res],
  ];

  const weights = [];
  const ratios = [];
  for (const [r0, r1, c0, c1] of quadBounds) {
    let dark = 0;
    let count = 0;
    for (let i = r0; i < r1; i++) {
      for (let j = c0; j < c1; j++) {
        if (escapeIters[i * res + j] === maxIter) dark++;
        count++;
      }
    }
    const ratio = dark / count;
    ratios.push(ratio);
    weights.push((ratio - 0.5) * 6.0);
  }

  return {
    w1: weights[0],
    w2: weights[1],
    w3: weights[2],
    bias: weights[3],
    ratios,
    blackRatio: blackTotal / (res * res),
    avgEscape: escapeSum / (res * res * maxIter),
  };
}

/**
 * Constructive Extended Euclidean Algorithm matching GAP-0331 / Lean 4 Nat.gcdA.
 */
export function constructiveExtendedGcd(a, b) {
  if (a === 0) return [b, 0, 1];
  const [gcd, x1, y1] = constructiveExtendedGcd(b % a, a);
  const x = y1 - Math.floor(b / a) * x1;
  const y = x1;
  return [gcd, x, y];
}

export function isResonantSubidealI3(a) {
  const m = ((a % 9) + 9) % 9;
  return m === 0 || m === 3 || m === 6;
}

export function isUnitMod9(a) {
  const m = ((a % 9) + 9) % 9;
  return m === 1 || m === 2 || m === 4 || m === 5 || m === 7 || m === 8;
}

export function constructiveInverseMod(a, n = 9) {
  const rem = ((a % n) + n) % n;
  if (rem === 0) {
    throw new Error(`GAP-0331 Error: Element 0 has no multiplicative inverse in Z/${n}Z.`);
  }
  const [gcd, x] = constructiveExtendedGcd(rem, n);
  if (gcd !== 1) {
    throw new Error(`GAP-0331 Error: gcd(${rem}, ${n}) = ${gcd} != 1 (resonant sub-ideal I_3).`);
  }
  return ((x % n) + n) % n;
}

/**
 * Classifies tactical state into the Z/9Z resonant sub-ideal I_3 = {0, 3, 6}.
 *   3 -> LAMINAR (balanced build-up / stable defensive block)
 *   6 -> BIFURCATION (high press / transition / defensive line breaking)
 *   0 -> RUPTURE (threshold break / high-xG shot, box penetration, penalty, goal)
 */
export function classifyZMod9Regime(dangerScore, momentumDelta, ballX, eventType = null) {
  if (
    eventType === "goal" ||
    eventType === "penalty" ||
    eventType === "red_card" ||
    eventType === "shot" ||
    dangerScore >= 0.72 ||
    (Math.abs(ballX - 50.0) >= 36.0 && dangerScore >= 0.52)
  ) {
    return 0;
  }
  if (
    eventType === "dangerous_attack" ||
    eventType === "corner" ||
    eventType === "free_kick" ||
    eventType === "var_check" ||
    dangerScore >= 0.42 ||
    Math.abs(momentumDelta) >= 0.18
  ) {
    return 6;
  }
  return 3;
}

export function regimeLabel(regimeMod9, lang = "en") {
  const labels = {
    en: {
      3: "LAMINAR (τ≡3)",
      6: "BIFURCATION (τ≡6)",
      0: "RUPTURE (τ≡0)",
    },
    tr: {
      3: "LAMİNAR (τ≡3)",
      6: "BİFÜRKASYON (τ≡6)",
      0: "EŞİK KIRILIMI (τ≡0)",
    },
  };
  return (labels[lang] || labels.en)[regimeMod9] || "LAMINAR (τ≡3)";
}

/**
 * Constant-storage (O(1) / 24-byte) procedural danger & momentum evaluator using 24-byte seed (cx, cy, zoom).
 */
export function evaluatePitchTelemetry(ball, players = [], prevMomentum = 0.0, eventType = null) {
  const t0 = typeof performance !== "undefined" ? performance.now() : Date.now();
  const bx = Math.max(0, Math.min(100, Number(ball.x ?? 50)));
  const by = Math.max(0, Math.min(100, Number(ball.y ?? 50)));

  // Map pitch coordinates into stable complex quadratic boundary neighborhood
  const cx = -0.745 + ((bx - 50.0) / 50.0) * 0.12;
  const cy = 0.186 + ((by - 50.0) / 50.0) * 0.12;
  const zoom = 2.4;

  const { w1, w2, w3, bias } = computeProceduralWeights(cx, cy, zoom, 12, 20);

  // Compute spatial pressure from nearby players if available
  let homeNear = 0;
  let awayNear = 0;
  for (const p of players) {
    const dx = (p.x - bx) * 1.05;
    const dy = (p.y - by) * 0.68;
    const d = Math.hypot(dx, dy);
    if (d < 18.0) {
      const w = 1.0 - d / 18.0;
      if (p.team === "home") homeNear += w;
      else awayNear += w;
    }
  }

  const xNorm = (bx - 50.0) / 50.0; // -1 (home goal) to +1 (away goal)
  const yCenter = 1.0 - Math.abs(by - 50.0) / 50.0;
  const rawSignal =
    Math.tanh(
      0.06 * w1 +
        0.05 * w2 +
        0.04 * w3 +
        0.03 * bias +
        1.25 * Math.abs(xNorm) +
        0.18 * yCenter +
        0.08 * (homeNear + awayNear)
    );

  const dangerIndex = Math.max(0.0, Math.min(1.0, rawSignal));
  const homeAttackShare = Math.max(0.0, Math.min(1.0, 0.5 + 0.42 * xNorm + 0.08 * (homeNear - awayNear)));
  const pressureHome = Math.max(0.0, Math.min(1.0, homeAttackShare * (0.45 + 0.55 * dangerIndex)));
  const pressureAway = Math.max(0.0, Math.min(1.0, (1.0 - homeAttackShare) * (0.45 + 0.55 * dangerIndex)));
  const momentumDelta = pressureHome - pressureAway - prevMomentum;
  const regimeMod9 = classifyZMod9Regime(dangerIndex, momentumDelta, bx, eventType);

  const t1 = typeof performance !== "undefined" ? performance.now() : Date.now();
  return {
    regime_mod9: regimeMod9,
    pressure_home: Number(pressureHome.toFixed(4)),
    pressure_away: Number(pressureAway.toFixed(4)),
    danger_index: Number(dangerIndex.toFixed(4)),
    latency_ms: Number(Math.max(0.01, t1 - t0).toFixed(3)),
  };
}

/**
 * Paper 16 Deterministic Feed Integrity Filter:
 * Rejects/clamps ball teleport spikes (> 45 m/s), out-of-bounds coords, and backward timestamps.
 */
export class FeedIntegrityFilter {
  constructor(maxSpeedMps = MAX_BALL_SPEED_MPS) {
    this.maxSpeedMps = maxSpeedMps;
    this.lastT = null;
    this.lastX = 50.0;
    this.lastY = 50.0;
    this.anomaliesFiltered = 0;
    this.lastReason = null;
    this._consecutiveSpikes = 0;
  }

  reset() {
    this.lastT = null;
    this.lastX = 50.0;
    this.lastY = 50.0;
    this.anomaliesFiltered = 0;
    this.lastReason = null;
    this._consecutiveSpikes = 0;
  }

  filter(tSec, rawX, rawY, isReset = false) {
    let integrityOk = true;
    let reason = null;
    let x = Number(rawX);
    let y = Number(rawY);

    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(tSec)) {
      this.anomaliesFiltered++;
      this.lastReason = "non_finite_input";
      return { x: this.lastX, y: this.lastY, tSec: this.lastT ?? 0, integrity_ok: false, reason: this.lastReason };
    }

    if (this.lastT !== null && tSec < this.lastT) {
      this.anomaliesFiltered++;
      this.lastReason = "non_monotonic_timestamp";
      return { x: this.lastX, y: this.lastY, tSec: this.lastT, integrity_ok: false, reason: this.lastReason };
    }

    if (x < 0.0 || x > 100.0 || y < 0.0 || y > 100.0) {
      x = Math.max(0.0, Math.min(100.0, x));
      y = Math.max(0.0, Math.min(100.0, y));
      integrityOk = false;
      reason = "out_of_bounds_spike";
      this.anomaliesFiltered++;
    }

    if (this.lastT !== null && !isReset) {
      const dt = Math.max(tSec - this.lastT, 1e-3);
      const dxM = (x - this.lastX) * (FIFA_LENGTH_M / 100.0);
      const dyM = (y - this.lastY) * (FIFA_WIDTH_M / 100.0);
      const speed = Math.hypot(dxM, dyM) / dt;
      if (speed > this.maxSpeedMps) {
        this._consecutiveSpikes++;
        if (this._consecutiveSpikes < 3) {
          this.anomaliesFiltered++;
          this.lastReason = "ball_teleport_spike";
          return { x: this.lastX, y: this.lastY, tSec, integrity_ok: false, reason: this.lastReason };
        }
        // Auto-resync after 3 consecutive frames at new position (camera cut / loop wrap)
        this._consecutiveSpikes = 0;
      } else {
        this._consecutiveSpikes = 0;
      }
    } else {
      this._consecutiveSpikes = 0;
    }

    this.lastT = tSec;
    this.lastX = x;
    this.lastY = y;
    this.lastReason = reason;
    return { x, y, tSec, integrity_ok: integrityOk, reason };
  }
}

/**
 * Deterministic Match State Machine (MatchRV) enforcing:
 * - Monotonic match clock
 * - Exact VAR goal rollback
 * - Red card lower bound (7 <= players <= 11)
 */
export class MatchStateMachine {
  constructor() {
    this.reset();
  }

  reset() {
    this.clockSec = 0;
    this.minute = 0;
    this.second = 0;
    this.period = "1H";
    this.homeScore = 0;
    this.awayScore = 0;
    this.homePlayers = 11;
    this.awayPlayers = 11;
    this.goalHistory = [];
    this.eventLog = [];
  }

  advanceClock(tSec) {
    if (tSec < this.clockSec) return false;
    this.clockSec = tSec;
    const totalSec = Math.floor(tSec);
    this.minute = Math.floor(totalSec / 60);
    this.second = totalSec % 60;
    return true;
  }

  applyEvent(evt) {
    const tSec = Number(evt.t_sec ?? this.clockSec);
    if (tSec < this.clockSec) return false;
    this.advanceClock(tSec);

    const type = evt.type;
    const team = evt.team || "neutral";

    if (type === "goal") {
      if (team === "home") {
        this.homeScore++;
        this.goalHistory.push({ team: "home", t_sec: tSec, minute: this.minute });
      } else if (team === "away") {
        this.awayScore++;
        this.goalHistory.push({ team: "away", t_sec: tSec, minute: this.minute });
      }
    } else if (type === "var_rollback") {
      let idx = -1;
      for (let i = this.goalHistory.length - 1; i >= 0; i--) {
        if (team === "neutral" || this.goalHistory[i].team === team) {
          idx = i;
          break;
        }
      }
      if (idx !== -1) {
        const removed = this.goalHistory.splice(idx, 1)[0];
        if (removed.team === "home" && this.homeScore > 0) this.homeScore--;
        if (removed.team === "away" && this.awayScore > 0) this.awayScore--;
      }
    } else if (type === "red_card") {
      if (team === "home" && this.homePlayers > 7) this.homePlayers--;
      if (team === "away" && this.awayPlayers > 7) this.awayPlayers--;
    } else if (type === "half_time") {
      this.period = "HT";
    } else if (type === "full_time") {
      this.period = "FT";
    } else if (type === "kickoff" && this.period === "HT") {
      this.period = "2H";
    }

    this.eventLog.push({
      id: evt.id || `evt_${this.eventLog.length + 1}`,
      type,
      team,
      t_sec: tSec,
      minute: evt.minute ?? this.minute,
      label: evt.label || type.replace(/_/g, " ").toUpperCase(),
    });
    return true;
  }

  snapshot() {
    return {
      clockSec: this.clockSec,
      minute: this.minute,
      second: this.second,
      period: this.period,
      score: { home: this.homeScore, away: this.awayScore },
      players_on_pitch: { home: this.homePlayers, away: this.awayPlayers },
    };
  }
}

/**
 * 60fps Deterministic WERR OED Sub-Frame Stream Bridge:
 * Analytic critically-damped 2nd-order OED v4.0 spring-damper integrator
 * (zeta = 1, zero packet-boundary resets) + Z/9Z-modulated gap bridging.
 */
function _clampCoord(v) {
  return Math.max(1.0, Math.min(99.0, v));
}

function _clampVel(vx, vy, maxSpeed) {
  const sp = Math.hypot(vx, vy);
  if (sp <= maxSpeed || sp < 1e-6) return { vx, vy };
  const s = maxSpeed / sp;
  return { vx: vx * s, vy: vy * s };
}

function _springStep(pos, vel, target, omega, dtSec) {
  const e = Math.exp(-omega * dtSec);
  const dx = pos - target;
  const c = vel + omega * dx;
  return {
    pos: target + (dx + c * dtSec) * e,
    vel: (vel - omega * c * dtSec) * e,
  };
}

export class WerrStreamBridge {
  constructor(options = {}) {
    this.mode = options.mode === "off" ? "off" : "oed_60fps";
    this.reset();
  }

  isEnabled() {
    return this.mode !== "off";
  }

  setMode(mode) {
    this.mode = mode === "off" ? "off" : "oed_60fps";
    if (this.currFrame) this._snapToCurrent();
  }

  setEnabled(enabled) {
    this.setMode(enabled ? "oed_60fps" : "off");
  }

  _snapToCurrent() {
    if (!this.currFrame) return;
    this.ballState = {
      x: this.currFrame.ball.x,
      y: this.currFrame.ball.y,
      z: this.currFrame.ball.z || 0,
      vx: 0,
      vy: 0,
    };
    this.ballTarget = {
      x: this.currFrame.ball.x,
      y: this.currFrame.ball.y,
      z: this.currFrame.ball.z || 0,
    };
    this.ballDrift = { vx: 0, vy: 0 };
    this.playerState.clear();
    this.playerTarget.clear();
    this.playerDrift.clear();
    for (const p of this.currFrame.players || []) {
      this.playerState.set(p.id, { x: p.x, y: p.y, vx: 0, vy: 0, meta: p });
      this.playerTarget.set(p.id, { x: p.x, y: p.y, meta: p });
    }
  }

  reset() {
    this.currFrame = null;
    this.currArrivalMs = 0;
    this.lastSampleMs = 0;
    this.lastFrameTSec = null;
    this.intervalMs = 100.0;
    this.ballState = { x: 50, y: 50, z: 0, vx: 0, vy: 0 };
    this.ballTarget = { x: 50, y: 50, z: 0 };
    this.ballDrift = { vx: 0, vy: 0 };
    this.playerState = new Map(); // id -> { x, y, vx, vy, meta }
    this.playerTarget = new Map(); // id -> { x, y, meta }
    this.playerDrift = new Map(); // id -> { vx, vy }
  }

  hasData() {
    return this.currFrame !== null;
  }

  _advanceTo(nowMs) {
    if (!this.currFrame) return;
    const rawDtMs = Math.max(0, nowMs - this.lastSampleMs);
    if (rawDtMs <= 0) return;

    const dtSec = Math.min(0.1, rawDtMs / 1000.0);
    this.lastSampleMs = nowMs;

    const elapsedMs = Math.max(0, nowMs - this.currArrivalMs);
    const inGap = elapsedMs > this.intervalMs;
    const regime = this.currFrame.werr?.regime_mod9 ?? 3;
    const k = regime === 0 ? 4.2 : regime === 6 ? 2.6 : 1.5;

    let bxT = this.ballTarget.x;
    let byT = this.ballTarget.y;
    if (inGap) {
      const extraSec = Math.min(2.5, (elapsedMs - this.intervalMs) / 1000.0);
      const damp = (1.0 - Math.exp(-k * extraSec)) / k;
      bxT = _clampCoord(bxT + this.ballDrift.vx * damp);
      byT = _clampCoord(byT + this.ballDrift.vy * damp);
    }

    const sx = _springStep(this.ballState.x, this.ballState.vx, bxT, 16.0, dtSec);
    const sy = _springStep(this.ballState.y, this.ballState.vy, byT, 16.0, dtSec);
    this.ballState.x = _clampCoord(sx.pos);
    this.ballState.y = _clampCoord(sy.pos);
    this.ballState.vx = sx.vel;
    this.ballState.vy = sy.vel;
    this.ballState.z += (this.ballTarget.z - this.ballState.z) * Math.min(1.0, dtSec * 14.0);

    for (const [pid, tgt] of this.playerTarget.entries()) {
      const st = this.playerState.get(pid);
      if (!st) {
        this.playerState.set(pid, { x: tgt.x, y: tgt.y, vx: 0, vy: 0, meta: tgt.meta });
        continue;
      }
      let pxT = tgt.x;
      let pyT = tgt.y;
      if (inGap) {
        const extraSec = Math.min(2.5, (elapsedMs - this.intervalMs) / 1000.0);
        const damp = (1.0 - Math.exp(-k * extraSec)) / k;
        const pv = this.playerDrift.get(pid) || { vx: 0, vy: 0 };
        pxT = _clampCoord(pxT + pv.vx * damp);
        pyT = _clampCoord(pyT + pv.vy * damp);
      }
      const psx = _springStep(st.x, st.vx, pxT, 9.5, dtSec);
      const psy = _springStep(st.y, st.vy, pyT, 9.5, dtSec);
      st.x = _clampCoord(psx.pos);
      st.y = _clampCoord(psy.pos);
      st.vx = psx.vel;
      st.vy = psy.vel;
      st.meta = tgt.meta;
    }
  }

  pushAnchor(frame, nowMs = typeof performance !== "undefined" ? performance.now() : Date.now()) {
    if (!this.currFrame) {
      this.currFrame = frame;
      this.currArrivalMs = nowMs;
      this.lastSampleMs = nowMs;
      this.lastFrameTSec = frame.t_sec ?? null;
      this.ballState = { x: frame.ball.x, y: frame.ball.y, z: frame.ball.z || 0, vx: 0, vy: 0 };
      this.ballTarget = { x: frame.ball.x, y: frame.ball.y, z: frame.ball.z || 0 };
      this.ballDrift = { vx: 0, vy: 0 };
      this.playerState.clear();
      this.playerTarget.clear();
      this.playerDrift.clear();
      for (const p of frame.players || []) {
        this.playerState.set(p.id, { x: p.x, y: p.y, vx: 0, vy: 0, meta: p });
        this.playerTarget.set(p.id, { x: p.x, y: p.y, meta: p });
      }
      return;
    }

    // Ignore duplicate frames with identical t_sec so velocity never stalls
    if (frame.t_sec !== undefined && this.lastFrameTSec !== null && frame.t_sec === this.lastFrameTSec) {
      return;
    }
    this.lastFrameTSec = frame.t_sec ?? this.lastFrameTSec;

    if (this.mode === "off") {
      this.currFrame = frame;
      this.currArrivalMs = nowMs;
      this.lastSampleMs = nowMs;
      this._snapToCurrent();
      return;
    }

    this._advanceTo(nowMs);
    const measuredDt = Math.max(20, nowMs - this.currArrivalMs);
    if (measuredDt <= 2500) {
      const clampedDt = Math.max(80, Math.min(1800, measuredDt));
      this.intervalMs = 0.7 * this.intervalMs + 0.3 * clampedDt;
    }

    const dtSec = Math.max(0.06, this.intervalMs / 1000.0);
    const rawBV = _clampVel(
      (frame.ball.x - this.ballTarget.x) / dtSec,
      (frame.ball.y - this.ballTarget.y) / dtSec,
      42.0
    );
    this.ballDrift = {
      vx: 0.65 * rawBV.vx + 0.35 * this.ballDrift.vx,
      vy: 0.65 * rawBV.vy + 0.35 * this.ballDrift.vy,
    };
    this.ballTarget = { x: frame.ball.x, y: frame.ball.y, z: frame.ball.z || 0 };

    const nextIds = new Set();
    for (const p of frame.players || []) {
      nextIds.add(p.id);
      const prevTgt = this.playerTarget.get(p.id);
      if (prevTgt) {
        const rawPV = _clampVel((p.x - prevTgt.x) / dtSec, (p.y - prevTgt.y) / dtSec, 14.0);
        const oldD = this.playerDrift.get(p.id) || { vx: 0, vy: 0 };
        this.playerDrift.set(p.id, {
          vx: 0.65 * rawPV.vx + 0.35 * oldD.vx,
          vy: 0.65 * rawPV.vy + 0.35 * oldD.vy,
        });
      }
      this.playerTarget.set(p.id, { x: p.x, y: p.y, meta: p });
      if (!this.playerState.has(p.id)) {
        this.playerState.set(p.id, { x: p.x, y: p.y, vx: 0, vy: 0, meta: p });
      }
    }
    for (const pid of [...this.playerTarget.keys()]) {
      if (!nextIds.has(pid)) {
        this.playerTarget.delete(pid);
        this.playerState.delete(pid);
        this.playerDrift.delete(pid);
      }
    }

    this.currFrame = frame;
    this.currArrivalMs = nowMs;
  }

  sample(nowMs = typeof performance !== "undefined" ? performance.now() : Date.now()) {
    if (!this.currFrame) return null;
    if (this.mode === "off") {
      return {
        ball: this.currFrame.ball,
        players: this.currFrame.players || [],
        werr: this.currFrame.werr,
        bridged: false,
        gapMs: 0,
      };
    }
    this._advanceTo(nowMs);

    const elapsedMs = Math.max(0, nowMs - this.currArrivalMs);
    const gapMs = Math.max(0, Math.round(elapsedMs - this.intervalMs));
    const players = [];
    for (const st of this.playerState.values()) {
      players.push({ ...st.meta, x: st.x, y: st.y });
    }

    return {
      ball: { ...this.currFrame.ball, x: this.ballState.x, y: this.ballState.y, z: this.ballState.z },
      players,
      werr: this.currFrame.werr,
      bridged: true,
      gapMs,
    };
  }
}
