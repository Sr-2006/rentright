"use strict";
/* Negotiation kit renderer & Request-for-changes builder (WP-24). */
window.renderNegotiation = function renderNegotiation(r) {
  const blk = document.getElementById("neg-block");
  const list = document.getElementById("neg-list");
  if (!blk || !list) return;
  const items = r.negotiation || [];
  blk.hidden = !items.length;
  if (!items.length) return;

  const $ = (s) => document.querySelector(s);
  const msgEn = $("#neg-msg-en");
  const msgTr = $("#neg-msg-tr");
  const outWrap = $("#neg-compiled");
  const copyBtn = $("#neg-copy");
  const waBtn = $("#neg-wa");
  if (outWrap) outWrap.hidden = true;
  if (copyBtn) copyBtn.hidden = true;
  if (waBtn) waBtn.hidden = true;

  list.replaceChildren(...items.map((it, idx) => {
    const row = document.createElement("div");
    row.className = "confirm-item";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.className = "neg-pick";
    cb.value = it.id;
    cb.checked = idx < 3;
    cb.setAttribute("aria-label", it.title);

    const det = document.createElement("details");
    det.open = idx < 3;
    const sum = document.createElement("summary");
    const ttl = document.createElement("strong");
    ttl.textContent = it.title + " ";
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.textContent = it.tag || "draft wording";
    sum.append(ttl, tag);

    const body = document.createElement("div");
    body.className = "card";
    const mkP = (label, text) => {
      const p = document.createElement("p");
      const b = document.createElement("strong");
      b.textContent = label + ": ";
      p.append(b, text);
      return p;
    };
    body.append(
      mkP(window.t ? t("neg_polite") : "Polite", it.ask_polite),
      mkP(window.t ? t("neg_firm") : "Firm", it.ask_firm),
      mkP(window.t ? t("neg_clause") : "Suggested clause", it.suggested_clause),
      mkP(window.t ? t("neg_fallback") : "Smaller option", it.fallback),
      (() => { const p = document.createElement("p"); p.className = "muted"; p.textContent = it.reason_line; return p; })(),
    );
    const tools = document.createElement("div");
    tools.className = "row-tools";
    const cBtn = document.createElement("button");
    cBtn.type = "button";
    cBtn.className = "btn";
    cBtn.textContent = window.t ? t("copy_btn") || "Copy" : "Copy";
    cBtn.onclick = () => copy && copy(it.ask_polite);
    const wA = document.createElement("a");
    wA.className = "btn";
    wA.target = "_blank";
    wA.rel = "noopener";
    wA.href = "https://wa.me/?text=" + encodeURIComponent(it.ask_polite);
    wA.textContent = "WhatsApp";
    tools.append(cBtn, wA);
    body.append(tools);
    det.append(sum, body);
    const head = document.createElement("label");
    head.className = "row-tools";
    const pickTxt = document.createElement("span");
    pickTxt.textContent = "Include in request";
    head.append(cb, pickTxt);
    row.append(head, det);
    return row;
  }));

  const buildBtn = $("#neg-compile");
  if (buildBtn) {
    buildBtn.onclick = async () => {
      const picked = [...document.querySelectorAll(".neg-pick:checked")].map(x => x.value);
      const tone = (document.querySelector("input[name=neg-tone]:checked") || {}).value || "polite";
      const res = await fetch(`api/reports/${state.job}/negotiate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_ids: picked, tone, lang: state.lang }),
      });
      if (!res.ok) return;
      const d = await res.json();
      if (outWrap) outWrap.hidden = false;
      if (msgEn) msgEn.value = d.english || "";
      if (msgTr) {
        const showTr = state.lang !== "en" && d.translated && d.translated !== d.english;
        msgTr.hidden = !showTr;
        msgTr.value = d.translated || "";
      }
      const combinedText = () => (msgTr && !msgTr.hidden && msgTr.value.trim()) ? `${msgEn.value}\n\n---\n\n${msgTr.value}` : (msgEn ? msgEn.value : "");
      if (copyBtn) {
        copyBtn.hidden = false;
        copyBtn.onclick = () => copy && copy(combinedText());
      }
      if (waBtn) {
        waBtn.hidden = false;
        waBtn.href = "https://wa.me/?text=" + encodeURIComponent(combinedText());
      }
    };
  }
};
