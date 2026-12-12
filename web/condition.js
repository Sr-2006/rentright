"use strict";
/* Browser-only Move-in & Move-out Condition Record (WP-27).
 * Uses ONLY IndexedDB & WebCrypto SHA-256 on the client device; zero /api calls, zero location.
 */
(() => {
  const DB_NAME = "rentright-condition-db";
  const STORE = "record";
  const DEFAULT_ROOMS = ["bedroom", "living", "kitchen", "bathroom", "balcony"];
  const CHECKLIST = [
    "walls", "floor", "ceiling", "windows", "doors", "switches and sockets",
    "fans and lights", "taps and drains", "geyser", "appliances", "cupboards", "keys", "meters",
  ];
  const slug = s => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

  let rec = { rooms: [...DEFAULT_ROOMS], items: {}, meters: { electricity: "", water: "", gas: "" }, photos: [], meterPhotos: [], mode: "movein" };

  function openDB() {
    return new Promise((res, rej) => {
      const r = indexedDB.open(DB_NAME, 1);
      r.onupgradeneeded = () => { if (!r.result.objectStoreNames.contains(STORE)) r.result.createObjectStore(STORE); };
      r.onsuccess = () => res(r.result);
      r.onerror = () => rej(r.error);
    });
  }

  async function saveRec() {
    try {
      const db = await openDB();
      await new Promise((res, rej) => {
        const tx = db.transaction(STORE, "readwrite");
        tx.objectStore(STORE).put(rec, "main");
        tx.oncomplete = res;
        tx.onerror = rej;
      });
    } catch (e) {}
  }

  async function loadRec() {
    try {
      const db = await openDB();
      const got = await new Promise(res => {
        const rq = db.transaction(STORE, "readonly").objectStore(STORE).get("main");
        rq.onsuccess = () => res(rq.result);
        rq.onerror = () => res(null);
      });
      if (got) {
        rec = Object.assign({ rooms: [...DEFAULT_ROOMS], items: {}, meters: { electricity: "", water: "", gas: "" }, photos: [], meterPhotos: [], mode: "movein" }, got);
      }
    } catch (e) {}
  }

  async function sha256Hex(file) {
    const buf = await file.arrayBuffer();
    const hash = await crypto.subtle.digest("SHA-256", buf);
    return [...new Uint8Array(hash)].map(b => b.toString(16).padStart(2, "0")).join("");
  }

  function renderClauseLinks() {
    const blk = document.getElementById("cond-clause-links");
    if (!blk) return;
    const rep = window.state?.data?.report;
    if (!rep || !rep.clauses) { blk.hidden = true; return; }
    const hits = rep.clauses.filter(c => /deposit|wear\s+and\s+tear|paint/i.test(c.text || "") || ["security_deposit", "damage_wear_and_tear"].includes(c.category));
    if (!hits.length) { blk.hidden = true; return; }
    blk.hidden = false;
    blk.replaceChildren(
      Object.assign(document.createElement("strong"), { textContent: "Related agreement clauses: " }),
      ...hits.slice(0, 4).map(c => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "chip";
        btn.textContent = `${c.category.replaceAll("_", " ")} clause ${c.number || c.index}`;
        btn.onclick = () => { history.pushState(null, "", "./"); window.show?.("report"); window.jumpToClause?.(c.index); };
        return btn;
      }),
    );
  }

  function renderPhotoList(wrap, list) {
    wrap.replaceChildren(...list.map(p => {
      const card = document.createElement("div");
      card.className = "cond-thumb";
      const img = document.createElement("img");
      img.src = p.dataUrl;
      img.alt = p.name || "room photo";
      const meta = document.createElement("div");
      meta.className = "cond-hash muted";
      meta.textContent = `${p.sha256} · ${p.ts}`;
      card.append(img, meta);
      return card;
    }));
  }

  function toDataUrl(blob) {
    return new Promise(res => {
      const fr = new FileReader();
      fr.onload = () => res(fr.result);
      fr.readAsDataURL(blob);
    });
  }

  async function addPhotos(files, room, side) {
    for (const f of Array.from(files || [])) {
      const sha256 = await sha256Hex(f);
      const dataUrl = await toDataUrl(f);
      const entry = { id: `${Date.now()}-${Math.random().toString(16).slice(2)}`, room, side, name: f.name, ts: new Date().toISOString(), sha256, dataUrl, blob: f };
      if (room === "_meter") rec.meterPhotos.push(entry);
      else rec.photos.push(entry);
    }
    await saveRec();
    renderAll();
  }

  function renderRoom(roomName) {
    const rSlug = slug(roomName);
    const det = document.createElement("details");
    det.id = `cond-room-${rSlug}`;
    det.className = "block";
    det.open = true;
    const sum = document.createElement("summary");
    sum.textContent = roomName.charAt(0).toUpperCase() + roomName.slice(1);
    det.append(sum);

    const grid = document.createElement("div");
    grid.className = "cond-checklist";
    for (const item of CHECKLIST) {
      const iSlug = slug(item);
      const key = `${rSlug}:${iSlug}`;
      const saved = rec.items[key] || { status: "fine", note: "" };
      const row = document.createElement("div");
      row.className = "row-tools";
      const lbl = document.createElement("span");
      lbl.textContent = item;
      const sel = document.createElement("select");
      sel.id = `cond-item-status-${rSlug}-${iSlug}`;
      sel.setAttribute("aria-label", `${roomName} ${item} status`);
      for (const opt of ["fine", "minor", "damaged"]) {
        const o = document.createElement("option");
        o.value = opt;
        o.textContent = opt;
        if (saved.status === opt) o.selected = true;
        sel.append(o);
      }
      sel.onchange = () => { rec.items[key] = { status: sel.value, note: note.value }; saveRec(); };
      const note = document.createElement("input");
      note.type = "text";
      note.id = `cond-item-note-${rSlug}-${iSlug}`;
      note.placeholder = "Note";
      note.value = saved.note || "";
      note.oninput = () => { rec.items[key] = { status: sel.value, note: note.value }; saveRec(); };
      row.append(lbl, sel, note);
      grid.append(row);
    }
    det.append(grid);

    const photoWrap = document.createElement("div");
    photoWrap.className = rec.mode === "moveout" ? "cond-side-by-side bilingual-wrap split" : "";
    const makePane = (side, heading) => {
      const pane = document.createElement("div");
      const h = document.createElement("h4");
      h.textContent = heading;
      const inp = document.createElement("input");
      inp.id = `cond-photo-${rSlug}-${side}`;
      inp.type = "file";
      inp.accept = "image/*";
      inp.multiple = true;
      inp.setAttribute("aria-label", `${roomName} ${heading}`);
      inp.onchange = () => addPhotos(inp.files, rSlug, side);
      const listEl = document.createElement("div");
      listEl.id = `cond-photos-${rSlug}-${side}`;
      listEl.className = "thumbs";
      renderPhotoList(listEl, rec.photos.filter(p => p.room === rSlug && p.side === side));
      pane.append(h, inp, listEl);
      return pane;
    };
    photoWrap.append(makePane("movein", "Move-in photos"));
    if (rec.mode === "moveout") photoWrap.append(makePane("moveout", "Move-out photos"));
    det.append(photoWrap);
    return det;
  }

  function renderAll() {
    renderClauseLinks();
    ["electricity", "water", "gas"].forEach(k => {
      const el = document.getElementById(`cond-meter-${k}`);
      if (el) {
        el.value = rec.meters[k] || "";
        el.oninput = () => { rec.meters[k] = el.value; saveRec(); };
      }
    });
    const mPhotos = document.getElementById("cond-meter-photos");
    if (mPhotos) renderPhotoList(mPhotos, rec.meterPhotos || []);
    const mi = document.getElementById("cond-mode-movein");
    const mo = document.getElementById("cond-mode-moveout");
    if (mi) mi.className = rec.mode === "movein" ? "btn primary" : "btn";
    if (mo) mo.className = rec.mode === "moveout" ? "btn primary" : "btn";
    const roomsEl = document.getElementById("cond-rooms");
    if (roomsEl) roomsEl.replaceChildren(...rec.rooms.map(renderRoom));
  }

  function crc32(buf) {
    let c = ~0;
    for (let i = 0; i < buf.length; i++) {
      c ^= buf[i];
      for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (c & 1 ? 0xedb88320 : 0);
    }
    return (~c) >>> 0;
  }

  async function buildStoreZip(files) {
    const chunks = [], cd = [];
    let offset = 0;
    const enc = new TextEncoder();
    for (const f of files) {
      const nameB = enc.encode(f.name), data = f.data, crc = crc32(data);
      const lfh = new Uint8Array(30 + nameB.length), lv = new DataView(lfh.buffer);
      lv.setUint32(0, 0x04034b50, true); lv.setUint16(4, 20, true);
      lv.setUint32(14, crc, true); lv.setUint32(18, data.length, true); lv.setUint32(22, data.length, true);
      lv.setUint16(26, nameB.length, true); lfh.set(nameB, 30);
      chunks.push(lfh, data);
      const cdh = new Uint8Array(46 + nameB.length), cv = new DataView(cdh.buffer);
      cv.setUint32(0, 0x02014b50, true); cv.setUint16(4, 20, true); cv.setUint16(6, 20, true);
      cv.setUint32(16, crc, true); cv.setUint32(20, data.length, true); cv.setUint32(24, data.length, true);
      cv.setUint16(28, nameB.length, true); cv.setUint32(42, offset, true); cdh.set(nameB, 46);
      cd.push(cdh);
      offset += lfh.length + data.length;
    }
    const cdSize = cd.reduce((s, a) => s + a.length, 0);
    const eocd = new Uint8Array(22), ev = new DataView(eocd.buffer);
    ev.setUint32(0, 0x06054b50, true); ev.setUint16(8, files.length, true); ev.setUint16(10, files.length, true);
    ev.setUint32(12, cdSize, true); ev.setUint32(16, offset, true);
    return new Blob([...chunks, ...cd, eocd], { type: "application/zip" });
  }

  function wireOnce() {
    if (document.body.dataset.condWired) return;
    document.body.dataset.condWired = "1";
    document.getElementById("cond-back")?.addEventListener("click", () => { history.pushState(null, "", "./"); window.show?.("start"); });
    document.getElementById("cond-mode-movein")?.addEventListener("click", () => { rec.mode = "movein"; saveRec(); renderAll(); });
    document.getElementById("cond-mode-moveout")?.addEventListener("click", () => { rec.mode = "moveout"; saveRec(); renderAll(); });
    document.getElementById("cond-meter-photo")?.addEventListener("change", e => addPhotos(e.target.files, "_meter", rec.mode));
    document.getElementById("cond-add-room")?.addEventListener("click", () => {
      const inp = document.getElementById("cond-custom-room");
      const name = (inp?.value || "").trim();
      if (!name) return;
      if (!rec.rooms.includes(name)) rec.rooms.push(name);
      inp.value = "";
      saveRec(); renderAll();
    });
    document.getElementById("cond-print-preview")?.addEventListener("click", () => {
      const sheet = document.getElementById("cond-print-sheet");
      if (!sheet) return;
      sheet.hidden = false;
      const lines = [
        Object.assign(document.createElement("h2"), { textContent: "Condition record summary" }),
        Object.assign(document.createElement("p"), { className: "warn", textContent: "Self-made record, not a notarised one. Hashes allow verifying photo integrity." }),
        Object.assign(document.createElement("p"), { textContent: `Meters — Electricity: ${rec.meters.electricity || "n/a"}, Water: ${rec.meters.water || "n/a"}, Gas: ${rec.meters.gas || "n/a"}` }),
      ];
      for (const p of [...rec.meterPhotos, ...rec.photos]) {
        lines.push(Object.assign(document.createElement("p"), { textContent: `[${p.room} / ${p.side}] ${p.name} — ${p.ts} — SHA-256: ${p.sha256}` }));
      }
      sheet.replaceChildren(...lines);
    });
    document.getElementById("cond-export-zip")?.addEventListener("click", async () => {
      const entries = [{
        name: "condition_manifest.json",
        data: new TextEncoder().encode(JSON.stringify({
          disclaimer: "Self-made record, not a notarised one.",
          meters: rec.meters, items: rec.items,
          photos: [...rec.meterPhotos, ...rec.photos].map(p => ({ room: p.room, side: p.side, name: p.name, ts: p.ts, sha256: p.sha256 })),
        }, null, 2)),
      }];
      for (const p of [...rec.meterPhotos, ...rec.photos]) {
        if (p.blob) entries.push({ name: `photos/${p.room}_${p.side}_${p.name}`, data: new Uint8Array(await p.blob.arrayBuffer()) });
      }
      const zip = await buildStoreZip(entries);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(zip);
      a.download = "rentright-condition-record.zip";
      a.click();
    });
    document.getElementById("cond-wipe")?.addEventListener("click", async () => {
      rec = { rooms: [...DEFAULT_ROOMS], items: {}, meters: { electricity: "", water: "", gas: "" }, photos: [], meterPhotos: [], mode: "movein" };
      try {
        const db = await openDB();
        await new Promise(res => { const tx = db.transaction(STORE, "readwrite"); tx.objectStore(STORE).clear(); tx.oncomplete = res; });
      } catch (e) {}
      const ps = document.getElementById("cond-print-sheet");
      if (ps) { ps.replaceChildren(); ps.hidden = true; }
      renderAll();
    });
  }

  window.openCondition = async function openCondition() {
    wireOnce();
    await loadRec();
    renderAll();
  };
})();
