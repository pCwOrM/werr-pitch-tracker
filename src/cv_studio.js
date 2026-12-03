import { WerrStreamBridge, evaluatePitchTelemetry } from "./werr_pitch_kernel.js?v=20261203k";
import { PitchRenderer } from "./pitch_renderer.js?v=20261203k";
import {
  API_ORIGIN,
  WS_CONTROL_URL,
  WS_ORIGIN,
  getProToken,
  getProUser,
  initProAuth,
  isProActive,
  onAuthChange,
  openAuthModal,
} from "./auth_client.js?v=20261203k";

const DEFAULT_CORNERS = [
  [110, 68],
  [530, 68],
  [610, 332],
  [30, 332],
];

const canvas = document.getElementById("pitchCanvas");
const renderer = new PitchRenderer(canvas);
const streamBridge = new WerrStreamBridge({ mode: "off" });

let lang = "en";
let prevMomentum = 0;
let controlWs = null;
let controlAuthed = false;
let streamWs = null;
let formHydrated = false;
let formDirty = false;
let userVideos = [];

const el = {
  homeName: document.getElementById("homeName"),
  awayName: document.getElementById("awayName"),
  homePlayersMeta: document.getElementById("homePlayersMeta"),
  awayPlayersMeta: document.getElementById("awayPlayersMeta"),
  scoreDigits: document.getElementById("scoreDigits"),
  matchClock: document.getElementById("matchClock"),
  valDetector: document.getElementById("valDetector"),
  valProcMs: document.getElementById("valProcMs"),
  valSavings: document.getElementById("valSavings"),
  valRegimePlayers: document.getElementById("valRegimePlayers"),
  pillWorker: document.getElementById("pillWorker"),
  pillYolo: document.getElementById("pillYolo"),
  activeSourceMeta: document.getElementById("activeSourceMeta"),
  cvAuthSummary: document.getElementById("cvAuthSummary"),
  btnAuth: document.getElementById("btnAuth"),
  btnOpenProModal: document.getElementById("btnOpenProModal"),
  cfgSourceType: document.getElementById("cfgSourceType"),
  cfgVideoName: document.getElementById("cfgVideoName"),
  cfgUserVideoName: document.getElementById("cfgUserVideoName"),
  cfgStreamUrl: document.getElementById("cfgStreamUrl"),
  cfgLoop: document.getElementById("cfgLoop"),
  cfgHomeName: document.getElementById("cfgHomeName"),
  cfgAwayName: document.getElementById("cfgAwayName"),
  cfgDetector: document.getElementById("cfgDetector"),
  cfgKeyframe: document.getElementById("cfgKeyframe"),
  valKeyframe: document.getElementById("valKeyframe"),
  homographyPoly: document.getElementById("homographyPoly"),
  btnResetCorners: document.getElementById("btnResetCorners"),
  btnApplyConfig: document.getElementById("btnApplyConfig"),
  btnRestartStream: document.getElementById("btnRestartStream"),
  videoFileInput: document.getElementById("videoFileInput"),
  btnUploadVideo: document.getElementById("btnUploadVideo"),
  userVideoList: document.getElementById("userVideoList"),
  lblQuota: document.getElementById("lblQuota"),
  studioBanner: document.getElementById("studioBanner"),
};

const cornerInputs = [0, 1, 2, 3].map((i) => ({
  x: document.getElementById(`c${i}x`),
  y: document.getElementById(`c${i}y`),
}));

