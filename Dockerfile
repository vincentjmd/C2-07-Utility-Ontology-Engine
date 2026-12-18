# ==============================================================================
# C2-07 Utility Ontology Engine — Production Single-Service Cloud Run Image
# Serves built React/Vite SPA + FastAPI /api/* + /health on $PORT (default 8080)
# Aligned with TechBharat Official Cloud Run Guide (10 Dec 2026)
# ==============================================================================

# Stage 1: Build static React/Vite production bundle
FROM node:20-alpine AS frontend-builder

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
# Empty VITE_API_BASE_URL ensures same-origin /api/* and /health calls on Cloud Run
ENV VITE_API_BASE_URL=""
RUN npm run build


# Stage 2: Production Python/FastAPI runtime serving API + built SPA
FROM python:3.13-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --shell /bin/bash appuser

COPY backend ./backend
COPY alembic.ini .
COPY --from=frontend-builder /frontend/dist ./frontend/dist

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV APP_ENV=production
ENV HOST=0.0.0.0
ENV PORT=8080
ENV FRONTEND_DIST_DIR=/app/frontend/dist

RUN chown -R appuser:appuser /app
USER appuser

EXPOSE 8080

# Health check uses PORT env var dynamically for Cloud Run parity
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD sh -c 'curl -fsS http://127.0.0.1:${PORT:-8080}/health || exit 1'

CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 75"]
