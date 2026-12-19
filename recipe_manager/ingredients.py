"""Ingredient Database views and REST API."""

from __future__ import annotations

import math
import sqlite3
from typing import Any

from flask import Blueprint, jsonify, render_template, request

from . import db, units

bp = Blueprint("ingredients", __name__)


def _serialize_ingredient(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "serving_size": row["serving_size"],
        "serving_measurement": row["serving_measurement"],
        "calories": row["calories"],
        "protein": row["protein"],
        "carbs": row["carbs"],
        "sugar": row["sugar"],
        "cost_per_unit": row["cost_per_unit"],
        "grams_per_cup": row["grams_per_cup"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _parse_float(
    payload: dict[str, Any],
    field: str,
    *,
    required: bool = False,
    default: float = 0.0,
    min_value: float = 0.0,
    strictly_positive: bool = False,
) -> tuple[float | None, str | None]:
    raw = payload.get(field)
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        if required:
            return None, f"{field.replace('_', ' ').title()} is required."
        return default, None

    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None, f"{field.replace('_', ' ').title()} must be a valid number."

    if not math.isfinite(value):
        return None, f"{field.replace('_', ' ').title()} must be a finite number."

    if strictly_positive and value <= min_value:
        return None, f"{field.replace('_', ' ').title()} must be greater than {min_value:g}."
    if not strictly_positive and value < min_value:
        return None, f"{field.replace('_', ' ').title()} cannot be negative."

    return value, None


def _validate_ingredient_payload(payload: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(payload, dict):
        return None, "Invalid JSON payload."

    name = str(payload.get("name", "")).strip()
    if not name:
        return None, "Ingredient name is required."
    if len(name) > 255:
        return None, "Ingredient name must be 255 characters or fewer."

    serving_measurement = str(payload.get("serving_measurement", "")).strip()
    if serving_measurement not in units.SUPPORTED_MEASUREMENTS:
        return None, f"Unsupported measurement: {serving_measurement or '(empty)'}."

    serving_size, err = _parse_float(
        payload, "serving_size", required=True, min_value=0.0, strictly_positive=True
    )
    if err:
        return None, err

    calories, err = _parse_float(payload, "calories", required=True, min_value=0.0)
    if err:
        return None, err

    protein, err = _parse_float(payload, "protein", default=0.0, min_value=0.0)
    if err:
        return None, err

    carbs, err = _parse_float(payload, "carbs", default=0.0, min_value=0.0)
    if err:
        return None, err

    sugar, err = _parse_float(payload, "sugar", default=0.0, min_value=0.0)
    if err:
        return None, err

    cost_per_unit, err = _parse_float(payload, "cost_per_unit", default=0.0, min_value=0.0)
    if err:
        return None, err

    raw_gpc = payload.get("grams_per_cup")
    if raw_gpc is None or (isinstance(raw_gpc, str) and raw_gpc.strip() == ""):
        grams_per_cup = None
    else:
        grams_per_cup, err = _parse_float(
            payload, "grams_per_cup", required=True, min_value=0.0, strictly_positive=True
        )
        if err:
            return None, "Weight per cup (grams) must be greater than 0."

    return {
        "name": name,
        "serving_size": serving_size,
        "serving_measurement": serving_measurement,
        "calories": calories,
        "protein": protein,
        "carbs": carbs,
        "sugar": sugar,
        "cost_per_unit": cost_per_unit,
        "grams_per_cup": grams_per_cup,
    }, None


@bp.route("/ingredients")
def ingredients_page():
    conn = db.get_db()
    rows = conn.execute(
        "SELECT * FROM ingredients ORDER BY name COLLATE NOCASE ASC"
    ).fetchall()
    return render_template(
        "ingredients.html",
        active_nav="ingredients",
        ingredients=[_serialize_ingredient(r) for r in rows],
        measurements=units.SUPPORTED_MEASUREMENTS,
        measurement_labels=units.MEASUREMENT_LABELS,
    )


@bp.route("/api/ingredients", methods=["GET"])
def api_list_ingredients():
    query = request.args.get("q", "").strip()
    conn = db.get_db()
    if query:
        rows = conn.execute(
            """
            SELECT * FROM ingredients
            WHERE name LIKE ? COLLATE NOCASE
            ORDER BY name COLLATE NOCASE ASC
            """,
            (f"%{query}%",),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM ingredients ORDER BY name COLLATE NOCASE ASC"
        ).fetchall()
    return jsonify({"ok": True, "ingredients": [_serialize_ingredient(r) for r in rows]})


@bp.route("/api/ingredients/<int:ingredient_id>", methods=["GET"])
def api_get_ingredient(ingredient_id: int):
    row = db.get_db().execute(
        "SELECT * FROM ingredients WHERE id = ?",
        (ingredient_id,),
    ).fetchone()
    if row is None:
        return jsonify({"ok": False, "error": "Ingredient not found."}), 404
    return jsonify({"ok": True, "ingredient": _serialize_ingredient(row)})


@bp.route("/api/ingredients", methods=["POST"])
def api_create_ingredient():
    data, err = _validate_ingredient_payload(request.get_json(silent=True))
    if err or data is None:
        return jsonify({"ok": False, "error": err}), 400

    conn = db.get_db()
    try:
        cur = conn.execute(
            """
            INSERT INTO ingredients
                (name, serving_size, serving_measurement, calories, protein, carbs, sugar, cost_per_unit, grams_per_cup)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["name"],
                data["serving_size"],
                data["serving_measurement"],
                data["calories"],
                data["protein"],
                data["carbs"],
                data["sugar"],
                data["cost_per_unit"],
                data["grams_per_cup"],
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        return jsonify(
            {"ok": False, "error": f"An ingredient named '{data['name']}' already exists."}
        ), 409

    row = conn.execute(
        "SELECT * FROM ingredients WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return jsonify({"ok": True, "ingredient": _serialize_ingredient(row)}), 201


@bp.route("/api/ingredients/<int:ingredient_id>", methods=["PUT"])
def api_update_ingredient(ingredient_id: int):
    data, err = _validate_ingredient_payload(request.get_json(silent=True))
    if err or data is None:
        return jsonify({"ok": False, "error": err}), 400

    conn = db.get_db()
    existing = conn.execute(
        "SELECT id FROM ingredients WHERE id = ?", (ingredient_id,)
    ).fetchone()
    if existing is None:
        return jsonify({"ok": False, "error": "Ingredient not found."}), 404

    try:
        conn.execute(
            """
            UPDATE ingredients
            SET name = ?,
                serving_size = ?,
                serving_measurement = ?,
                calories = ?,
                protein = ?,
                carbs = ?,
                sugar = ?,
                cost_per_unit = ?,
                grams_per_cup = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                data["name"],
                data["serving_size"],
                data["serving_measurement"],
                data["calories"],
                data["protein"],
                data["carbs"],
                data["sugar"],
                data["cost_per_unit"],
                data["grams_per_cup"],
                ingredient_id,
            ),
        )
        # Keep pantry snapshot name in sync when an ingredient is renamed.
        conn.execute(
            """
            UPDATE pantry_items
            SET ingredient_name = ?, updated_at = CURRENT_TIMESTAMP
            WHERE ingredient_id = ?
            """,
            (data["name"], ingredient_id),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        return jsonify(
            {"ok": False, "error": f"An ingredient named '{data['name']}' already exists."}
        ), 409

    row = conn.execute(
        "SELECT * FROM ingredients WHERE id = ?", (ingredient_id,)
    ).fetchone()
    return jsonify({"ok": True, "ingredient": _serialize_ingredient(row)})


@bp.route("/api/ingredients/<int:ingredient_id>", methods=["DELETE"])
def api_delete_ingredient(ingredient_id: int):
    conn = db.get_db()
    cur = conn.execute("DELETE FROM ingredients WHERE id = ?", (ingredient_id,))
    conn.commit()
    if cur.rowcount == 0:
        return jsonify({"ok": False, "error": "Ingredient not found."}), 404
    return jsonify({"ok": True, "deleted_id": ingredient_id})


@bp.route("/api/calculate-nutrition", methods=["POST"])
def api_calculate_nutrition():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Invalid JSON payload."}), 400

    try:
        ingredient_id = int(payload.get("ingredient_id", 0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid ingredient_id."}), 400

    quantity, err = _parse_float(payload, "quantity", required=True, min_value=0.0)
    if err or quantity is None:
        return jsonify({"ok": False, "error": err}), 400

    measurement = str(payload.get("measurement", "")).strip()
    if measurement not in units.SUPPORTED_MEASUREMENTS:
        return jsonify({"ok": False, "error": f"Unsupported measurement: {measurement or '(empty)'}."}), 400

    row = db.get_db().execute(
        "SELECT * FROM ingredients WHERE id = ?", (ingredient_id,)
    ).fetchone()
    if row is None:
        return jsonify({"ok": False, "error": "Ingredient not found."}), 404

    nutrition = units.calculate_ingredient_nutrition(row, quantity, measurement)
    return jsonify(
        {
            "ok": True,
            "nutrition": {k: round(v, 4) for k, v in nutrition.items()},
            "units_compatible": units.units_compatible(
                measurement, row["serving_measurement"], row["grams_per_cup"]
            ),
        }
    )
