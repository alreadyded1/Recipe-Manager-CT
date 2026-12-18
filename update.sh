#!/bin/bash

# Recipe Manager CT — Safe Update Script for Proxmox LXC Container
# Backs up instance/ (SQLite DB + secret key), updates code and venv packages,
# preserves /etc/recipe-manager.env, and restarts recipe-manager.service.
#
# Usage:
#   - From a local git clone after `git pull`:
#       sudo bash update.sh
#   - Or specify a source directory explicitly:
#       sudo RM_UPDATE_SOURCE=/root/Recipe-Manager-CT bash update.sh
#   - Or pull directly from GitHub (if git auth / SSH key is configured for root):
#       sudo GITHUB_REPO=git@github.com:alreadyded1/Recipe-Manager-CT.git bash /opt/recipe-manager/update.sh

set -euo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/recipe-manager}"
SERVICE_USER="${SERVICE_USER:-recipemgr}"
SERVICE_FILE="/etc/systemd/system/recipe-manager.service"
CLEANUP_SERVICE_FILE="/etc/systemd/system/recipe-manager-cleanup.service"
CLEANUP_TIMER_FILE="/etc/systemd/system/recipe-manager-cleanup.timer"
ENV_FILE="/etc/recipe-manager.env"
GITHUB_REPO="${GITHUB_REPO:-https://github.com/alreadyded1/Recipe-Manager-CT.git}"
GITHUB_BRANCH="${GITHUB_BRANCH:-main}"

echo "=========================================="
echo "Recipe Manager CT Update"
echo "=========================================="
echo ""

if [ "$EUID" -ne 0 ]; then
    echo "ERROR: This script must be run as root."
    echo "Please run: sudo bash update.sh"
    exit 1
fi

if [ ! -d "$INSTALL_DIR" ]; then
    echo "ERROR: Installation not found at $INSTALL_DIR."
    echo "Please run install.sh first."
    exit 1
fi

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )"
SOURCE_DIR="${RM_UPDATE_SOURCE:-}"
CLEANUP_TEMP=""

cleanup_temp_dir() {
    if [ -n "$CLEANUP_TEMP" ] && [ -d "$CLEANUP_TEMP" ]; then
        rm -rf "$CLEANUP_TEMP"
    fi
}
trap cleanup_temp_dir EXIT

if [ -z "$SOURCE_DIR" ]; then
    if [ "$SCRIPT_DIR" != "$INSTALL_DIR" ] && [ -f "$SCRIPT_DIR/wsgi.py" ]; then
        SOURCE_DIR="$SCRIPT_DIR"
        echo "Step 1: Using local source directory: $SOURCE_DIR"
    else
        echo "Step 1: Downloading latest code from GitHub ($GITHUB_BRANCH)..."
        if ! command -v git &>/dev/null; then
            apt-get update -qq
            apt-get install -y -qq git
        fi
        CLEANUP_TEMP="/tmp/recipe-manager-update-$(date +%Y%m%d%H%M%S)"
        if ! git clone -q --depth 1 --branch "$GITHUB_BRANCH" "$GITHUB_REPO" "$CLEANUP_TEMP"; then
            echo "ERROR: Failed to clone $GITHUB_REPO. Nothing was changed."
            echo "Tip: For a private repo, pull your local clone first and run: sudo bash update.sh"
            exit 1
        fi
        if ! cmp -s "$CLEANUP_TEMP/update.sh" "${BASH_SOURCE[0]}"; then
            echo "Handing off to newer update.sh from the downloaded release..."
            RM_UPDATE_SOURCE="$CLEANUP_TEMP" exec bash "$CLEANUP_TEMP/update.sh"
        fi
        SOURCE_DIR="$CLEANUP_TEMP"
    fi
else
    echo "Step 1: Using source directory: $SOURCE_DIR"
fi

if [ ! -f "$SOURCE_DIR/wsgi.py" ] || [ ! -d "$SOURCE_DIR/recipe_manager" ]; then
    echo "ERROR: $SOURCE_DIR does not appear to contain Recipe Manager CT."
    exit 1
fi

echo ""
echo "Step 2: Stopping recipe-manager.service..."
systemctl stop recipe-manager.service

echo ""
echo "Step 3: Backing up instance data..."
BACKUP_DIR="/root/recipe-manager-backup-$(date +%Y%m%d%H%M%S)"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
if [ -d "$INSTALL_DIR/instance" ]; then
    cp -a "$INSTALL_DIR/instance" "$BACKUP_DIR/"
    echo "Backup saved to: $BACKUP_DIR/instance"
fi

echo ""
echo "Step 4: Updating application files (preserving instance/ and $ENV_FILE)..."
cp "$SOURCE_DIR/app.py" \
   "$SOURCE_DIR/wsgi.py" \
   "$SOURCE_DIR/gunicorn.conf.py" \
   "$SOURCE_DIR/requirements.txt" \
   "$SOURCE_DIR/install.sh" \
   "$SOURCE_DIR/update.sh" \
   "$INSTALL_DIR/"
cp "$SOURCE_DIR"/*.md "$INSTALL_DIR/" 2>/dev/null || true

rm -rf "$INSTALL_DIR/recipe_manager" "$INSTALL_DIR/templates" "$INSTALL_DIR/static" "$INSTALL_DIR/migration"
cp -r "$SOURCE_DIR/recipe_manager" "$INSTALL_DIR/"
cp -r "$SOURCE_DIR/templates" "$INSTALL_DIR/"
cp -r "$SOURCE_DIR/static" "$INSTALL_DIR/"
if [ -d "$SOURCE_DIR/migration" ]; then
    cp -r "$SOURCE_DIR/migration" "$INSTALL_DIR/"
fi

echo ""
echo "Step 5: Updating Python dependencies..."
if [ ! -d "$INSTALL_DIR/venv" ]; then
    python3 -m venv "$INSTALL_DIR/venv"
fi
"$INSTALL_DIR/venv/bin/pip" install --quiet --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install --quiet -r "$INSTALL_DIR/requirements.txt"

echo ""
echo "Step 6: Refreshing permissions and systemd units..."
chown -R "$SERVICE_USER":"$SERVICE_USER" "$INSTALL_DIR"
chmod -R 755 "$INSTALL_DIR"
mkdir -p "$INSTALL_DIR/instance"
find "$INSTALL_DIR/instance" -type d -exec chmod 700 {} +
find "$INSTALL_DIR/instance" -type f -exec chmod 600 {} +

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

systemctl daemon-reload
systemctl enable --now recipe-manager-cleanup.timer

echo ""
echo "Step 7: Starting recipe-manager.service..."
systemctl start recipe-manager.service
sleep 2

if systemctl is-active --quiet recipe-manager.service; then
    echo ""
    echo "=========================================="
    echo "Update completed successfully!"
    echo "=========================================="
    echo "Backup preserved at: $BACKUP_DIR"
    echo "Check logs:          journalctl -u recipe-manager -n 50"
else
    echo ""
    echo "ERROR: recipe-manager.service failed to start after update!"
    echo "Backup is safe at: $BACKUP_DIR"
    echo "Check logs with:   journalctl -u recipe-manager -xe"
    exit 1
fi
