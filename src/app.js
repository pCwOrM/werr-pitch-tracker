import {
  FeedIntegrityFilter,
  MatchStateMachine,
  WerrStreamBridge,
  evaluatePitchTelemetry,
  regimeLabel,
  synthesizeTacticalPlayers,
} from "./werr_pitch_kernel.js?v=20261206a";
import { PitchRenderer } from "./pitch_renderer.js?v=20261206a";
import { MatchSimulator } from "./match_simulator.js?v=20261206a";
import {
  API_ORIGIN,
  WS_ORIGIN,
  getProUser,
  initProAuth,
  isProActive,
  onAuthChange,
  openAuthModal,
} from "./auth_client.js?v=20261206a";

const canvas = document.getElementById("pitchCanvas");
const renderer = new PitchRenderer(canvas);
const simulator = new MatchSimulator();
const integrityFilter = new FeedIntegrityFilter();
const matchRV = new MatchStateMachine();
const streamBridge = new WerrStreamBridge();

let lang = "en";
let sourceMode = "synthetic"; // "synthetic" | "replay" | "ws"
let playing = true;
let speedMult = 1;
let prevMomentum = 0;
let replayFrames = [];
let replayIdx = 0;
let ws = null;
let wsFrameCount = 0;
let fixturesLoaded = false;
let lastFrameTime = performance.now();
let accumulator = 0;
let lastRenderedFrame = null;

const ui = {
  scoreDigits: document.getElementById("scoreDigits"),
  matchClock: document.getElementById("matchClock"),
  homeName: document.getElementById("homeName"),
  awayName: document.getElementById("awayName"),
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
  const snap = matchRV.snapshot();

  const players =
    Array.isArray(rawFrame.players) && rawFrame.players.length > 0
      ? rawFrame.players
      : synthesizeTacticalPlayers(
          cleanBall,
          filtered.tSec,
          snap.players_on_pitch.home,
          snap.players_on_pitch.away
        );

  let lastEventType = null;
  if (Array.isArray(rawFrame.events) && rawFrame.events.length > 0) {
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
    renderTimeline();
  }

  if (!filtered.integrity_ok) {
    renderer.triggerBanner(`SPOOF BLOCKED: ${filtered.reason}`, "#f43f5e", 1800);
  }

  const werr =
    rawFrame.werr ||
    evaluatePitchTelemetry(cleanBall, players, prevMomentum, lastEventType);
  prevMomentum = werr.pressure_home - werr.pressure_away;

  const updatedSnap = matchRV.snapshot();
  const displayScore = rawFrame.score || updatedSnap.score;
  if (rawFrame.home_name) ui.homeName.textContent = rawFrame.home_name;
  if (rawFrame.away_name) ui.awayName.textContent = rawFrame.away_name;
  ui.scoreDigits.textContent = `${displayScore.home} - ${displayScore.away}`;
  const mm = String(rawFrame.minute ?? updatedSnap.minute).padStart(2, "0");
  const ss = String(rawFrame.second ?? updatedSnap.second).padStart(2, "0");
  ui.matchClock.textContent = `${rawFrame.period || updatedSnap.period} · ${mm}:${ss}`;
  ui.homePlayersMeta.textContent =
    lang === "tr" ? `${updatedSnap.players_on_pitch.home} Oyuncu` : `${updatedSnap.players_on_pitch.home} Players`;
  ui.awayPlayersMeta.textContent =
    lang === "tr" ? `${updatedSnap.players_on_pitch.away} Oyuncu` : `${updatedSnap.players_on_pitch.away} Players`;

  if (rawFrame.source_mode) {
    ui.connPill.textContent = rawFrame.source_mode.toUpperCase();
    ui.connPill.className = rawFrame.source_mode.includes("fallback") ? "status-pill warn" : "status-pill";
  }

  ui.valRegime.textContent = regimeLabel(werr.regime_mod9, lang);
  ui.valRegime.className = `metric-value regime-${werr.regime_mod9}`;
  ui.valDanger.textContent = werr.danger_index.toFixed(2);
  ui.valLatency.textContent =
    sourceMode === "ws"
      ? `${werr.latency_ms.toFixed(2)} ms · ${streamBridge.isEnabled() ? "60fps" : "RAW"}`
      : `${werr.latency_ms.toFixed(2)} ms`;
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

  lastRenderedFrame = { ball: cleanBall, players, werr };
  if (sourceMode === "ws") {
    streamBridge.pushAnchor(lastRenderedFrame, performance.now());
  } else {
    renderer.render(lastRenderedFrame);
  }
}

