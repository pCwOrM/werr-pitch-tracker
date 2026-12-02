/**
 * WERR Match Simulator (20 Hz Agent-Based Synthetic PitchStream v1.0)
 * Generates realistic 22-player formations, passing chains, parabolic ball flight,
 * shots, corners, cards, goals, and optional VAR / Spoof Spike triggers.
 */

const HOME_FORMATION = [
  [5, 50],
  [20, 18], [18, 39], [18, 61], [20, 82],
  [38, 25], [36, 50], [38, 75],
  [56, 20], [62, 50], [56, 80],
];

const AWAY_FORMATION = [
  [95, 50],
  [80, 18], [82, 39], [82, 61], [80, 82],
  [62, 25], [64, 50], [62, 75],
  [44, 20], [38, 50], [44, 80],
];

export class MatchSimulator {
  constructor() {
    this.reset();
  }

  reset() {
    this.tSec = 0;
    this.ball = { x: 50, y: 50, z: 0, vx: 0, vy: 0 };
    this.target = { x: 64, y: 42 };
    this.possession = "home";
    this.phaseTimer = 0;
    this.pendingSpoof = false;
    this.pendingVar = false;
    this.players = [
      ...HOME_FORMATION.map(([x, y], idx) => ({
        id: `H${idx + 1}`,
        team: "home",
        num: idx + 1,
        baseX: x,
        baseY: y,
        x,
        y,
      })),
      ...AWAY_FORMATION.map(([x, y], idx) => ({
        id: `A${idx + 1}`,
        team: "away",
        num: idx + 1,
        baseX: x,
        baseY: y,
        x,
        y,
      })),
    ];
  }

  triggerSpoofSpike() {
    this.pendingSpoof = true;
  }

  triggerVarCheck() {
    this.pendingVar = true;
  }

  step(dt = 0.05) {
    this.tSec = Number((this.tSec + dt).toFixed(3));
    this.phaseTimer += dt;
    const events = [];

    if (this.tSec <= dt + 1e-4) {
      events.push({
        id: `sim_kickoff`,
        type: "kickoff",
        team: "home",
        t_sec: this.tSec,
        minute: 0,
        label: "Kick-off (1H)",
      });
    }

    // Choose new tactical pass / shot target periodically
    const distToTarget = Math.hypot(this.target.x - this.ball.x, this.target.y - this.ball.y);
    if (distToTarget < 1.8 || this.phaseTimer > 2.2) {
      this.phaseTimer = 0;
      const flip = Math.random() < 0.26;
      if (flip) this.possession = this.possession === "home" ? "away" : "home";

      const attackingRight = this.possession === "home";
      const roll = Math.random();
      if (roll < 0.14) {
        // Shot toward goal
        this.target = {
          x: attackingRight ? 98.5 : 1.5,
          y: 44 + Math.random() * 12,
        };
        const isGoal = Math.random() < 0.25;
        events.push({
          id: `evt_${Math.round(this.tSec * 20)}`,
          type: isGoal ? "goal" : "shot",
          team: this.possession,
          t_sec: this.tSec,
          minute: Math.floor(this.tSec / 60),
          x: this.ball.x,
          y: this.ball.y,
          label: isGoal ? "GOAL!" : "Shot on Target",
        });
      } else if (roll < 0.24) {
        // Dangerous attack / corner
        this.target = {
          x: attackingRight ? 82 + Math.random() * 14 : 4 + Math.random() * 14,
          y: 18 + Math.random() * 64,
        };
        events.push({
          id: `evt_${Math.round(this.tSec * 20)}`,
          type: Math.random() < 0.35 ? "corner" : "dangerous_attack",
          team: this.possession,
          t_sec: this.tSec,
          minute: Math.floor(this.tSec / 60),
          x: this.target.x,
          y: this.target.y,
          label: "Dangerous Attack",
        });
      } else {
        // Progressive pass
        const drift = attackingRight ? 12 : -12;
        this.target = {
          x: Math.max(8, Math.min(92, this.ball.x + drift + (Math.random() - 0.5) * 26)),
          y: Math.max(8, Math.min(92, 12 + Math.random() * 76)),
        };
      }
    }

    // Move ball smoothly toward target with parabolic arc
    const dx = this.target.x - this.ball.x;
    const dy = this.target.y - this.ball.y;
    const speed = 18.0; // normalized units/sec (~19 m/s, well under 45 m/s filter)
    const dist = Math.hypot(dx, dy) || 1;
    const stepLen = Math.min(dist, speed * dt);
    this.ball.vx = (dx / dist) * speed;
    this.ball.vy = (dy / dist) * speed;
    this.ball.x += (dx / dist) * stepLen;
    this.ball.y += (dy / dist) * stepLen;
    this.ball.z = Math.max(0, Math.sin(Math.min(1, dist / 25) * Math.PI) * 2.2);

    // Optional manual VAR check + rollback demo
    if (this.pendingVar) {
      this.pendingVar = false;
      events.push({
        id: `var_${Math.round(this.tSec * 20)}`,
        type: "var_rollback",
        team: "neutral",
        t_sec: this.tSec,
        minute: Math.floor(this.tSec / 60),
        label: "VAR Goal Cancelled (Rollback)",
      });
    }

    // Shift players dynamically around ball & base formation
    const ballShiftX = (this.ball.x - 50) * 0.34;
    const ballShiftY = (this.ball.y - 50) * 0.22;
    for (const p of this.players) {
      const isGK = p.num === 1;
      const targetX = isGK
        ? p.baseX
        : Math.max(4, Math.min(96, p.baseX + ballShiftX + Math.sin(this.tSec * 1.3 + p.num) * 2.2));
      const targetY = isGK
        ? Math.max(38, Math.min(62, p.baseY + (this.ball.y - 50) * 0.2))
        : Math.max(5, Math.min(95, p.baseY + ballShiftY + Math.cos(this.tSec * 1.1 + p.num) * 2.5));
      p.x += (targetX - p.x) * Math.min(1, dt * 3.5);
      p.y += (targetY - p.y) * Math.min(1, dt * 3.5);
    }

    let rawBallX = this.ball.x;
    let rawBallY = this.ball.y;
    if (this.pendingSpoof) {
      this.pendingSpoof = false;
      // Inject an impossible 90-unit teleport spike in 50ms to demonstrate Paper 16 filter
      rawBallX = this.ball.x > 50 ? 3.0 : 97.0;
      rawBallY = 98.0;
    }

    return {
      version: "1.0",
      match_id: "WERR-SYNTH-001",
      t_sec: this.tSec,
      period: "1H",
      minute: Math.floor(this.tSec / 60),
      second: Math.floor(this.tSec) % 60,
      ball: {
        x: Number(rawBallX.toFixed(3)),
        y: Number(rawBallY.toFixed(3)),
        z: Number(this.ball.z.toFixed(3)),
        vx: Number(this.ball.vx.toFixed(2)),
        vy: Number(this.ball.vy.toFixed(2)),
      },
      players: this.players.map((p) => ({
        id: p.id,
        team: p.team,
        num: p.num,
        x: Number(p.x.toFixed(2)),
        y: Number(p.y.toFixed(2)),
      })),
      events,
    };
  }
}
