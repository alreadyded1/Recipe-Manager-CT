"""Baking Plans, batch multipliers, interactive shopping lists, restock, bake deduction, and print views."""

from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import Blueprint, abort, jsonify, render_template, request

from . import db, pantry, recipes, units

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


def _make_item_key(ingredient_name: str, measurement: str) -> str:
    return f"{ingredient_name.casefold()}|{measurement}"


def build_shopping_list(
    conn: sqlite3.Connection,
    recipe_entries: list[tuple[int, float]],
    checked_state: dict[str, dict[str, bool]] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate scaled ingredients across recipes and subtract compatible pantry stock."""
    if not recipe_entries:
        return []

    mult_by_recipe = {rid: float(mult) for rid, mult in recipe_entries}
    recipe_ids = list(mult_by_recipe.keys())
    placeholders = ",".join("?" for _ in recipe_ids)
    rows = conn.execute(
        f"""
        SELECT recipe_id, ingredient_name, measurement, quantity
        FROM recipe_ingredients
        WHERE recipe_id IN ({placeholders})
        ORDER BY ingredient_name COLLATE NOCASE ASC
        """,
        recipe_ids,
    ).fetchall()

    scaled_rows = [
        {
            "ingredient_name": r["ingredient_name"],
            "measurement": r["measurement"],
            "quantity": float(r["quantity"]) * mult_by_recipe.get(r["recipe_id"], 1.0),
        }
        for r in rows
    ]

    # Index ingredients (id + grams_per_cup density) by case-folded name.
    ing_rows = conn.execute("SELECT id, name, grams_per_cup FROM ingredients").fetchall()
    ing_by_name = {r["name"].casefold(): r for r in ing_rows}
    grams_per_cup_by_name = {
        r["name"]: r["grams_per_cup"] for r in ing_rows if r["grams_per_cup"] is not None
    }

    aggregated = units.aggregate_ingredients(scaled_rows, grams_per_cup_by_name)

    # Index pantry stock by case-folded ingredient name for fast lookups.
    pantry_rows = conn.execute(
        """
        SELECT pi.quantity, pi.measurement, i.name AS ingredient_name, i.grams_per_cup
        FROM pantry_items pi
        INNER JOIN ingredients i ON i.id = pi.ingredient_id
        """
    ).fetchall()
    pantry_by_name = {r["ingredient_name"].casefold(): r for r in pantry_rows}

    checked_map = checked_state or {}
    shopping_list: list[dict[str, Any]] = []
    for item in aggregated:
        needed = float(item["total_quantity"])
        target_unit = item["measurement"]
        name = item["ingredient_name"]
        key = _make_item_key(name, target_unit)
        state = checked_map.get(key, {})
        ing_meta = ing_by_name.get(name.casefold())

        entry: dict[str, Any] = {
            "item_key": key,
            "ingredient_id": ing_meta["id"] if ing_meta else None,
            "ingredient_name": name,
            "measurement": target_unit,
            "total_quantity": round(needed, 2),
            "pantry_quantity": 0.0,
            "to_buy": round(needed, 2),
            "unit_mismatch": False,
            "pantry_note": "",
            "checked": bool(state.get("checked", False)),
            "restocked": bool(state.get("restocked", False)),
        }

        pantry_row = pantry_by_name.get(name.casefold())
        if pantry_row and float(pantry_row["quantity"]) > 0:
            pantry_qty = float(pantry_row["quantity"])
            pantry_unit = str(pantry_row["measurement"])
            density = pantry_row["grams_per_cup"]
            if units.units_compatible(pantry_unit, target_unit, density):
                converted = units.convert_measurement(
                    pantry_qty, pantry_unit, target_unit, density
                )
                entry["pantry_quantity"] = round(converted, 2)
                entry["to_buy"] = round(max(0.0, needed - converted), 2)
            else:
                entry["unit_mismatch"] = True
                entry["pantry_note"] = (
                    f"{pantry_qty:g} {pantry_unit} in pantry (add g/cup on ingredient to auto-convert)"
                )

        shopping_list.append(entry)

    return shopping_list


def _format_multiplier_label(mult: float) -> str:
    if mult == 1.0:
        return ""
    return f" ({mult:g}x)"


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
            SELECT r.id, r.name, bpr.multiplier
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
                "recipe_names": [
                    f"{r['name']}{_format_multiplier_label(float(r['multiplier']))}"
                    for r in recipe_rows
                ],
            }
        )
    return plans


def get_full_plan(conn: sqlite3.Connection, plan_id: int) -> dict[str, Any] | None:
    plan_row = conn.execute(
        "SELECT * FROM baking_plans WHERE id = ?", (plan_id,)
    ).fetchone()
    if plan_row is None:
        return None

    bpr_rows = conn.execute(
        "SELECT recipe_id, multiplier FROM baking_plan_recipes WHERE plan_id = ? ORDER BY id ASC",
        (plan_id,),
    ).fetchall()
    recipe_entries = [(int(r["recipe_id"]), float(r["multiplier"])) for r in bpr_rows]

    checked_rows = conn.execute(
        "SELECT item_key, checked, restocked FROM baking_plan_checked_items WHERE plan_id = ?",
        (plan_id,),
    ).fetchall()
    checked_state = {
        r["item_key"]: {"checked": bool(r["checked"]), "restocked": bool(r["restocked"])}
        for r in checked_rows
    }

    full_recipes: list[dict[str, Any]] = []
    for rid, mult in recipe_entries:
        rec = recipes.get_full_recipe(conn, rid)
        if rec is None:
            continue
        scaled_ings = [
            {
                **ing,
                "scaled_quantity": round(float(ing["quantity"]) * mult, 2),
            }
            for ing in rec["ingredients"]
        ]
        rec["multiplier"] = mult
        rec["scaled_servings"] = round(rec["servings"] * mult, 2)
        rec["scaled_ingredients"] = scaled_ings
        full_recipes.append(rec)

    shopping_list = build_shopping_list(conn, recipe_entries, checked_state=checked_state)
    return {
        "id": plan_row["id"],
        "name": plan_row["name"],
        "created_at": plan_row["created_at"],
        "expires_at": plan_row["expires_at"],
        "recipe_ids": [rid for rid, _ in recipe_entries],
        "shopping_list": shopping_list,
        "recipes": full_recipes,
    }


def _parse_recipe_entries(payload: dict[str, Any]) -> list[tuple[int, float]]:
    """Parse either new `recipes: [{recipe_id, multiplier}]` or legacy `recipe_ids: [id]`."""
    entries: list[tuple[int, float]] = []
    seen: set[int] = set()

    raw_recipes = payload.get("recipes")
    if isinstance(raw_recipes, list) and len(raw_recipes) > 0:
        for item in raw_recipes:
            if not isinstance(item, dict):
                continue
            try:
                rid = int(item.get("recipe_id", 0))
                mult = float(item.get("multiplier", 1.0))
            except (TypeError, ValueError):
                continue
            if rid <= 0 or rid in seen or not math.isfinite(mult) or mult <= 0 or mult > 50:
                continue
            seen.add(rid)
            entries.append((rid, round(mult, 2)))
        return entries

    raw_ids = payload.get("recipe_ids")
    if isinstance(raw_ids, list):
        for raw_id in raw_ids:
            try:
                rid = int(raw_id)
            except (TypeError, ValueError):
                continue
            if rid > 0 and rid not in seen:
                seen.add(rid)
                entries.append((rid, 1.0))
    return entries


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

    requested = _parse_recipe_entries(payload)
    if not requested:
        return jsonify({"ok": False, "error": "Please select at least one valid recipe."}), 400

    req_ids = [rid for rid, _ in requested]
    placeholders = ",".join("?" for _ in req_ids)
    existing_rows = conn.execute(
        f"SELECT id FROM recipes WHERE id IN ({placeholders})",
        req_ids,
    ).fetchall()
    valid_set = {r["id"] for r in existing_rows}
    valid_entries = [(rid, mult) for rid, mult in requested if rid in valid_set]

    if not valid_entries:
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

    for rid, mult in valid_entries:
        conn.execute(
            "INSERT INTO baking_plan_recipes (plan_id, recipe_id, multiplier) VALUES (?, ?, ?)",
            (plan_id, rid, mult),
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


@bp.route("/api/baking-plans/<int:plan_id>/items/check", methods=["PATCH"])
def api_toggle_shopping_item(plan_id: int):
    """Persist checked state for a shopping list item on a baking plan."""
    conn = db.get_db()
    exists = conn.execute("SELECT id FROM baking_plans WHERE id = ?", (plan_id,)).fetchone()
    if exists is None:
        return jsonify({"ok": False, "error": "Baking plan not found."}), 404

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    item_key = str(payload.get("item_key", "")).strip()
    if not item_key:
        return jsonify({"ok": False, "error": "item_key is required."}), 400

    checked = 1 if bool(payload.get("checked", True)) else 0
    conn.execute(
        """
        INSERT INTO baking_plan_checked_items (plan_id, item_key, checked, updated_at)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(plan_id, item_key) DO UPDATE SET
            checked = excluded.checked,
            updated_at = CURRENT_TIMESTAMP
        """,
        (plan_id, item_key, checked),
    )
    conn.commit()
    return jsonify({"ok": True, "item_key": item_key, "checked": bool(checked)})


@bp.route("/api/baking-plans/<int:plan_id>/restock", methods=["POST"])
def api_restock_checked_items(plan_id: int):
    """Add checked (not yet restocked) shopping-list quantities directly into Pantry Stock."""
    conn = db.get_db()
    cleanup_expired_plans(conn)
    plan = get_full_plan(conn, plan_id)
    if plan is None:
        return jsonify({"ok": False, "error": "Baking plan not found or expired."}), 404

    payload = request.get_json(silent=True) or {}
    explicit_keys = (
        set(payload["item_keys"])
        if isinstance(payload, dict) and isinstance(payload.get("item_keys"), list)
        else None
    )

    restocked_items: list[dict[str, Any]] = []
    warnings: list[str] = []
    note = f"Restocked from: {plan['name']}"

    for item in plan["shopping_list"]:
        key = item["item_key"]
        if explicit_keys is not None:
            if key not in explicit_keys:
                continue
        else:
            if not item["checked"]:
                continue

        if item["restocked"]:
            continue

        qty_to_add = float(item["to_buy"])
        if qty_to_add <= 0:
            continue

        ing_id = item["ingredient_id"]
        if ing_id is None:
            warnings.append(
                f"Skipped '{item['ingredient_name']}': not found in Ingredient Database."
            )
            continue

        ing_row = conn.execute(
            "SELECT id, name, grams_per_cup FROM ingredients WHERE id = ?",
            (ing_id,),
        ).fetchone()
        if ing_row is None:
            warnings.append(
                f"Skipped '{item['ingredient_name']}': ingredient no longer exists."
            )
            continue

        existing_pantry = conn.execute(
            "SELECT * FROM pantry_items WHERE ingredient_id = ?",
            (ing_id,),
        ).fetchone()

        item_unit = item["measurement"]
        if existing_pantry is not None:
            pantry_unit = existing_pantry["measurement"]
            density = ing_row["grams_per_cup"]
            if not units.units_compatible(item_unit, pantry_unit, density):
                warnings.append(
                    f"Skipped '{ing_row['name']}': cannot add {qty_to_add:g} {item_unit} "
                    f"to pantry tracked in {pantry_unit} (add g/cup on ingredient to convert)."
                )
                continue

            added_in_pantry_unit = units.convert_measurement(
                qty_to_add, item_unit, pantry_unit, density
            )
            new_qty = round(float(existing_pantry["quantity"]) + added_in_pantry_unit, 2)
            conn.execute(
                """
                UPDATE pantry_items
                SET quantity = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (new_qty, existing_pantry["id"]),
            )
            pantry.log_history(
                conn,
                "update",
                {
                    "ingredient_id": ing_id,
                    "ingredient_name": ing_row["name"],
                    "quantity": new_qty,
                    "measurement": pantry_unit,
                    "brand": existing_pantry["brand"],
                    "product": existing_pantry["product"],
                    "store": existing_pantry["store"],
                    "lot_number": existing_pantry["lot_number"],
                    "cost": existing_pantry["cost"],
                },
                notes=note,
            )
            restocked_items.append(
                {
                    "ingredient_name": ing_row["name"],
                    "added": round(added_in_pantry_unit, 2),
                    "new_quantity": new_qty,
                    "measurement": pantry_unit,
                }
            )
        else:
            new_qty = round(qty_to_add, 2)
            conn.execute(
                """
                INSERT INTO pantry_items
                    (ingredient_id, ingredient_name, quantity, measurement)
                VALUES (?, ?, ?, ?)
                """,
                (ing_id, ing_row["name"], new_qty, item_unit),
            )
            pantry.log_history(
                conn,
                "add",
                {
                    "ingredient_id": ing_id,
                    "ingredient_name": ing_row["name"],
                    "quantity": new_qty,
                    "measurement": item_unit,
                },
                notes=note,
            )
            restocked_items.append(
                {
                    "ingredient_name": ing_row["name"],
                    "added": new_qty,
                    "new_quantity": new_qty,
                    "measurement": item_unit,
                }
            )

        conn.execute(
            """
            INSERT INTO baking_plan_checked_items (plan_id, item_key, checked, restocked, updated_at)
            VALUES (?, ?, 1, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(plan_id, item_key) DO UPDATE SET
                checked = 1,
                restocked = 1,
                updated_at = CURRENT_TIMESTAMP
            """,
            (plan_id, key),
        )

    conn.commit()
    return jsonify(
        {
            "ok": True,
            "restocked": restocked_items,
            "warnings": warnings,
            "plan": get_full_plan(conn, plan_id),
        }
    )


@bp.route("/api/baking-plans/<int:plan_id>/bake", methods=["POST"])
def api_bake_plan(plan_id: int):
    """Deduct all scaled ingredients in a baking plan from pantry stock."""
    conn = db.get_db()
    cleanup_expired_plans(conn)
    plan = get_full_plan(conn, plan_id)
    if plan is None:
        return jsonify({"ok": False, "error": "Baking plan not found or expired."}), 404

    usages: list[dict[str, Any]] = []
    for rec in plan["recipes"]:
        mult = float(rec.get("multiplier", 1.0))
        for ing in rec["ingredients"]:
            usages.append(
                {
                    "ingredient_id": ing["ingredient_id"],
                    "ingredient_name": ing["ingredient_name"],
                    "quantity": float(ing["quantity"]) * mult,
                    "measurement": ing["measurement"],
                }
            )

    result = pantry.deduct_ingredients_from_pantry(
        conn, usages, note=f"Baked plan: {plan['name']}"
    )
    return jsonify(
        {
            "ok": True,
            "plan_name": plan["name"],
            "result": result,
            "plan": get_full_plan(conn, plan_id),
        }
    )
