"use strict";
/* RentRight web app: no build step, no external requests. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const LANGS = { en: "English", kn: "ಕನ್ನಡ", hi: "हिंदी", te: "తెలుగు", ta: "தமிழ்", ml: "മലയാളം" };
// Leading clause numbers, in ASCII or any script RentRight reads.
const CLAUSE_NUMBER = /^\s*[\d०-९௦-௯౦-౯೦-೯൦-൯]{1,2}\s*[.)]\s*/;
const LOCALES = { en: "en-IN", kn: "kn-IN", hi: "hi-IN", te: "te-IN", ta: "ta-IN", ml: "ml-IN" };
const STAGES = ["reading_pages", "finding_clauses", "checking_law", "translating"];
const state = { lang: "en", strings: {}, pages: [], job: null, data: null, filter: "attention" };

function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }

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
  $$("[data-t]").forEach(n => { n.textContent = t(n.dataset.t); });
  $$("[data-tp]").forEach(n => { n.placeholder = t(n.dataset.tp); });
  $("#lang-select").value = lang;
  store("rr-lang", lang);
  renderStages();
  if (state.data) await fetchReport();
}

function show(id) {
  $$(".screen").forEach(s => { s.hidden = s.id !== id; });
  window.scrollTo(0, 0);
}

/* ---------- pages ---------- */
function addFiles(list) {
  for (const f of list) state.pages.push({ file: f, url: f.type.startsWith("image/") ? URL.createObjectURL(f) : null });
  renderThumbs();
}

function renderThumbs() {
  const ol = $("#thumbs");
  ol.replaceChildren(...state.pages.map((p, i) => el("li", {},
    p.url ? el("img", { src: p.url, alt: t("page", { n: i + 1 }) }) : el("div", { class: "pdf", text: "PDF" }),
    el("div", { class: "num", text: t("page", { n: i + 1 }) }),
    el("div", { class: "tools" },
      el("button", { type: "button", "aria-label": t("move_up"), text: "↑", disabled: i === 0, onclick: () => move(i, -1) }),
      el("button", { type: "button", "aria-label": t("move_down"), text: "↓", disabled: i === state.pages.length - 1, onclick: () => move(i, 1) }),
      el("button", { type: "button", "aria-label": t("remove"), text: "✕", onclick: () => { state.pages.splice(i, 1); renderThumbs(); } })))));
  const c = $("#page-count");
  c.hidden = !state.pages.length;
  c.textContent = t("pages_added", { n: state.pages.length });
}

function move(i, d) {
  const p = state.pages;
  [p[i], p[i + d]] = [p[i + d], p[i]];
  renderThumbs();
}

/* ---------- submit and progress ---------- */
async function submit(ev) {
  ev.preventDefault();
  const err = $("#form-error");
  const text = $("#text").value.trim();
  if (!state.pages.length && !text) { err.textContent = t("need_input"); err.hidden = false; return; }
  err.hidden = true;
  const f = new FormData(ev.target);
  const year = new Date().getFullYear();
  const age = f.get("age");
  const body = new FormData();
  state.pages.forEach(p => body.append("files", p.file, p.file.name));
  if (text && !state.pages.length) body.append("text", text);
  body.append("rent", (f.get("rent") || "").replace(/[^0-9]/g, ""));
  body.append("year", age === "new" ? year - 5 : age === "old" ? year - 20 : "");
  body.append("area", f.get("area"));
  body.append("use", f.get("use"));
  body.append("language", state.lang);
  let res;
  try {
    res = await fetch("api/analyze", { method: "POST", body });
  } catch (e) { return fail(e.message); }
  const j = await res.json().catch(() => ({}));
  if (!res.ok) { err.textContent = (j.error && j.error.message) || j.error_message || j.error || `Error ${res.status}`; err.hidden = false; return; }
  state.job = j.job_id;
  show("progress");
  poll();
}

function renderStages(current = null, done = false) {
  const idx = STAGES.indexOf(current);
  $("#stages").replaceChildren(...STAGES.filter(s => s !== "translating" || state.lang !== "en").map((s, i) =>
    el("li", { class: done || i < idx ? "done" : i === idx ? "active" : "", text: t(`stage_${s}`) })));
}

async function poll() {
  const r = await fetch(`api/jobs/${state.job}`).then(x => x.json()).catch(() => null);
  if (!r) return setTimeout(poll, 2000);
  renderStages(r.stage, r.status === "done");
  if (r.status === "failed") return fail((r.error && r.error.message) || r.error || "Failed");
  if (r.status === "done") { state.warnings = r.warnings || []; await fetchReport(); show("report"); return; }
  setTimeout(poll, 1500);
}

