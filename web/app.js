"use strict";
/* RentRight web app: no build step, no external requests. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const LANGS = { en: "English", kn: "ಕನ್ನಡ", hi: "हिंदी", te: "తెలుగు", ta: "தமிழ்", ml: "മലയാളം" };
// Leading clause numbers, in ASCII or any script RentRight reads.
const CLAUSE_NUMBER = /^\s*[\d०-९௦-௯౦-౯೦-೯൦-൯]{1,2}\s*[.)]\s*/;
const LOCALES = { en: "en-IN", kn: "kn-IN", hi: "hi-IN", te: "te-IN", ta: "ta-IN", ml: "ml-IN" };
const STAGES = ["reading_pages", "finding_clauses", "checking_law", "translating"];
const SESSION_KEY = "rr-session";
const IDB_NAME = "rentright-db";
const IDB_STORE = "pages";
const TTL_MS = 24 * 3600 * 1000;
const state = {
  lang: "en", strings: {}, pages: [], job: null, data: null,
  filter: "attention", search: "", nextFlagPtr: -1, mtDismissed: {},
  activeTab: "photos", screen: "start", healthTimer: null,
};

function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }

function openIDB() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) return reject(new Error("no indexedDB"));
    const req = indexedDB.open(IDB_NAME, 1);
    req.onupgradeneeded = () => { if (!req.result.objectStoreNames.contains(IDB_STORE)) req.result.createObjectStore(IDB_STORE); };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function idbTx(mode, fn) {
  try {
    const db = await openIDB();
    return await fn(db.transaction(IDB_STORE, mode).objectStore(IDB_STORE));
  } catch (e) { return null; }
}

const idbSavePages = pages => idbTx("readwrite", s => s.put({
  savedAt: Date.now(),
  items: pages.map(p => ({ name: p.name || p.file?.name || "page.jpg", origBlob: p.file, uploadBlob: p.uploadBlob || p.file, quality: p.quality || "sharp", isImage: !!p.isImage })),
}, "current"));

async function idbLoadPages() {
  return (await idbTx("readonly", st => new Promise(res => {
    const req = st.get("current");
    req.onsuccess = () => {
      const rec = req.result;
      if (!rec || Date.now() - rec.savedAt > TTL_MS) { idbClearPages(); res([]); } else res(rec.items || []);
    };
    req.onerror = () => res([]);
  }))) || [];
}

const idbClearPages = () => idbTx("readwrite", s => s.delete("current"));

function saveSession() {
  try {
    const q = $("#questions");
    sessionStorage.setItem(SESSION_KEY, JSON.stringify({
      savedAt: Date.now(), job: state.job, screen: state.screen, activeTab: state.activeTab,
      text: $("#text")?.value || "", rent: q ? q.rent.value : "", age: q ? q.age.value : "unknown",
      exact_year: $("#exact-year")?.value || "", area: q ? q.area.value : "bengaluru", use: q ? q.use.value : "residential",
    }));
  } catch (e) {}
}

function loadSession() {
  try {
    const s = JSON.parse(sessionStorage.getItem(SESSION_KEY) || "null");
    if (!s || !s.savedAt || Date.now() - s.savedAt > TTL_MS) { sessionStorage.removeItem(SESSION_KEY); return null; }
    return s;
  } catch (e) { return null; }
}

function clearSession() { try { sessionStorage.removeItem(SESSION_KEY); } catch (e) {} }

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) n.append(c);
  return n;
}

function t(key, vars = {}) {
  let s = state.strings[key] ?? key;
  for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
  return s;
}

async function loadLang(lang) {
  state.lang = lang;
  state.strings = await (await fetch(`i18n/${lang}.json`)).json();
  document.documentElement.lang = lang;
  if ($("#app")) $("#app").lang = lang;
  $$("[data-t]").forEach(n => { n.textContent = t(n.dataset.t); });
  $$("[data-tp]").forEach(n => { n.placeholder = t(n.dataset.tp); });
  $("#lang-select").value = lang;
  store("rr-lang", lang);
  renderStages();
  updatePasteCount();
  updateAreaHint();
  renderThumbs();
  if (state.healthData) renderPreflight(state.healthData);
  if (state.data) {
    const spin = $("#translating-status");
    if (spin) spin.hidden = false;
    try { await fetchReport(); } finally { if (spin) spin.hidden = true; }
  }
}

function show(id) {
  state.screen = id;
  $$(".screen").forEach(s => { s.hidden = s.id !== id; });
  window.scrollTo(0, 0);
  if (id !== "progress") {
    clearPollTimer();
    releaseWakeLock();
  }
  const hd = $(`#${id} .screen-heading`);
  if (hd) {
    try { hd.focus({ preventScroll: true }); } catch (e) { hd.focus(); }
  }
  saveSession();
}

function selectTab(tab) {
  state.activeTab = tab;
  $$("#input-tabs [data-tab]").forEach(b => b.setAttribute("aria-selected", String(b.dataset.tab === tab)));
  ["photos", "files", "paste"].forEach(p => {
    const elPanel = $(`#panel-${p}`);
    if (elPanel) elPanel.hidden = p !== tab;
  });
  saveSession();
}

function updatePasteCount() {
  const pc = $("#paste-count");
  const ta = $("#text");
  if (pc && ta) pc.textContent = t("char_count", { n: ta.value.length });
  const clr = $("#clear-device");
  if (clr && ta) clr.hidden = !(state.pages.length || ta.value.trim().length);
}

function updateAreaHint() {
  const sel = $("select[name=area]");
  const hint = $("#area-hint");
  if (sel && hint) hint.textContent = t(`area_hint_${sel.value}`);
}

function renderPreflight(h) {
  state.healthData = h;
  const pf = $("#preflight");
  if (!pf || !h) return;
  const items = [];
  if (h.llm && h.llm.ok) {
    items.push(el("div", { class: "pf-item ok", text: t("preflight_model_ok", { name: h.llm.model || "local" }) }));
    if (h.llm.cpu_spill) items.push(el("div", { class: "pf-item warn", text: t("preflight_cpu_spill", { name: h.llm.model || "local" }) }));
  } else {
    const msg = (h.llm && h.llm.message) || "";
    const txt = msg.includes("ollama pull") ? t("preflight_model_missing", { name: (h.llm && h.llm.model) || "qwen2.5:3b" }) : t("preflight_model_down");
    items.push(el("div", { class: "pf-item warn", text: txt }));
  }
  if (h.ocr && h.ocr.ok) {
    items.push(el("div", { class: "pf-item ok", text: t("preflight_ocr_ok") }));
  } else {
    items.push(el("div", { class: "pf-item warn", text: t("preflight_ocr_missing", { lang: LANGS[state.lang] || state.lang, pack: state.lang === "en" ? "eng" : "kan/hin" }) }));
  }
  if (h.translator && !h.translator.ok) {
    items.push(el("div", { class: "pf-item warn", text: t("preflight_tr_missing") }));
  }
  pf.replaceChildren(...items);
}

async function checkHealth() {
  if (state.screen && state.screen !== "start") return;
  const off = $("#offline-shell-banner");
  try {
    const res = await fetch("api/health");
    if (res.ok) {
      if (off) off.hidden = true;
      renderPreflight(await res.json());
    } else if (off) off.hidden = false;
  } catch (e) { if (off) off.hidden = false; }
}

