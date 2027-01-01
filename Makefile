.PHONY: dev test reset run web
PORT ?= 8000
export PORT

# The API with reload, and the Vite dev server (which sends /api to it). Ctrl+C stops both.
dev:
	@trap 'kill $$pids 2>/dev/null' EXIT INT TERM; \
	uv run python server/main.py --reload & pids=$$!; \
	if [ -f web/package.json ]; then npm --prefix web run dev & pids="$$pids $$!"; \
	else echo "web/package.json does not exist yet: starting only the API"; fi; \
	wait

test:
	uv run pytest -q

# A running server keeps open bills in memory, so reset that one with POST /api/reset instead.
reset:
	@if curl -s -m 2 http://127.0.0.1:$(PORT)/healthz | grep -q '"voice"'; then \
	echo "The server is running on port $(PORT). Stop it first, or use: curl -X POST -H \"X-Demo-Key: ...\" http://127.0.0.1:$(PORT)/api/reset"; exit 1; fi
	uv run python scripts/reset_demo.py

web:
	@if [ -f web/package.json ]; then npm --prefix web ci && npm --prefix web run build; \
	else echo "web/package.json does not exist yet: serving the API without a page"; fi

run: web
	uv run python server/main.py
