#!/usr/bin/env bash
# Install backend packages, prepare MongoDB indexes and build the frontend. Run as the app user.
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"

cd "$APP_DIR/backend"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt -q
.venv/bin/python -m app.mongo.setup

cd "$APP_DIR/frontend"
npm ci --no-audit --no-fund
# Same origin as the API (nginx forwards /v1), so no VITE_API_URL.
VITE_API_URL= npm run build
