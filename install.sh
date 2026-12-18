#!/bin/bash

# Recipe Manager CT — Installation Script for Proxmox LXC Container (Debian/Ubuntu)
# Installs Recipe Manager as a standalone Python/Flask + SQLite systemd service (no Docker).

set -euo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/recipe-manager}"
SERVICE_USER="${SERVICE_USER:-recipemgr}"
SERVICE_FILE="/etc/systemd/system/recipe-manager.service"
CLEANUP_SERVICE_FILE="/etc/systemd/system/recipe-manager-cleanup.service"
CLEANUP_TIMER_FILE="/etc/systemd/system/recipe-manager-cleanup.timer"
ENV_FILE="/etc/recipe-manager.env"

echo "=========================================="
echo "Recipe Manager CT Installation"
echo "=========================================="
echo ""

if [ "$EUID" -ne 0 ]; then
    echo "ERROR: This script must be run as root."
    echo "Please run: sudo bash install.sh"
    exit 1
fi

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"

echo "Step 1: Updating system packages..."
apt-get update -qq
apt-get install -y -qq python3 python3-pip python3-venv sqlite3

echo ""
echo "Step 2: Creating service user and directories..."
if ! id "$SERVICE_USER" &>/dev/null; then
    useradd -r -s /bin/false "$SERVICE_USER"
    echo "Created system user: $SERVICE_USER"
fi

mkdir -p "$INSTALL_DIR" "$INSTALL_DIR/instance"

echo ""
echo "Step 3: Copying application files to $INSTALL_DIR..."
cp "$SCRIPT_DIR/app.py" \
   "$SCRIPT_DIR/wsgi.py" \
   "$SCRIPT_DIR/gunicorn.conf.py" \
   "$SCRIPT_DIR/requirements.txt" \
   "$SCRIPT_DIR/install.sh" \
   "$SCRIPT_DIR/update.sh" \
   "$INSTALL_DIR/"
cp "$SCRIPT_DIR"/*.md "$INSTALL_DIR/" 2>/dev/null || true

rm -rf "$INSTALL_DIR/recipe_manager" "$INSTALL_DIR/templates" "$INSTALL_DIR/static" "$INSTALL_DIR/migration"
cp -r "$SCRIPT_DIR/recipe_manager" "$INSTALL_DIR/"
cp -r "$SCRIPT_DIR/templates" "$INSTALL_DIR/"
cp -r "$SCRIPT_DIR/static" "$INSTALL_DIR/"
if [ -d "$SCRIPT_DIR/migration" ]; then
    cp -r "$SCRIPT_DIR/migration" "$INSTALL_DIR/"
fi

echo ""
echo "Step 4: Setting up Python virtual environment..."
python3 -m venv "$INSTALL_DIR/venv"
"$INSTALL_DIR/venv/bin/pip" install --quiet --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install --quiet -r "$INSTALL_DIR/requirements.txt"

echo ""
echo "Step 5: Setting permissions..."
chown -R "$SERVICE_USER":"$SERVICE_USER" "$INSTALL_DIR"
chmod -R 755 "$INSTALL_DIR"
find "$INSTALL_DIR/instance" -type d -exec chmod 700 {} +
find "$INSTALL_DIR/instance" -type f -exec chmod 600 {} +

echo ""
echo "Step 6: Configuring environment file ($ENV_FILE)..."
if [ ! -f "$ENV_FILE" ]; then
    cat > "$ENV_FILE" << 'SETTINGS'
# Recipe Manager CT settings.
# Updates never overwrite this file. Uncomment a line to change a setting, then
# run: systemctl restart recipe-manager
#
# Listen address, port, and worker count
#RM_HOST=0.0.0.0
#RM_PORT=5000
#RM_WORKERS=2
#
# Optional: set an initial shared login password on first boot (only used if no
# password has been configured yet). Otherwise, set it in the browser on /setup.
#RM_INITIAL_PASSWORD=
#
# Session signing key. Normally generated automatically in instance/.secret_key.
#RM_SECRET_KEY=
#
# Set to 1 only if serving exclusively over HTTPS (e.g. behind a TLS proxy).
#RM_SECURE_COOKIES=0
SETTINGS
    chmod 600 "$ENV_FILE"
    echo "Created $ENV_FILE"
else
    echo "Keeping existing $ENV_FILE"
fi

echo ""
echo "Step 7: Installing systemd service and daily cleanup timer..."
cat > "$SERVICE_FILE" << EOF
[Unit]
Description=Recipe Book Manager (Standalone CT)
After=network.target

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$INSTALL_DIR
Environment="PATH=$INSTALL_DIR/venv/bin"
EnvironmentFile=-$ENV_FILE
ExecStart=$INSTALL_DIR/venv/bin/gunicorn -c $INSTALL_DIR/gunicorn.conf.py wsgi:app
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

cat > "$CLEANUP_SERVICE_FILE" << EOF
[Unit]
Description=Clean up expired Recipe Manager baking plans

[Service]
Type=oneshot
User=$SERVICE_USER
WorkingDirectory=$INSTALL_DIR
Environment="PATH=$INSTALL_DIR/venv/bin"
EnvironmentFile=-$ENV_FILE
ExecStart=$INSTALL_DIR/venv/bin/flask --app wsgi cleanup-plans
EOF

cat > "$CLEANUP_TIMER_FILE" << EOF
[Unit]
Description=Daily cleanup of expired Recipe Manager baking plans

[Timer]
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
EOF

echo ""
echo "Step 8: Enabling and starting services..."
systemctl daemon-reload
systemctl enable recipe-manager.service
systemctl enable --now recipe-manager-cleanup.timer
systemctl restart recipe-manager.service

sleep 2

if systemctl is-active --quiet recipe-manager.service; then
    LISTEN_PORT="$(grep -E '^[[:space:]]*RM_PORT=' "$ENV_FILE" 2>/dev/null | tail -n 1 | cut -d= -f2 | tr -d '[:space:]' || true)"
    LISTEN_PORT="${LISTEN_PORT:-5000}"
    LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
    LAN_IP="${LAN_IP:-<ct-ip>}"

    echo ""
    echo "=========================================="
    echo "Installation completed successfully!"
    echo "=========================================="
    echo ""
    echo "Recipe Manager is now running on:"
    echo ""
    echo "  http://${LAN_IP}:${LISTEN_PORT}"
    echo ""
    echo "On first visit, you will be prompted to create your shared login password."
    echo ""
    echo "Useful commands:"
    echo "  - Service status:  systemctl status recipe-manager"
    echo "  - Restart app:     systemctl restart recipe-manager"
    echo "  - View logs:       journalctl -u recipe-manager -f"
    echo "  - Cleanup timer:   systemctl status recipe-manager-cleanup.timer"
    echo ""
    echo "Settings file: $ENV_FILE"
    echo "SQLite DB:     $INSTALL_DIR/instance/recipes.db"
    echo ""
else
    echo ""
    echo "ERROR: recipe-manager.service failed to start."
    echo "Check logs with: journalctl -u recipe-manager -xe"
    exit 1
fi
