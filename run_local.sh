#!/usr/bin/env bash
# run_local.sh — run IdeaGraph on your own machine (macOS / Linux / WSL / Git Bash).
#
#   ./run_local.sh            install into .venv (first time only) and start the app
#   ./run_local.sh --demo     same, but with the built-in stand-in LLM: no API key needed
#   ./run_local.sh --port 8600
#
# Environment overrides:  PYTHON=python3.12   IDEAGRAPH_SKIP_INSTALL=1   PORT=8510
set -euo pipefail
cd "$(dirname "$0")"

PORT="${PORT:-8510}"
DEMO=0
while [ $# -gt 0 ]; do
  case "$1" in
    --demo) DEMO=1 ;;
    --port) shift; PORT="$1" ;;
    -h|--help) sed -n 2,9p "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

# ── Python ────────────────────────────────────────────────────────────────────
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for c in python3.12 python3.11 python3.13 python3 python; do
    if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
  done
fi
[ -n "$PY" ] || { echo "Python 3.10+ not found. Install it from https://www.python.org/downloads/ and rerun." >&2; exit 1; }
"$PY" - <<'PYCHK' || { echo "Python 3.10 or newer is required (found $("$PY" --version 2>&1))." >&2; exit 1; }
import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)
PYCHK

# ── Virtual environment + dependencies ───────────────────────────────────────
if [ ! -d .venv ]; then
  echo "▸ creating .venv with $PY"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
if [ -f .venv/bin/activate ]; then . .venv/bin/activate; else . .venv/Scripts/activate; fi

if [ "${IDEAGRAPH_SKIP_INSTALL:-0}" != "1" ]; then
  if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
    echo "▸ installing dependencies (first run takes a few minutes)"
    python -m pip install --upgrade pip >/dev/null
    python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
    python -m pip install -r requirements.txt
    touch .venv/.installed
  fi
fi

# ── Config ───────────────────────────────────────────────────────────────────
if [ ! -f .env ]; then
  cp .env.example .env
  echo "▸ created .env from .env.example — add your provider key there (IDEAGRAPH_PROVIDER + *_API_KEY)."
fi
mkdir -p data output
# This machine has one user, so keep them signed in across browser reloads.
export IDEAGRAPH_SINGLE_USER="${IDEAGRAPH_SINGLE_USER:-1}"

STUB_PID=""
cleanup() { [ -n "$STUB_PID" ] && kill "$STUB_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM

if [ "$DEMO" = "1" ]; then
  STUB_PORT=8099
  python -m tools.stub_llm --port "$STUB_PORT" >/dev/null 2>&1 &
  STUB_PID=$!
  export IDEAGRAPH_PROVIDER=kimi IDEAGRAPH_MODEL=stub-1
  export KIMI_BASE_URL="http://127.0.0.1:${STUB_PORT}/v1" KIMI_API_KEY=sk-local-stub
  export NO_PROXY="127.0.0.1,localhost${NO_PROXY:+,$NO_PROXY}"
  echo "▸ demo mode: stand-in LLM on port ${STUB_PORT} (placeholder ideas, no key needed)"
fi

echo "▸ IdeaGraph → http://localhost:${PORT}   (Ctrl+C to stop)"
exec python -m streamlit run app.py --server.port "$PORT" --server.address 127.0.0.1 \
  --browser.gatherUsageStats false
