"""Baking Plans, pantry-aware shopping list generation, print views, and expiry cleanup."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import Blueprint, abort, jsonify, render_template, request

from . import db, recipes, units

bp = Blueprint("baking_plans", __name__)

PLAN_TTL_DAYS = 3


def cleanup_expired_plans(conn: sqlite3.Connection) -> int:
    """Delete baking plans whose expires_at timestamp is in the past."""
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    cur = conn.execute(
        "DELETE FROM baking_plans WHERE expires_at < ?",
        (now_str,),
    )
    if cur.rowcount > 0:
        conn.commit()
    return cur.rowcount


def build_shopping_list(
    conn: sqlite3.Connection,
    recipe_ids: list[int],
) -> list[dict[str, Any]]:
    """Aggregate ingredients across recipes and subtract compatible pantry stock."""
    if not recipe_ids:
        return []

    placeholders = ",".join("?" for _ in recipe_ids)
    rows = conn.execute(
        f"""
        SELECT ingredient_name, measurement, quantity
        FROM recipe_ingredients
        WHERE recipe_id IN ({placeholders})
        ORDER BY ingredient_name COLLATE NOCASE ASC
        """,
        recipe_ids,
    ).fetchall()

    aggregated = units.aggregate_ingredients(rows)

    # Index pantry stock by case-folded ingredient name for fast lookups.
    pantry_rows = conn.execute(
        """
        SELECT pi.quantity, pi.measurement, i.name AS ingredient_name
        FROM pantry_items pi
        INNER JOIN ingredients i ON i.id = pi.ingredient_id
        """
    ).fetchall()
    pantry_by_name = {
        r["ingredient_name"].casefold(): r for r in pantry_rows
    }

    shopping_list: list[dict[str, Any]] = []
    for item in aggregated:
        needed = float(item["total_quantity"])
        target_unit = item["measurement"]
        entry: dict[str, Any] = {
            "ingredient_name": item["ingredient_name"],
            "measurement": target_unit,
            "total_quantity": round(needed, 2),
            "pantry_quantity": 0.0,
            "to_buy": round(needed, 2),
            "unit_mismatch": False,
            "pantry_note": "",
        }

        pantry_row = pantry_by_name.get(item["ingredient_name"].casefold())
        if pantry_row and float(pantry_row["quantity"]) > 0:
            pantry_qty = float(pantry_row["quantity"])
            pantry_unit = str(pantry_row["measurement"])
            if units.units_compatible(pantry_unit, target_unit):
                converted = units.convert_measurement(pantry_qty, pantry_unit, target_unit)
                entry["pantry_quantity"] = round(converted, 2)
                entry["to_buy"] = round(max(0.0, needed - converted), 2)
            else:
                entry["unit_mismatch"] = True
                entry["pantry_note"] = f"{pantry_qty:g} {pantry_unit} in pantry"

        shopping_list.append(entry)

    return shopping_list


def _fetch_plan_summary_list(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT bp.id, bp.name, bp.created_at, bp.expires_at,
               COUNT(bpr.recipe_id) AS recipe_count
        FROM baking_plans bp
        LEFT JOIN baking_plan_recipes bpr ON bpr.plan_id = bp.id
        GROUP BY bp.id
        ORDER BY bp.created_at DESC, bp.id DESC
        """
    ).fetchall()
    plans: list[dict[str, Any]] = []
    for row in rows:
        recipe_rows = conn.execute(
            """
            SELECT r.id, r.name
            FROM baking_plan_recipes bpr
            INNER JOIN recipes r ON r.id = bpr.recipe_id
            WHERE bpr.plan_id = ?
            ORDER BY bpr.id ASC
            """,
            (row["id"],),
        ).fetchall()
        plans.append(
            {
                "id": row["id"],
                "name": row["name"],
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
                "recipe_count": row["recipe_count"],
                "recipe_ids": [r["id"] for r in recipe_rows],
                "recipe_names": [r["name"] for r in recipe_rows],
            }
        )
    return plans


def get_full_plan(conn: sqlite3.Connection, plan_id: int) -> dict[str, Any] | None:
    plan_row = conn.execute(
        "SELECT * FROM baking_plans WHERE id = ?", (plan_id,)
    ).fetchone()
    if plan_row is None:
        return None

    recipe_id_rows = conn.execute(
        "SELECT recipe_id FROM baking_plan_recipes WHERE plan_id = ? ORDER BY id ASC",
        (plan_id,),
    ).fetchall()
    recipe_ids = [r["recipe_id"] for r in recipe_id_rows]

    full_recipes = []
    for rid in recipe_ids:
        rec = recipes.get_full_recipe(conn, rid)
        if rec is not None:
            full_recipes.append(rec)

    shopping_list = build_shopping_list(conn, recipe_ids)
    return {
        "id": plan_row["id"],
        "name": plan_row["name"],
        "created_at": plan_row["created_at"],
        "expires_at": plan_row["expires_at"],
        "recipe_ids": recipe_ids,
        "shopping_list": shopping_list,
        "recipes": full_recipes,
    }


