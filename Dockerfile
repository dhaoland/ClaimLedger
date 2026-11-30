FROM node:22-bookworm-slim AS web
WORKDIR /work
RUN npm install --global pnpm@10.15.1 --fetch-timeout=30000 --no-audit --no-fund
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm typecheck && pnpm build

FROM python:3.12-slim-bookworm AS app
COPY --from=ghcr.io/astral-sh/uv:0.9.28 /uv /usr/local/bin/uv
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONUTF8=1 UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src/ src/
RUN uv sync --locked --no-dev
COPY alembic.ini ./
COPY migrations/ migrations/
COPY fixtures/ fixtures/
COPY --from=web /work/dist web/dist
CMD ["sh", "-ec", "alembic upgrade head && python -m claimledger.storage.seed && exec uvicorn claimledger.api.app:app --host 0.0.0.0 --port 8460"]
