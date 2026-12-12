# RentRight 5-Minute Reviewer Walkthrough (`DEMO_SCRIPT.md`)

Use this script to walk through every core RentRight capability offline or locally in ~5 minutes.

## Before you start (30 seconds)
1. Start RentRight cleanly with `.\run.ps1` (Windows) or `./run.sh` (macOS/Linux), or run in test/demo mode with `LLM_PROVIDER=fake`.
2. Open `http://localhost:8000` in Chrome or Edge.
3. **Start screen & preflight**: Look at the top status chips (`#preflight`). They tell you before uploading whether the local Ollama model, Tesseract OCR packs, and IndicTrans2 translator are ready (or cleanly degraded).

## Minute 1: Load sample agreement & watch progress
4. Click **Try sample agreement** (`#demo-btn`) on the Start screen (this loads the synthetic agreement bannered as *"Synthetic sample agreement (not real)"*—never use raw personal files in demos).
5. **Progress screen**: Notice the 4-stage indicator, numeric clause counter, queue position chip, **elapsed seconds + ETA**, and the **Early preview** card appearing midway while clauses are still checked.

## Minute 2: Law applicability, number verification & priority list
6. **Which law protects me?**: Read `#which-law` showing whether the Karnataka Rent Act, 1999 applies (based on Bengaluru/city area, residential use, building age >= 15 years, and rent ceiling) and listing central laws that always apply.
7. **Confirm & edit numbers (zero model calls)**: Expand `"Monthly rent"` or `"Security deposit"` in **Please confirm these numbers** (`#confirm-facts-card`). Click **Edit**, change the number, and click **Save**. Watch the deposit-months flag, money table, and **Privacy and safety receipt** recalculate deterministically **without making any LLM call**.
8. **Ask for these first**: Click the first item in `#priorities-list` to jump directly to the highest-priority flagged clause.

## Minute 3: Provenance, law dialog, gaps, costs & calendar
9. **Flagged clause & provenance**: Expand a flagged clause card (`#clauses`). Tap the **Checked by rule / Read by model** chip and **Provision status** chip (`#provenance-dlg`) to inspect how it was verified. Tap a blue citation button (`TPA-107`, `MTA-11-1`, etc.) to open `#law` showing RentRight's verified summary, official source link, or **"Needs lawyer verification"** tag.
10. **What was not addressed**: Scroll to `#gaps-block` (**Not addressed in the text we read**) to inspect common omissions (e.g., itemised deductions, move-in inventory) with the missing-pages caveat.
11. **What does this cost me & Key dates**: Expand a row in `#money-block` to check formulas and escalation schedules, then tap **Add to calendar (.ics)** under `#dates-block` to download the RFC-5545 `.ics` file with lock-in end, notice deadline, and expiry reminders.

## Minute 4: Kannada negotiation wording & Myth check
12. **Switch language & Negotiation kit**: Switch `#lang-select` to **ಕನ್ನಡ (`kn`)** (note the *"Machine-translated; not reviewed by a native speaker"* banner). Scroll to **Words you can use** (`#neg-block`), confirm 3 checked items, and click **Build message** (`#neg-compile`). See side-by-side editable English + Kannada text ending with *"This is a request, not a legal requirement."*
13. **Myth check**: In `#myths-block` / `#myth-form`, tap or test the claim **"Karnataka capped the security deposit at 2 months in 2026."** Observe the grounded answer explaining no deposit cap appears in the Karnataka Rent Act as amended to Act 07 of 2026 (`MTA-11-1` is model law only).

## Minute 5: Safety receipt, Evidence, Free Legal Help & Degraded Mode
14. **Privacy and safety receipt**: Open **Privacy and safety receipt** (`#safety-receipt`) to check masked entity counts before any model call, blocked unsupported flags count, verified quote counts, and the explicit **"What was not checked"** list.
15. **Evidence & metrics (`/evidence`) & Free legal help (`/help`)**: Tap **Evidence & metrics** in the footer (`/evidence`) to review evaluation metrics, zero hallucinated citations invariant, and human-recorded chatbot comparisons (`eval/baseline_web/review.csv`). Tap **Free legal help** in the footer (`/help`) to see verified NALSA `tel:15100` and KSLSA Nyaya Degula details with `checked on` date and what documents to bring.
16. **Switch model off (Degraded Mode)**: Stop Ollama (or set `LLM_PROVIDER=ollama` with an unreachable URL) and upload the sample text again. Observe `#degraded-banner`: RentRight still runs the gate, rule checks, regex facts extraction, money view, dates, gaps, and negotiation kit cleanly with **zero model hallucinations** and drops zero-verified LLM guesses. Click **Delete my report now** before ending.
