#!/usr/bin/env bash
# Start RentRight on macOS/Linux. Phones on the same Wi-Fi can open the printed address.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

VENV_DIR="$ROOT/.venv"
VENV_PY="$VENV_DIR/bin/python"
REQ_FILE="$ROOT/requirements.txt"
HASH_FILE="$VENV_DIR/.requirements.sha256"

if [ ! -d "$VENV_DIR" ]; then
  python3 -m venv "$VENV_DIR"
fi

if command -v sha256sum >/dev/null 2>&1; then
  CUR_HASH="$(sha256sum "$REQ_FILE" | awk '{print $1}')"
else
  CUR_HASH="$(shasum -a 256 "$REQ_FILE" | awk '{print $1}')"
fi
PREV_HASH="$(cat "$HASH_FILE" 2>/dev/null || true)"
if [ "$CUR_HASH" != "$PREV_HASH" ]; then
  "$VENV_PY" -m pip install -q -r "$REQ_FILE"
  printf "%s\n" "$CUR_HASH" > "$HASH_FILE"
fi

if [ ! -f "$ROOT/.env" ] && [ -f "$ROOT/.env.example" ]; then
  cp "$ROOT/.env.example" "$ROOT/.env"
  echo "Created .env from .env.example."
fi

"$VENV_PY" -m pipeline.doctor

if ! "$VENV_PY" -m pipeline.warmup; then
  echo "Ollama is not reachable or OLLAMA_MODEL is not pulled."
  echo "Install Ollama from https://ollama.com/download and run: ollama pull qwen2.5:7b-instruct"
  echo "Continuing in degraded offline mode (deterministic checks active)."
fi

PORT_VAL="${PORT:-8000}"
LOCAL_URL="http://127.0.0.1:$PORT_VAL"
echo "Laptop URL: $LOCAL_URL"
if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$LOCAL_URL" >/dev/null 2>&1 || true
elif command -v open >/dev/null 2>&1; then
  open "$LOCAL_URL" >/dev/null 2>&1 || true
fi

exec "$VENV_PY" -m api.main
