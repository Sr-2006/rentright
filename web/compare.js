"use strict";
/* Compare Old vs New agreement screen (WP-28). */
window.openCompare = function openCompare() {
  const form = document.getElementById("compare-form");
  const out = document.getElementById("compare-result");
  const back = document.getElementById("compare-back");
  if (back && !back.dataset.wired) {
    back.dataset.wired = "1";
    back.addEventListener("click", () => { history.pushState(null, "", "./"); window.show?.("start"); });
  }
  if (!form || form.dataset.wired) return;
  form.dataset.wired = "1";
  form.addEventListener("submit", async e => {
    e.preventDefault();
    if (!out) return;
    out.textContent = "Checking both agreements…";
    out.hidden = false;
    const oldTxt = document.getElementById("cmp-old")?.value?.trim() || "";
    const newTxt = document.getElementById("cmp-new")?.value?.trim() || "";
    if (!oldTxt || !newTxt) { out.textContent = "Paste both Old and New agreement texts."; return; }

    const runOne = async txt => {
      const fd = new FormData();
      fd.append("text", txt);
      const r = await fetch("api/analyze", { method: "POST", body: fd }).then(x => x.json());
      const jid = r.job_id;
      for (let i = 0; i < 60; i++) {
        const s = await fetch(`api/jobs/${jid}`).then(x => x.json());
        if (s.status === "done") return jid;
        await new Promise(res => setTimeout(res, 250));
      }
      return jid;
    };
    try {
      const [oldId, newId] = await Promise.all([runOne(oldTxt), runOne(newTxt)]);
      const diff = await fetch("api/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ old_job_id: oldId, new_job_id: newId }),
      }).then(x => x.json());
      const parts = [Object.assign(document.createElement("h2"), { textContent: "Changes found" })];
      const tbl = document.createElement("table");
      tbl.className = "facts";
      for (const f of (diff.fact_diffs || [])) {
        const tr = document.createElement("tr");
        const pct = f.pct_change !== null && f.pct_change !== undefined ? ` (${f.pct_change > 0 ? "+" : ""}${f.pct_change}%)` : "";
        tr.innerHTML = "";
        const th = Object.assign(document.createElement("th"), { textContent: f.label });
        const td = Object.assign(document.createElement("td"), { textContent: `${f.old ?? "not stated"} -> ${f.new ?? "not stated"}${pct}` });
        tr.append(th, td);
        tbl.append(tr);
      }
      parts.push(tbl);
      if ((diff.new_flags || []).length) {
        parts.push(Object.assign(document.createElement("h3"), { textContent: "New flags in renewal" }));
        const ul = document.createElement("ul");
        for (const nf of diff.new_flags) ul.append(Object.assign(document.createElement("li"), { textContent: `${nf.clause}: ${nf.message}` }));
        parts.push(ul);
      }
      if ((diff.added_clauses || []).length || (diff.removed_clauses || []).length || (diff.reworded_clauses || []).length) {
        parts.push(Object.assign(document.createElement("p"), {
          textContent: `Added: ${diff.added_clauses.length} · Removed: ${diff.removed_clauses.length} · Reworded: ${diff.reworded_clauses.length}`,
        }));
      }
      out.replaceChildren(...parts);
    } catch (err) {
      out.textContent = "Could not compare agreements right now.";
    }
  });
};
