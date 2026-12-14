# textplot: the web UI and API (`python -m textplot serve`). Deployed by github.com/nikhil1231/infra
# (stacks/textplot), which mounts ~/data/textplot at /data: the SQLite database (/data/textplot.db)
# and the raw exports under /data/data/, which the personal-data browser reads in place. Paths
# stored in the database are relative to /data, the working directory. No env file, no secrets.
FROM node:22.12-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.6 /uv /usr/local/bin/uv

RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app \
    UV_PYTHON_DOWNLOADS=never \
    TZ=Europe/London

WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-cache
COPY textplot ./textplot
COPY --from=web /web/dist ./web/dist

WORKDIR /data
EXPOSE 8765
CMD ["python", "-m", "textplot", "--db", "/data/textplot.db", "serve", "--host", "0.0.0.0", "--port", "8765"]