function resetEngine(keepDefaultNames = false) {
  integrityFilter.reset();
  matchRV.reset();
  streamBridge.reset();
  renderer.resetOverlays();
  prevMomentum = 0;
  wsFrameCount = 0;
  ui.timelineList.innerHTML = "";
  if (keepDefaultNames) {
    ui.homeName.textContent = "WERR FC";
    ui.awayName.textContent = "ATLETI LAB";
  }
}

async function loadSampleReplay() {
  resetEngine(true);
  const res = await fetch("data/sample_match_replay.json");
  const data = await res.json();
  replayFrames = data.frames || [];
  replayIdx = 0;
  ui.scrubber.max = Math.max(0, replayFrames.length - 1);
  ui.scrubber.value = 0;
  ui.connPill.textContent = "REPLAY 10Hz";
  ui.connPill.className = "status-pill";
  if (replayFrames.length > 0) processFrame(replayFrames[0], true);
}

function buildWsUrl() {
  const modeVal = document.getElementById("wsModeSelect").value;
  const fixtureId = document.getElementById("wsFixtureInput").value.trim();
  if (modeVal.startsWith("live:")) {
    const provider = modeVal.split(":")[1];
    return `${WS_ORIGIN}?mode=live&provider=${encodeURIComponent(provider)}&fixture=${encodeURIComponent(fixtureId || "0")}`;
  }
  return `${WS_ORIGIN}?mode=${encodeURIComponent(modeVal)}`;
}

function connectWebSocket(url) {
  if (ws) {
    ws.onclose = null;
    ws.close();
    ws = null;
  }
  resetEngine(false);
  ui.connPill.textContent = "CONNECTING...";
  ui.connPill.className = "status-pill warn";
  ui.frameCounter.textContent = "LIVE · 0f";

  ws = new WebSocket(url);
  ws.onopen = () => {
    ui.connPill.textContent = "LIVE WSS";
    ui.connPill.className = "status-pill";
    matchRV.eventLog.push({
      id: "ws_open",
      type: "kickoff",
      team: "neutral",
      t_sec: 0,
      minute: 0,
      label: lang === "tr" ? "Canlı WebSocket Bağlandı" : "Live WebSocket Connected",
    });
    renderTimeline();
  };
  ws.onmessage = (msg) => {
    if (!playing) return;
    try {
      const frame = JSON.parse(msg.data);
      wsFrameCount++;
      ui.frameCounter.textContent = `LIVE · ${wsFrameCount}f`;
      processFrame(frame, wsFrameCount === 1 || Boolean(frame.is_reset));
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

function renderFixtureBoard(list, activeKey = "") {
  const board = document.getElementById("fixtureBoardList");
  if (!board) return;
  if (!list || list.length === 0) {
    board.innerHTML = `<div style="font-size:0.78rem;color:var(--text-muted);">${lang === "tr" ? "Şu an canlı maç bulunamadı." : "No live fixtures right now."}</div>`;
    return;
  }
  board.innerHTML = list
    .map((f) => {
      const key = `${f.provider}:${f.id}`;
      const tag = f.provider === "apifootball" ? "AF" : "SM";
      const badge = f.is_live
        ? `<span class="live-badge"><span class="live-dot"></span>LIVE ${f.minute}'</span>`
        : `<span>${f.status}</span>`;
      return `
      <div class="fixture-card ${activeKey === key ? "active" : ""}" data-key="${key}">
        <div class="fixture-top">
          ${badge}
          <span>[${tag}] ${f.league}</span>
        </div>
        <div class="fixture-teams">
          <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${f.home} vs ${f.away}</span>
          <span class="fixture-score">${f.score}</span>
        </div>
      </div>`;
    })
    .join("");

  board.querySelectorAll(".fixture-card").forEach((el) => {
    el.onclick = () => {
      const val = el.getAttribute("data-key");
      const [prov, fid] = val.split(":");
      board.querySelectorAll(".fixture-card").forEach((c) => c.classList.remove("active"));
      el.classList.add("active");

      sourceMode = "ws";
      document.getElementById("sourceSelect").value = "ws";
      document.getElementById("wsModeSelect").value = `live:${prov}`;
      syncWsToolbarVisibility();
      document.getElementById("wsFixtureInput").value = fid;
      const fixSel = document.getElementById("wsFixtureSelect");
      if ([...fixSel.options].some((o) => o.value === val)) fixSel.value = val;
      connectWebSocket(buildWsUrl());
    };
  });
}

async function fetchLiveFixtures() {
  const sel = document.getElementById("wsFixtureSelect");
  sel.innerHTML = `<option value="">${lang === "tr" ? "Yükleniyor..." : "Loading..."}</option>`;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 12000);
  try {
    const r = await fetch(`${API_ORIGIN}/fixtures?provider=all`, { signal: ctrl.signal });
    clearTimeout(timer);
    const data = await r.json();
    const list = data.fixtures || [];
    fixturesLoaded = true;
    renderFixtureBoard(list);
    if (list.length === 0) {
      sel.innerHTML = `<option value="">${lang === "tr" ? "Canlı maç yok" : "No live fixtures"}</option>`;
      return;
    }
    sel.innerHTML =
      `<option value="">-- ${lang === "tr" ? "Maç Seçin" : "Select Match"} (${list.length}) --</option>` +
      list
        .map(
          (f) =>
            `<option value="${f.provider}:${f.id}">[${f.provider === "apifootball" ? "AF" : "SM"}] ${f.is_live ? "LIVE" : f.status} ${f.home} ${f.score} ${f.away} (${f.minute}')</option>`
        )
        .join("");
  } catch (_) {
    clearTimeout(timer);
    sel.innerHTML = `<option value="">${lang === "tr" ? "Yüklenemedi" : "Fetch failed"}</option>`;
    const board = document.getElementById("fixtureBoardList");
    if (board) board.innerHTML = `<div style="font-size:0.78rem;color:var(--text-muted);">${lang === "tr" ? "Fikstür yüklenemedi" : "Could not load fixtures"}</div>`;
  }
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
      ui.scrubber.max = 100;
      ui.scrubber.value = Math.floor(simulator.tSec) % 100;
      ui.frameCounter.textContent = `${Math.floor(simulator.tSec)}s`;
    } else if (sourceMode === "replay" && replayFrames.length > 0) {
      accumulator += dtSec;
      while (accumulator >= 0.1) {
        replayIdx = (replayIdx + 1) % replayFrames.length;
        if (replayIdx === 0) resetEngine(true);
        processFrame(replayFrames[replayIdx], replayIdx === 0);
        ui.scrubber.value = replayIdx;
        ui.frameCounter.textContent = `${replayIdx + 1} / ${replayFrames.length}`;
        accumulator -= 0.1;
      }
    } else if (sourceMode === "ws" && streamBridge.hasData()) {
      const smooth = streamBridge.sample(now);
      if (smooth) {
        lastRenderedFrame = smooth;
        renderer.render(smooth);
      }
    }
  }
  requestAnimationFrame(tick);
}