/* ---------- pages & photo quality ---------- */
async function processImageFile(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((resolve, reject) => {
      const i = new Image();
      i.onload = () => resolve(i);
      i.onerror = reject;
      i.src = url;
    });
    const aw = Math.min(256, img.naturalWidth || 256);
    const ah = Math.max(8, Math.round((img.naturalHeight || 256) * (aw / (img.naturalWidth || 256))));
    const cSmall = document.createElement("canvas");
    cSmall.width = aw; cSmall.height = ah;
    const ctxSmall = cSmall.getContext("2d");
    ctxSmall.drawImage(img, 0, 0, aw, ah);
    const data = ctxSmall.getImageData(0, 0, aw, ah).data;
    const gray = new Float32Array(aw * ah);
    let lumaSum = 0;
    for (let i = 0; i < gray.length; i++) {
      const g = 0.299 * data[i * 4] + 0.587 * data[i * 4 + 1] + 0.114 * data[i * 4 + 2];
      gray[i] = g;
      lumaSum += g;
    }
    const meanLuma = lumaSum / Math.max(1, gray.length);
    let lapSum = 0, lapSq = 0, cnt = 0;
    for (let y = 1; y < ah - 1; y++) {
      for (let x = 1; x < aw - 1; x++) {
        const idx = y * aw + x;
        const lap = 4 * gray[idx] - gray[idx - 1] - gray[idx + 1] - gray[idx - aw] - gray[idx + aw];
        lapSum += lap;
        lapSq += lap * lap;
        cnt++;
      }
    }
    const lapMean = cnt ? lapSum / cnt : 0;
    const lapVar = cnt ? (lapSq / cnt - lapMean * lapMean) : 0;
    const quality = meanLuma < 45 ? "dark" : lapVar < 25 ? "blurry" : "sharp";

    const maxEdge = 2500;
    const scale = Math.min(1, maxEdge / Math.max(img.naturalWidth || 1, img.naturalHeight || 1));
    const dw = Math.max(1, Math.round((img.naturalWidth || 1) * scale));
    const dh = Math.max(1, Math.round((img.naturalHeight || 1) * scale));
    const cOut = document.createElement("canvas");
    cOut.width = dw; cOut.height = dh;
    cOut.getContext("2d").drawImage(img, 0, 0, dw, dh);
    const uploadBlob = await new Promise(res => cOut.toBlob(b => res(b || file), "image/jpeg", 0.85));
    return { file, uploadBlob, url, name: file.name, isImage: true, quality };
  } catch (e) {
    return { file, uploadBlob: file, url, name: file.name, isImage: true, quality: "sharp" };
  }
}

async function addFiles(list, replaceIdx = null) {
  const files = Array.from(list || []);
  const entries = [];
  for (const f of files) {
    if (f.type && f.type.startsWith("image/")) {
      entries.push(await processImageFile(f));
    } else {
      entries.push({ file: f, uploadBlob: f, url: null, name: f.name, isImage: false, quality: null });
    }
  }
  if (replaceIdx !== null && entries.length) {
    const old = state.pages[replaceIdx];
    if (old && old.url) URL.revokeObjectURL(old.url);
    state.pages.splice(replaceIdx, 1, ...entries);
  } else {
    state.pages.push(...entries);
  }
  renderThumbs();
  await idbSavePages(state.pages);
}

function renderThumbs() {
  const ol = $("#thumbs");
  if (!ol) return;
  ol.replaceChildren(...state.pages.map((p, i) => el("li", {},
    p.url ? el("img", { src: p.url, alt: t("page", { n: i + 1 }), loading: "lazy", decoding: "async" }) : el("div", { class: "pdf", text: (p.name || "FILE").split(".").pop().toUpperCase().slice(0, 4) }),
    el("div", { class: "num", text: t("page", { n: i + 1 }) }),
    p.quality ? el("div", { class: `quality-badge ${p.quality === "sharp" ? "ok" : "warn"}`, text: t(`badge_${p.quality}`) }) : null,
    p.quality && p.quality !== "sharp" ? el("button", {
      type: "button", class: "btn retake-btn", text: t("retake"), onclick: () => {
        const inp = el("input", { type: "file", accept: "image/*", capture: "environment" });
        inp.addEventListener("change", () => { if (inp.files.length) addFiles(inp.files, i); });
        inp.click();
      },
    }) : null,
    el("div", { class: "tools" },
      el("button", { type: "button", "aria-label": t("move_up"), text: "↑", disabled: i === 0, onclick: () => move(i, -1) }),
      el("button", { type: "button", "aria-label": t("move_down"), text: "↓", disabled: i === state.pages.length - 1, onclick: () => move(i, 1) }),
      el("button", { type: "button", "aria-label": t("remove"), text: "✕", onclick: () => { if (p.url) URL.revokeObjectURL(p.url); state.pages.splice(i, 1); renderThumbs(); idbSavePages(state.pages); } })))));
  const c = $("#page-count");
  if (c) {
    c.hidden = !state.pages.length;
    c.textContent = t("pages_added", { n: state.pages.length });
  }
  const clr = $("#clear-device");
  if (clr && $("#text")) clr.hidden = !(state.pages.length || $("#text").value.trim().length);
}

function move(i, d) {
  const p = state.pages;
  [p[i], p[i + d]] = [p[i + d], p[i]];
  renderThumbs();
  idbSavePages(state.pages);
}

const setT = (sel, txt, hid) => {
  const n = $(sel);
  if (!n) return;
  if (txt !== undefined) n.textContent = txt;
  if (hid !== undefined) n.hidden = hid;
};

function clearFieldErrors() {
  $$("[data-field-error]").forEach(n => { n.textContent = ""; n.hidden = true; });
  setT("#form-error", "", true);
}

function showFieldError(field, msg) {
  const tgt = field ? `[data-field-error="${field}"]` : "#form-error";
  if ($(tgt)) setT(tgt, msg, false);
  else setT("#form-error", msg, false);
}

/* ---------- submit and progress ---------- */
async function submitCore(formEl) {
  clearFieldErrors();
  const text = $("#text").value.trim();
  if (!state.pages.length && !text) { showFieldError(null, t("need_input")); return; }
  const f = new FormData(formEl || $("#questions"));
  const yearNow = new Date().getFullYear();
  const age = f.get("age");
  let yearVal = "";
  if (age === "new") yearVal = String(yearNow - 5);
  else if (age === "old") yearVal = String(yearNow - 20);
  else if (age === "exact") yearVal = String(f.get("exact_year") || "").trim();

  const body = new FormData();
  state.pages.forEach(p => {
    const blob = p.uploadBlob || p.file;
    const fname = p.name || (p.file && p.file.name) || "page.jpg";
    body.append("files", blob, fname);
  });
  if (text && !state.pages.length) body.append("text", text);
  body.append("rent", (f.get("rent") || "").replace(/[^0-9]/g, ""));
  body.append("year", yearVal);
  body.append("area", f.get("area"));
  body.append("use", f.get("use"));
  body.append("language", state.lang);
  let res;
  try {
    res = await fetch("api/analyze", { method: "POST", body });
  } catch (e) { return fail(e.message); }
  const j = await res.json().catch(() => ({}));
  if (!res.ok) {
    const errObj = j.error || {};
    const msg = errObj.message || `Error ${res.status}`;
    if (res.status === 422 && errObj.field) {
      showFieldError(errObj.field, msg);
      show("start");
      return;
    }
    if (state.pages.length && res.status >= 500) return fail(msg);
    showFieldError(errObj.field, msg);
    return;
  }
  state.job = j.job_id;
  saveSession();
  show("progress");
  startPolling();
}

async function submit(ev) {
  ev.preventDefault();
  await submitCore(ev.target);
}

function renderStages(current = null, done = false) {
  const idx = STAGES.indexOf(current);
  $("#stages").replaceChildren(...STAGES.filter(s => s !== "translating" || state.lang !== "en").map((s, i) =>
    el("li", { class: done || i < idx ? "done" : i === idx ? "active" : "", text: t(`stage_${s}`) })));
}

let pollTimer = null;
let wakeLockSentinel = null;
const pollState = { delayMs: 1000, netErrors: 0, startedAt: 0, lastStage: null, lastBucket: -1, partialShown: false };

const clearPollTimer = () => { if (pollTimer !== null) { clearTimeout(pollTimer); pollTimer = null; } };
async function acquireWakeLock() { try { if (navigator.wakeLock && !wakeLockSentinel) wakeLockSentinel = await navigator.wakeLock.request("screen"); } catch (e) {} }
function releaseWakeLock() { try { wakeLockSentinel?.release(); } catch (e) {} wakeLockSentinel = null; }

