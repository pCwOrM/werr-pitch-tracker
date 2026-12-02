import {
  FeedIntegrityFilter,
  MatchStateMachine,
  evaluatePitchTelemetry,
  regimeLabel,
} from "../src/werr_pitch_kernel.js";
import { PitchRenderer } from "../src/pitch_renderer.js";
import { MatchSimulator } from "../src/match_simulator.js";

/**
 * <werr-pitch-tracker mode="compact|full" ws-url="..." lang="en|tr" home="WERR FC" away="ATLETI LAB">
 * Self-contained Shadow DOM White-Label Web Component.
 */
export class WerrPitchTrackerElement extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._rafId = null;
    this._ws = null;
  }

  connectedCallback() {
    const mode = this.getAttribute("mode") || "full";
    const wsUrl = this.getAttribute("ws-url") || "";
    const lang = this.getAttribute("lang") || "en";
    const home = this.getAttribute("home") || "WERR FC";
    const away = this.getAttribute("away") || "ATLETI LAB";

    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; font-family: Inter, system-ui, sans-serif; color: #e6edf7; }
        .wrap { background: #0d1422; border: 1px solid #1e2c45; border-radius: 12px; padding: 12px; }
        .hdr { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 13px; font-weight: 700; }
        .score { font-family: monospace; font-size: 15px; background: #121b2d; padding: 3px 10px; border-radius: 999px; border: 1px solid #1e2c45; }
        .pitch { position: relative; width: 100%; aspect-ratio: 105 / 68; border-radius: 8px; overflow: hidden; border: 1px solid #1e2c45; }
        canvas { width: 100%; height: 100%; display: block; }
        .ftr { display: flex; justify-content: space-between; align-items: center; margin-top: 8px; font-size: 11px; color: #8a9bb8; font-family: monospace; }
        .badge { padding: 2px 7px; border-radius: 6px; background: rgba(16,185,129,0.14); color: #10b981; font-weight: 700; }
      </style>
      <div class="wrap">
        <div class="hdr">
          <span>${home} vs ${away}</span>
          <span class="score" id="score">0 - 0 · 00:00</span>
        </div>
        <div class="pitch"><canvas id="c"></canvas></div>
        <div class="ftr" style="${mode === "compact" ? "display:none" : ""}">
          <span class="badge" id="regime">LAMINAR (τ≡3)</span>
          <span id="meta">WERR O(1) · 0.1 ms</span>
        </div>
      </div>
    `;

    const canvas = this.shadowRoot.getElementById("c");
    const scoreEl = this.shadowRoot.getElementById("score");
    const regimeEl = this.shadowRoot.getElementById("regime");
    const metaEl = this.shadowRoot.getElementById("meta");

    const renderer = new PitchRenderer(canvas);
    if (mode === "2.5d") renderer.setMode("2.5d");
    const filter = new FeedIntegrityFilter();
    const matchRV = new MatchStateMachine();
    const sim = new MatchSimulator();
    let prevMom = 0;

    const handleFrame = (frame, isReset = false) => {
      const clean = filter.filter(frame.t_sec, frame.ball.x, frame.ball.y, isReset);
      matchRV.advanceClock(clean.tSec);
      if (Array.isArray(frame.events)) {
        for (const ev of frame.events) matchRV.applyEvent(ev);
      }
      const werr = frame.werr || evaluatePitchTelemetry({ ...frame.ball, x: clean.x, y: clean.y }, frame.players || [], prevMom);
      prevMom = werr.pressure_home - werr.pressure_away;
      const snap = matchRV.snapshot();
      scoreEl.textContent = `${snap.score.home} - ${snap.score.away} · ${String(snap.minute).padStart(2, "0")}:${String(snap.second).padStart(2, "0")}`;
      if (regimeEl) regimeEl.textContent = regimeLabel(werr.regime_mod9, lang);
      if (metaEl) metaEl.textContent = `WERR O(1) · ${werr.latency_ms.toFixed(2)} ms · ${filter.anomaliesFiltered} filtered`;
      renderer.render({ ball: { ...frame.ball, x: clean.x, y: clean.y }, players: frame.players || [], werr });
    };

    if (wsUrl) {
      this._ws = new WebSocket(wsUrl);
      this._ws.onmessage = (m) => {
        try {
          handleFrame(JSON.parse(m.data), matchRV.eventLog.length === 0);
        } catch (_) {}
      };
    } else {
      let last = performance.now();
      let acc = 0;
      const loop = (now) => {
        acc += Math.min(0.1, (now - last) / 1000);
        last = now;
        while (acc >= 0.05) {
          const f = sim.step(0.05);
          handleFrame(f, f.t_sec <= 0.06);
          acc -= 0.05;
        }
        this._rafId = requestAnimationFrame(loop);
      };
      this._rafId = requestAnimationFrame(loop);
    }
  }

  disconnectedCallback() {
    if (this._rafId) cancelAnimationFrame(this._rafId);
    if (this._ws) this._ws.close();
  }
}

if (!customElements.get("werr-pitch-tracker")) {
  customElements.define("werr-pitch-tracker", WerrPitchTrackerElement);
}