// Camera & Layer Bindings
document.getElementById("btnCam2d").onclick = (e) => {
  renderer.setMode("2d");
  e.target.classList.add("active");
  document.getElementById("btnCam25d").classList.remove("active");
  if (lastRenderedFrame) renderer.render(lastRenderedFrame);
};

document.getElementById("btnCam25d").onclick = (e) => {
  renderer.setMode("2.5d");
  e.target.classList.add("active");
  document.getElementById("btnCam2d").classList.remove("active");
  if (lastRenderedFrame) renderer.render(lastRenderedFrame);
};

document.getElementById("btnRadar").onclick = (e) => {
  const next = !renderer.layers.werrRadar;
  renderer.setLayer("werrRadar", next);
  e.target.classList.toggle("active", next);
  if (lastRenderedFrame) renderer.render(lastRenderedFrame);
};

document.getElementById("btnHeatmap").onclick = (e) => {
  const next = !renderer.layers.heatmap;
  renderer.setLayer("heatmap", next);
  e.target.classList.toggle("active", next);
  if (lastRenderedFrame) renderer.render(lastRenderedFrame);
};

document.getElementById("btnVoronoi").onclick = (e) => {
  const next = !renderer.layers.voronoi;
  renderer.setLayer("voronoi", next);
  e.target.classList.toggle("active", next);
  if (lastRenderedFrame) renderer.render(lastRenderedFrame);
};

