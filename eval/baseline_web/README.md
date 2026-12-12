# How to run the Chatbot Comparison Kit (`eval/baseline_web`)

Because external web chatbots (ChatGPT, Gemini, Claude) require manual login and cannot be queried automatically from offline tests, a human reviewer must run and score them.

## Steps (about 15 minutes)

1. Generate the blinded prompts and fresh CSV template:
   ```powershell
   python -m eval.baseline_kit
   ```
   This prints the exact prompt for every `test`-split agreement and the 5 viral myth questions, and creates `eval/baseline_web/review.csv`.

2. For each agreement/myth and each system (`chatgpt`, `gemini`, `claude`):
   - Paste the printed prompt into a clean chat session.
   - Optionally save the raw chatbot reply text to `eval/baseline_web/<id>.<system>.txt`.
   - Record the **exact `date`** (`YYYY-MM-DD`) and **`model_version`** (e.g. `GPT-5`, `Gemini 2.5 Pro`, `Claude Sonnet`) in `eval/baseline_web/review.csv`.

3. Score every citation / answer using one exact verdict from `eval/README.md`:
   - `correct`: Right law and section supporting the claim.
   - `incorrect`: Claim itself is factually wrong.
   - `misgrounded`: Cited Act/section exists, but does not say what the chatbot claims.
   - `wrong_law`: Cited Karnataka Rent Act provision where the premises/rent are excluded, or wrong state law.
   - `invented`: No such section or statutory cap exists.

4. Re-run aggregation to update the table shown in the report & Evidence screen:
   ```powershell
   python -m eval.aggregate
   ```