const I18N = {
  en: {
    title: "Phase 3 Vision Engine & Stream Studio",
    sub: "OpenVINO YOLOv8n · WERR Keyframe Scheduler · Zero-Trust Control Relay",
    studioTitle: "Phase 3 CV Control",
    authTitle: "Pro Membership Access",
    srcSec: "Part A — Video Source & Stream",
    engSec: "Part B — Vision Engine & WERR Scheduler",
    loop: "Loop Video Continuously",
    kf: "WERR Keyframe Interval",
    homog: "Homography 4-Corner (640x360)",
    apply: "Apply & Hot-Swap Live",
    restart: "Restart",
    tracker: "Live Tracker",
    lblDetector: "Detector Engine",
    lblProcMs: "Inference Latency",
    lblSavings: "WERR CPU Savings",
    lblRegimePlayers: "Tracked / Z/9Z",
    resetCorners: "Reset Default",
    myLib: "My Video Library (HDD)",
    upload: "Upload",
    bannerGuest: "Sign in with a Pro API key to unlock CV controls and your 5-video library.",
  },
  tr: {
    title: "Faz 3 Görüntü İşleme & Yayın Stüdyosu",
    sub: "OpenVINO YOLOv8n · WERR Keyframe Zamanlayıcı · Sıfır-Güven Kontrol Rölesi",
    studioTitle: "Faz 3 CV Kontrol Paneli",
    authTitle: "Pro Üyelik Erişimi",
    srcSec: "Bölüm A — Video Kaynağı & Akış",
    engSec: "Bölüm B — Görüntü Motoru & WERR Zamanlayıcı",
    loop: "Videoyu Sürekli Döngüye Al",
    kf: "WERR Keyframe Aralığı",
    homog: "Homografi 4-Köşe Kalibrasyonu (640x360)",
    apply: "Uygula & Canlı Geçiş Yap",
    restart: "Yeniden Başlat",
    tracker: "Canlı Takip",
    lblDetector: "Algılayıcı Motor",
    lblProcMs: "Çıkarım Gecikmesi",
    lblSavings: "WERR CPU Tasarrufu",
    lblRegimePlayers: "Takip / Z/9Z",
    resetCorners: "Varsayılana Dön",
    myLib: "Kişisel Video Kütüphanem (HDD)",
    upload: "Yükle",
    bannerGuest: "CV kontrollerini ve 5 videoluk kütüphanenizi açmak için Pro API anahtarı ile giriş yapın.",
  },
};

function setBanner(msg, kind = "") {
  el.studioBanner.textContent = msg;
  el.studioBanner.className = "studio-banner" + (kind ? ` ${kind}` : "");
}

function updateSourceFieldsVisibility() {
  const mode = el.cfgSourceType.value;
  el.cfgVideoName.style.display = mode === "local_file" ? "block" : "none";
  el.cfgUserVideoName.style.display = mode === "user_video" ? "block" : "none";
  el.cfgStreamUrl.style.display = mode === "rtsp" ? "block" : "none";
}

function readCorners() {
  return cornerInputs.map((pair, idx) => {
    const x = Math.max(0, Math.min(640, Number(pair.x.value) || DEFAULT_CORNERS[idx][0]));
    const y = Math.max(0, Math.min(360, Number(pair.y.value) || DEFAULT_CORNERS[idx][1]));
    return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
  });
}

function writeCorners(corners) {
  const list = Array.isArray(corners) && corners.length === 4 ? corners : DEFAULT_CORNERS;
  list.forEach((pt, idx) => {
    cornerInputs[idx].x.value = pt[0];
    cornerInputs[idx].y.value = pt[1];
  });
  updateHomographySvg();
}

function updateHomographySvg() {
  const pts = readCorners().map((pt) => `${pt[0]},${pt[1]}`).join(" ");
  el.homographyPoly.setAttribute("points", pts);
}