function resetPollState() {
  clearPollTimer();
  Object.assign(pollState, { delayMs: 1000, netErrors: 0, startedAt: Date.now(), lastStage: null, lastBucket: -1, partialShown: false });
  if ($("#progress-bar")) $("#progress-bar").value = 0;
  ["#progress-detail", "#progress-timing", "#progress-live"].forEach(s => setT(s, ""));
  ["#queue-pos", "#net-status"].forEach(s => setT(s, "", true));
  setT("#partial-preview", undefined, true);
}

function startPolling() {
  resetPollState();
  acquireWakeLock();
  poll();
}

function announceLive(stage, pct) {
  const bucket = Math.floor(Math.max(0, Math.min(100, pct)) / 25) * 25;
  if (stage !== pollState.lastStage || bucket > pollState.lastBucket) {
    pollState.lastStage = stage;
    pollState.lastBucket = Math.max(pollState.lastBucket, bucket);
    const live = $("#progress-live");
    if (live) live.textContent = `${t(`stage_${stage}`)} (${bucket}%)`;
  }
}

async function fetchPartialReport() {
  try {
    const res = await fetch(`api/reports/${state.job}?partial=1&lang=${state.lang}`);
    if (!res.ok) return;
    const data = await res.json();
    const rep = data && data.report;
    if (!rep) return;
    pollState.partialShown = true;
    const box = $("#partial-preview");
    if (!box) return;
    box.hidden = false;
    if ($("#partial-gate")) $("#partial-gate").textContent = (rep.gate && rep.gate.text) || "";
    const kf = rep.key_facts || {};
    const pf = $("#partial-facts");
    if (pf) {
      pf.replaceChildren(
        el("dt", { text: t("f_rent") }), el("dd", { text: money(kf.monthly_rent) }),
        el("dt", { text: t("f_deposit") }), el("dd", { text: money(kf.deposit) }),
      );
    }
    if ($("#partial-notes") && rep.summary) {
      $("#partial-notes").textContent = rep.summary.notes ? t("vague_notes", { n: rep.summary.notes }) : "";
    }
  } catch (e) { /* non-fatal */ }
}

async function cancelJob() {
  const jid = state.job;
  clearPollTimer();
  releaseWakeLock();
  state.job = null;
  saveSession();
  if (jid) fetch(`api/jobs/${jid}/cancel`, { method: "POST" }).catch(() => null);
  show("start");
}

async function poll() {
  if (!state.job || state.screen !== "progress") return;
  const timeoutS = (state.healthData && state.healthData.job_timeout_s) || 900;
  const watchdogMs = (typeof window.RR_WATCHDOG_MS === "number") ? window.RR_WATCHDOG_MS : (timeoutS + 60) * 1000;
  if (Date.now() - pollState.startedAt >= watchdogMs) {
    const j = state.job;
    state.job = null;
    if (j) fetch(`api/jobs/${j}/cancel`, { method: "POST" }).catch(() => {});
    clearPollTimer();
    return fail(t("watchdog_timeout"));
  }

  function onNetErr() {
    pollState.netErrors += 1;
    if (pollState.netErrors >= 3) { clearPollTimer(); return fail(t("net_failed")); }
    const ns = $("#net-status");
    if (ns) { ns.textContent = t("net_retrying"); ns.hidden = false; }
    pollState.delayMs = Math.min(5000, Math.round(pollState.delayMs * 1.5));
    pollTimer = setTimeout(poll, pollState.delayMs);
  }
  let res;
  try { res = await fetch(`api/jobs/${state.job}`); } catch (e) { return onNetErr(); }
  if (res.status === 404) { clearPollTimer(); return fail(t("expired_retry")); }
  if (!res.ok) return onNetErr();

  const r = await res.json().catch(() => null);
  if (!r) {
    pollState.delayMs = Math.min(5000, Math.round(pollState.delayMs * 1.5));
    pollTimer = setTimeout(poll, pollState.delayMs);
    return;
  }

  pollState.netErrors = 0;
  if ($("#net-status")) $("#net-status").hidden = true;
  renderStages(r.stage, r.status === "done");

  const done = Number(r.done || 0);
  const total = Math.max(1, Number(r.total || 1));
  const pct = Math.min(100, Math.round((done / total) * 100));
  if ($("#progress-bar")) $("#progress-bar").value = pct;
  if ($("#progress-detail")) $("#progress-detail").textContent = t("clause_progress", { done, total });
  const qp = $("#queue-pos");
  if (qp) {
    if (r.queue_position && r.queue_position > 0) {
      qp.textContent = t("queue_ahead", { n: r.queue_position });
      qp.hidden = false;
    } else {
      qp.hidden = true;
    }
  }
  const timingParts = [];
  if (typeof r.elapsed_s === "number") timingParts.push(t("elapsed_label", { s: Math.round(r.elapsed_s) }));
  if (typeof r.eta_s === "number") timingParts.push(t("eta_label", { s: Math.round(r.eta_s) }));
  if ($("#progress-timing")) $("#progress-timing").textContent = timingParts.join(" · ");

  announceLive(r.stage || "checking_law", pct);
  if (r.partial_ready && !pollState.partialShown) fetchPartialReport();

  if (r.status === "failed") { clearPollTimer(); return fail((r.error && r.error.message) || r.error || "Failed"); }
  if (r.status === "done") {
    clearPollTimer();
    releaseWakeLock();
    state.warnings = r.warnings || [];
    await fetchReport();
    show("report");
    return;
  }
  pollState.delayMs = (r.stage !== pollState.lastStage) ? 1000 : Math.min(5000, Math.round(pollState.delayMs * 1.5));
  pollTimer = setTimeout(poll, pollState.delayMs);
}

function fail(msg) { clearPollTimer(); releaseWakeLock(); $("#fail-msg").textContent = msg; show("failed"); }

async function fetchReport() {
  const res = await fetch(`api/reports/${state.job}?lang=${state.lang}`);
  if (!res.ok) {
    const j = await res.json().catch(() => ({}));
    return fail((j.error && j.error.message) || j.error_message || j.error || "Report not found");
  }
  state.data = await res.json();
  renderReport();
}

/* ---------- report ---------- */
function money(v) {
  if (v === null || v === undefined) return t("not_stated");
  const loc = LOCALES[state.lang] || "en-IN";
  const fmt = new Intl.NumberFormat(loc, { maximumFractionDigits: 0 }).format(Math.round(v));
  return "₹" + fmt;
}
function fmtDate(d) { return d ? new Date(d + "T00:00:00").toLocaleDateString(LOCALES[state.lang] || "en-IN", { day: "numeric", month: "short", year: "numeric" }) : "?"; }