@bp.route("/baking-plan")
def baking_plan_page():
    conn = db.get_db()
    cleanup_expired_plans(conn)
    recipe_rows = conn.execute(
        "SELECT id, name, servings, calories_per_serving FROM recipes ORDER BY name COLLATE NOCASE ASC"
    ).fetchall()
    recipe_list = [
        {
            "id": r["id"],
            "name": r["name"],
            "servings": r["servings"],
            "calories_per_serving": r["calories_per_serving"],
        }
        for r in recipe_rows
    ]
    return render_template(
        "baking_plan.html",
        active_nav="baking_plan",
        recipes=recipe_list,
        active_plans=_fetch_plan_summary_list(conn),
    )


@bp.route("/baking-plan/<int:plan_id>/print")
def baking_plan_print(plan_id: int):
    conn = db.get_db()
    cleanup_expired_plans(conn)
    plan = get_full_plan(conn, plan_id)
    if plan is None:
        abort(404)

    mode = request.args.get("mode", "all").lower()
    if mode not in ("shopping", "recipes", "all"):
        mode = "all"

    return render_template(
        "baking_plan_print.html",
        plan=plan,
        mode=mode,
    )


@bp.route("/api/baking-plans", methods=["GET"])
def api_list_baking_plans():
    conn = db.get_db()
    cleanup_expired_plans(conn)
    return jsonify({"ok": True, "plans": _fetch_plan_summary_list(conn)})


@bp.route("/api/baking-plans/<int:plan_id>", methods=["GET"])
def api_get_baking_plan(plan_id: int):
    conn = db.get_db()
    cleanup_expired_plans(conn)
    plan = get_full_plan(conn, plan_id)
    if plan is None:
        return jsonify({"ok": False, "error": "Baking plan not found or expired."}), 404
    return jsonify({"ok": True, "plan": plan})


@bp.route("/api/baking-plans", methods=["POST"])
def api_create_baking_plan():
    conn = db.get_db()
    cleanup_expired_plans(conn)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    name = str(payload.get("name", "")).strip()
    if not name:
        return jsonify({"ok": False, "error": "Plan name is required."}), 400
    if len(name) > 255:
        return jsonify({"ok": False, "error": "Plan name must be 255 characters or fewer."}), 400

    raw_ids = payload.get("recipe_ids")
    if not isinstance(raw_ids, list) or len(raw_ids) == 0:
        return jsonify({"ok": False, "error": "Please select at least one recipe."}), 400

    # Deduplicate while preserving selection order.
    deduped_ids: list[int] = []
    seen: set[int] = set()
    for raw_id in raw_ids:
        try:
            rid = int(raw_id)
        except (TypeError, ValueError):
            continue
        if rid > 0 and rid not in seen:
            seen.add(rid)
            deduped_ids.append(rid)

    if not deduped_ids:
        return jsonify({"ok": False, "error": "Please select at least one valid recipe."}), 400

    placeholders = ",".join("?" for _ in deduped_ids)
    existing_rows = conn.execute(
        f"SELECT id FROM recipes WHERE id IN ({placeholders})",
        deduped_ids,
    ).fetchall()
    valid_set = {r["id"] for r in existing_rows}
    valid_ids = [rid for rid in deduped_ids if rid in valid_set]

    if not valid_ids:
        return jsonify({"ok": False, "error": "No valid recipes selected."}), 400

    expires_at = (datetime.now(timezone.utc) + timedelta(days=PLAN_TTL_DAYS)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    cur = conn.execute(
        "INSERT INTO baking_plans (name, expires_at) VALUES (?, ?)",
        (name, expires_at),
    )
    plan_id = cur.lastrowid
    assert plan_id is not None

    for rid in valid_ids:
        conn.execute(
            "INSERT INTO baking_plan_recipes (plan_id, recipe_id) VALUES (?, ?)",
            (plan_id, rid),
        )
    conn.commit()

    plan = get_full_plan(conn, plan_id)
    return jsonify({"ok": True, "plan": plan}), 201


@bp.route("/api/baking-plans/<int:plan_id>", methods=["DELETE"])
def api_delete_baking_plan(plan_id: int):
    conn = db.get_db()
    cur = conn.execute("DELETE FROM baking_plans WHERE id = ?", (plan_id,))
    conn.commit()
    if cur.rowcount == 0:
        return jsonify({"ok": False, "error": "Baking plan not found."}), 404
    return jsonify({"ok": True, "deleted_id": plan_id})