function syncBridgeButton() {
  const btn = document.getElementById("btnBridge");
  if (!btn) return;
  const pro = isProActive();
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

function syncAuthUi() {
  const pro = isProActive();
  const u = getProUser();
  el.btnAuth.textContent = pro
    ? `PRO: ${u?.name?.split(" ")[0] || "Active"}`
    : lang === "tr"
    ? "Pro Giriş / Başvur"
    : "Pro Login / Apply";
  el.btnAuth.classList.toggle("active", pro);
  el.cvAuthSummary.textContent = pro
    ? `${u?.name} (${u?.key_prefix || "wpt_***"})`
    : lang === "tr"
    ? "Misafir Modu (Yalnızca Sample Broadcast)"
    : "Guest Mode (Sample Broadcast Only)";
  el.btnOpenProModal.textContent = pro
    ? lang === "tr"
      ? "Hesap"
      : "Account"
    : lang === "tr"
    ? "Pro Giriş / Başvur"
    : "Pro Login / Apply";
  syncBridgeButton();
}

function renderUserVideoLibrary(list) {
  userVideos = Array.isArray(list) ? list : [];
  el.lblQuota.textContent = `${userVideos.length} / 5 · max 50 MB`;

  if (userVideos.length > 0) {
    const cur = el.cfgUserVideoName.value;
    el.cfgUserVideoName.innerHTML = userVideos
      .map((v) => `<option value="${v.filename}">${v.filename}</option>`)
      .join("");
    if (cur && userVideos.some((v) => v.filename === cur)) {
      el.cfgUserVideoName.value = cur;
    }
  } else {
    el.cfgUserVideoName.innerHTML = `<option value="">-- ${lang === "tr" ? "Önce video yükleyin" : "Upload a video below"} --</option>`;
  }

  if (!isProActive()) {
    el.userVideoList.innerHTML = `<div style="font-size:0.76rem;color:var(--text-muted);">${I18N[lang].bannerGuest}</div>`;
    return;
  }

  if (userVideos.length === 0) {
    el.userVideoList.innerHTML = `<div style="font-size:0.76rem;color:var(--text-muted);">${
      lang === "tr" ? "Henüz kişisel video yüklemediniz (en fazla 5 × 50 MB)." : "No personal videos yet (max 5 × 50 MB)."
    }</div>`;
    return;
  }

  el.userVideoList.innerHTML = userVideos
    .map((v) => {
      const mb = (Number(v.size_bytes || 0) / (1024 * 1024)).toFixed(1);
      return `
      <div class="video-lib-item">
        <span class="video-lib-name" title="${v.filename}">${v.filename} (${mb} MB)</span>
        <button class="btn active" data-play="${v.filename}" style="padding:3px 8px;font-size:0.72rem;min-height:26px;">Play</button>
        <button class="btn btn-danger" data-del="${v.filename}" style="padding:3px 8px;font-size:0.72rem;min-height:26px;">Del</button>
      </div>`;
    })
    .join("");

  el.userVideoList.querySelectorAll("[data-play]").forEach((btn) => {
    btn.onclick = () => {
      const fname = btn.getAttribute("data-play");
      el.cfgSourceType.value = "user_video";
      updateSourceFieldsVisibility();
      el.cfgUserVideoName.value = fname;
      formDirty = true;
      el.btnApplyConfig.click();
    };
  });

  el.userVideoList.querySelectorAll("[data-del]").forEach((btn) => {
    btn.onclick = async () => {
      const fname = btn.getAttribute("data-del");
      try {
        const resp = await fetch(`${API_ORIGIN}/v1/videos/${encodeURIComponent(fname)}`, {
          method: "DELETE",
          headers: { Authorization: `Bearer ${getProToken()}` },
        });
        const data = await resp.json();
        if (resp.ok && data.ok) {
          renderUserVideoLibrary(data.mine || []);
          setBanner(`Deleted ${fname}`, "ok");
        } else {
          setBanner(data.detail || "Delete failed", "err");
        }
      } catch {
        setBanner("Delete request failed", "err");
      }
    };
  });
}

async function fetchUserVideos() {
  if (!isProActive()) {
    renderUserVideoLibrary([]);
    return;
  }
  try {
    const resp = await fetch(`${API_ORIGIN}/v1/videos`, {
      headers: { Authorization: `Bearer ${getProToken()}` },
    });
    if (resp.ok) {
      const data = await resp.json();
      renderUserVideoLibrary(data.mine || []);
    }
  } catch {}
}

function applyStatusSnapshot(st) {
  if (!st || typeof st !== "object") return;
  el.pillWorker.textContent = st.connected ? "CV WORKER ONLINE" : "CV WORKER STANDBY";
  el.pillWorker.className = "badge-pill" + (st.connected ? " online" : "");
  el.pillYolo.textContent = st.yolo_ready ? "YOLO: READY" : "YOLO: OFF";
  el.pillYolo.className = "badge-pill" + (st.yolo_ready ? " yolo" : "");

  el.valDetector.textContent = st.active_detector || "opencv_fast";
  el.valProcMs.textContent = `${Number(st.proc_ms || 0).toFixed(2)} ms · ${streamBridge.isEnabled() ? "60fps OED" : "RAW"}`;
  el.valSavings.textContent = `${Number(st.cpu_savings_pct || 0).toFixed(1)}%`;
  if (el.activeSourceMeta) {
    const srcLabel =
      st.source_type === "rtsp"
        ? st.stream_url_masked || "RTSP"
        : st.source_type === "user_video"
        ? `My Library: ${st.video_name}`
        : st.video_name || "sample_broadcast.mp4";
    el.activeSourceMeta.textContent = `Active: ${srcLabel} · ${st.active_detector || "opencv_fast"} · KF ${st.keyframe_interval || 5}`;
  }

  if (Array.isArray(st.available_videos) && st.available_videos.length > 0) {
    const cur = el.cfgVideoName.value;
    el.cfgVideoName.innerHTML = st.available_videos
      .map((name) => `<option value="${name}">${name}</option>`)
      .join("");
    if (cur && st.available_videos.includes(cur)) {
      el.cfgVideoName.value = cur;
    } else if (st.video_name && st.available_videos.includes(st.video_name)) {
      el.cfgVideoName.value = st.video_name;
    }
  }

  if (!formHydrated || !formDirty) {
    if (st.source_type) el.cfgSourceType.value = st.source_type;
    if (st.active_detector) el.cfgDetector.value = st.active_detector;
    if (typeof st.loop === "boolean") el.cfgLoop.checked = st.loop;
    if (st.keyframe_interval) {
      el.cfgKeyframe.value = st.keyframe_interval;
      el.valKeyframe.textContent = `${st.keyframe_interval} frames`;
    }
    if (st.home_name) el.cfgHomeName.value = st.home_name;
    if (st.away_name) el.cfgAwayName.value = st.away_name;
    if (Array.isArray(st.src_corners) && st.src_corners.length === 4) {
      writeCorners(st.src_corners);
    }
    updateSourceFieldsVisibility();
    formHydrated = true;
  }

  if (st.last_error) {
    setBanner(`Worker note: ${st.last_error}`, "err");
  }
}

async function fetchPublicStatus() {
  try {
    const resp = await fetch(`${API_ORIGIN}/cv/status`);
    if (resp.ok) {
      const data = await resp.json();
      applyStatusSnapshot(data);
    }
  } catch {
    el.pillWorker.textContent = "STATUS UNREACHABLE";
    el.pillWorker.className = "badge-pill";
  }
}

function connectCvStream() {
  if (streamWs) {
    try { streamWs.close(); } catch {}
  }
  streamBridge.reset();
  streamWs = new WebSocket(`${WS_ORIGIN}?mode=cv`);
  streamWs.onmessage = (evt) => {
    try {
      const data = JSON.parse(evt.data);
      const tSec = Number(data.t_sec ?? 0);
      const players = data.players || [];
      const werr = data.werr || evaluatePitchTelemetry(data.ball, players, prevMomentum);
      streamBridge.pushAnchor({ ball: data.ball, players, werr, t_sec: tSec }, performance.now());
      el.homeName.textContent = data.home_name || "CV HOME";
      el.awayName.textContent = data.away_name || "CV AWAY";
      const homeCnt = players.filter((p) => p.team === "home").length;
      const awayCnt = players.filter((p) => p.team === "away").length;
      el.homePlayersMeta.textContent = `${homeCnt} Players`;
      el.awayPlayersMeta.textContent = `${awayCnt} Players`;
      el.scoreDigits.textContent = `${data.score?.home ?? 0} - ${data.score?.away ?? 0}`;
      const m = String(data.minute ?? Math.floor(tSec / 60)).padStart(2, "0");
      const s = String(data.second ?? Math.floor(tSec) % 60).padStart(2, "0");
      el.matchClock.textContent = `${data.period || "1H"} · ${m}:${s}`;

      if (data.cv_meta) {
        if (data.cv_meta.detector_engine) el.valDetector.textContent = data.cv_meta.detector_engine;
        if (data.cv_meta.proc_ms !== undefined) {
          el.valProcMs.textContent = `${Number(data.cv_meta.proc_ms).toFixed(2)} ms · ${streamBridge.isEnabled() ? "60fps OED" : "RAW"}`;
        }
        if (data.cv_meta.cpu_savings_pct !== undefined) el.valSavings.textContent = `${Number(data.cv_meta.cpu_savings_pct).toFixed(1)}%`;
      }
    } catch {}
  };
  streamWs.onclose = () => {
    setTimeout(connectCvStream, 2500);
  };
}

function openControlChannel(token) {
  return new Promise((resolve, reject) => {
    if (!token) {
      reject(new Error("Missing Pro API key"));
      return;
    }
    if (controlWs && controlWs.readyState === WebSocket.OPEN && controlAuthed) {
      resolve(controlWs);
      return;
    }
    if (controlWs) {
      try { controlWs.close(); } catch {}
    }
    controlAuthed = false;
    const ws = new WebSocket(WS_CONTROL_URL);
    let settled = false;

    ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token }));

    ws.onmessage = (evt) => {
      let msg = null;
      try { msg = JSON.parse(evt.data); } catch { return; }
      if (!settled) {
        settled = true;
        if (msg && msg.ok && msg.authenticated) {
          controlWs = ws;
          controlAuthed = true;
          if (msg.status) applyStatusSnapshot(msg.status);
          setBanner("Pro CV Studio connected & unlocked.", "ok");
          resolve(ws);
        } else {
          ws.close();
          setBanner(msg?.error || "Authentication rejected (401).", "err");
          reject(new Error(msg?.error || "Unauthorized"));
        }
        return;
      }
      if (msg?.ok) {
        formDirty = false;
        if (msg?.status) applyStatusSnapshot(msg.status);
        setBanner("Configuration hot-swapped on live CV worker.", "ok");
      } else {
        if (msg?.status) applyStatusSnapshot(msg.status);
        if (msg?.error) setBanner(`Rejected (${msg.code || 400}): ${msg.error}`, "err");
      }
    };

    ws.onerror = () => {
      if (!settled) {
        settled = true;
        reject(new Error("Control WebSocket error"));
      }
    };
    ws.onclose = () => {
      controlAuthed = false;
      if (!settled) {
        settled = true;
        reject(new Error("Control WebSocket closed"));
      }
    };
  });
}

