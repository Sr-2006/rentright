"""Browser pass over the web app at phone size: every language renders, no JS errors.

Run the server first:  LLM_PROVIDER=fake TRANSLATOR=fake python -m api.main
Then:                  python tools/browser_check.py
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

LANGS = {"en": "English", "kn": "ಕನ್ನಡ", "hi": "हिंदी", "te": "తెలుగు", "ta": "தமிழ்", "ml": "മലയാളം"}
SAMPLE = Path("tests/fixtures/sample_agreement.txt").read_text(encoding="utf-8")


def main() -> int:
    errors, failures = [], []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 390, "height": 844})
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://localhost:8000/", wait_until="networkidle")

        opts = page.eval_on_selector_all("#lang-select option", "els => els.map(e => [e.value, e.textContent])")
        got = {v: t for v, t in opts}
        if got != LANGS:
            failures.append(f"language picker is {got}, expected {LANGS}")
        print(f"picker: {len(opts)} languages - {', '.join(t for _, t in opts)}")

        # Run one analysis, then switch the report through every language.
        page.click("[data-tab=paste]")
        page.fill("#text", SAMPLE)
        page.select_option("select[name=area]", "bengaluru")
        page.check("input[name=age][value=new]")
        page.click("button[data-t=check]")
        page.wait_for_selector("#report:not([hidden])", timeout=120_000)

        for code, native in LANGS.items():
            page.select_option("#lang-select", code)
            page.wait_for_function("() => !document.querySelector('#clauses').textContent.includes('…')",
                                   timeout=60_000)
            page.wait_for_timeout(400)
            tagline = page.inner_text("[data-t=summary_title]")
            labels = page.eval_on_selector_all("#clauses .label", "els => els.map(e => e.textContent)")
            html_lang = page.get_attribute("html", "lang")
            n_clauses = page.eval_on_selector_all("#clauses > li", "e => e.length")
            page.click("[data-filter=all]")
            page.wait_for_timeout(200)
            n_all = page.eval_on_selector_all("#clauses > li", "e => e.length")
            page.click("[data-filter=attention]")
            page.wait_for_timeout(200)
            aloud = page.eval_on_selector_all("button", "els => els.filter(e => /aloud|ಓದಿ/i.test(e.textContent)).length")
            if html_lang != code:
                failures.append(f"{code}: <html lang> is {html_lang}")
            # 19 clauses in the report; the closing "IN WITNESS WHEREOF" block is not listed.
            if n_all != 18:
                failures.append(f"{code}: filter 'all' shows {n_all} clauses, expected 18")
            if n_clauses != 6:
                failures.append(f"{code}: filter 'attention' shows {n_clauses} clauses, expected 6")
            if not labels:
                failures.append(f"{code}: no flag labels rendered")
            if aloud:
                failures.append(f"{code}: {aloud} read-aloud button(s) still present")
            print(f"{code} ({native}): summary={tagline!r} attention={n_clauses} all={n_all} "
                  f"labels={len(labels)} first={labels[0] if labels else '-'!r}")

        # The law dialog still opens, in the last language. Clause cards are <details>: open one first.
        page.eval_on_selector("#clauses > li details", "d => d.open = true")
        page.wait_for_timeout(200)
        page.click("#clauses > li details .cite-btn >> nth=0")
        page.wait_for_selector("#law[open]")
        print("law dialog:", page.inner_text("#law-title"))
        page.click("#law [data-t=close]")
        b.close()

    for e in errors:
        print("JS ERROR:", e)
    for f in failures:
        print("FAIL:", f)
    print("\nconsole errors:", len(errors), "| failures:", len(failures))
    return 1 if errors or failures else 0


if __name__ == "__main__":
    sys.exit(main())