function fail(msg) { $("#fail-msg").textContent = msg; show("failed"); }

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
  const db = $("#degraded-banner");
  if (db) {
    db.hidden = !r.degraded_banner;
    db.textContent = r.degraded_banner || "";
  }
  $("#n-attention").textContent = r.summary.attention;
  $("#n-noting").textContent = r.summary.noting;
  $("#n-standard").textContent = r.summary.standard;
  const ap = $("#n-attention-pending");
  if (ap) {
    ap.hidden = !r.summary.attention_pending;
    if (r.summary.attention_pending) ap.textContent = t("attention_pending_note", { n: r.summary.attention_pending });
  }
  $("#gate").textContent = r.gate.text;
  const wl = $("#which-law");
  if (wl && r.which_law) {
    wl.hidden = false;
    $("#wl-applies").textContent = r.which_law.applies_line || "";
    $("#wl-why").textContent = r.which_law.why_line || "";
    $("#wl-rent-src").textContent = r.which_law.rent_source_note || "";
    $("#wl-still").replaceChildren(
      ...(r.which_law.still_applies || []).map(a => el("li", { text: `${a.act} (${a.sections})` })),
    );
  }
  $("#n-notes").textContent = r.summary.notes ? t("vague_notes", { n: r.summary.notes }) : "";
  const ng = $("#n-gaps");
  if (ng) ng.textContent = r.summary.gaps_count ? t("gaps_summary", { n: r.summary.gaps_count }) : "";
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
      ...(mc.citations || []).map(ci => ci.kind === "law"
        ? el("button", { type: "button", class: "cite-btn", text: ci.title, onclick: () => openLaw(ci) })
        : el("span", { class: "ref-note", text: t("reference_pattern") })),
    )));
  }

  if (!r.clauses.some(c => c.status === state.filter) && state.filter !== "all") state.filter = r.summary.attention ? "attention" : r.summary.noting ? "noting" : "all";
  renderClauses();
  $("#whatsapp").href = "#";
  $("#sheet").href = `api/reports/${state.job}/share`;
  fetch(`api/reports/${state.job}/share.txt?lang=${state.lang}`).then(x => x.text()).then(txt => {
    state.shareText = txt;
    $("#whatsapp").href = "https://wa.me/?text=" + encodeURIComponent(txt);
  });
}

function renderClauses() {
  const r = state.data.report;
  $$(".filters button").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.filter === state.filter)));
  const list = r.clauses.filter(c => c.kind !== "end" && (state.filter === "all" || c.status === state.filter));
  $("#clauses").replaceChildren(...list.map(clauseItem));
}

function clauseItem(c) {
  const title = c.kind === "preamble" ? t("preamble") : t(`cat_${c.category}`);
  const shown = c.original_text || c.text;
  const first = shown.replace(CLAUSE_NUMBER, "").slice(0, 120);
  const statusText = c.flags.length ? c.flags[0].label_text : c.status === "note" ? t("status_note") : t("status_standard");
  const d = el("details", {},
    el("summary", {},
      el("span", { class: `dot ${c.status}`, "aria-hidden": "true" }),
      el("span", {}, el("span", { class: "c-title", text: title }), el("span", { class: "c-first", text: first })),
      el("span", { class: "c-num", text: c.number ? t("clause_n", { n: c.number }) : "" })),
    el("div", { class: "card" },
      c.flags.length ? null : el("p", { class: "muted", text: statusText }),
      c.original_text ? el("p", { class: "muted", text: t("translated_note") }) : null,
      c.needs_manual_review ? el("p", { class: "warn", text: t("manual_review") }) : null,
      docText(c),
      c.notes.length ? el("div", {}, el("h4", { text: t("vague_title") }),
        el("ul", { class: "notes" }, c.notes.map(n => el("li", {}, el("b", { text: `“${n.phrase}” ` }), n.why)))) : null,
      c.flags.map((f, j) => flagBlock(c, f, j)),
      !c.flags.length && state.data.boxes[`c${c.index}`] ? el("div", { class: "row-tools" },
        el("button", { type: "button", class: "btn", text: t("show_on_page"), onclick: () => showPage(state.data.boxes[`c${c.index}`]) })) : null));
  return el("li", {}, d);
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
  return el("div", { class: "flag" },
    el("button", { type: "button", class: `label ${f.label}`, text: f.label_text, onclick: () => openLegend() }),
    f.verification_pending ? el("p", { class: "muted", text: f.verification_note || t("pending_lawyer_note") }) : null,
    el("h4", { text: t("what") }), el("p", { text: f.explanation.what_it_says }),
    el("h4", { text: t("why") }), el("p", { text: f.explanation.why_it_matters }),
    el("h4", { text: t("ask") }), el("p", { class: "ask-q", text: f.explanation.ask }),
    el("h4", { text: t("based_on") }),
    el("ul", { class: "cites" }, f.citations.map(ci => el("li", { lang: "en" },
      ci.kind === "law"
        ? el("button", { type: "button", class: "cite-btn", text: ci.title, onclick: () => openLaw(ci) })
        : el("span", { class: "ref-note", text: t("reference_pattern") }),
      ci.verify ? el("span", { class: "tag", text: t("verify") }) : null))),
    el("div", { class: "row-tools" },
      boxes && boxes.length ? el("button", { type: "button", class: "btn", text: t("show_on_page"), onclick: () => showPage(boxes) }) : null));
}

