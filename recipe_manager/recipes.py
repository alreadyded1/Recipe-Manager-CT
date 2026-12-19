"""Recipe Manager views, print rendering, and REST API."""

from __future__ import annotations

import math
import sqlite3
from typing import Any

from flask import Blueprint, abort, jsonify, render_template, request

from . import db, pantry, units

bp = Blueprint("recipes", __name__)


def _serialize_recipe_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "servings": row["servings"],
        "notes": row["notes"],
        "total_calories": row["total_calories"],
        "calories_per_serving": row["calories_per_serving"],
        "total_protein": row["total_protein"],
        "protein_per_serving": row["protein_per_serving"],
        "total_carbs": row["total_carbs"],
        "carbs_per_serving": row["carbs_per_serving"],
        "total_sugar": row["total_sugar"],
        "sugar_per_serving": row["sugar_per_serving"],
        "total_cost": row["total_cost"],
        "cost_per_serving": row["cost_per_serving"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _serialize_recipe_ingredient(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "recipe_id": row["recipe_id"],
        "ingredient_id": row["ingredient_id"],
        "ingredient_name": row["ingredient_name"],
        "quantity": row["quantity"],
        "measurement": row["measurement"],
        "calories": row["calories"],
        "protein": row["protein"],
        "carbs": row["carbs"],
        "sugar": row["sugar"],
        "cost": row["cost"],
        "sort_order": row["sort_order"],
    }


def _serialize_instruction(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "recipe_id": row["recipe_id"],
        "step_number": row["step_number"],
        "instruction": row["instruction"],
    }


def get_full_recipe(conn: sqlite3.Connection, recipe_id: int) -> dict[str, Any] | None:
    """Fetch a recipe along with its ordered ingredients and instructions."""
    row = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if row is None:
        return None

    ing_rows = conn.execute(
        """
        SELECT * FROM recipe_ingredients
        WHERE recipe_id = ?
        ORDER BY sort_order ASC, id ASC
        """,
        (recipe_id,),
    ).fetchall()
    instr_rows = conn.execute(
        """
        SELECT * FROM recipe_instructions
        WHERE recipe_id = ?
        ORDER BY step_number ASC, id ASC
        """,
        (recipe_id,),
    ).fetchall()

    recipe = _serialize_recipe_summary(row)
    recipe["ingredients"] = [_serialize_recipe_ingredient(r) for r in ing_rows]
    recipe["instructions"] = [_serialize_instruction(r) for r in instr_rows]
    return recipe


def _all_ingredients_for_form(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM ingredients ORDER BY name COLLATE NOCASE ASC"
    ).fetchall()
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "serving_size": r["serving_size"],
            "serving_measurement": r["serving_measurement"],
            "calories": r["calories"],
            "protein": r["protein"],
            "carbs": r["carbs"],
            "sugar": r["sugar"],
            "cost_per_unit": r["cost_per_unit"],
            "grams_per_cup": r["grams_per_cup"],
        }
        for r in rows
    ]