document.getElementById("btnTrail").onclick = (e) => {
  const next = !renderer.layers.trail;
  renderer.setLayer("trail", next);
  e.target.classList.toggle("active", next);
  if (lastRenderedFrame) renderer.render(lastRenderedFrame);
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

function syncWsToolbarVisibility() {
  const showWs = sourceMode === "ws";
  const wsModeVal = document.getElementById("wsModeSelect").value;
  const showLive = showWs && wsModeVal.startsWith("live:");
  document.getElementById("wsModeSelect").style.display = showWs ? "inline-block" : "none";
  document.getElementById("wsFixtureSelect").style.display = showLive ? "inline-block" : "none";
  document.getElementById("wsFixtureInput").style.display = showLive ? "inline-block" : "none";
  document.getElementById("btnLoadFixtures").style.display = showLive ? "inline-block" : "none";
  document.getElementById("btnWsConnect").style.display = showWs ? "inline-block" : "none";
}

document.getElementById("sourceSelect").onchange = (e) => {
  sourceMode = e.target.value;
  const showWs = sourceMode === "ws";
  syncWsToolbarVisibility();

  if (ws && !showWs) {
    ws.onclose = null;
    ws.close();
    ws = null;
  }
  if (sourceMode === "synthetic") {
    resetEngine(true);
    simulator.reset();
    ui.connPill.textContent = "SYNTHETIC 20Hz";
    ui.connPill.className = "status-pill";
  } else if (sourceMode === "replay") {
    loadSampleReplay();
  } else if (sourceMode === "ws") {
    if (!fixturesLoaded) fetchLiveFixtures();
    connectWebSocket(buildWsUrl());
  }
};

document.getElementById("wsModeSelect").onchange = () => {
  syncWsToolbarVisibility();
  if (sourceMode === "ws") connectWebSocket(buildWsUrl());
};

document.getElementById("wsFixtureSelect").onchange = (e) => {
  const val = e.target.value;
  if (!val) return;
  const [prov, fid] = val.split(":");
  document.getElementById("wsFixtureInput").value = fid;
  document.getElementById("wsModeSelect").value = `live:${prov}`;
  if (sourceMode === "ws") connectWebSocket(buildWsUrl());
};

document.getElementById("btnLoadFixtures").onclick = fetchLiveFixtures;

document.getElementById("btnWsConnect").onclick = () => {
  connectWebSocket(buildWsUrl());
};

document.getElementById("btnVarRollback").onclick = () => {
  if (sourceMode === "synthetic") {
    simulator.triggerVarCheck();
  } else {
    const tNow = matchRV.clockSec + 0.05;
    if (matchRV.homeScore === 0 && matchRV.awayScore === 0) {
      matchRV.applyEvent({ type: "goal", team: "home", t_sec: tNow, label: "Demo Goal (Pending VAR)" });
    }
    matchRV.applyEvent({ type: "var_rollback", team: "neutral", t_sec: tNow + 0.05, label: "VAR Goal Cancelled (Rollback)" });
    const snap = matchRV.snapshot();
    ui.scoreDigits.textContent = `${snap.score.home} - ${snap.score.away}`;
    renderer.triggerBanner("VAR GOAL CANCELLED", "#f59e0b", 2600);
    renderTimeline();
    if (lastRenderedFrame) renderer.render(lastRenderedFrame);
  }
};

document.getElementById("btnSpoofSpike").onclick = () => {
  if (sourceMode === "synthetic") {
    simulator.triggerSpoofSpike();
  } else {
    const res = integrityFilter.filter(
      (integrityFilter.lastT ?? matchRV.clockSec) + 0.05,
      integrityFilter.lastX > 50 ? 2.0 : 98.0,
      98.0,
      false
    );
    ui.valIntegrity.textContent = `BLOCKED · ${integrityFilter.anomaliesFiltered} filtered`;
    if (!res.integrity_ok) {
      renderer.triggerBanner(`SPOOF BLOCKED: ${res.reason}`, "#f43f5e", 2200);
      if (lastRenderedFrame) renderer.render(lastRenderedFrame);
    }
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
    if (ws) {
      ws.onclose = null;
      ws.close();
      ws = null;
    }
    sourceMode = "replay";
    document.getElementById("sourceSelect").value = "replay";
    resetEngine(true);
    replayIdx = 0;
    ui.scrubber.max = replayFrames.length - 1;
    ui.connPill.textContent = `FILE (${replayFrames.length}f)`;
    processFrame(replayFrames[0], true);
  }
};

document.getElementById("btnLang").onclick = () => {
  lang = lang === "en" ? "tr" : "en";
  const tr = lang === "tr";
  document.getElementById("titleText").textContent = tr
    ? "Canlı Maç ve Prosedürel Sınır Telemetrisi"
    : "Live Match & Procedural Boundary Telemetry";
  document.getElementById("subtitleText").textContent = tr
    ? "Sabit-Depolamalı O(1) Çekirdek · Z/9Z Modüler Rezonans Şasisi · MatchRV Doğrulamalı"
    : "Constant-Storage O(1) Kernel · Z/9Z Modular Residue Chassis · MatchRV Verified";
  document.getElementById("btnCam2d").textContent = tr ? "2B Taktik" : "2D Tactical";
  document.getElementById("btnCam25d").textContent = tr ? "2.5B İzometrik" : "2.5D Isometric";
  document.getElementById("btnRadar").textContent = tr ? "Z/9Z Radarı" : "Z/9Z Radar";
  document.getElementById("btnHeatmap").textContent = tr ? "Isı Haritası" : "Heatmap";
  document.getElementById("btnTrail").textContent = tr ? "Top İzi" : "Ball Trail";
  syncBridgeButton();
  document.getElementById("btnPlayPause").textContent = playing ? (tr ? "Duraklat" : "Pause") : (tr ? "Oynat" : "Play");
  document.getElementById("btnLoadFixtures").textContent = tr ? "Canlı Maçlar" : "Load Live Matches";
  document.getElementById("btnWsConnect").textContent = tr ? "Bağlan" : "Connect";
  document.getElementById("uploadLabel").textContent = tr ? "JSON Yükle" : "Load JSON";
  document.getElementById("btnVarRollback").textContent = tr ? "VAR İptali Tetikle" : "Trigger VAR Rollback";
  document.getElementById("btnSpoofSpike").textContent = tr ? "Spoof Saldırısı Dene" : "Simulate Spoof Spike";
  document.getElementById("lblRegime").textContent = tr ? "Z/9Z Rejimi (I_3)" : "Z/9Z Regime (I_3)";
  document.getElementById("lblDanger").textContent = tr ? "Sınır Tehlike İndeksi" : "Boundary Danger Index";
  document.getElementById("lblLatency").textContent = tr ? "WERR Çekirdek Gecikmesi" : "WERR Kernel Latency";
  document.getElementById("lblIntegrity").textContent = tr ? "Akış Bütünlüğü (Paper 16)" : "Feed Integrity (Paper 16)";
  document.getElementById("lblFixturesTitle").textContent = tr ? "Canlı & Günün Fikstürü" : "Live & Today's Fixtures";
  document.getElementById("btnRefreshBoard").textContent = tr ? "Yenile" : "Refresh";
  document.getElementById("lblTimelineTitle").textContent = tr ? "Maç Olay Zaman Çizelgesi" : "Match Event Timeline";
  document.getElementById("lblArchTitle").textContent = tr ? "Sistem Mimarisi" : "System Architecture";
};

function syncBridgeButton() {
  const btn = document.getElementById("btnBridge");
  const authBtn = document.getElementById("btnAuth");
  const pro = isProActive();
  if (authBtn) {
    const u = getProUser();
    authBtn.textContent = pro
      ? `PRO: ${u?.name?.split(" ")[0] || "Active"}`
      : lang === "tr"
      ? "Pro Giriş / Başvur"
      : "Pro Login / Apply";
    authBtn.classList.toggle("active", pro);
  }
  if (!btn) return;
  if (!pro) {
    btn.classList.remove("active");
    btn.textContent = lang === "tr" ? "OED Köprü: PRO" : "OED Bridge: PRO";
    return;
  }
  const on = streamBridge.isEnabled();
  btn.classList.toggle("active", on);
  btn.textContent =
    lang === "tr"
      ? `OED Köprü: ${on ? "AÇIK" : "KAPALI"}`
      : `OED Bridge: ${on ? "ON" : "OFF"}`;
}

const initBridgeParam = new URLSearchParams(window.location.search).get("bridge");
streamBridge.setEnabled(false);
syncBridgeButton();

onAuthChange((user) => {
  if (user) {
    streamBridge.setEnabled(initBridgeParam !== "off");
  } else {
    streamBridge.setEnabled(false);
  }
  syncBridgeButton();
});

document.getElementById("btnAuth").onclick = () => openAuthModal("login", () => lang);
document.getElementById("btnBridge").onclick = () => {
  if (!isProActive()) {
    openAuthModal("login", () => lang);
    return;
  }
  streamBridge.setEnabled(!streamBridge.isEnabled());
  syncBridgeButton();
};

initProAuth();
document.getElementById("btnRefreshBoard").onclick = fetchLiveFixtures;
fetchLiveFixtures();
requestAnimationFrame(tick);