function renderReport() {
  const r = state.data.report;
  const mt = $("#mt-banner");
  if (mt) {
    const showMt = r.language !== "en" && !(r.model && r.model.glossary_reviewed) && !state.mtDismissed[r.language];
    mt.hidden = !showMt;
  }
  const rdn = $("#report-demo-note");
  if (rdn) rdn.hidden = !state.isDemo;
  const db = $("#degraded-banner");
  if (db) {
    db.hidden = !r.degraded_banner;
    db.textContent = r.degraded_banner || "";
  }
  const dtb = $("#doctype-banner");
  if (dtb) {
    dtb.hidden = !r.doc_type_banner;
    dtb.textContent = r.doc_type_banner || "";
  }
  const mpb = $("#missing-pages-banner");
  const mpl = $("#missing-pages-list");
  if (mpb && mpl) {
    const mp = r.missing_pages_warnings || [];
    mpb.hidden = !mp.length;
    mpl.replaceChildren(...mp.map(w => el("li", { text: w })));
  }
  setT("#n-attention", r.summary.attention);
  setT("#n-noting", r.summary.noting);
  setT("#n-standard", r.summary.standard);
  setT("#n-attention-pending", r.summary.attention_pending ? t("attention_pending_note", { n: r.summary.attention_pending }) : "", !r.summary.attention_pending);
  setT("#gate", r.gate.text);
  const wl = $("#which-law");
  if (wl && r.which_law) {
    wl.hidden = false;
    setT("#wl-applies", r.which_law.applies_line || "");
    setT("#wl-why", r.which_law.why_line || "");
    setT("#wl-rent-src", r.which_law.rent_source_note || "");
    $("#wl-still").replaceChildren(...(r.which_law.still_applies || []).map(a => el("li", { text: `${a.act} (${a.sections})` })));
  }
  setT("#n-notes", r.summary.notes ? t("vague_notes", { n: r.summary.notes }) : "");
  setT("#n-gaps", r.summary.gaps_count ? t("gaps_summary", { n: r.summary.gaps_count }) : "");
  const gb = $("#gaps-block");
  if (gb) {
    const gaps = r.gaps || [];
    gb.hidden = !gaps.length;
    $("#gaps-heading").textContent = r.gaps_heading || t("gaps_title");
    $("#gaps-note").textContent = r.gaps_note || t("gaps_missing_note");
    $("#gaps-list").replaceChildren(...gaps.map(g => el("li", {},
      el("strong", { text: g.title }),
      g.status_note ? el("div", { class: "muted", text: g.status_note }) : null,
      el("p", { text: g.why_it_matters }),
      el("p", {}, el("em", { text: t("ask") + ": " }), g.ask),
      ...(g.see_also || []).map(ci => el("span", { class: "chip muted", text: `${t("related_provision")}: ${ci.title || ci.id}` })),
    )));
  }
  const probs = [...(state.warnings || []), ...r.problems];
  if (state.lang !== "en" && r.language !== state.lang) probs.unshift(t("translation_unavailable", { lang: LANGS[state.lang] }));
  if (r.scope_note) probs.unshift(r.scope_note);
  $("#problems").replaceChildren(...probs.map(p => el("li", { text: p })));
  renderConfirmFacts(r);
  renderPriorities(r);
  renderReceipt(r);

  const k = r.key_facts, dl = $("#facts"), rows = [];
  const add = (label, value) => rows.push(el("dt", { text: label }), el("dd", { text: value }));
  add(t("f_rent"), money(k.monthly_rent));
  add(t("f_deposit"), money(k.deposit) + (k.deposit_months ? ` (${t("f_deposit_months", { n: k.deposit_months })})` : ""));
  if (k.start_date || k.end_date) add(t("f_dates"), `${fmtDate(k.start_date)} – ${fmtDate(k.end_date)}`);
  add(t("f_lock_in"), k.lock_in_months ? t("months", { n: k.lock_in_months }) : t("not_stated"));
  const days = v => (v || v === 0) ? t("days", { n: v }) : t("not_stated");
  add(t("f_notice"), t("f_notice_value", { t: days(k.tenant_notice_days), l: days(k.landlord_notice_days) }));
  add(t("f_increase"), k.escalation_pct ? `${k.escalation_pct}%` : t("not_stated"));
  add(t("f_renewal"), k.renewal ? t(`renewal_${k.renewal}`) : t("not_stated"));
  dl.replaceChildren(...rows);

  const mb = $("#money-block");
  if (mb) {
    const ml = r.money || [];
    mb.hidden = !ml.length;
    $("#money-note").textContent = r.money_note || t("money_note");
    $("#money-list").replaceChildren(...ml.map(m => {
      const valText = m.unit === "months" ? t("months", { n: m.amount }) : money(m.amount);
      const src = m.source_clause ? ` · ${t("clause_n", { n: m.source_clause })}` : "";
      const sched = (m.yearly_schedule || []).length
        ? el("div", { class: "muted", text: m.yearly_schedule.map(s => `Y${s.year}: ${money(s.monthly_rent)}`).join(" · ") })
        : null;
      return el("details", { class: "money-item" },
        el("summary", {}, el("span", { text: m.label + " " }), el("strong", { text: valText })),
        el("div", { class: "muted" }, `${t("money_formula")}: ${m.formula}${src}`),
        m.note ? el("div", { class: "muted", text: m.note }) : null,
        sched,
      );
    }));
  }

  const dbBlock = $("#dates-block");
  if (dbBlock) {
    const dlList = r.dates || [];
    dbBlock.hidden = !dlList.length;
    $("#dates-body").replaceChildren(...dlList.map(d => el("tr", {},
      el("th", { text: d.title }),
      el("td", { text: fmtDate(d.date) }),
      el("td", { class: "muted", text: d.arithmetic }),
    )));
    const calLink = $("#add-calendar");
    if (calLink) {
      calLink.href = `api/reports/${state.job}/calendar.ics?lang=${state.lang}`;
      calLink.download = `rentright-${state.job}.ics`;
    }
    const copyDatesBtn = $("#copy-dates");
    if (copyDatesBtn) {
      copyDatesBtn.onclick = () => {
        const lines = dlList.map(d => `${d.title}: ${d.date} (${d.arithmetic})`);
        navigator.clipboard?.writeText(lines.join("\n"));
      };
    }
  }

  const mythBlock = $("#myths-block");
  if (mythBlock) {
    const ml = r.myths || [];
    mythBlock.hidden = !ml.length;
    $("#myths-list").replaceChildren(...ml.map(mc => el("li", {},
      el("strong", { text: mc.claim }),
      el("p", { text: mc.verdict_text }),
      mc.caveat ? el("p", { class: "muted", text: mc.caveat }) : null,
      ...citeNodes(mc.citations))));
  }

  if (!r.clauses.some(c => c.status === state.filter) && state.filter !== "all") state.filter = r.summary.attention ? "attention" : r.summary.noting ? "noting" : "all";
  renderClauses();
  if (window.renderNegotiation) window.renderNegotiation(r);
  $("#whatsapp").href = "#";
  $("#sheet").href = `api/reports/${state.job}/share`;
  if ($("#print-report")) $("#print-report").href = `api/reports/${state.job}/print?lang=${state.lang}`;
  if ($("#print-large-report")) $("#print-large-report").href = `api/reports/${state.job}/print?lang=${state.lang}&large=1`;
  state.priorityText = (r.priorities || []).map(p => `${p.rank}. ${p.title} (${p.label_text}${p.number_involved ? " — " + p.number_involved : ""})`).join("\n");
  fetch(`api/reports/${state.job}/share.txt?lang=${state.lang}`).then(x => x.text()).then(txt => {
    state.shareText = txt;
    $("#whatsapp").href = "https://wa.me/?text=" + encodeURIComponent(txt);
    if ($("#email-self")) {
      $("#email-self").href = "mailto:?subject=" + encodeURIComponent("RentRight: questions before signing") + "&body=" + encodeURIComponent(txt);
    }
  });
}