/* ---------- dialogs ---------- */
async function openLaw(ci) {
  const d = $("#law");
  $("#law-title").textContent = ci.title;
  $("#law-body").textContent = "…";
  const src = $("#law-source");
  src.hidden = !ci.source_url;
  if (ci.source_url) src.href = ci.source_url;
  d.showModal();
  const r = await fetch(`api/law/${encodeURIComponent(ci.id)}`).then(x => x.json()).catch(() => ({}));
  const body = $("#law-body");
  body.replaceChildren();
  if (r.review_required) {
    body.append(el("p", { class: "tag", text: "Needs lawyer verification" }));
  }
  if (r.rule) {
    body.append(el("h4", { text: "RentRight's verified summary" }));
    body.append(el("p", { text: r.rule }));
  }
  if (r.text) {
    body.append(el("h4", { text: "Official section text" }));
    body.append(el("pre", { class: "law-official", text: r.text }));
  }
  if (!r.rule && !r.text) {
    body.append(el("p", { text: t("law_missing") }));
  }
  if (r.source_url) {
    src.hidden = false;
    src.href = r.source_url;
  }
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
  if (dlg) dlg.showModal();
}

function showPage(boxes) {
  const page = boxes[0].page, p = state.data.pages.find(x => x.index === page);
  if (!p || !p.image) return;
  $("#page-img").src = "data:image/jpeg;base64," + p.image;
  $("#page-marks").replaceChildren(...boxes.filter(b => b.page === page).map(b => el("span", {
    style: `left:${b.x * 100}%;top:${b.y * 100}%;width:${b.w * 100}%;height:${b.h * 100}%`,
  })));
  $("#pageview").showModal();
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
    (a.evidence || []).map(e => el("blockquote", { lang: "en", text: `${t("clause_n", { n: e.clause })}: “${e.text}”` })),
    a.citations && a.citations.length ? el("ul", { class: "cites" }, a.citations.map(ci => el("li", { lang: "en" },
      ci.kind === "law" ? el("button", { type: "button", class: "cite-btn", text: ci.title, onclick: () => openLaw(ci) })
        : el("span", { class: "ref-note", text: t("reference_pattern") })))) : null].flat().filter(Boolean));
}

async function del() {
  await fetch(`api/reports/${state.job}`, { method: "DELETE" });
  alert(t("deleted"));
  restart();
}

function restart() {
  state.pages.forEach(p => p.url && URL.revokeObjectURL(p.url));
  Object.assign(state, { pages: [], job: null, data: null, filter: "attention" });
  $("#text").value = ""; $("#questions").reset(); $("#answer").hidden = true;
  renderThumbs(); show("start");
}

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
      (d.citations || []).length ? el("ul", { class: "cites" }, d.citations.map(ci => el("li", { lang: "en" },
        ci.kind === "law"
          ? el("button", { type: "button", class: "cite-btn", text: ci.title, onclick: () => openLaw(ci) })
          : el("span", { class: "ref-note", text: t("reference_pattern") })))) : null,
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

/* ---------- wiring ---------- */
document.addEventListener("DOMContentLoaded", async () => {
  $("#lang-select").addEventListener("change", e => { loadLang(e.target.value); loadMythChips(); });
  $("#camera").addEventListener("change", e => { addFiles(e.target.files); e.target.value = ""; });
  $("#files").addEventListener("change", e => { addFiles(e.target.files); e.target.value = ""; });
  $("#questions").addEventListener("submit", submit);
  $$("[data-filter]").forEach(b => b.addEventListener("click", () => { state.filter = b.dataset.filter; renderClauses(); $("#clauses").scrollIntoView({ block: "start" }); }));
  $$("[data-action=restart]").forEach(b => b.addEventListener("click", restart));
  $("#copy").addEventListener("click", async () => { await copy(state.shareText || ""); $("#copy").textContent = t("copied"); setTimeout(() => { $("#copy").textContent = t("copy_questions"); }, 1500); });
  $("#ask").addEventListener("submit", ask);
  if ($("#myth-form")) $("#myth-form").addEventListener("submit", checkMyth);
  $("#delete").addEventListener("click", del);
  const browser = (navigator.language || "en").slice(0, 2);
  await loadLang(store("rr-lang") || (LANGS[browser] ? browser : "en"));
  loadMythChips();
});
