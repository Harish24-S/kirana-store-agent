# The whole app in one container: page, API, voice brain and the 4 MCP servers. Settings: docs/DEPLOY.md
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN pip install --no-cache-dir uv
WORKDIR /app
# Compiled ahead, because the free plan has a tenth of a CPU and five Python processes to start
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY . .
COPY --from=web /web/dist web/dist
RUN python -m compileall -q agent common scripts server servers voice \
 && useradd --create-home shop && mkdir -p data && chown -R shop data
USER shop
# Everything that is not a secret. The host sets PORT; keys are set in the host's own settings.
ENV HOST=0.0.0.0 PORT=8000 TZ=Asia/Kolkata DB_PATH=/app/data/kirana.db PYTHONUNBUFFERED=1 \
    RESET_ON_START=1 BEHIND_PROXY=1 NEW_CUSTOMERS=private PARSER_MODE=rules \
    STT_MODEL=audira VOICE_ID=aurivox-1/ananya \
    OPENAI_BASE_URL=https://api.groq.com/openai/v1 \
    PARSER_MODELS=openai/gpt-oss-20b,qwen/qwen3.8-27b,openai/gpt-oss-120b \
    FALLBACK_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/ FALLBACK_MODEL=gemma-4-31b-it
EXPOSE 8000
# One process only: bills, sessions and the voice connection are in its memory
CMD ["/app/.venv/bin/python", "server/main.py"]
