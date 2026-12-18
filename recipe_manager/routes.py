"""Core page routes and health check."""

from __future__ import annotations

from flask import Blueprint, jsonify, redirect, render_template, url_for

from . import db

bp = Blueprint("main", __name__)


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


@bp.route("/pantry")
def pantry_page():
    return render_template(
        "placeholder.html",
        active_nav="pantry",
        page_title="My Pantry",
        phase_label="Phase 4",
        description="Track pantry stock on hand along with a searchable history log of changes.",
    )


@bp.route("/baking-plan")
def baking_plan_page():
    return render_template(
        "placeholder.html",
        active_nav="baking_plan",
        page_title="Baking Plan",
        phase_label="Phase 4",
        description="Select recipes to generate pantry-aware shopping lists and printable baking packets.",
    )