function renderConfirmFacts(r) {
  const card = $("#confirm-facts-card"), list = $("#confirm-facts-list");
  if (!card || !list) return;
  const k = r.key_facts || {}, srcs = r.fact_sources || {};
  const confirmFields = new Set((r.confirm_items || []).map(x => x.field));
  if (r.rent_conflict) confirmFields.add("monthly_rent");
  const editedSet = new Set((r.edited_facts || []).map(x => x.field));
  const fMo = v => v != null ? t("months", { n: v }) : t("not_stated");
  const fDay = v => v != null ? t("days", { n: v }) : t("not_stated");
  const rowsSpec = [
    ["monthly_rent", "rent", "f_rent", money, "number"],
    ["deposit", "deposit", "f_deposit", money, "number"],
    ["start_date", "term", "f_start_date", v => v ? fmtDate(v) : t("not_stated"), "date"],
    ["term_months", "term", "f_term_months", fMo, "number"],
    ["lock_in_months", "lock_in", "f_lock_in", fMo, "number"],
    ["tenant_notice_days", "notice", "f_tenant_notice", fDay, "number"],
    ["landlord_notice_days", "notice", "f_landlord_notice", fDay, "number"],
    ["escalation_pct", "escalation", "f_increase", v => v != null ? `${v}%` : t("not_stated"), "number"],
  ];
  card.hidden = false;
  list.replaceChildren(...rowsSpec.map(([field, srcKey, lbl, fmt, type]) => {
    const val = k[field], isWarn = confirmFields.has(field), isEdited = editedSet.has(field), cIdx = srcs[srcKey];
    const boxes = cIdx !== undefined ? (state.data.boxes[`c${cIdx}`] || null) : null;
    const inp = el("input", { name: `edit_${field}`, type, value: val != null ? String(val) : "" });
    const errMsg = el("span", { class: "error", hidden: true });
    const editorWrap = el("div", { class: "confirm-row", hidden: true },
      inp,
      el("button", {
        type: "button", class: "btn primary", "data-save-field": field, text: t("save_btn"),
        onclick: async () => {
          errMsg.hidden = true;
          const raw = inp.value.trim();
          const parsed = raw === "" ? null : (type === "date" ? raw : Number(raw));
          const res = await fetch(`api/reports/${state.job}/facts?lang=${state.lang}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ [field]: parsed }) });
          const j = await res.json().catch(() => ({}));
          if (!res.ok) { errMsg.textContent = (j.error && j.error.message) || `Error ${res.status}`; errMsg.hidden = false; return; }
          state.data.report = j.report;
          renderReport();
        },
      }),
      el("button", { type: "button", class: "btn", text: t("cancel_btn"), onclick: () => { editorWrap.hidden = true; } }),
      errMsg);
    return el("details", { class: `confirm-item ${isWarn ? "confirm-warn" : ""}`, open: isWarn },
      el("summary", {}, el("strong", { text: `${t(lbl)}: ` }), el("span", { text: fmt(val) }), isEdited ? el("span", { class: "edited-badge", text: t("edited_by_you") }) : null),
      el("div", { class: "row-tools" },
        cIdx !== undefined ? el("button", { type: "button", class: "btn", text: boxes ? t("show_on_page") : t("clause_n", { n: cIdx }), onclick: () => boxes ? showPage(boxes) : jumpToClause(cIdx) }) : null,
        el("button", { type: "button", class: "btn", "data-edit-field": field, text: t("edit_btn"), onclick: () => { editorWrap.hidden = !editorWrap.hidden; } })),
      editorWrap);
  }));
}

function renderReceipt(r) {
  const det = $("#safety-receipt");
  const body = $("#receipt-body");
  if (!det || !body || !r.receipt) return;
  const rc = r.receipt;
  det.open = !!state.isDemo;
  const rcRev = $("#reviewer-controls");
  if (rcRev) rcRev.hidden = !state.isDemo;
  const maskParts = Object.entries(rc.masking_counts || {}).map(([k, v]) => `${k}: ${v}`);
  const reasonParts = Object.entries(rc.blocked_reason_counts || {}).map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`);
  body.replaceChildren(
    el("p", { text: `${rc.model_name} (${rc.runtime_location})` }),
    el("p", { text: maskParts.length ? `Masked before model: ${maskParts.join(", ")}` : "Masked before model: 0" }),
    el("p", { text: `Suggestions generated: ${rc.suggestions_generated}` }),
    el("p", { text: t("receipt_blocked", { n: rc.blocked_count }) + (reasonParts.length ? ` (${reasonParts.join(", ")})` : "") }),
    el("p", { text: t("receipt_citations", { n: rc.citations_shown }) }),
    el("p", { text: t("receipt_quotes", { n: rc.quotes_verified }) }),
    el("p", { class: "muted", text: t("lawset_ver_label", { v: rc.lawset_version }) }),
    el("h4", { text: t("receipt_not_checked") }),
    el("ul", {}, ...(rc.not_checked || []).map(x => el("li", { text: x }))),
  );
}

async function openHelp() {
  show("help");
  const box = $("#help-body");
  if (!box) return;
  box.textContent = "…";
  const d = await fetch("api/help").then(x => x.json()).catch(() => null);
  if (!d) { box.textContent = "Could not load help contacts."; return; }
  const out = [];
  for (const c of d.contacts || []) {
    out.push(el("div", { class: "block" },
      el("h2", { text: c.name }),
      c.tel_href ? el("p", {}, el("a", { class: "btn primary", href: c.tel_href, text: `Call ${c.phone}` })) : null,
      c.address ? el("p", { text: c.address }) : null,
      c.hours ? el("p", { class: "muted", text: c.hours }) : null,
      el("p", { class: "muted" },
        `checked on ${c.last_checked} · `,
        el("a", { href: c.source_url, target: "_blank", rel: "noopener", text: "Official website" }))));
  }
  if (d.eligibility_statement) out.push(el("p", {}, d.eligibility_statement));
  if ((d.what_to_bring || []).length) {
    out.push(el("h2", { text: "What to bring" }), el("ul", {}, ...d.what_to_bring.map(x => el("li", { text: x }))));
  }
  box.replaceChildren(...out);
}

async function openEvidence() {
  show("evidence");
  const box = $("#evidence-body");
  if (!box) return;
  box.textContent = "…";
  const d = await fetch("api/evidence").then(x => x.json()).catch(() => null);
  if (!d) { box.textContent = "Could not load evidence."; return; }
  const parts = [];
  if (!d.available) {
    parts.push(el("p", { class: "warn", text: "No evaluation summary file found yet." }));
    parts.push(el("p", { text: d.how_to || "Run: python eval/run_eval.py --mode fake" }));
  } else if (d.summary) {
    const s = d.summary;
    const pct = v => typeof v === "number" ? `${Math.round(v * 100)}%` : String(v ?? "n/a");
    parts.push(el("ul", {},
      el("li", { text: `Seeded-issue recall: ${pct(s.seeded_issue_recall)}` }),
      el("li", { text: `Clean-control false-positive rate: ${pct(s.clean_control_fp_rate)}` }),
      el("li", { text: `Hallucinated citations (RentRight): ${s.hallucinated_citations ?? 0}` }),
      el("li", { text: `Masking recall on PII golden set: ${pct(s.masking_recall)}` }),
    ));
    if (s.layer_counts) {
      parts.push(el("p", { class: "muted", text: "Tests per layer: " + Object.entries(s.layer_counts).map(([k, v]) => `${k}: ${v}`).join(" · ") }));
    }
  }
  if (d.hallucinated_citations_invariant) parts.push(el("p", { text: `Invariant: ${d.hallucinated_citations_invariant}` }));
  const bc = d.baseline_comparison;
  if (bc && bc.filled_rows) {
    parts.push(el("h2", { text: "Human-recorded chatbot comparison" }));
    parts.push(el("ul", {}, ...Object.entries(bc.by_system || {}).map(([sys, c]) => el("li", { text: `${sys}: ${c.correct}/${c.total} correct, ${c.invented} invented, ${c.wrong_law} wrong_law, ${c.misgrounded} misgrounded` }))));
  }
  if (d.coverage) parts.push(el("p", { class: "muted", text: `Coverage: ${d.coverage.total} provisions (${d.coverage.review_required} awaiting verification, ${d.coverage.kra_gated} KRA-gated).` }));
  box.replaceChildren(...parts);
}

async function toggleReviewerView() {
  const panel = $("#reviewer-panel");
  if (!panel) return;
  panel.hidden = !panel.hidden;
  if (panel.hidden) return;
  const d = await fetch("api/baseline").then(x => x.json()).catch(() => ({ entries: [] }));
  const entries = d.entries || [];
  if (!entries.length) {
    panel.replaceChildren(el("p", { class: "muted", text: t("reviewer_empty") }));
    return;
  }
  panel.replaceChildren(...entries.map(it => el("div", { class: "block" },
    el("strong", { text: it.prompt || it.id }),
    el("p", { text: `Plain chatbot output: ${it.baseline_answer}` }),
  )));
}

function renderPriorities(r) {
  const blk = $("#priorities-block");
  const list = $("#priorities-list");
  if (!blk || !list) return;
  const items = r.priorities || [];
  blk.hidden = !items.length;
  list.replaceChildren(...items.map(p => el("li", {},
    el("button", {
      type: "button", class: "cite-btn",
      text: `${p.title}${p.number_involved ? ` (${p.number_involved})` : ""}`,
      onclick: () => {
        if (p.clause_index !== null && p.clause_index !== undefined) jumpToClause(p.clause_index);
      },
    }),
    el("span", { class: "muted", text: ` — ${p.label_text}` }),
  )));
}

function jumpToClause(clauseIdx) {
  state.filter = "all";
  state.search = "";
  if ($("#clause-search")) $("#clause-search").value = "";
  renderClauses(true);
  const li = $(`#clause-item-${clauseIdx}`);
  if (li) {
    const det = li.querySelector("details");
    if (det) det.open = true;
    li.scrollIntoView({ block: "center" });
  }
}

let _clauseObserver = null;
function renderClauses(renderAll = false) {
  const r = state.data.report;
  $$(".filters button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.filter === state.filter)));
  const q = (state.search || "").trim().toLowerCase();
  const list = r.clauses.filter(c => {
    if (c.kind === "end") return false;
    if (state.filter !== "all" && c.status !== state.filter) return false;
    if (q) {
      const hay = `${c.text} ${c.original_text || ""} ${(c.flags || []).map(f => f.message).join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const enMap = new Map((r.en_clauses || []).map(ec => [ec.index, ec]));
  const ul = $("#clauses");
  const more = $("#clauses-more");
  if (_clauseObserver) { _clauseObserver.disconnect(); _clauseObserver = null; }
  const step = renderAll ? list.length : 8;
  let shown = Math.min(list.length, step);
  ul.replaceChildren(...list.slice(0, shown).map(c => clauseItem(c, enMap.get(c.index) || null)));
  if (more) {
    more.hidden = shown >= list.length;
    if (!more.hidden) {
      more.textContent = `+${list.length - shown}`;
      const appendBatch = () => {
        const next = list.slice(shown, shown + 8).map(c => clauseItem(c, enMap.get(c.index) || null));
        shown += next.length;
        ul.append(...next);
        if (shown >= list.length) {
          if (_clauseObserver) _clauseObserver.disconnect();
          more.hidden = true;
        } else {
          more.textContent = `+${list.length - shown}`;
        }
      };
      more.onclick = appendBatch;
      if (window.IntersectionObserver) {
        _clauseObserver = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) appendBatch(); });
        _clauseObserver.observe(more);
      }
    }
  }
  state.nextFlagPtr = -1;
}

function openModal(dlg) {
  if (!dlg) return;
  const trigger = document.activeElement;
  if (!dlg._trapped) {
    dlg._trapped = true;
    dlg.addEventListener("keydown", e => {
      if (e.key !== "Tab") return;
      const focusables = $$("button:not([hidden]):not(:disabled),a[href]:not([hidden]),input:not([hidden]),[tabindex]:not([tabindex='-1'])", dlg).filter(x => x.offsetParent !== null);
      if (!focusables.length) return;
      const first = focusables[0], last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });
  }
  dlg.addEventListener("close", () => { if (trigger && trigger.focus) trigger.focus(); }, { once: true });
  dlg.showModal();
  const f0 = $("button:not([hidden]),a[href]:not([hidden])", dlg);
  if (f0) f0.focus();
}

function sevIcon(key) {
  if (key === "attention" || key === "CONFLICTS_WITH_BINDING_LAW") return "⚠";
  if (key === "noting" || key === "ONE_SIDED_VS_REFERENCE" || key.startsWith("DEPARTS_")) return "◆";
  if (key === "note") return "•";
  return "✓";
}

function openProvenance(titleText, bodyText) {
  const dlg = $("#provenance-dlg");
  if (!dlg) return;
  if ($("#provenance-title")) $("#provenance-title").textContent = titleText;
  if ($("#provenance-body")) $("#provenance-body").textContent = bodyText;
  openModal(dlg);
}

function clauseItem(c, enItem = null) {
  const title = c.kind === "preamble" ? t("preamble") : t(`cat_${c.category}`);
  const shown = c.original_text || c.text;
  const first = shown.replace(CLAUSE_NUMBER, "").slice(0, 120);
  const statusText = c.flags.length ? c.flags[0].label_text : c.status === "note" ? t("status_note") : t("status_standard");
  const enPanel = (state.lang !== "en" && enItem)
    ? el("div", { class: "bilingual-en", lang: "en", hidden: true },
        el("p", { text: enItem.text }),
        ...(enItem.flags || []).map(ef => el("p", { class: "muted", text: `${ef.label_text}: ${ef.what_it_says} — ${ef.ask}` })))
    : null;
  const docWrap = el("div", { class: "bilingual-wrap" }, docText(c), enPanel);
  const sum = el("summary", { "aria-expanded": "false" },
    el("span", { class: `dot ${c.status}`, "aria-hidden": "true" }),
    el("span", { class: "sev-icon", "aria-hidden": "true", text: sevIcon(c.status) }),
    el("span", {}, el("span", { class: "c-title", text: title }), el("span", { class: "c-first", text: first })),
    el("span", { class: "c-num", text: c.number ? t("clause_n", { n: c.number }) : "" }));
  const d = el("details", { ontoggle: () => sum.setAttribute("aria-expanded", String(d.open)) },
    sum,
    el("div", { class: "card" },
      c.flags.length ? null : el("p", { class: "muted", text: statusText }),
      c.original_text ? el("p", { class: "muted", text: t("translated_note") }) : null,
      c.needs_manual_review ? el("p", { class: "warn", text: t("manual_review") }) : null,
      enPanel ? el("div", { class: "row-tools" },
        el("button", {
          type: "button", class: "btn bilingual-toggle", text: t("bilingual_toggle"),
          onclick: () => {
            enPanel.hidden = !enPanel.hidden;
            docWrap.classList.toggle("split", !enPanel.hidden);
          },
        })) : null,
      docWrap,
      c.notes.length ? el("div", {}, el("h4", { text: t("vague_title") }),
        el("ul", { class: "notes" }, c.notes.map(n => el("li", {}, el("b", { text: `“${n.phrase}” ` }), n.why)))) : null,
      c.flags.map((f, j) => flagBlock(c, f, j)),
      !c.flags.length && state.data.boxes[`c${c.index}`] ? el("div", { class: "row-tools" },
        el("button", { type: "button", class: "btn", text: t("show_on_page"), onclick: () => showPage(state.data.boxes[`c${c.index}`]) })) : null));
  return el("li", { id: `clause-item-${c.index}`, class: c.flags.length ? "has-flags" : "" }, d);
}

function docText(c) {
  const box = el("div", { class: "doc", lang: c.original_text ? (c.source_language || "en") : "en" });
  if (c.original_text) { box.textContent = c.original_text; return box; }
  const ranges = [
    ...c.flags.filter(f => f.span).map(f => ({ s: f.span[0], e: f.span[1], kind: "mark" })),
    ...c.notes.map(n => ({ s: n.span[0], e: n.span[1], kind: "vague", title: n.why })),
  ].sort((a, b) => a.s - b.s || b.e - a.e);
  let pos = 0;
  for (const r of ranges) {
    if (r.s < pos) continue;
    box.append(c.text.slice(pos, r.s));
    box.append(r.kind === "mark" ? el("mark", { text: c.text.slice(r.s, r.e) })
      : el("span", { class: "vague", title: r.title, text: c.text.slice(r.s, r.e) }));
    pos = r.e;
  }
  box.append(c.text.slice(pos));
  return box;
}

function flagBlock(c, f, j) {
  const boxes = state.data.boxes[`f${c.index}-${j}`] || state.data.boxes[`c${c.index}`];
  const lVer = (state.data.report.model && state.data.report.model.lawset_version) || "";
  const isRule = f.source !== "llm";
  return el("div", { class: "flag" },
    el("button", { type: "button", class: `label ${f.label}`, onclick: () => openLegend() },
      el("span", { class: "sev-icon", "aria-hidden": "true", text: sevIcon(f.label) }),
      f.label_text),
    el("div", { class: "prov-row" },
      el("button", {
        type: "button", class: "prov-chip",
        text: t(isRule ? "prov_checked_rule" : "prov_checked_llm"),
        onclick: () => openProvenance(t(isRule ? "prov_checked_rule" : "prov_checked_llm"), t(isRule ? "prov_explain_rule" : "prov_explain_llm")),
      }),
      el("button", {
        type: "button", class: "prov-chip",
        text: t(f.verification_pending ? "prov_pending" : "prov_verified"),
        onclick: () => openProvenance(t(f.verification_pending ? "prov_pending" : "prov_verified"), t(f.verification_pending ? "prov_explain_pending" : "prov_explain_verified")),
      })),
    f.verification_pending ? el("p", { class: "muted", text: f.verification_note || t("pending_lawyer_note") }) : null,
    el("h4", { text: t("what") }), el("p", { text: f.explanation.what_it_says }),
    el("h4", { text: t("why") }), el("p", { text: f.explanation.why_it_matters }),
    el("h4", { text: t("ask") }), el("p", { class: "ask-q", text: f.explanation.ask }),
    el("h4", { text: t("based_on") }),
    citeList(f.citations),
    lVer ? el("div", { class: "lawset-foot", text: t("lawset_ver_label", { v: lVer }) }) : null,
    el("div", { class: "row-tools" },
      boxes && boxes.length ? el("button", { type: "button", class: "btn", text: t("show_on_page"), onclick: () => showPage(boxes) }) : null));
}

/* ---------- dialogs ---------- */
const fetchJ = (u, o) => fetch(u, o).then(x => x.json()).catch(() => null);
const citeNodes = arr => (arr || []).map(ci => ci.kind === "law"
  ? el("button", { type: "button", class: "cite-btn", text: ci.title, onclick: () => openLaw(ci) })
  : el("span", { class: "ref-note", text: t("reference_pattern") }));
const citeList = arr => (arr || []).length ? el("ul", { class: "cites" }, arr.map(ci => el("li", { lang: "en" },
  ci.kind === "law" ? el("button", { type: "button", class: "cite-btn", text: ci.title, onclick: () => openLaw(ci) }) : el("span", { class: "ref-note", text: t("reference_pattern") }),
  ci.verify ? el("span", { class: "tag", text: t("verify") }) : null))) : null;

async function openLaw(ci) {
  const d = $("#law");
  setT("#law-title", ci.title);
  setT("#law-body", "…");
  const src = $("#law-source");
  src.hidden = !ci.source_url;
  if (ci.source_url) src.href = ci.source_url;
  openModal(d);
  const r = await fetchJ(`api/law/${encodeURIComponent(ci.id)}`) || {};
  const body = $("#law-body");
  const out = [];
  if (r.review_required) out.push(el("p", { class: "tag", text: "Needs lawyer verification" }));
  if (r.rule) out.push(el("h4", { text: "RentRight's verified summary" }), el("p", { text: r.rule }));
  if (r.text) out.push(el("h4", { text: "Official section text" }), el("pre", { class: "law-official", text: r.text }));
  if (!r.rule && !r.text) out.push(el("p", { text: t("law_missing") }));
  body.replaceChildren(...out);
  if (r.source_url) { src.hidden = false; src.href = r.source_url; }
}

function openLegend() {
  const keys = [
    "CONFLICTS_WITH_BINDING_LAW",
    "ONE_SIDED_VS_REFERENCE",
    "DEPARTS_FROM_LEGAL_DEFAULT",
    "DEPARTS_FROM_BENCHMARK",
  ];
  const dl = $("#legend-body");
  if (dl) {
    const items = [];
    for (const k of keys) {
      items.push(el("dt", { text: k }), el("dd", { text: t(`legend_${k}`) }));
    }
    dl.replaceChildren(...items);
  }
  const dlg = $("#legend");
  if (dlg) openModal(dlg);
}

function showPage(boxes) {
  const page = boxes[0].page, p = state.data.pages.find(x => x.index === page);
  if (!p || !p.image) return;
  $("#page-img").src = "data:image/jpeg;base64," + p.image;
  $("#page-marks").replaceChildren(...boxes.filter(b => b.page === page).map(b => el("span", {
    style: `left:${b.x * 100}%;top:${b.y * 100}%;width:${b.w * 100}%;height:${b.h * 100}%`,
  })));
  openModal($("#pageview"));
  setTimeout(() => { const m = $("#page-marks span"); if (m) m.scrollIntoView({ block: "center" }); }, 50);
}

/* ---------- share, ask, delete ---------- */
function copy(text) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  const ta = el("textarea", { style: "position:fixed;opacity:0" });
  ta.value = text; document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove();
  return Promise.resolve();
}

async function ask(ev) {
  ev.preventDefault();
  const q = ev.target.q.value.trim();
  if (!q) return;
  const box = $("#answer");
  box.hidden = false; box.textContent = "…";
  const res = await fetch("api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ job_id: state.job, question: q, lang: state.lang }) });
  const a = await res.json().catch(() => ({}));
  if (!res.ok) { box.textContent = a.error || `Error ${res.status}`; return; }
  box.replaceChildren(...[
    a.false_premise ? el("p", { class: "correction", text: t("correction") }) : null,
    !a.answerable ? el("p", { class: "warn", text: t("cannot_tell") }) : null,
    el("p", { text: a.answer }),
    ...(a.evidence || []).map(e => el("blockquote", { lang: "en", text: `${t("clause_n", { n: e.clause })}: “${e.text}”` })),
    citeList(a.citations)].filter(Boolean));
}

async function del() {
  if (state.job) await fetch(`api/reports/${state.job}`, { method: "DELETE" });
  alert(t("deleted"));
  await clearAllLocal();
}

async function clearAllLocal() {
  state.pages.forEach(p => p.url && URL.revokeObjectURL(p.url));
  Object.assign(state, { pages: [], job: null, data: null, filter: "attention", isDemo: false });
  $("#text").value = ""; $("#questions").reset(); $("#answer").hidden = true;
  if ($("#exact-year")) $("#exact-year").hidden = true;
  if ($("#demo-badge")) $("#demo-badge").hidden = true;
  clearFieldErrors();
  clearSession();
  await idbClearPages();
  renderThumbs();
  updatePasteCount();
  updateAreaHint();
  show("start");
}

function restart() { return clearAllLocal(); }

async function loadMythChips() {
  const wrap = $("#myth-chips");
  if (!wrap) return;
  const r = await fetch(`api/myths?lang=${state.lang}`).then(x => x.json()).catch(() => ({ myths: [] }));
  wrap.replaceChildren(...(r.myths || []).map(m => el("button", {
    type: "button", class: "chip", text: m.claim, onclick: () => {
      const box = $("#myth-answer");
      renderMythResult({ matched: true, ...m }, box);
    },
  })));
}

function renderMythResult(d, box) {
  box.hidden = false;
  if (d.matched) {
    box.replaceChildren(...[
      el("p", {}, el("strong", { text: d.claim })),
      el("p", { text: d.verdict_text }),
      d.verified_as_of ? el("p", { class: "muted", text: t("verified_as_of", { v: d.verified_as_of }) }) : null,
      d.caveat ? el("p", { class: "muted", text: d.caveat }) : null,
      citeList(d.citations),
    ].filter(Boolean));
  } else if (d.fallback_ask) {
    box.replaceChildren(el("p", { text: d.fallback_ask.answer }));
  } else {
    box.replaceChildren(el("p", { class: "muted", text: d.message || t("cannot_tell") }));
  }
}

async function checkMyth(ev) {
  ev.preventDefault();
  const claim = ev.target.claim.value.trim();
  if (!claim) return;
  const box = $("#myth-answer");
  box.hidden = false; box.textContent = "…";
  const res = await fetch("api/myths/check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ claim, job_id: state.job, lang: state.lang }),
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) { box.textContent = (d.error && d.error.message) || `Error ${res.status}`; return; }
  renderMythResult(d, box);
}

async function runDemoSample() {
  const res = await fetch("api/demo").catch(() => null);
  if (!res || !res.ok) return;
  const d = await res.json().catch(() => null);
  if (!d || !d.text) return;
  state.isDemo = true;
  state.pages.forEach(p => p.url && URL.revokeObjectURL(p.url));
  state.pages = [];
  renderThumbs();
  selectTab("paste");
  $("#text").value = d.text;
  updatePasteCount();
  if ($("#demo-badge")) $("#demo-badge").hidden = false;
  $("select[name=area]").value = d.area || "bengaluru";
  const rExact = $("input[name=age][value=exact]");
  if (rExact && $("#exact-year")) {
    rExact.checked = true;
    $("#exact-year").hidden = false;
    $("#exact-year").value = String(d.year || "2019");
  }
  updateAreaHint();
  await submitCore($("#questions"));
}

/* ---------- wiring ---------- */
document.addEventListener("DOMContentLoaded", async () => {
  const on = (s, ev, fn) => { const n = $(s); if (n) n.addEventListener(ev, fn); };
  on("#lang-select", "change", e => { loadLang(e.target.value); loadMythChips(); });
  $$("#input-tabs [data-tab]").forEach(b => b.addEventListener("click", () => selectTab(b.dataset.tab)));
  on("#camera", "change", e => { addFiles(e.target.files); e.target.value = ""; });
  on("#files", "change", e => { addFiles(e.target.files); e.target.value = ""; });
  const ab = $("#add-block");
  if (ab) {
    ab.addEventListener("dragover", e => { e.preventDefault(); ab.classList.add("drop-active"); });
    ab.addEventListener("dragleave", () => ab.classList.remove("drop-active"));
    ab.addEventListener("drop", e => { e.preventDefault(); ab.classList.remove("drop-active"); if (e.dataTransfer?.files?.length) addFiles(e.dataTransfer.files); });
  }
  on("#text", "input", () => { updatePasteCount(); saveSession(); });
  on("#paste-btn", "click", async () => { try { const clip = await navigator.clipboard.readText(); if (clip) { $("#text").value = clip; updatePasteCount(); saveSession(); } } catch (e) {} });
  on("#demo-btn", "click", runDemoSample);
  on("#reviewer-toggle", "click", toggleReviewerView);
  on("#evidence-back", "click", () => { history.pushState(null, "", "./"); show("start"); });
  on("#help-back", "click", () => { history.pushState(null, "", "./"); show("start"); });
  $$("[data-nav=evidence]").forEach(a => a.addEventListener("click", e => { e.preventDefault(); history.pushState(null, "", "evidence"); openEvidence(); }));
  $$("[data-nav=help]").forEach(a => a.addEventListener("click", e => { e.preventDefault(); history.pushState(null, "", "help"); openHelp(); }));
  $$("[data-nav=condition]").forEach(a => a.addEventListener("click", e => { e.preventDefault(); history.pushState(null, "", "condition"); show("condition"); window.openCondition?.(); }));
  $$("[data-nav=compare]").forEach(a => a.addEventListener("click", e => { e.preventDefault(); history.pushState(null, "", "compare"); show("compare"); window.openCompare?.(); }));
  on("#clear-device", "click", clearAllLocal);
  on("#retry-same", "click", () => {
    if (state.job) { const j = state.job; state.job = null; fetch(`api/jobs/${j}/cancel`, { method: "POST" }).catch(() => {}); }
    submitCore($("#questions"));
  });
  $$("input[name=age]").forEach(r => r.addEventListener("change", () => {
    const ey = $("#exact-year");
    if (ey) ey.hidden = !$("input[name=age][value=exact]")?.checked;
    saveSession();
  }));
  const rentInput = $("input[name=rent]");
  if (rentInput) {
    rentInput.addEventListener("blur", () => { const d = rentInput.value.replace(/[^0-9]/g, ""); if (d) rentInput.value = "₹" + Number(d).toLocaleString("en-IN"); saveSession(); });
    rentInput.addEventListener("focus", () => { rentInput.value = rentInput.value.replace(/[^0-9]/g, ""); });
    rentInput.addEventListener("input", saveSession);
  }
  on("select[name=area]", "change", () => { updateAreaHint(); saveSession(); });
  $$("input[name=use]").forEach(r => r.addEventListener("change", saveSession));
  on("#questions", "submit", submit);
  $$("[data-filter]").forEach(b => b.addEventListener("click", () => { state.filter = b.dataset.filter; renderClauses(); $("#clauses").scrollIntoView({ block: "start" }); }));
  on("#mt-dismiss", "click", () => { state.mtDismissed[state.lang] = true; $("#mt-banner").hidden = true; });
  on("#clause-search", "input", e => { state.search = e.target.value; renderClauses(); });
  on("#expand-all", "click", () => { renderClauses(true); $$("#clauses > li details").forEach(d => { d.open = true; }); });
  on("#collapse-all", "click", () => $$("#clauses > li details").forEach(d => { d.open = false; }));
  on("#next-flagged", "click", () => {
    const flagged = $$("#clauses > li.has-flags");
    if (!flagged.length) return;
    state.nextFlagPtr = (state.nextFlagPtr + 1) % flagged.length;
    const item = flagged[state.nextFlagPtr], det = item.querySelector("details");
    if (det) det.open = true;
    item.scrollIntoView({ block: "center" });
  });
  $$("[data-action=restart]").forEach(b => b.addEventListener("click", restart));
  const setBtnCopy = (btn, key, fn) => btn && btn.addEventListener("click", async () => { await copy(fn()); btn.textContent = t("copied"); setTimeout(() => { btn.textContent = t(key); }, 1500); });
  setBtnCopy($("#copy"), "copy_questions", () => state.shareText || "");
  setBtnCopy($("#copy-priorities"), "copy_priorities", () => state.priorityText || state.shareText || "");
  on("#ask", "submit", ask);
  on("#myth-form", "submit", checkMyth);
  on("#cancel-job", "click", cancelJob);
  on("#delete", "click", del);
  window.addEventListener("beforeunload", e => { if (state.screen === "progress" && !navigator.webdriver) { e.preventDefault(); e.returnValue = ""; } });

  const browser = (navigator.language || "en").slice(0, 2);
  await loadLang(store("rr-lang") || (LANGS[browser] ? browser : "en"));

  // Restore stored pages & session answers
  const savedPages = await idbLoadPages();
  if (savedPages.length) {
    state.pages = savedPages.map(it => ({
      file: it.origBlob,
      uploadBlob: it.uploadBlob || it.origBlob,
      url: it.isImage ? URL.createObjectURL(it.uploadBlob || it.origBlob) : null,
      name: it.name,
      isImage: it.isImage,
      quality: it.quality,
    }));
    renderThumbs();
  }
  const sess = loadSession();
  if (sess) {
    if (sess.text && $("#text")) $("#text").value = sess.text;
    if (sess.rent && $("input[name=rent]")) $("input[name=rent]").value = sess.rent;
    if (sess.age) {
      const r = $(`input[name=age][value="${sess.age}"]`);
      if (r) r.checked = true;
      if ($("#exact-year")) { $("#exact-year").hidden = sess.age !== "exact"; $("#exact-year").value = sess.exact_year || ""; }
    }
    if (sess.area && $("select[name=area]")) $("select[name=area]").value = sess.area;
    if (sess.use) { const ru = $(`input[name=use][value="${sess.use}"]`); if (ru) ru.checked = true; }
    selectTab(sess.activeTab || "photos");
    updatePasteCount();
    updateAreaHint();
    if (sess.job && (sess.screen === "progress" || sess.screen === "report")) {
      state.job = sess.job;
      show("progress");
      startPolling();
    }
  } else {
    selectTab("photos");
  }
  loadMythChips();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
  await checkHealth();
  state.healthTimer = setInterval(checkHealth, 15000);
  if (window.location.pathname.endsWith("/evidence")) {
    await openEvidence();
  } else if (window.location.pathname.endsWith("/help")) {
    await openHelp();
  } else if (window.location.pathname.endsWith("/condition")) {
    show("condition");
    await window.openCondition?.();
  } else if (window.location.pathname.endsWith("/compare")) {
    show("compare");
    window.openCompare?.();
  } else if (new URLSearchParams(window.location.search).get("demo") === "1") {
    await runDemoSample();
  }
});
