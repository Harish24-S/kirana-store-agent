#!/usr/bin/env bash
# One-command demo: install deps, reset the demo DB, start the Streamlit UI.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Add your free OPENAI_API_KEY (Groq) and FALLBACK_API_KEY (Gemini), then re-run."
  exit 1
fi
uv sync
uv run python scripts/reset_demo.py
uv run streamlit run app.py
