# Recipe Manager CT

A lightweight, self-hosted **Recipe Book Manager** built with **Python/Flask, SQLite, Gunicorn, and `systemd`** — designed to run directly inside a **Proxmox LXC container (CT) without Docker**.

Ported from the WordPress `Recipe-Manager` plugin into a clean, single-CT standalone web application with a shared login and one-time WordPress data migration.

---

## Features

- **Ingredient Database** — Manage ingredients with serving size/unit, calories, protein, carbs, sugar, and cost per serving.
- **Recipe Manager** — Create, edit, view, search, scale, print, and delete recipes. Includes live nutrition & cost totals (whole recipe + per serving), drag-and-drop + arrow-button instruction step reordering, and scaled printing.
- **Pantry Manager & History Log** — Track pantry stock linked to your ingredient database (quantity, unit, brand, product, store, lot #, cost paid) with a searchable audit log (`Added` / `Updated` / `Removed`).
- **Baking Plans & Pantry-Aware Shopping Lists** — Combine multiple recipes, consolidate mixed units (`tsp`/`tbsp`/`fl oz`/`cup`, `grams`/`lbs`, `whole`), automatically subtract compatible pantry stock, view recipe cards below the list, and print Shopping List, Recipes, or All. Plans expire automatically after 3 days.
- **Single Shared Login** — Browser-based first-run password setup (or headless env var), CSRF protection, and in-app password management under **Settings**.
- **One-Time WordPress Migration** — Uploadable WordPress Admin exporter plugin (`recipe-book-exporter.zip`) + in-app **Settings** JSON importer with dry-run preview.

---

## Recommended Proxmox LXC Container Specs

- **Template**: Debian 12 (Bookworm) or Debian 13 (Trixie) — unprivileged CT
- **CPU**: 1 vCPU
- **Memory**: 512 MB RAM (256 MB also works)
- **Disk**: 4 GB
- **Network**: Static LAN IP or DHCP reservation (direct LAN access on port `5000` by default)
- **Docker / Nesting**: Not required

---

## Installation on a Proxmox CT

1. Open the CT console (or SSH in as `root`) and install `git`:
   ```bash
   apt-get update && apt-get install -y git
   ```

2. Clone this private repository (using a GitHub Personal Access Token or SSH deploy key):
   ```bash
   git clone https://github.com/alreadyded1/Recipe-Manager-CT.git /root/Recipe-Manager-CT
   cd /root/Recipe-Manager-CT
   ```

3. Run the installer:
   ```bash
   bash install.sh
   ```

4. Open the app in your browser at:
   ```text
   http://<ct-ip>:5000
   ```
   On first visit you will be redirected to `/setup` to create your shared login password.

---

## Migrating Data from WordPress (WP Admin Only)

No SSH or phpMyAdmin access to WordPress is required.

### Step 1 — Export JSON from WordPress Admin

1. Grab `migration/recipe-book-exporter.zip` from this repo *(or regenerate it locally with `python3 migration/build_exporter_zip.py`)*.
2. In WordPress Admin, go to **Plugins → Add New → Upload Plugin**, select `recipe-book-exporter.zip`, click **Install Now**, and **Activate**.
3. Go to **Tools → Export Recipe Book**.
4. Verify the record counts shown (keep **All users** selected unless you want a single WP user's data) and click **Download JSON Export** (`recipe-book-export-YYYY-MM-DD.json`).
5. Deactivate and delete the exporter plugin from WordPress.

### Step 2 — Import into Recipe Manager CT

**Option A — Browser Upload (Recommended):**
1. Sign in to your new Recipe Manager CT (`http://<ct-ip>:5000`).
2. Open **Settings → Import WordPress Recipe Book Data**.
3. Choose your `recipe-book-export-*.json` file and click **Preview (Dry Run)** to inspect counts and any warnings without modifying the database.
4. Click **Import Data**.

**Option B — CLI Import on the CT:**
```bash
/opt/recipe-manager/venv/bin/python /opt/recipe-manager/migration/import_wp.py \
    /path/to/recipe-book-export.json \
    --db /opt/recipe-manager/instance/recipes.db \
    --dry-run

# Remove --dry-run to commit:
/opt/recipe-manager/venv/bin/python /opt/recipe-manager/migration/import_wp.py \
    /path/to/recipe-book-export.json \
    --db /opt/recipe-manager/instance/recipes.db
```

---

## Configuration & Operations

Settings live in `/etc/recipe-manager.env` and are preserved across updates.

```ini
# Listen address, port, and worker count
RM_HOST=0.0.0.0
RM_PORT=5000
RM_WORKERS=2

# Optional: seed initial password on first boot (ignored once a password exists)
#RM_INITIAL_PASSWORD=

# Set to 1 only if served strictly over HTTPS behind a reverse proxy
RM_SECURE_COOKIES=0
```

After editing `/etc/recipe-manager.env`, apply changes with:
```bash
systemctl restart recipe-manager
```

### Useful Commands

```bash
systemctl status recipe-manager                 # Check web app status
journalctl -u recipe-manager -f                 # Tail live logs
systemctl status recipe-manager-cleanup.timer   # Check daily expired-plan cleanup timer
curl http://127.0.0.1:5000/health               # Verify app + SQLite health
```

### Updating

From your git clone inside the CT:
```bash
cd /root/Recipe-Manager-CT
git pull
bash update.sh
```
`update.sh` automatically backs up `/opt/recipe-manager/instance` to `/root/recipe-manager-backup-<timestamp>` before touching any files and never overwrites `/etc/recipe-manager.env`.

### Backups

All persistent data lives in a single directory: `/opt/recipe-manager/instance/` (`recipes.db` and `.secret_key`). Standard Proxmox CT snapshots/backups capture everything cleanly, or you can take a hot SQLite backup anytime:
```bash
sqlite3 /opt/recipe-manager/instance/recipes.db ".backup '/root/recipes-backup.db'"
```

---

## Local Development & Testing

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt pytest

# Run automated test suite
pytest -v

# Run local dev server on http://127.0.0.1:5000
python3 app.py
```