def _validate_and_resolve_recipe(
    conn: sqlite3.Connection,
    payload: Any,
) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(payload, dict):
        return None, "Invalid JSON payload."

    name = str(payload.get("name", "")).strip()
    if not name:
        return None, "Recipe name is required."
    if len(name) > 255:
        return None, "Recipe name must be 255 characters or fewer."

    raw_servings = payload.get("servings")
    try:
        servings = int(raw_servings)
    except (TypeError, ValueError):
        return None, "Number of servings must be a whole number."
    if servings < 1:
        return None, "Number of servings must be at least 1."

    notes = str(payload.get("notes", "") or "").strip()

    raw_ingredients = payload.get("ingredients")
    if not isinstance(raw_ingredients, list) or len(raw_ingredients) == 0:
        return None, "Please add at least one ingredient."

    resolved_ingredients: list[dict[str, Any]] = []
    totals = {"calories": 0.0, "protein": 0.0, "carbs": 0.0, "sugar": 0.0, "cost": 0.0}

    for idx, item in enumerate(raw_ingredients):
        if not isinstance(item, dict):
            return None, f"Ingredient row {idx + 1} is invalid."

        try:
            quantity = float(item.get("quantity", 0))
        except (TypeError, ValueError):
            return None, f"Ingredient row {idx + 1}: quantity must be a valid number."
        if not math.isfinite(quantity) or quantity < 0:
            return None, f"Ingredient row {idx + 1}: quantity cannot be negative."

        measurement = str(item.get("measurement", "")).strip()
        if measurement not in units.SUPPORTED_MEASUREMENTS:
            return None, f"Ingredient row {idx + 1}: unsupported measurement '{measurement}'."

        raw_ing_id = item.get("ingredient_id")
        if raw_ing_id not in (None, "", 0, "0"):
            try:
                ing_id = int(raw_ing_id)
            except (TypeError, ValueError):
                return None, f"Ingredient row {idx + 1}: invalid ingredient selection."

            ing_row = conn.execute(
                "SELECT * FROM ingredients WHERE id = ?", (ing_id,)
            ).fetchone()
            if ing_row is None:
                return None, f"Ingredient row {idx + 1}: selected ingredient no longer exists."

            calc = units.calculate_ingredient_nutrition(ing_row, quantity, measurement)
            resolved = {
                "ingredient_id": ing_row["id"],
                "ingredient_name": ing_row["name"],
                "quantity": quantity,
                "measurement": measurement,
                "calories": calc["calories"],
                "protein": calc["protein"],
                "carbs": calc["carbs"],
                "sugar": calc["sugar"],
                "cost": calc["cost"],
                "sort_order": idx,
            }
        else:
            # Allow preserving an orphaned/imported ingredient row if its snapshot name is kept.
            snap_name = str(item.get("ingredient_name", "")).strip()
            if not snap_name:
                return None, f"Ingredient row {idx + 1}: please select an ingredient."

            def _safe_num(key: str) -> float:
                try:
                    val = float(item.get(key, 0) or 0)
                    return val if math.isfinite(val) and val >= 0 else 0.0
                except (TypeError, ValueError):
                    return 0.0

            resolved = {
                "ingredient_id": None,
                "ingredient_name": snap_name,
                "quantity": quantity,
                "measurement": measurement,
                "calories": _safe_num("calories"),
                "protein": _safe_num("protein"),
                "carbs": _safe_num("carbs"),
                "sugar": _safe_num("sugar"),
                "cost": _safe_num("cost"),
                "sort_order": idx,
            }

        for k in totals:
            totals[k] += resolved[k]
        resolved_ingredients.append(resolved)

    raw_instructions = payload.get("instructions")
    if not isinstance(raw_instructions, list):
        return None, "Please add at least one instruction step."

    cleaned_instructions: list[str] = []
    for step in raw_instructions:
        text = step.get("instruction", "") if isinstance(step, dict) else step
        text = str(text or "").strip()
        if text:
            cleaned_instructions.append(text)

    if not cleaned_instructions:
        return None, "Please add at least one instruction step."

    return {
        "name": name,
        "servings": servings,
        "notes": notes,
        "ingredients": resolved_ingredients,
        "instructions": cleaned_instructions,
        "total_calories": totals["calories"],
        "calories_per_serving": totals["calories"] / servings,
        "total_protein": totals["protein"],
        "protein_per_serving": totals["protein"] / servings,
        "total_carbs": totals["carbs"],
        "carbs_per_serving": totals["carbs"] / servings,
        "total_sugar": totals["sugar"],
        "sugar_per_serving": totals["sugar"] / servings,
        "total_cost": totals["cost"],
        "cost_per_serving": totals["cost"] / servings,
    }, None