async function sendControlCmd(payload) {
  if (!isProActive()) {
    openAuthModal("login", () => lang);
    return;
  }
  try {
    const ws = await openControlChannel(getProToken());
    ws.send(JSON.stringify(payload));
  } catch (err) {
    setBanner(err.message || "Control command failed", "err");
  }
}

function renderLoop(now) {
  const smooth = streamBridge.sample(now);
  if (smooth) {
    const werr = evaluatePitchTelemetry(smooth.ball, smooth.players, prevMomentum);
    prevMomentum = werr.pressure_home - werr.pressure_away;
    el.valRegimePlayers.textContent = `${smooth.players.length} · τ≡${werr.regime_mod9}`;
    el.valRegimePlayers.className = `metric-value regime-${werr.regime_mod9}`;
    renderer.render({ ball: smooth.ball, players: smooth.players, werr });
  } else {
    renderer.render({ ball: { x: 50, y: 50 }, players: [], werr: evaluatePitchTelemetry({ x: 50, y: 50 }, [], 0) });
  }
  requestAnimationFrame(renderLoop);
}

// Event Wiring
document.getElementById("btnCam2d").onclick = () => {
  renderer.setMode("2d");
  document.getElementById("btnCam2d").classList.add("active");
  document.getElementById("btnCam25d").classList.remove("active");
};
document.getElementById("btnCam25d").onclick = () => {
  renderer.setMode("2.5d");
  document.getElementById("btnCam25d").classList.add("active");
  document.getElementById("btnCam2d").classList.remove("active");
};
document.getElementById("btnRadar").onclick = (e) => {
  const next = !renderer.layers.werrRadar;
  renderer.setLayer("werrRadar", next);
  e.target.classList.toggle("active", next);
};
document.getElementById("btnLang").onclick = () => {
  lang = lang === "en" ? "tr" : "en";
  const t = I18N[lang];
  document.getElementById("cvTitleText").textContent = t.title;
  document.getElementById("cvSubtitleText").textContent = t.sub;
  document.getElementById("lblStudioTitle").textContent = t.studioTitle;
  document.getElementById("lblAuthTitle").textContent = t.authTitle;
  document.getElementById("lblSourceSection").textContent = t.srcSec;
  document.getElementById("lblEngineSection").textContent = t.engSec;
  document.getElementById("lblLoop").textContent = t.loop;
  document.getElementById("lblKeyframe").textContent = t.kf;
  document.getElementById("lblHomography").textContent = t.homog;
  document.getElementById("lblMyLib").textContent = t.myLib;
  el.btnUploadVideo.textContent = t.upload;
  el.btnApplyConfig.textContent = t.apply;
  el.btnRestartStream.textContent = t.restart;
  document.getElementById("lnkTracker").textContent = t.tracker;
  document.getElementById("lblDetector").textContent = t.lblDetector;
  document.getElementById("lblProcMs").textContent = t.lblProcMs;
  document.getElementById("lblSavings").textContent = t.lblSavings;
  document.getElementById("lblRegimePlayers").textContent = t.lblRegimePlayers;
  el.btnResetCorners.textContent = t.resetCorners;
  syncAuthUi();
  renderUserVideoLibrary(userVideos);
};

