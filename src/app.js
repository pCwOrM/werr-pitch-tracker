import {
  FeedIntegrityFilter,
  MatchStateMachine,
  evaluatePitchTelemetry,
  regimeLabel,
} from "./werr_pitch_kernel.js";
import { PitchRenderer } from "./pitch_renderer.js";
import { MatchSimulator } from "./match_simulator.js";

const canvas = document.getElementById("pitchCanvas");
const renderer = new PitchRenderer(canvas);
const simulator = new MatchSimulator();
const integrityFilter = new FeedIntegrityFilter();
const matchRV = new MatchStateMachine();

let lang = "en";
let sourceMode = "synthetic"; // "synthetic" | "replay" | "ws"
let playing = true;
let speedMult = 1;
let prevMomentum = 0;
let replayFrames = [];
let replayIdx = 0;
let ws = null;
let lastFrameTime = performance.now();
let accumulator = 0;

const ui = {
  scoreDigits: document.getElementById("scoreDigits"),
  matchClock: document.getElementById("matchClock"),
  homePlayersMeta: document.getElementById("homePlayersMeta"),
  awayPlayersMeta: document.getElementById("awayPlayersMeta"),
  valRegime: document.getElementById("valRegime"),
  valDanger: document.getElementById("valDanger"),
  valLatency: document.getElementById("valLatency"),
  valIntegrity: document.getElementById("valIntegrity"),
  lblHomeMom: document.getElementById("lblHomeMom"),
  lblAwayMom: document.getElementById("lblAwayMom"),
  barHome: document.getElementById("barHome"),
  barAway: document.getElementById("barAway"),
  timelineList: document.getElementById("timelineList"),
  connPill: document.getElementById("connPill"),
  scrubber: document.getElementById("timelineScrubber"),
  frameCounter: document.getElementById("frameCounter"),
};

function renderTimeline() {
  const logs = [...matchRV.eventLog].reverse().slice(0, 30);
  ui.timelineList.innerHTML = logs
    .map(
      (ev) => `
      <div class="event-item ${ev.team} ${ev.type}">
        <div>
          <strong>${ev.label}</strong>
          <div style="font-size:0.72rem;color:var(--text-muted)">${ev.team.toUpperCase()}</div>
        </div>
        <span class="event-min">${ev.minute}'</span>
      </div>`
    )
    .join("");
}

