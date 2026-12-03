import {
  FeedIntegrityFilter,
  MatchStateMachine,
  WerrStreamBridge,
  evaluatePitchTelemetry,
  regimeLabel,
  synthesizeTacticalPlayers,
} from "../src/werr_pitch_kernel.js?v=20261203k";
import { PitchRenderer } from "../src/pitch_renderer.js?v=20261203k";
import { MatchSimulator } from "../src/match_simulator.js?v=20261203k";

/**
 * <werr-pitch-tracker
 *   mode="full|compact"
 *   camera="2d|2.5d"
 *   theme="dark|light"
 *   lang="en|tr"
 *   ws-url="wss://tracker-ws.werr.io/ws"
 *   source="synthetic|cv|live"
 *   fixture-picker="true|false"
 *   home="WERR FC"
 *   away="ATLETI LAB">
 * </werr-pitch-tracker>
 *
 * Self-contained Shadow DOM White-Label B2B Web Component.
 */
export class WerrPitchTrackerElement extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._rafId = null;
    this._ws = null;
  }

  connectedCallback() {
    const mode = (this.getAttribute("mode") || "full").toLowerCase();
    const initialCam = (this.getAttribute("camera") || "2d").toLowerCase() === "2.5d" ? "2.5d" : "2d";
    const theme = (this.getAttribute("theme") || "dark").toLowerCase() === "light" ? "light" : "dark";
    const lang = (this.getAttribute("lang") || "en").toLowerCase() === "tr" ? "tr" : "en";
    const wsBaseUrl = this.getAttribute("ws-url") || "wss://tracker-ws.werr.io/ws";
    const initialSource = (this.getAttribute("source") || "synthetic").toLowerCase();
    const pickerAttr = this.getAttribute("fixture-picker");
    const showPicker = pickerAttr !== null ? pickerAttr !== "false" : mode !== "compact";
    const initHome = this.getAttribute("home") || "WERR FC";
    const initAway = this.getAttribute("away") || "ATLETI LAB";
    const bridgeOn = (this.getAttribute("bridge") || "on").toLowerCase() !== "off";

    const isLight = theme === "light";
    const bgWrap = isLight ? "#ffffff" : "#0d1422";
    const bgCard = isLight ? "#f1f5f9" : "#121b2d";
    const border = isLight ? "#cbd5e1" : "#1e2c45";
    const textMain = isLight ? "#0f172a" : "#e6edf7";
    const textMuted = isLight ? "#475569" : "#8a9bb8";

    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; font-family: Inter, system-ui, sans-serif; color: ${textMain}; }
        .wrap { background: ${bgWrap}; border: 1px solid ${border}; border-radius: 12px; padding: 12px; box-shadow: 0 8px 24px rgba(0,0,0,0.18); }
        .toolbar { display: ${showPicker ? "flex" : "none"}; gap: 6px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
        select, button {
          background: ${bgCard}; color: ${textMain}; border: 1px solid ${border};
          border-radius: 7px; padding: 6px 8px; font-size: 11.5px; font-weight: 600; cursor: pointer; min-height: 34px;
        }
        select { flex: 1 1 140px; min-width: 0; max-width: 100%; }
        button:hover { border-color: #06b6d4; }
        .hdr { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 13px; font-weight: 700; gap: 8px; }
        .teams { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .score { font-family: monospace; font-size: 14px; background: ${bgCard}; padding: 3px 10px; border-radius: 999px; border: 1px solid ${border}; white-space: nowrap; }
        .pitch { position: relative; width: 100%; aspect-ratio: 105 / 68; border-radius: 8px; overflow: hidden; border: 1px solid ${border}; }
        canvas { width: 100%; height: 100%; display: block; }
        .mom { margin-top: 8px; height: 6px; border-radius: 999px; background: ${bgCard}; overflow: hidden; display: ${mode === "compact" ? "none" : "flex"}; }
        .mom-h { background: #3b82f6; transition: width 0.2s ease; }
        .mom-a { background: #ef4444; transition: width 0.2s ease; }
        .ftr { display: ${mode === "compact" ? "none" : "flex"}; justify-content: space-between; align-items: center; margin-top: 8px; font-size: 11px; color: ${textMuted}; font-family: monospace; gap: 8px; flex-wrap: wrap; }
        .badge { padding: 2px 7px; border-radius: 6px; background: rgba(16,185,129,0.14); color: #10b981; font-weight: 700; }
        .badge.r6 { background: rgba(245,158,11,0.16); color: #f59e0b; }
        .badge.r0 { background: rgba(244,63,94,0.16); color: #f43f5e; }
      </style>
      <div class="wrap">
        <div class="toolbar">
          <select id="srcSel" aria-label="Match Source">
            <option value="synthetic">${lang === "tr" ? "Sentetik 20 Hz Maç" : "Synthetic 20 Hz Match"}</option>
            <option value="cv">${lang === "tr" ? "Faz 3 CV (Canlı Görü)" : "Phase 3 CV (Live Vision)"}</option>
          </select>
          <button id="btnLoad" title="Load Live Fixtures">${lang === "tr" ? "Canlı Maçlar" : "Live Matches"}</button>
          <button id="btnCam">${initialCam === "2.5d" ? "2.5D" : "2D"}</button>
        </div>
        <div class="hdr">
          <span class="teams" id="teams">${initHome} vs ${initAway}</span>
          <span class="score" id="score">0 - 0 · 00:00</span>
        </div>
        <div class="pitch"><canvas id="c"></canvas></div>
        <div class="mom">
          <div class="mom-h" id="momH" style="width:50%;"></div>
          <div class="mom-a" id="momA" style="width:50%;"></div>
        </div>
        <div class="ftr">
          <span class="badge" id="regime">${regimeLabel(3, lang)}</span>
          <span id="meta">WERR O(1) · 0.10 ms</span>
        </div>
      </div>
    `;

    const canvas = this.shadowRoot.getElementById("c");
    const teamsEl = this.shadowRoot.getElementById("teams");
    const scoreEl = this.shadowRoot.getElementById("score");
    const regimeEl = this.shadowRoot.getElementById("regime");
    const metaEl = this.shadowRoot.getElementById("meta");
    const momH = this.shadowRoot.getElementById("momH");
    const momA = this.shadowRoot.getElementById("momA");
    const srcSel = this.shadowRoot.getElementById("srcSel");
    const btnLoad = this.shadowRoot.getElementById("btnLoad");
    const btnCam = this.shadowRoot.getElementById("btnCam");

    const renderer = new PitchRenderer(canvas);
    let camMode = initialCam;
    renderer.setMode(camMode);

    const filter = new FeedIntegrityFilter();
    const matchRV = new MatchStateMachine();
    const bridge = new WerrStreamBridge({ mode: bridgeOn ? "oed_60fps" : "off" });
    const sim = new MatchSimulator();
    let prevMom = 0;

    const handleFrame = (frame, isReset = false, useBridge = false) => {
      const clean = filter.filter(frame.t_sec, frame.ball.x, frame.ball.y, isReset);
      matchRV.advanceClock(clean.tSec);
      if (Array.isArray(frame.events)) {
        for (const ev of frame.events) matchRV.applyEvent(ev);
      }
      const werr =
        frame.werr ||
        evaluatePitchTelemetry({ ...frame.ball, x: clean.x, y: clean.y }, frame.players || [], prevMom);
      prevMom = werr.pressure_home - werr.pressure_away;

      const snap = matchRV.snapshot();
      const score = frame.score || snap.score;
      if (frame.home_name && frame.away_name) {
        teamsEl.textContent = `${frame.home_name} vs ${frame.away_name}`;
      }
      const mm = String(frame.minute ?? snap.minute).padStart(2, "0");
      const ss = String(frame.second ?? snap.second).padStart(2, "0");
      scoreEl.textContent = `${score.home} - ${score.away} · ${mm}:${ss}`;

      if (regimeEl) {
        regimeEl.textContent = regimeLabel(werr.regime_mod9, lang);
        regimeEl.className = `badge r${werr.regime_mod9}`;
      }
      if (metaEl) {
        metaEl.textContent = `WERR O(1) · ${werr.latency_ms.toFixed(2)} ms · ${bridge.isEnabled() ? "60fps" : "RAW"} · ${filter.anomaliesFiltered} filtered`;
      }
      const tot = Math.max(0.01, werr.pressure_home + werr.pressure_away);
      const hp = Math.round((werr.pressure_home / tot) * 100);
      if (momH && momA) {
        momH.style.width = `${hp}%`;
        momA.style.width = `${100 - hp}%`;
      }
      const players =
        Array.isArray(frame.players) && frame.players.length > 0
          ? frame.players
          : synthesizeTacticalPlayers(
              { ...frame.ball, x: clean.x, y: clean.y },
              clean.tSec,
              snap.players_on_pitch.home,
              snap.players_on_pitch.away
            );
      const renderObj = { ball: { ...frame.ball, x: clean.x, y: clean.y }, players, werr };
      if (useBridge) bridge.pushAnchor(renderObj, performance.now());
      else renderer.render(renderObj);
    };

    const stopStreams = () => {
      if (this._rafId) {
        cancelAnimationFrame(this._rafId);
        this._rafId = null;
      }
      if (this._ws) {
        this._ws.close();
        this._ws = null;
      }
    };

    const startSynthetic = () => {
      stopStreams();
      filter.reset();
      matchRV.reset();
      sim.reset();
      renderer.resetOverlays();
      teamsEl.textContent = `${initHome} vs ${initAway}`;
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
    };

    const startWs = (url) => {
      stopStreams();
      filter.reset();
      matchRV.reset();
      bridge.reset();
      renderer.resetOverlays();
      this._ws = new WebSocket(url);
      this._ws.onmessage = (m) => {
        try {
          handleFrame(JSON.parse(m.data), matchRV.eventLog.length === 0, true);
        } catch (_) {}
      };
      const wsLoop = (now) => {
        if (bridge.hasData()) {
          const smooth = bridge.sample(now);
          if (smooth) renderer.render(smooth);
        }
        this._rafId = requestAnimationFrame(wsLoop);
      };
      this._rafId = requestAnimationFrame(wsLoop);
    };

    const loadFixtures = async () => {
      const httpBase = wsBaseUrl.replace(/^wss:/, "https:").replace(/^ws:/, "http:").replace(/\/ws.*$/, "");
      btnLoad.textContent = "...";
      try {
        const res = await fetch(`${httpBase}/fixtures?provider=all`);
        const data = await res.json();
        const list = data.fixtures || [];
        const baseOpts = [
          `<option value="synthetic">${lang === "tr" ? "Sentetik 20 Hz Maç" : "Synthetic 20 Hz Match"}</option>`,
          `<option value="cv">${lang === "tr" ? "Faz 3 CV (Canlı Görü)" : "Phase 3 CV (Live Vision)"}</option>`,
        ];
        const fixOpts = list.map(
          (f) => `<option value="live:${f.provider}:${f.id}">[${f.provider === "apifootball" ? "AF" : "SM"}] ${f.home} ${f.score} ${f.away} (${f.minute}')</option>`
        );
        srcSel.innerHTML = [...baseOpts, ...fixOpts].join("");
        btnLoad.textContent = lang === "tr" ? `Canlı (${list.length})` : `Live (${list.length})`;
      } catch (_) {
        btnLoad.textContent = lang === "tr" ? "Hata" : "Retry";
      }
    };

    srcSel.onchange = (e) => {
      const val = e.target.value;
      const sep = wsBaseUrl.includes("?") ? "&" : "?";
      if (val === "synthetic") {
        startSynthetic();
      } else if (val === "cv") {
        startWs(`${wsBaseUrl}${sep}mode=cv`);
      } else if (val.startsWith("live:")) {
        const [, prov, fid] = val.split(":");
        startWs(`${wsBaseUrl}${sep}mode=live&provider=${encodeURIComponent(prov)}&fixture=${encodeURIComponent(fid)}`);
      }
    };

    btnLoad.onclick = loadFixtures;
    btnCam.onclick = () => {
      camMode = camMode === "2d" ? "2.5d" : "2d";
      renderer.setMode(camMode);
      btnCam.textContent = camMode === "2.5d" ? "2.5D" : "2D";
    };

    if (initialSource === "cv") {
      srcSel.value = "cv";
      const sep = wsBaseUrl.includes("?") ? "&" : "?";
      startWs(`${wsBaseUrl}${sep}mode=cv`);
    } else {
      startSynthetic();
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
