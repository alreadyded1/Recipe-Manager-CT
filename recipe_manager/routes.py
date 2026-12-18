"""Core page routes, health check, and WordPress import endpoint."""

from __future__ import annotations

import json

from flask import Blueprint, jsonify, redirect, request, url_for

from . import db, importer

bp = Blueprint("main", __name__)

MAX_IMPORT_BYTES = 20 * 1024 * 1024  # 20 MB


@bp.route("/health")
def health():
    """Unauthenticated health check verifying SQLite reachability."""
    try:
        db.get_db().execute("SELECT 1").fetchone()
    except Exception:
        return jsonify({"ok": False, "status": "db_error"}), 503
    return jsonify({"ok": True, "status": "healthy"})


@bp.route("/")
def index():
    return redirect(url_for("recipes.recipes_list"))


@bp.route("/api/import/wordpress", methods=["POST"])
def api_import_wordpress():
    """Import (or dry-run preview) a WordPress Recipe Book Exporter JSON file."""
    dry_run = False
    skip_existing = True

    if "file" in request.files:
        uploaded = request.files["file"]
        raw_bytes = uploaded.read(MAX_IMPORT_BYTES + 1)
        if len(raw_bytes) > MAX_IMPORT_BYTES:
            return jsonify({"ok": False, "error": "Import file exceeds 20 MB limit."}), 413
        if not raw_bytes:
            return jsonify({"ok": False, "error": "Uploaded file is empty."}), 400
        try:
            payload = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return jsonify({"ok": False, "error": f"Invalid JSON file: {exc}"}), 400

        dry_run = request.form.get("dry_run", "").lower() in ("1", "true", "yes")
        overwrite = request.form.get("overwrite", "").lower() in ("1", "true", "yes")
        skip_existing = not overwrite
    else:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"ok": False, "error": "Please upload a JSON export file."}), 400
        dry_run = bool(body.get("dry_run", False))
        skip_existing = not bool(body.get("overwrite", False))
        payload = body.get("data") if isinstance(body.get("data"), dict) else body

    conn = db.get_db()
    try:
        summary = importer.import_wp_export(
            conn,
            payload,
            dry_run=dry_run,
            skip_existing=skip_existing,
        )
    except importer.ImportValidationError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    stats = {
        "ingredients": conn.execute("SELECT COUNT(*) FROM ingredients").fetchone()[0],
        "recipes": conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0],
        "pantry_items": conn.execute("SELECT COUNT(*) FROM pantry_items").fetchone()[0],
        "baking_plans": conn.execute("SELECT COUNT(*) FROM baking_plans").fetchone()[0],
    }
    return jsonify({"ok": True, "summary": summary, "stats": stats})
