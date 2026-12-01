#!/usr/bin/env bash
# Pull the latest code, rebuild and restart. Run on the VPS from the repo folder:
#   bash deploy/update.sh
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP_DIR"
git pull --ff-only
bash deploy/build.sh
sudo systemctl restart jobportal-backend
sleep 3
curl -fsS http://127.0.0.1:8000/health && echo " backend ok"
