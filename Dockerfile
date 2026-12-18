# GridBench: una sola imagen (UI compilada + API + servidores Modbus).

# --- 1) frontend: rsbuild -> dist estático -------------------------------------------
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 2) backend: dependencias con uv en un venv ---------------------------------------
FROM python:3.13-slim AS deps
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/README.md ./
COPY backend/src ./src
RUN uv sync --frozen --no-dev --no-editable

# --- 3) runtime: solo venv + dist, usuario sin privilegios ----------------------------
FROM python:3.13-slim
# NET_BIND_SERVICE solo para el intérprete: permite puertos < 1024 (Modbus estándar 502)
# sin ejecutar como root.
RUN apt-get update && apt-get install -y --no-install-recommends libcap2-bin \
 && setcap cap_net_bind_service=+ep "$(readlink -f /usr/local/bin/python3)" \
 && apt-get purge -y libcap2-bin && apt-get autoremove -y && rm -rf /var/lib/apt/lists/* \
 && useradd --system --uid 10001 --gid dialout --home /app gridbench \
 && mkdir -p /data && chown gridbench:dialout /data
WORKDIR /app
COPY --from=deps /app/.venv /app/.venv
COPY --from=web /web/dist /app/ui
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    GRIDBENCH_DATA=/data \
    GRIDBENCH_FRONTEND=/app/ui \
    GRIDBENCH_PORT=8095
USER gridbench
EXPOSE 8095
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"GRIDBENCH_PORT\"]}/api/catalog',timeout=2)"
CMD ["gridbench"]