def _write_recipe_children(
    conn: sqlite3.Connection,
    recipe_id: int,
    ingredients: list[dict[str, Any]],
    instructions: list[str],
) -> None:
    conn.execute("DELETE FROM recipe_ingredients WHERE recipe_id = ?", (recipe_id,))
    conn.execute("DELETE FROM recipe_instructions WHERE recipe_id = ?", (recipe_id,))

    for ing in ingredients:
        conn.execute(
            """
            INSERT INTO recipe_ingredients
                (recipe_id, ingredient_id, ingredient_name, quantity, measurement,
                 calories, protein, carbs, sugar, cost, sort_order)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                recipe_id,
                ing["ingredient_id"],
                ing["ingredient_name"],
                ing["quantity"],
                ing["measurement"],
                ing["calories"],
                ing["protein"],
                ing["carbs"],
                ing["sugar"],
                ing["cost"],
                ing["sort_order"],
            ),
        )

    for idx, text in enumerate(instructions, start=1):
        conn.execute(
            """
            INSERT INTO recipe_instructions (recipe_id, step_number, instruction)
            VALUES (?, ?, ?)
            """,
            (recipe_id, idx, text),
        )


@bp.route("/recipes")
def recipes_list():
    conn = db.get_db()
    rows = conn.execute(
        "SELECT * FROM recipes ORDER BY name COLLATE NOCASE ASC"
    ).fetchall()
    return render_template(
        "recipes_list.html",
        active_nav="recipes",
        recipes=[_serialize_recipe_summary(r) for r in rows],
    )


@bp.route("/recipes/new")
def recipe_create():
    conn = db.get_db()
    return render_template(
        "recipe_form.html",
        active_nav="create_recipe",
        recipe=None,
        ingredients=_all_ingredients_for_form(conn),
        measurements=units.SUPPORTED_MEASUREMENTS,
        measurement_labels=units.MEASUREMENT_LABELS,
    )


@bp.route("/recipes/<int:recipe_id>/edit")
def recipe_edit(recipe_id: int):
    conn = db.get_db()
    recipe = get_full_recipe(conn, recipe_id)
    if recipe is None:
        abort(404)
    return render_template(
        "recipe_form.html",
        active_nav="recipes",
        recipe=recipe,
        ingredients=_all_ingredients_for_form(conn),
        measurements=units.SUPPORTED_MEASUREMENTS,
        measurement_labels=units.MEASUREMENT_LABELS,
    )


@bp.route("/recipes/<int:recipe_id>/print")
def recipe_print(recipe_id: int):
    conn = db.get_db()
    recipe = get_full_recipe(conn, recipe_id)
    if recipe is None:
        abort(404)

    original_servings = recipe["servings"]
    raw_scaled = request.args.get("servings")
    scaled_servings = original_servings
    if raw_scaled:
        try:
            parsed = int(raw_scaled)
            if parsed >= 1:
                scaled_servings = parsed
        except ValueError:
            pass

    scale_factor = scaled_servings / original_servings
    scaled_ingredients = []
    for ing in recipe["ingredients"]:
        scaled_ingredients.append(
            {
                **ing,
                "scaled_quantity": ing["quantity"] * scale_factor,
                "scaled_calories": ing["calories"] * scale_factor,
                "scaled_protein": ing["protein"] * scale_factor,
                "scaled_carbs": ing["carbs"] * scale_factor,
                "scaled_sugar": ing["sugar"] * scale_factor,
            }
        )

    return render_template(
        "recipe_print.html",
        recipe=recipe,
        scaled_servings=scaled_servings,
        scale_factor=scale_factor,
        scaled_ingredients=scaled_ingredients,
        scaled_total_cost=recipe["total_cost"] * scale_factor,
        scaled_total_calories=recipe["total_calories"] * scale_factor,
    )


@bp.route("/api/recipes", methods=["GET"])
def api_list_recipes():
    query = request.args.get("q", "").strip()
    conn = db.get_db()
    if query:
        rows = conn.execute(
            """
            SELECT * FROM recipes
            WHERE name LIKE ? COLLATE NOCASE
            ORDER BY name COLLATE NOCASE ASC
            """,
            (f"%{query}%",),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM recipes ORDER BY name COLLATE NOCASE ASC"
        ).fetchall()
    return jsonify({"ok": True, "recipes": [_serialize_recipe_summary(r) for r in rows]})


@bp.route("/api/recipes/<int:recipe_id>", methods=["GET"])
def api_get_recipe(recipe_id: int):
    recipe = get_full_recipe(db.get_db(), recipe_id)
    if recipe is None:
        return jsonify({"ok": False, "error": "Recipe not found."}), 404
    return jsonify({"ok": True, "recipe": recipe})


@bp.route("/api/recipes", methods=["POST"])
def api_create_recipe():
    conn = db.get_db()
    data, err = _validate_and_resolve_recipe(conn, request.get_json(silent=True))
    if err or data is None:
        return jsonify({"ok": False, "error": err}), 400

    cur = conn.execute(
        """
        INSERT INTO recipes
            (name, servings, notes,
             total_calories, calories_per_serving,
             total_protein, protein_per_serving,
             total_carbs, carbs_per_serving,
             total_sugar, sugar_per_serving,
             total_cost, cost_per_serving)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["name"],
            data["servings"],
            data["notes"],
            data["total_calories"],
            data["calories_per_serving"],
            data["total_protein"],
            data["protein_per_serving"],
            data["total_carbs"],
            data["carbs_per_serving"],
            data["total_sugar"],
            data["sugar_per_serving"],
            data["total_cost"],
            data["cost_per_serving"],
        ),
    )
    recipe_id = cur.lastrowid
    assert recipe_id is not None
    _write_recipe_children(conn, recipe_id, data["ingredients"], data["instructions"])
    conn.commit()

    return jsonify({"ok": True, "recipe": get_full_recipe(conn, recipe_id)}), 201