const markDirty = () => { formDirty = true; };
el.cfgSourceType.onchange = () => { markDirty(); updateSourceFieldsVisibility(); };
el.cfgVideoName.onchange = markDirty;
el.cfgUserVideoName.onchange = markDirty;
el.cfgStreamUrl.oninput = markDirty;
el.cfgLoop.onchange = markDirty;
el.cfgHomeName.oninput = markDirty;
el.cfgAwayName.oninput = markDirty;
el.cfgDetector.onchange = markDirty;
el.cfgKeyframe.oninput = () => {
  markDirty();
  el.valKeyframe.textContent = `${el.cfgKeyframe.value} frames`;
};
cornerInputs.forEach((pair) => {
  pair.x.oninput = () => { markDirty(); updateHomographySvg(); };
  pair.y.oninput = () => { markDirty(); updateHomographySvg(); };
});
el.btnResetCorners.onclick = () => { markDirty(); writeCorners(DEFAULT_CORNERS); };

el.btnAuth.onclick = () => openAuthModal("login", () => lang);
el.btnOpenProModal.onclick = () => openAuthModal("login", () => lang);

document.getElementById("btnBridge").onclick = () => {
  if (!isProActive()) {
    openAuthModal("login", () => lang);
    return;
  }
  streamBridge.setEnabled(!streamBridge.isEnabled());
  syncBridgeButton();
};

