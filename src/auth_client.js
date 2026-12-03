/**
 * WERR Pitch Tracker Pro Membership Client & Modal UI
 * Handles API key login (`localStorage`), application (`POST /v1/auth/register`),
 * and reactive Pro entitlement updates across index.html and cv.html.
 */

export const API_ORIGIN = "https://tracker-ws.werr.io";
export const WS_ORIGIN = "wss://tracker-ws.werr.io/ws";
export const WS_CONTROL_URL = "wss://tracker-ws.werr.io/ws/cv-control";
const STORAGE_KEY = "werr_pro_api_key";

let currentUser = null;
let currentToken = "";
const listeners = new Set();

export function getProToken() {
  return currentToken;
}

export function getProUser() {
  return currentUser;
}

export function isProActive() {
  return Boolean(currentUser && currentToken);
}

export function onAuthChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function notifyAuth() {
  for (const fn of listeners) {
    try { fn(currentUser, currentToken); } catch {}
  }
}

export async function verifyProToken(token) {
  const tok = String(token || "").trim();
  if (!tok) {
    currentUser = null;
    currentToken = "";
    localStorage.removeItem(STORAGE_KEY);
    notifyAuth();
    return { ok: false, error: "Empty key" };
  }
  try {
    const resp = await fetch(`${API_ORIGIN}/v1/auth/me`, {
      headers: { Authorization: `Bearer ${tok}` },
    });
    if (!resp.ok) {
      currentUser = null;
      currentToken = "";
      localStorage.removeItem(STORAGE_KEY);
      notifyAuth();
      return { ok: false, error: "Invalid or unapproved API key" };
    }
    const data = await resp.json();
    currentUser = data.user || null;
    currentToken = tok;
    localStorage.setItem(STORAGE_KEY, tok);
    notifyAuth();
    return { ok: true, user: currentUser };
  } catch {
    return { ok: false, error: "Verification service unreachable" };
  }
}

export function logoutPro() {
  currentUser = null;
  currentToken = "";
  localStorage.removeItem(STORAGE_KEY);
  notifyAuth();
}

export async function initProAuth() {
  const saved = localStorage.getItem(STORAGE_KEY) || "";
  if (saved) {
    await verifyProToken(saved);
  }
  return currentUser;
}

let modalEl = null;