@bp.route("/api/recipes/<int:recipe_id>", methods=["PUT"])
def api_update_recipe(recipe_id: int):
    conn = db.get_db()
    existing = conn.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if existing is None:
        return jsonify({"ok": False, "error": "Recipe not found."}), 404

    data, err = _validate_and_resolve_recipe(conn, request.get_json(silent=True))
    if err or data is None:
        return jsonify({"ok": False, "error": err}), 400

    conn.execute(
        """
        UPDATE recipes
        SET name = ?,
            servings = ?,
            notes = ?,
            total_calories = ?,
            calories_per_serving = ?,
            total_protein = ?,
            protein_per_serving = ?,
            total_carbs = ?,
            carbs_per_serving = ?,
            total_sugar = ?,
            sugar_per_serving = ?,
            total_cost = ?,
            cost_per_serving = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (
            data["name"],
            data["servings"],
            data["notes"],
            data["total_calories"],
            data["calories_per_serving"],
            data["total_protein"],
            data["protein_per_serving"],
            data["total_carbs"],
            data["carbs_per_serving"],
            data["total_sugar"],
            data["sugar_per_serving"],
            data["total_cost"],
            data["cost_per_serving"],
            recipe_id,
        ),
    )
    _write_recipe_children(conn, recipe_id, data["ingredients"], data["instructions"])
    conn.commit()

    return jsonify({"ok": True, "recipe": get_full_recipe(conn, recipe_id)})


@bp.route("/api/recipes/<int:recipe_id>", methods=["DELETE"])
def api_delete_recipe(recipe_id: int):
    conn = db.get_db()
    cur = conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
    conn.commit()
    if cur.rowcount == 0:
        return jsonify({"ok": False, "error": "Recipe not found."}), 404
    return jsonify({"ok": True, "deleted_id": recipe_id})


@bp.route("/api/recipes/<int:recipe_id>/bake", methods=["POST"])
def api_bake_recipe(recipe_id: int):
    """Deduct a recipe's ingredients (optionally scaled to target servings) from pantry stock."""
    conn = db.get_db()
    recipe = get_full_recipe(conn, recipe_id)
    if recipe is None:
        return jsonify({"ok": False, "error": "Recipe not found."}), 404

    payload = request.get_json(silent=True) or {}
    original_servings = max(1, int(recipe["servings"]))
    target_servings = original_servings
    if isinstance(payload, dict) and payload.get("servings") is not None:
        try:
            target_servings = int(payload["servings"])
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Servings must be a whole number."}), 400
        if target_servings < 1:
            return jsonify({"ok": False, "error": "Servings must be at least 1."}), 400

    scale = target_servings / original_servings
    usages = [
        {
            "ingredient_id": ing["ingredient_id"],
            "ingredient_name": ing["ingredient_name"],
            "quantity": float(ing["quantity"]) * scale,
            "measurement": ing["measurement"],
        }
        for ing in recipe["ingredients"]
    ]
    note = f"Baked: {recipe['name']} ({target_servings} srv)"
    result = pantry.deduct_ingredients_from_pantry(conn, usages, note=note)
    return jsonify(
        {
            "ok": True,
            "recipe_name": recipe["name"],
            "servings": target_servings,
            "result": result,
        }
    )