function processFrame(rawFrame, isReset = false) {
  const filtered = integrityFilter.filter(
    rawFrame.t_sec,
    rawFrame.ball.x,
    rawFrame.ball.y,
    isReset
  );

  const cleanBall = {
    ...rawFrame.ball,
    x: filtered.x,
    y: filtered.y,
  };

  matchRV.advanceClock(filtered.tSec);
  let lastEventType = null;
  if (Array.isArray(rawFrame.events)) {
    for (const evt of rawFrame.events) {
      matchRV.applyEvent(evt);
      lastEventType = evt.type;
      if (evt.type === "goal") {
        renderer.triggerBanner("GOAL!", "#10b981", 2400);
      } else if (evt.type === "var_rollback") {
        renderer.triggerBanner("VAR GOAL CANCELLED", "#f59e0b", 2600);
      } else if (evt.type === "red_card") {
        renderer.triggerBanner("RED CARD", "#f43f5e", 2200);
      }
    }
    if (rawFrame.events.length > 0) renderTimeline();
  }

  if (!filtered.integrity_ok) {
    renderer.triggerBanner(`SPOOF BLOCKED: ${filtered.reason}`, "#f43f5e", 1800);
  }

  const werr =
    rawFrame.werr ||
    evaluatePitchTelemetry(cleanBall, rawFrame.players || [], prevMomentum, lastEventType);
  prevMomentum = werr.pressure_home - werr.pressure_away;

  const snap = matchRV.snapshot();
  const displayScore = rawFrame.score || snap.score;
  if (rawFrame.home_name) document.getElementById("homeName").textContent = rawFrame.home_name;
  if (rawFrame.away_name) document.getElementById("awayName").textContent = rawFrame.away_name;
  ui.scoreDigits.textContent = `${displayScore.home} - ${displayScore.away}`;
  const mm = String(rawFrame.minute ?? snap.minute).padStart(2, "0");
  const ss = String(rawFrame.second ?? snap.second).padStart(2, "0");
  ui.matchClock.textContent = `${rawFrame.period || snap.period} · ${mm}:${ss}`;
  ui.homePlayersMeta.textContent =
    lang === "tr" ? `${snap.players_on_pitch.home} Oyuncu` : `${snap.players_on_pitch.home} Players`;
  ui.awayPlayersMeta.textContent =
    lang === "tr" ? `${snap.players_on_pitch.away} Oyuncu` : `${snap.players_on_pitch.away} Players`;

  ui.valRegime.textContent = regimeLabel(werr.regime_mod9, lang);
  ui.valRegime.className = `metric-value regime-${werr.regime_mod9}`;
  ui.valDanger.textContent = werr.danger_index.toFixed(2);
  ui.valLatency.textContent = `${werr.latency_ms.toFixed(2)} ms`;
  ui.valIntegrity.textContent = filtered.integrity_ok
    ? `OK · ${integrityFilter.anomaliesFiltered} filtered`
    : `BLOCKED · ${integrityFilter.anomaliesFiltered} filtered`;

  const totalP = Math.max(0.01, werr.pressure_home + werr.pressure_away);
  const homePct = Math.round((werr.pressure_home / totalP) * 100);
  const awayPct = 100 - homePct;
  ui.lblHomeMom.textContent = `${lang === "tr" ? "Ev Baskısı" : "Home Pressure"}: ${homePct}%`;
  ui.lblAwayMom.textContent = `${lang === "tr" ? "Deplasman Baskısı" : "Away Pressure"}: ${awayPct}%`;
  ui.barHome.style.width = `${homePct}%`;
  ui.barAway.style.width = `${awayPct}%`;

  renderer.render({
    ball: cleanBall,
    players: rawFrame.players || [],
    werr,
  });
}

function resetEngine() {
  integrityFilter.reset();
  matchRV.reset();
  renderer.resetOverlays();
  prevMomentum = 0;
  ui.timelineList.innerHTML = "";
}

async function loadSampleReplay() {
  resetEngine();
  const res = await fetch("data/sample_match_replay.json");
  const data = await res.json();
  replayFrames = data.frames || [];
  replayIdx = 0;
  ui.scrubber.max = Math.max(0, replayFrames.length - 1);
  ui.scrubber.value = 0;
  ui.connPill.textContent = "REPLAY 10Hz";
  if (replayFrames.length > 0) processFrame(replayFrames[0], true);
}

function connectWebSocket(url) {
  if (ws) {
    ws.close();
    ws = null;
  }
  resetEngine();
  ui.connPill.textContent = "CONNECTING...";
  ui.connPill.className = "status-pill warn";
  ws = new WebSocket(url);
  ws.onopen = () => {
    ui.connPill.textContent = "LIVE WSS";
    ui.connPill.className = "status-pill";
  };
  ws.onmessage = (msg) => {
    try {
      const frame = JSON.parse(msg.data);
      processFrame(frame, matchRV.eventLog.length === 0);
    } catch (_) {}
  };
  ws.onerror = () => {
    ui.connPill.textContent = "WS ERROR";
    ui.connPill.className = "status-pill warn";
  };
  ws.onclose = () => {
    if (sourceMode === "ws") {
      ui.connPill.textContent = "DISCONNECTED";
      ui.connPill.className = "status-pill warn";
    }
  };
}

function tick(now) {
  const dtSec = Math.min(0.1, (now - lastFrameTime) / 1000.0) * speedMult;
  lastFrameTime = now;

  if (playing) {
    if (sourceMode === "synthetic") {
      accumulator += dtSec;
      while (accumulator >= 0.05) {
        const frame = simulator.step(0.05);
        processFrame(frame, frame.t_sec <= 0.06);
        accumulator -= 0.05;
      }
      ui.frameCounter.textContent = `${Math.floor(simulator.tSec)}s`;
    } else if (sourceMode === "replay" && replayFrames.length > 0) {
      accumulator += dtSec;
      while (accumulator >= 0.1) {
        replayIdx = (replayIdx + 1) % replayFrames.length;
        if (replayIdx === 0) resetEngine();
        processFrame(replayFrames[replayIdx], replayIdx === 0);
        ui.scrubber.value = replayIdx;
        ui.frameCounter.textContent = `${replayIdx + 1} / ${replayFrames.length}`;
        accumulator -= 0.1;
      }
    }
  }
  requestAnimationFrame(tick);
}