function ensureModal(getLang) {
  if (modalEl) return modalEl;
  modalEl = document.createElement("div");
  modalEl.id = "werrAuthModal";
  modalEl.className = "werr-modal-backdrop";
  modalEl.style.display = "none";
  modalEl.innerHTML = `
    <div class="werr-modal-card">
      <div class="werr-modal-hdr">
        <strong id="authModalTitle">WERR Pro Membership</strong>
        <button class="btn" id="authModalClose" style="padding:3px 9px;min-height:28px;">✕</button>
      </div>
      <div class="werr-modal-tabs">
        <button class="btn active" id="tabLoginBtn">API Key Login</button>
        <button class="btn" id="tabApplyBtn">Apply for Pro</button>
      </div>

      <div id="paneLogin" class="werr-modal-pane">
        <p class="werr-modal-desc" id="loginDesc">Enter your approved Pro API key to unlock 60fps OED Bridge, OpenVINO YOLOv8n, and your 5-video HDD library.</p>
        <input type="password" id="authKeyInput" class="studio-input" placeholder="wpt_..." autocomplete="off" />
        <div class="studio-row">
          <button class="btn active" id="authLoginSubmit" style="flex:1;">Unlock Pro Features</button>
          <button class="btn" id="authLogoutBtn" style="display:none;">Sign Out</button>
        </div>
      </div>

      <div id="paneApply" class="werr-modal-pane" style="display:none;">
        <p class="werr-modal-desc" id="applyDesc">Submit your details for admin approval. Your API key will be emailed once approved.</p>
        <input type="text" id="applyName" class="studio-input" placeholder="Full Name" maxlength="80" />
        <input type="email" id="applyEmail" class="studio-input" placeholder="Email Address" maxlength="120" />
        <textarea id="applyUseCase" class="studio-input" rows="3" placeholder="Intended use case (e.g. match analysis, broadcast CV)" maxlength="500"></textarea>
        <button class="btn active" id="authApplySubmit" style="width:100%;">Submit Pro Application</button>
      </div>

      <div class="studio-banner" id="authModalBanner" style="display:none;"></div>
    </div>
  `;
  document.body.appendChild(modalEl);

  const close = () => { modalEl.style.display = "none"; };
  modalEl.querySelector("#authModalClose").onclick = close;
  modalEl.onclick = (e) => { if (e.target === modalEl) close(); };

  const tabLogin = modalEl.querySelector("#tabLoginBtn");
  const tabApply = modalEl.querySelector("#tabApplyBtn");
  const paneLogin = modalEl.querySelector("#paneLogin");
  const paneApply = modalEl.querySelector("#paneApply");
  const banner = modalEl.querySelector("#authModalBanner");

  const setModalBanner = (msg, kind = "") => {
    banner.style.display = "block";
    banner.textContent = msg;
    banner.className = "studio-banner" + (kind ? ` ${kind}` : "");
  };

  tabLogin.onclick = () => {
    tabLogin.classList.add("active");
    tabApply.classList.remove("active");
    paneLogin.style.display = "flex";
    paneApply.style.display = "none";
    banner.style.display = "none";
  };
  tabApply.onclick = () => {
    tabApply.classList.add("active");
    tabLogin.classList.remove("active");
    paneApply.style.display = "flex";
    paneLogin.style.display = "none";
    banner.style.display = "none";
  };

  const keyInput = modalEl.querySelector("#authKeyInput");
  const submitLogin = async () => {
    const key = keyInput.value.trim();
    const res = await verifyProToken(key);
    if (res.ok) {
      keyInput.value = "";
      setModalBanner(
        getLang() === "tr" ? `Hoş geldiniz, ${res.user.name}! Pro aktif.` : `Welcome, ${res.user.name}! Pro unlocked.`,
        "ok"
      );
      setTimeout(close, 550);
    } else {
      setModalBanner(res.error || "Unauthorized", "err");
    }
  };
  modalEl.querySelector("#authLoginSubmit").onclick = submitLogin;
  keyInput.onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      submitLogin();
    }
  };

  modalEl.querySelector("#authLogoutBtn").onclick = () => {
    logoutPro();
    modalEl.querySelector("#authKeyInput").value = "";
    setModalBanner(getLang() === "tr" ? "Oturum kapatıldı." : "Signed out.");
  };

  modalEl.querySelector("#authApplySubmit").onclick = async () => {
    const name = modalEl.querySelector("#applyName").value.trim();
    const email = modalEl.querySelector("#applyEmail").value.trim();
    const use_case = modalEl.querySelector("#applyUseCase").value.trim();
    const lang = getLang();
    try {
      const resp = await fetch(`${API_ORIGIN}/v1/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, email, use_case, lang }),
      });
      const data = await resp.json();
      if (resp.ok && data.ok) {
        setModalBanner(
          lang === "tr"
            ? "Başvurunuz alındı! Yönetici onayladığında API anahtarınız e-postanıza gönderilecek."
            : "Application submitted! Your API key will be emailed once approved.",
          "ok"
        );
      } else {
        setModalBanner(data.error || "Application failed", "err");
      }
    } catch {
      setModalBanner("Network error submitting application", "err");
    }
  };

  return modalEl;
}

export function openAuthModal(defaultTab = "login", getLang = () => "en") {
  const m = ensureModal(getLang);
  const tr = getLang() === "tr";
  m.querySelector("#authModalTitle").textContent = tr ? "WERR Pro Üyelik" : "WERR Pro Membership";
  m.querySelector("#tabLoginBtn").textContent = tr ? "API Key ile Giriş" : "API Key Login";
  m.querySelector("#tabApplyBtn").textContent = tr ? "Pro Başvurusu" : "Apply for Pro";
  m.querySelector("#loginDesc").textContent = tr
    ? "60fps OED Bridge, OpenVINO YOLOv8n ve 5 videoluk kişisel HDD kütüphanesini açmak için onaylı API anahtarınızı girin."
    : "Enter your approved Pro API key to unlock 60fps OED Bridge, OpenVINO YOLOv8n, and your 5-video HDD library.";
  m.querySelector("#applyDesc").textContent = tr
    ? "Ad, e-posta ve kullanım amacınızı gönderin. Yönetici onayladığında API anahtarınız e-posta ile iletilir."
    : "Submit your name, email, and use case for review. Once approved, your API key will be emailed to you.";
  m.querySelector("#authLoginSubmit").textContent = tr ? "Pro Özellikleri Aç" : "Unlock Pro Features";
  m.querySelector("#authApplySubmit").textContent = tr ? "Başvuruyu Gönder" : "Submit Pro Application";
  m.querySelector("#authLogoutBtn").textContent = tr ? "Çıkış Yap" : "Sign Out";
  m.querySelector("#authLogoutBtn").style.display = isProActive() ? "inline-flex" : "none";
  m.querySelector("#authModalBanner").style.display = "none";

  if (defaultTab === "apply") {
    m.querySelector("#tabApplyBtn").click();
  } else {
    m.querySelector("#tabLoginBtn").click();
  }
  m.style.display = "flex";
}
