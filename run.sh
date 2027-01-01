#!/usr/bin/env bash
# One-command demo: install deps, reset the demo DB, build the page and start the web app on http://localhost:8000.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Add your free OPENAI_API_KEY (Groq) and FALLBACK_API_KEY (Gemini), then re-run."
  exit 1
fi
uv sync
uv run python scripts/reset_demo.py
make run