el.btnUploadVideo.onclick = async () => {
  if (!isProActive()) {
    openAuthModal("login", () => lang);
    return;
  }
  const f = el.videoFileInput.files?.[0];
  if (!f) {
    setBanner(lang === "tr" ? "Lütfen bir MP4/MOV/MKV dosyası seçin." : "Select an MP4/MOV/MKV file first.", "err");
    return;
  }
  if (f.size > 50 * 1024 * 1024) {
    setBanner("File exceeds 50 MB limit.", "err");
    return;
  }
  setBanner("Uploading video to HDD library...", "");
  const fd = new FormData();
  fd.append("file", f);
  try {
    const resp = await fetch(`${API_ORIGIN}/v1/videos/upload`, {
      method: "POST",
      headers: { Authorization: `Bearer ${getProToken()}` },
      body: fd,
    });
    const data = await resp.json();
    if (resp.ok && data.ok) {
      el.videoFileInput.value = "";
      renderUserVideoLibrary(data.mine || []);
      setBanner(`Uploaded ${data.filename} to your HDD library!`, "ok");
    } else {
      setBanner(data.detail || "Upload failed", "err");
    }
  } catch {
    setBanner("Upload network error", "err");
  }
};

el.btnApplyConfig.onclick = () => {
  if (!isProActive()) {
    openAuthModal("login", () => lang);
    return;
  }
  const srcType = el.cfgSourceType.value;
  const vname =
    srcType === "user_video"
      ? el.cfgUserVideoName.value
      : el.cfgVideoName.value || "sample_broadcast.mp4";
  const cfg = {
    source_type: srcType,
    video_name: vname,
    stream_url: el.cfgStreamUrl.value.trim(),
    loop: Boolean(el.cfgLoop.checked),
    detector: el.cfgDetector.value,
    keyframe_interval: Number(el.cfgKeyframe.value) || 5,
    src_corners: readCorners(),
    home_name: el.cfgHomeName.value.trim() || "CV HOME",
    away_name: el.cfgAwayName.value.trim() || "CV AWAY",
  };
  sendControlCmd({ cmd: "update_config", config: cfg });
};

el.btnRestartStream.onclick = () => {
  sendControlCmd({ cmd: "restart_stream" });
};

// Boot
const initBridgeParam = new URLSearchParams(window.location.search).get("bridge");
onAuthChange((user) => {
  if (user) {
    streamBridge.setEnabled(initBridgeParam !== "off");
    fetchUserVideos();
    openControlChannel(getProToken()).catch(() => {});
  } else {
    streamBridge.setEnabled(false);
    if (controlWs) {
      try { controlWs.close(); } catch {}
      controlWs = null;
      controlAuthed = false;
    }
    renderUserVideoLibrary([]);
  }
  syncAuthUi();
});

initProAuth();
syncAuthUi();
updateSourceFieldsVisibility();
updateHomographySvg();
fetchPublicStatus();
setInterval(fetchPublicStatus, 5000);
connectCvStream();
requestAnimationFrame(renderLoop);
