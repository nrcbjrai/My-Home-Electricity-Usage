#!/usr/bin/env bash
set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CURRENT_USER="$(whoami)"

echo "=== Installing My-Home-Electricity-Usage in $APP_DIR for user $CURRENT_USER ==="

python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

mkdir -p "$APP_DIR/data"
chmod 700 "$APP_DIR/data"
if [ -f "$APP_DIR/data/electricity.db" ]; then
  chmod 600 "$APP_DIR/data/electricity.db"
fi

SERVICE_FILE="/etc/systemd/system/my-home-electricity.service"
sed -e "s|User=pi|User=$CURRENT_USER|g" \
    -e "s|/home/pi/My-Home-Electricity-Usage|$APP_DIR|g" \
    "$APP_DIR/deploy/my-home-electricity.service" | sudo tee "$SERVICE_FILE" > /dev/null

sudo systemctl daemon-reload
sudo systemctl enable my-home-electricity.service
sudo systemctl restart my-home-electricity.service

echo "=== Done! Check status with: sudo systemctl status my-home-electricity ==="
echo "=== Open dashboard at: http://$(hostname -I | awk '{print $1}'):8085 ==="
