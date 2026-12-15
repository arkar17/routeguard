#!/usr/bin/env bash
# Reproducible production build without Docker: locked installs, Vite build, gzip copies.
set -euo pipefail
cd "$(dirname "$0")/.."
(cd frontend && npm ci && npm run build)
(cd backend && uv sync --locked --no-dev && uv run --no-dev python -m whitenoise.compress ../frontend/dist)
echo "Built. Start with: cd backend && DJANGO_DEBUG=false DJANGO_SECRET_KEY=... DJANGO_ALLOWED_HOSTS=... uv run --no-dev gunicorn --config gunicorn.conf.py config.wsgi:application"
