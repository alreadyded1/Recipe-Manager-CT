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
    return redirect(url_for("main.recipes_list"))


@bp.route("/recipes")
def recipes_list():
    return render_template(
        "placeholder.html",
        active_nav="recipes",
        page_title="My Recipes",
        phase_label="Phase 3",
        description="Browse, search, view, scale, edit, print, and delete your recipes.",
    )


@bp.route("/recipes/new")
def recipe_create():
    return render_template(
        "placeholder.html",
        active_nav="create_recipe",
        page_title="Create Recipe",
        phase_label="Phase 3",
        description="Build recipes with auto-calculated nutrition/cost and drag-to-reorder steps.",
    )


@bp.route("/ingredients")
def ingredients_page():
    return render_template(
        "placeholder.html",
        active_nav="ingredients",
        page_title="Ingredient Database",
        phase_label="Phase 2",
        description="Manage your ingredient library with serving sizes, macros, and cost per serving.",
    )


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
