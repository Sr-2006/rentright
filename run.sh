#!/usr/bin/env bash
# Start RentRight on this laptop. Phones on the same Wi-Fi can open the address it prints.
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || { cp .env.example .env; echo "Created .env - set OLLAMA_MODEL in it, then run again."; exit 1; }
python -m pipeline.warmup || { echo "Fix the problem above (is Ollama running? is the model pulled?)"; exit 1; }
exec python -m api.main
