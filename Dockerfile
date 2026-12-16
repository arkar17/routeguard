# RouteGuard: one container serving the React build and the Django API (same origin).
# No secrets are baked in: TOMTOM_API_KEY, DJANGO_SECRET_KEY and DJANGO_ALLOWED_HOSTS come
# from the runtime environment.

# ---- Frontend build ---------------------------------------------------------------------
FROM node:24-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- Backend runtime --------------------------------------------------------------------
FROM python:3.13-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/backend/.venv/bin:$PATH" \
    DJANGO_DEBUG=false \
    ROUTEGUARD_FRONTEND_DIST=/app/frontend/dist
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/ ./
COPY --from=frontend /app/frontend/dist /app/frontend/dist
# Precompressed .gz copies are served by WhiteNoise to clients that accept gzip.
# staticfiles/ (STATIC_ROOT) stays empty: no Django-collected assets are served, but its
# absence makes WhiteNoise warn at startup. Root-owned and read-only for the app user.
RUN python -m whitenoise.compress /app/frontend/dist \
    && mkdir -p /app/backend/staticfiles \
    && useradd --system --no-create-home routeguard
USER routeguard
EXPOSE 10000
CMD ["gunicorn", "--config", "gunicorn.conf.py", "config.wsgi:application"]