// UI Bindings
document.getElementById("btnCam2d").onclick = (e) => {
  renderer.setMode("2d");
  e.target.classList.add("active");
  document.getElementById("btnCam25d").classList.remove("active");
};

document.getElementById("btnCam25d").onclick = (e) => {
  renderer.setMode("2.5d");
  e.target.classList.add("active");
  document.getElementById("btnCam2d").classList.remove("active");
};

document.getElementById("btnRadar").onclick = (e) => {
  const next = !renderer.layers.werrRadar;
  renderer.setLayer("werrRadar", next);
  e.target.classList.toggle("active", next);
};

document.getElementById("btnHeatmap").onclick = (e) => {
  const next = !renderer.layers.heatmap;
  renderer.setLayer("heatmap", next);
  e.target.classList.toggle("active", next);
};

document.getElementById("btnVoronoi").onclick = (e) => {
  const next = !renderer.layers.voronoi;
  renderer.setLayer("voronoi", next);
  e.target.classList.toggle("active", next);
};

document.getElementById("btnTrail").onclick = (e) => {
  const next = !renderer.layers.trail;
  renderer.setLayer("trail", next);
  e.target.classList.toggle("active", next);
};

document.getElementById("btnPlayPause").onclick = (e) => {
  playing = !playing;
  e.target.textContent = playing ? (lang === "tr" ? "Duraklat" : "Pause") : (lang === "tr" ? "Oynat" : "Play");
  e.target.classList.toggle("active", playing);
};

document.getElementById("btnSpeed").onclick = (e) => {
  speedMult = speedMult === 1 ? 2 : speedMult === 2 ? 4 : 1;
  e.target.textContent = `${speedMult}x`;
};

document.getElementById("sourceSelect").onchange = (e) => {
  sourceMode = e.target.value;
  const wsInput = document.getElementById("wsUrlInput");
  const wsMode = document.getElementById("wsModeSelect");
  const wsFixSel = document.getElementById("wsFixtureSelect");
  const wsFixture = document.getElementById("wsFixtureInput");
  const wsLoadBtn = document.getElementById("btnLoadFixtures");
  const wsBtn = document.getElementById("btnWsConnect");
  const showWs = sourceMode === "ws";
  wsInput.style.display = showWs ? "inline-block" : "none";
  wsMode.style.display = showWs ? "inline-block" : "none";
  wsFixSel.style.display = showWs ? "inline-block" : "none";
  wsFixture.style.display = showWs ? "inline-block" : "none";
  wsLoadBtn.style.display = showWs ? "inline-block" : "none";
  wsBtn.style.display = showWs ? "inline-block" : "none";

  if (ws && sourceMode !== "ws") {
    ws.close();
    ws = null;
  }
  if (sourceMode === "synthetic") {
    resetEngine();
    simulator.reset();
    ui.connPill.textContent = "SYNTHETIC 20Hz";
    ui.connPill.className = "status-pill";
  } else if (sourceMode === "replay") {
    loadSampleReplay();
  }
};

document.getElementById("wsFixtureSelect").onchange = (e) => {
  const val = e.target.value;
  if (!val) return;
  const [prov, fid] = val.split(":");
  document.getElementById("wsFixtureInput").value = fid;
  document.getElementById("wsModeSelect").value = `live:${prov}`;
};

