#!/usr/bin/env bash
# One-time setup of the job portal on an Ubuntu/Debian VPS (run with sudo from the repo folder):
#   sudo DOMAIN=jobportal-mettle.duckdns.org EMAIL=you@example.com bash deploy/setup_vps.sh
# Before running: point the domain at this VPS's IP and put the production settings in backend/.env.
# Safe to run again. Other sites already on the VPS are not changed; set PORT if 8000 is taken.
set -euo pipefail

DOMAIN="${DOMAIN:?set DOMAIN, e.g. jobportal-mettle.duckdns.org}"
EMAIL="${EMAIL:-}"
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_USER="${APP_USER:-${SUDO_USER:-$(stat -c %U "$APP_DIR")}}"
# Backend port on 127.0.0.1. Pick a free one if another app on this VPS already uses 8000.
PORT="${PORT:-8000}"

if ss -ltn "sport = :$PORT" | grep -q LISTEN && ! systemctl is-active --quiet jobportal-backend; then
  echo "Port $PORT is already used by another program. Run again with PORT=<free port>." >&2
  exit 1
fi

if [ ! -f "$APP_DIR/backend/.env" ]; then
  echo "Missing $APP_DIR/backend/.env (copy backend/.env.example and fill it in)." >&2
  exit 1
fi

echo "== packages"
apt-get update -y
apt-get install -y python3 python3-venv python3-pip nginx certbot python3-certbot-nginx curl git
if ! command -v node >/dev/null; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
  apt-get install -y nodejs
elif [ "$(node -v | cut -c2- | cut -d. -f1)" -lt 18 ]; then
  # Not upgraded here: another app on this VPS may depend on the installed Node.
  echo "Node $(node -v) is older than 18. Upgrade it (or use nvm) and run again." >&2
  exit 1
fi

echo "== app (backend venv + frontend build) as $APP_USER"
sudo -u "$APP_USER" bash "$APP_DIR/deploy/build.sh"

echo "== backend service"
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__APP_USER__|$APP_USER|g" -e "s|__PORT__|$PORT|g" \
  "$APP_DIR/deploy/jobportal-backend.service" > /etc/systemd/system/jobportal-backend.service
systemctl daemon-reload
systemctl enable --now jobportal-backend
systemctl restart jobportal-backend

echo "== nginx"
# nginx (www-data) must be able to read frontend/dist
chmod o+x "$APP_DIR" "$(dirname "$APP_DIR")" 2>/dev/null || true
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__DOMAIN__|$DOMAIN|g" -e "s|__PORT__|$PORT|g" \
  "$APP_DIR/deploy/nginx-jobportal.conf" > /etc/nginx/sites-available/jobportal
ln -sf /etc/nginx/sites-available/jobportal /etc/nginx/sites-enabled/jobportal
# Other sites on this VPS are left as they are; this only adds the jobportal site.
nginx -t
systemctl reload nginx

if command -v ufw >/dev/null && ufw status | grep -q active; then
  ufw allow 'Nginx Full' || true
fi

echo "== https (Let's Encrypt)"
if [ -n "$EMAIL" ]; then
  certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos -m "$EMAIL" --redirect
else
  certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email --redirect
fi

echo "== check"
sleep 3
curl -fsS "https://$DOMAIN/health" && echo
echo "Done: https://$DOMAIN"
