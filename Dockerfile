# Stage 1: Build frontend static export
FROM node:20-slim AS frontend-build

WORKDIR /build
# Copy before installing: npm ci replaces any node_modules copied from the host.
COPY frontend/ .
RUN npm ci && npm run build

# Stage 2: Production image with backend + static frontend
FROM python:3.12-slim

WORKDIR /app

# Install uv
COPY --from=ghcr.io/astral-sh/uv:0.11.33 /uv /uvx /usr/local/bin/

# Install Python dependencies. --locked fails the build if uv.lock is out of date.
COPY backend/ backend/
RUN cd backend && uv sync --locked --no-dev

# Copy frontend build output as static files
COPY --from=frontend-build /build/out/ static/

EXPOSE 8000

WORKDIR /app/backend

# python:3.12-slim has no curl. urlopen raises, so exits non-zero, on errors and 4xx/5xx.
HEALTHCHECK --interval=5s --timeout=3s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"]

# --no-sync: run what was installed above instead of re-resolving (and adding the
# dev dependencies) every time the container starts.
CMD ["uv", "run", "--no-sync", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