document.getElementById("btnLoadFixtures").onclick = async () => {
  const baseUrl = document.getElementById("wsUrlInput").value.trim();
  const httpBase = baseUrl.replace(/^wss:/, "https:").replace(/^ws:/, "http:").replace(/\/ws.*$/, "");
  const sel = document.getElementById("wsFixtureSelect");
  sel.innerHTML = `<option value="">Loading...</option>`;
  try {
    const r = await fetch(`${httpBase}/fixtures?provider=all`);
    const data = await r.json();
    const list = data.fixtures || [];
    if (list.length === 0) {
      sel.innerHTML = `<option value="">No live fixtures</option>`;
      return;
    }
    sel.innerHTML = `<option value="">-- Select Match (${list.length}) --</option>` + list.map(
      (f) => `<option value="${f.provider}:${f.id}">[${f.provider === "apifootball" ? "AF" : "SM"}] ${f.home} ${f.score} ${f.away} (${f.minute}')</option>`
    ).join("");
  } catch (_) {
    sel.innerHTML = `<option value="">Fetch failed</option>`;
  }
};

document.getElementById("btnWsConnect").onclick = () => {
  const baseUrl = document.getElementById("wsUrlInput").value.trim();
  const modeVal = document.getElementById("wsModeSelect").value;
  const fixtureId = document.getElementById("wsFixtureInput").value.trim();
  const sep = baseUrl.includes("?") ? "&" : "?";
  let fullUrl = baseUrl;
  if (modeVal.startsWith("live:")) {
    const provider = modeVal.split(":")[1];
    fullUrl = `${baseUrl}${sep}mode=live&provider=${encodeURIComponent(provider)}&fixture=${encodeURIComponent(fixtureId || "0")}`;
  } else {
    fullUrl = `${baseUrl}${sep}mode=${encodeURIComponent(modeVal)}`;
  }
  connectWebSocket(fullUrl);
};

document.getElementById("btnVarRollback").onclick = () => {
  if (sourceMode === "synthetic") simulator.triggerVarCheck();
  else {
    matchRV.applyEvent({ type: "var_rollback", team: "neutral", t_sec: matchRV.clockSec + 0.01, label: "Manual VAR Rollback" });
    renderTimeline();
  }
};

document.getElementById("btnSpoofSpike").onclick = () => {
  if (sourceMode === "synthetic") simulator.triggerSpoofSpike();
  else {
    const res = integrityFilter.filter(matchRV.clockSec + 0.05, 99.5, 99.5, false);
    if (!res.integrity_ok) renderer.triggerBanner(`SPOOF BLOCKED: ${res.reason}`, "#f43f5e", 1800);
  }
};

document.getElementById("timelineScrubber").oninput = (e) => {
  if (sourceMode === "replay" && replayFrames.length > 0) {
    const idx = Number(e.target.value);
    replayIdx = idx;
    processFrame(replayFrames[idx], true);
    ui.frameCounter.textContent = `${idx + 1} / ${replayFrames.length}`;
  }
};

document.getElementById("fileUpload").onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const text = await file.text();
  const parsed = JSON.parse(text);
  replayFrames = Array.isArray(parsed) ? parsed : parsed.frames || [];
  if (replayFrames.length > 0) {
    sourceMode = "replay";
    document.getElementById("sourceSelect").value = "replay";
    resetEngine();
    replayIdx = 0;
    ui.scrubber.max = replayFrames.length - 1;
    ui.connPill.textContent = `FILE (${replayFrames.length}f)`;
    processFrame(replayFrames[0], true);
  }
};

document.getElementById("btnLang").onclick = () => {
  lang = lang === "en" ? "tr" : "en";
  document.getElementById("titleText").textContent =
    lang === "tr" ? "Canlı Maç ve Prosedürel Sınır Telemetrisi" : "Live Match & Procedural Boundary Telemetry";
  document.getElementById("lblRegime").textContent =
    lang === "tr" ? "Z/9Z Rejimi (I_3)" : "Z/9Z Regime (I_3)";
  document.getElementById("lblDanger").textContent =
    lang === "tr" ? "Sınır Tehlike İndeksi" : "Boundary Danger Index";
  document.getElementById("lblLatency").textContent =
    lang === "tr" ? "WERR Çekirdek Gecikmesi" : "WERR Kernel Latency";
  document.getElementById("lblIntegrity").textContent =
    lang === "tr" ? "Akış Bütünlüğü (Paper 16)" : "Feed Integrity (Paper 16)";
  document.getElementById("lblTimelineTitle").textContent =
    lang === "tr" ? "Maç Olay Zaman Çizelgesi" : "Match Event Timeline";
};

requestAnimationFrame(tick);
