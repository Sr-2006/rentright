"""Standalone print-ready A4 HTML report generator (WP-17, offline & zero unescaped HTML)."""
from api.html_builder import esc, html_document, tag


def _fmt_money(val: float | None) -> str:
    if val is None:
        return "Not stated"
    return f"Rs. {val:,.0f}"


def _section(title: str, inner_html: str, *, lang: str | None = None) -> str:
    hdr = tag("h2", title, **({"lang": lang} if lang else {}))
    return tag("section", hdr + inner_html, raw=True, class_="sec")


def build_print_report(rep, *, lang: str = "en", large_print: bool = False) -> str:
    """Build a self-contained A4 printable HTML report containing every RentRight section."""
    sec_lang = lang if lang != "en" else None
    lawset_ver = (rep.model or {}).get("lawset_version") or ""
    body: list[str] = []

    # 1. Header
    hdr_meta = f"Check date: {rep.created_at} · Lawset version: {lawset_ver}"
    body.append(
        tag(
            "header",
            tag("h1", "RentRight Agreement Report")
            + tag("p", hdr_meta, class_="meta")
            + (tag("p", rep.doc_type_banner, class_="warn", lang=lang) if getattr(rep, "doc_type_banner", None) else "")
            + (tag("p", rep.degraded_banner, class_="warn", lang=lang) if getattr(rep, "degraded_banner", None) else "")
            + tag(
                "p",
                tag("button", "Print / Save as PDF", type="button", id="print-btn"),
                raw=True,
                class_="no-print",
            ),
            raw=True,
            class_="hdr",
        )
    )

    # 2. Which law protects me?
    wl = getattr(rep, "which_law", None)
    wl_parts = [tag("p", rep.gate.text, **({"lang": sec_lang} if sec_lang else {}))]
    if wl:
        wl_parts = [
            tag("p", wl.applies_line, **({"lang": sec_lang} if sec_lang else {})),
            tag("p", wl.why_line, class_="muted", **({"lang": sec_lang} if sec_lang else {})),
        ]
        if wl.rent_source_note:
            wl_parts.append(tag("p", wl.rent_source_note, class_="muted", **({"lang": sec_lang} if sec_lang else {})))
        if wl.still_applies:
            items = "".join(tag("li", f"{a['act']} ({a['sections']})", lang="en") for a in wl.still_applies)
            wl_parts.append(tag("ul", items, raw=True))
    body.append(_section("Which law protects me?", "".join(wl_parts)))

    # 3. Key facts + Edited facts list
    k = rep.key_facts
    fact_rows = [
        ("Monthly rent", _fmt_money(k.monthly_rent)),
        ("Security deposit", f"{_fmt_money(k.deposit)}" + (f" ({k.deposit_months:g} months)" if k.deposit_months else "")),
        ("Term (months)", f"{k.term_months}" if k.term_months is not None else "Not stated"),
        ("Start date", k.start_date or "Not stated"),
        ("End date", k.end_date or "Not stated"),
        ("Lock-in (months)", f"{k.lock_in_months}" if k.lock_in_months is not None else "Not stated"),
        ("Your notice (days)", f"{k.tenant_notice_days}" if k.tenant_notice_days is not None else "Not stated"),
        ("Landlord notice (days)", f"{k.landlord_notice_days}" if k.landlord_notice_days is not None else "Not stated"),
        ("Annual escalation", f"{k.escalation_pct:g}%" if k.escalation_pct is not None else "Not stated"),
        ("Late fee (annual %)", f"{k.late_fee_annual_pct:g}%" if k.late_fee_annual_pct is not None else "Not stated"),
        ("Brokerage", _fmt_money(k.brokerage)),
    ]
    edited_fields = {e.get("field") for e in getattr(rep, "edited_facts", [])}
    rows_html = "".join(
        tag("tr", tag("th", label) + tag("td", val), raw=True) for label, val in fact_rows
    )
    facts_html = tag("table", rows_html, raw=True, class_="tbl")
    if edited_fields:
        ed_items = "".join(
            tag(
                "li",
                f"{e.get('field', '')}: {e.get('new_value', '')} (Edited by you)",
            )
            for e in rep.edited_facts
        )
        facts_html += tag("p", "Edited by you:", class_="subhead") + tag("ul", ed_items, raw=True)
    body.append(_section("Key facts", facts_html))

    # 4. Priority list ("Ask for these first")
    prio_items = getattr(rep, "priorities", [])
    prio_html = (
        tag(
            "ol",
            "".join(
                tag(
                    "li",
                    f"[{pr.rank}] {pr.title} ({pr.label_text})"
                    + (f" — {pr.number_involved}" if pr.number_involved else ""),
                    **({"lang": sec_lang} if sec_lang else {}),
                )
                for pr in prio_items
            ),
            raw=True,
        )
        if prio_items
        else tag("p", "No top priority items identified.")
    )
    body.append(_section("Ask for these first", prio_html))

    # 5. Flagged clauses
    flag_blocks: list[str] = []
    for c in rep.clauses:
        if not c.flags:
            continue
        c_title = f"Clause {c.number or c.index}"
        c_txt = c.original_text or c.text
        c_lang = c.source_language or lang
        f_parts = [tag("blockquote", c_txt, class_="quote", lang=c_lang)]
        for f in c.flags:
            cites = ", ".join(ci.title for ci in f.citations)
            f_parts.append(
                tag(
                    "div",
                    tag("p", tag("strong", f.label_text), raw=True, **({"lang": sec_lang} if sec_lang else {}))
                    + tag("p", f"What it says: {f.explanation.what_it_says}", **({"lang": sec_lang} if sec_lang else {}))
                    + tag("p", f"Why it matters: {f.explanation.why_it_matters}", **({"lang": sec_lang} if sec_lang else {}))
                    + tag("p", f"Ask before signing: {f.explanation.ask}", **({"lang": sec_lang} if sec_lang else {}))
                    + (tag("p", f"Based on: {cites}", class_="cite", lang="en") if cites else ""),
                    raw=True,
                    class_="flag-item",
                )
            )
        flag_blocks.append(tag("article", tag("h3", c_title) + "".join(f_parts), raw=True, class_="clause-card"))
    for f in getattr(rep, "agreement_flags", []):
        cites = ", ".join(ci.title for ci in f.citations)
        flag_blocks.append(
            tag(
                "article",
                tag("h3", "Whole agreement")
                + tag("p", tag("strong", f.label_text), raw=True, **({"lang": sec_lang} if sec_lang else {}))
                + tag("p", f.explanation.what_it_says, **({"lang": sec_lang} if sec_lang else {}))
                + tag("p", f.explanation.why_it_matters, **({"lang": sec_lang} if sec_lang else {}))
                + tag("p", f"Ask: {f.explanation.ask}", **({"lang": sec_lang} if sec_lang else {}))
                + (tag("p", f"Based on: {cites}", class_="cite", lang="en") if cites else ""),
                raw=True,
                class_="clause-card",
            )
        )
    body.append(_section("Flagged clauses", "".join(flag_blocks) or tag("p", "No clauses were flagged.")))

    # 6. Gaps
    gap_rows = "".join(
        tag(
            "li",
            tag("strong", g.title, **({"lang": sec_lang} if sec_lang else {}))
            + (f" — {esc(g.status_note)}" if g.status_note else "")
            + f" Ask: {esc(g.ask)}",
            raw=True,
        )
        for g in getattr(rep, "gaps", [])
    )
    body.append(
        _section(
            "Not addressed in the text we read",
            (tag("ul", gap_rows, raw=True) if gap_rows else tag("p", "All checked topics were addressed."))
            + tag("p", rep.gaps_note, class_="muted", **({"lang": sec_lang} if sec_lang else {})),
        )
    )

    # 7. Money view
    m_rows = "".join(
        tag(
            "tr",
            tag("td", m.label, **({"lang": sec_lang} if sec_lang else {}))
            + tag("td", f"{m.amount:g} months" if m.unit == "months" else _fmt_money(m.amount))
            + tag("td", m.formula or m.note),
            raw=True,
        )
        for m in getattr(rep, "money", [])
    )
    money_html = tag("table", m_rows, raw=True, class_="tbl") if m_rows else tag("p", "No money figures extracted.")
    if getattr(rep, "money_note", None):
        money_html += tag("p", rep.money_note, class_="muted", **({"lang": sec_lang} if sec_lang else {}))
    body.append(_section("What does this cost me", money_html))

    # 8. Calendar dates
    d_rows = "".join(
        tag(
            "tr",
            tag("td", d.title, **({"lang": sec_lang} if sec_lang else {}))
            + tag("td", d.date)
            + tag("td", d.arithmetic),
            raw=True,
        )
        for d in getattr(rep, "dates", [])
    )
    dates_html = tag("table", d_rows, raw=True, class_="tbl") if d_rows else tag("p", "No key dates computed.")
    body.append(_section("Key dates", dates_html))

    # 9. Negotiation wording summary (WP-24 draft wording)
    neg_items: list[str] = []
    for n in getattr(rep, "negotiation", []):
        neg_items.append(
            tag(
                "li",
                tag("strong", f"{n.title} [{n.tag}]", **({"lang": sec_lang} if sec_lang else {}))
                + tag("p", f"Polite request: {n.ask_polite}", **({"lang": sec_lang} if sec_lang else {}))
                + tag("p", f"Firm request: {n.ask_firm}", **({"lang": sec_lang} if sec_lang else {}))
                + tag("p", f"Suggested clause: {n.suggested_clause}", **({"lang": sec_lang} if sec_lang else {}))
                + tag("p", f"Fallback: {n.fallback}", **({"lang": sec_lang} if sec_lang else {})),
                raw=True,
            )
        )
    if not neg_items:
        for c in rep.clauses:
            for f in c.flags:
                neg_items.append(tag("li", f"Clause {c.number or c.index}: {f.explanation.ask}", **({"lang": sec_lang} if sec_lang else {})))
        for g in getattr(rep, "gaps", []):
            neg_items.append(tag("li", f"{g.title}: {g.ask}", **({"lang": sec_lang} if sec_lang else {})))
    neg_html = (
        tag("ol", "".join(neg_items), raw=True) + tag("p", "This is a request, not a legal requirement.", class_="muted")
        if neg_items
        else tag("p", "No changes suggested.")
    )
    body.append(_section("Negotiation wording", neg_html))

    # 10. Privacy & safety receipt
    rc = getattr(rep, "receipt", None)
    if rc:
        rc_parts = [
            tag("p", f"Model: {rc.model_name} ({rc.runtime_location})"),
            tag("p", f"Masked before model: {rc.masking_counts or {}}"),
            tag("p", f"Blocked ungrounded flags: {rc.blocked_count}"),
            tag("p", f"Verified citations shown: {rc.citations_shown} · Quotes verified: {rc.quotes_verified}"),
            tag("p", f"Lawset version: {rc.lawset_version}"),
            tag("ul", "".join(tag("li", n) for n in rc.not_checked), raw=True),
        ]
        rc_html = "".join(rc_parts)
    else:
        rc_html = tag("p", f"Lawset version: {lawset_ver}")
    body.append(_section("Privacy & safety receipt", rc_html))

    # 11. Footer disclaimer & notifications note
    footer_html = (
        tag("p", rep.disclaimer, **({"lang": sec_lang} if sec_lang else {}))
        + tag("p", rep.notifications_note, **({"lang": sec_lang} if sec_lang else {}))
    )
    if getattr(rep, "scope_note", None):
        footer_html += tag("p", rep.scope_note, **({"lang": sec_lang} if sec_lang else {}))
    body.append(tag("footer", footer_html, raw=True, class_="foot"))

    font_size = "150%" if large_print else "100%"
    style = (
        '@page{size:A4;margin:14mm;}'
        f'body{{font-family:"Noto Sans","Noto Sans Kannada","Noto Sans Devanagari","Noto Sans Telugu",'
        f'"Noto Sans Tamil","Noto Sans Malayalam",Arial,sans-serif;font-size:{font_size};line-height:1.45;'
        "color:#000;background:#fff;max-width:820px;margin:16px auto;padding:0 14px;}"
        ".hdr{border-bottom:2px solid #000;padding-bottom:8px;margin-bottom:14px;}"
        ".sec{margin:14px 0;page-break-inside:avoid;}"
        ".clause-card,.flag-item{border:1px solid #333;padding:8px 10px;margin:8px 0;page-break-inside:avoid;}"
        ".quote{border-left:3px solid #000;margin:6px 0;padding:4px 8px;background:#f5f5f5;}"
        ".tbl{width:100%;border-collapse:collapse;margin:6px 0;}"
        ".tbl th,.tbl td{border:1px solid #333;padding:5px 8px;text-align:left;}"
        ".warn{border:2px solid #000;padding:6px 8px;font-weight:600;}"
        ".cite{font-size:0.85em;color:#111;}.muted{color:#333;font-size:0.92em;}"
        ".foot{border-top:2px solid #000;margin-top:18px;padding-top:8px;font-size:0.9em;}"
        "@media print{.no-print{display:none;}body{color:#000;background:#fff;margin:0;padding:0;}}"
    )
    return html_document(
        "RentRight Agreement Report",
        "".join(body),
        lang=lang,
        style=style,
        scripts=("/print.js",),
    )
