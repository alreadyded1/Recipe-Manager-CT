"""Pantry Manager and Pantry History views and REST API."""

from __future__ import annotations

import math
import sqlite3
from typing import Any

from flask import Blueprint, jsonify, render_template, request

from . import db, units

bp = Blueprint("pantry", __name__)


def _serialize_pantry_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "ingredient_id": row["ingredient_id"],
        "ingredient_name": row["ingredient_name"],
        "quantity": row["quantity"],
        "measurement": row["measurement"],
        "cost": row["cost"],
        "store": row["store"],
        "brand": row["brand"],
        "product": row["product"],
        "lot_number": row["lot_number"],
        "updated_at": row["updated_at"],
        "serving_size": row["serving_size"],
        "serving_measurement": row["serving_measurement"],
        "calories": row["calories"],
        "protein": row["protein"],
        "carbs": row["carbs"],
        "sugar": row["sugar"],
    }


def _serialize_history_entry(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "ingredient_id": row["ingredient_id"],
        "ingredient_name": row["ingredient_name"],
        "action": row["action"],
        "quantity": row["quantity"],
        "measurement": row["measurement"],
        "brand": row["brand"],
        "product": row["product"],
        "store": row["store"],
        "lot_number": row["lot_number"],
        "cost": row["cost"],
        "created_at": row["created_at"],
    }


def _fetch_pantry_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT pi.*, i.serving_size, i.serving_measurement,
               i.calories, i.protein, i.carbs, i.sugar
        FROM pantry_items pi
        INNER JOIN ingredients i ON i.id = pi.ingredient_id
        ORDER BY pi.ingredient_name COLLATE NOCASE ASC
        """
    ).fetchall()
    return [_serialize_pantry_item(r) for r in rows]


def _fetch_pantry_item(conn: sqlite3.Connection, pantry_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT pi.*, i.serving_size, i.serving_measurement,
               i.calories, i.protein, i.carbs, i.sugar
        FROM pantry_items pi
        INNER JOIN ingredients i ON i.id = pi.ingredient_id
        WHERE pi.id = ?
        """,
        (pantry_id,),
    ).fetchone()
    return _serialize_pantry_item(row) if row else None


def _log_history(conn: sqlite3.Connection, action: str, data: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO pantry_history
            (ingredient_id, ingredient_name, action, quantity, measurement,
             brand, product, store, lot_number, cost)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["ingredient_id"],
            data["ingredient_name"],
            action,
            data["quantity"],
            data["measurement"],
            data["brand"],
            data["product"],
            data["store"],
            data["lot_number"],
            data["cost"],
        ),
    )


def _validate_pantry_payload(
    conn: sqlite3.Connection,
    payload: Any,
) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(payload, dict):
        return None, "Invalid JSON payload."

    try:
        ingredient_id = int(payload.get("ingredient_id", 0))
    except (TypeError, ValueError):
        return None, "Please select an ingredient."
    if ingredient_id <= 0:
        return None, "Please select an ingredient."

    ing = conn.execute(
        "SELECT id, name FROM ingredients WHERE id = ?", (ingredient_id,)
    ).fetchone()
    if ing is None:
        return None, "Selected ingredient not found."

    raw_qty = payload.get("quantity")
    if raw_qty is None or (isinstance(raw_qty, str) and raw_qty.strip() == ""):
        return None, "Quantity on hand is required."
    try:
        quantity = float(raw_qty)
    except (TypeError, ValueError):
        return None, "Quantity must be a valid number."
    if not math.isfinite(quantity) or quantity < 0:
        return None, "Quantity cannot be negative."

    measurement = str(payload.get("measurement", "")).strip()
    if measurement not in units.SUPPORTED_MEASUREMENTS:
        return None, f"Unsupported measurement: {measurement or '(empty)'}."

    raw_cost = payload.get("cost")
    if raw_cost is None or (isinstance(raw_cost, str) and raw_cost.strip() == ""):
        cost = 0.0
    else:
        try:
            cost = float(raw_cost)
        except (TypeError, ValueError):
            return None, "Cost must be a valid number."
        if not math.isfinite(cost) or cost < 0:
            return None, "Cost cannot be negative."

    def _clean_text(key: str, max_len: int = 255) -> str:
        return str(payload.get(key, "") or "").strip()[:max_len]

    return {
        "ingredient_id": ing["id"],
        "ingredient_name": ing["name"],
        "quantity": quantity,
        "measurement": measurement,
        "cost": cost,
        "brand": _clean_text("brand"),
        "product": _clean_text("product"),
        "store": _clean_text("store"),
        "lot_number": _clean_text("lot_number", 100),
    }, None


@bp.route("/pantry")
def pantry_page():
    conn = db.get_db()
    ing_rows = conn.execute(
        "SELECT * FROM ingredients ORDER BY name COLLATE NOCASE ASC"
    ).fetchall()
    ingredients = [
        {
            "id": r["id"],
            "name": r["name"],
            "serving_size": r["serving_size"],
            "serving_measurement": r["serving_measurement"],
            "calories": r["calories"],
            "protein": r["protein"],
            "carbs": r["carbs"],
            "sugar": r["sugar"],
        }
        for r in ing_rows
    ]
    history_rows = conn.execute(
        "SELECT * FROM pantry_history ORDER BY created_at DESC, id DESC LIMIT 500"
    ).fetchall()
    return render_template(
        "pantry.html",
        active_nav="pantry",
        pantry_items=_fetch_pantry_items(conn),
        pantry_history=[_serialize_history_entry(r) for r in history_rows],
        ingredients=ingredients,
        measurements=units.SUPPORTED_MEASUREMENTS,
        measurement_labels=units.MEASUREMENT_LABELS,
    )


@bp.route("/api/pantry", methods=["GET"])
def api_list_pantry():
    return jsonify({"ok": True, "items": _fetch_pantry_items(db.get_db())})


@bp.route("/api/pantry/<int:pantry_id>", methods=["GET"])
def api_get_pantry_item(pantry_id: int):
    item = _fetch_pantry_item(db.get_db(), pantry_id)
    if item is None:
        return jsonify({"ok": False, "error": "Pantry item not found."}), 404
    return jsonify({"ok": True, "item": item})


@bp.route("/api/pantry", methods=["POST"])
def api_upsert_pantry_item():
    conn = db.get_db()
    data, err = _validate_pantry_payload(conn, request.get_json(silent=True))
    if err or data is None:
        return jsonify({"ok": False, "error": err}), 400

    existing = conn.execute(
        "SELECT id FROM pantry_items WHERE ingredient_id = ?",
        (data["ingredient_id"],),
    ).fetchone()

    if existing is not None:
        pantry_id = existing["id"]
        conn.execute(
            """
            UPDATE pantry_items
            SET ingredient_name = ?,
                quantity = ?,
                measurement = ?,
                cost = ?,
                store = ?,
                brand = ?,
                product = ?,
                lot_number = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                data["ingredient_name"],
                data["quantity"],
                data["measurement"],
                data["cost"],
                data["store"],
                data["brand"],
                data["product"],
                data["lot_number"],
                pantry_id,
            ),
        )
        _log_history(conn, "update", data)
        conn.commit()
        return jsonify(
            {"ok": True, "action": "updated", "item": _fetch_pantry_item(conn, pantry_id)}
        ), 200

    cur = conn.execute(
        """
        INSERT INTO pantry_items
            (ingredient_id, ingredient_name, quantity, measurement,
             cost, store, brand, product, lot_number)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data["ingredient_id"],
            data["ingredient_name"],
            data["quantity"],
            data["measurement"],
            data["cost"],
            data["store"],
            data["brand"],
            data["product"],
            data["lot_number"],
        ),
    )
    pantry_id = cur.lastrowid
    assert pantry_id is not None
    _log_history(conn, "add", data)
    conn.commit()
    return jsonify(
        {"ok": True, "action": "added", "item": _fetch_pantry_item(conn, pantry_id)}
    ), 201


@bp.route("/api/pantry/<int:pantry_id>", methods=["PUT"])
def api_update_pantry_item(pantry_id: int):
    conn = db.get_db()
    existing = conn.execute(
        "SELECT id FROM pantry_items WHERE id = ?", (pantry_id,)
    ).fetchone()
    if existing is None:
        return jsonify({"ok": False, "error": "Pantry item not found."}), 404

    data, err = _validate_pantry_payload(conn, request.get_json(silent=True))
    if err or data is None:
        return jsonify({"ok": False, "error": err}), 400

    try:
        conn.execute(
            """
            UPDATE pantry_items
            SET ingredient_id = ?,
                ingredient_name = ?,
                quantity = ?,
                measurement = ?,
                cost = ?,
                store = ?,
                brand = ?,
                product = ?,
                lot_number = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                data["ingredient_id"],
                data["ingredient_name"],
                data["quantity"],
                data["measurement"],
                data["cost"],
                data["store"],
                data["brand"],
                data["product"],
                data["lot_number"],
                pantry_id,
            ),
        )
        _log_history(conn, "update", data)
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        return jsonify(
            {
                "ok": False,
                "error": f"'{data['ingredient_name']}' is already in your pantry. Edit that entry instead.",
            }
        ), 409

    return jsonify(
        {"ok": True, "action": "updated", "item": _fetch_pantry_item(conn, pantry_id)}
    )


@bp.route("/api/pantry/<int:pantry_id>", methods=["DELETE"])
def api_delete_pantry_item(pantry_id: int):
    conn = db.get_db()
    row = conn.execute(
        "SELECT * FROM pantry_items WHERE id = ?", (pantry_id,)
    ).fetchone()
    if row is None:
        return jsonify({"ok": False, "error": "Pantry item not found."}), 404

    conn.execute("DELETE FROM pantry_items WHERE id = ?", (pantry_id,))
    _log_history(
        conn,
        "delete",
        {
            "ingredient_id": row["ingredient_id"],
            "ingredient_name": row["ingredient_name"],
            "quantity": row["quantity"],
            "measurement": row["measurement"],
            "brand": row["brand"],
            "product": row["product"],
            "store": row["store"],
            "lot_number": row["lot_number"],
            "cost": row["cost"],
        },
    )
    conn.commit()
    return jsonify({"ok": True, "deleted_id": pantry_id})


@bp.route("/api/pantry/history", methods=["GET"])
def api_pantry_history():
    query = request.args.get("q", "").strip()
    conn = db.get_db()
    if query:
        rows = conn.execute(
            """
            SELECT * FROM pantry_history
            WHERE ingredient_name LIKE ? COLLATE NOCASE
            ORDER BY created_at DESC, id DESC
            LIMIT 500
            """,
            (f"%{query}%",),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM pantry_history ORDER BY created_at DESC, id DESC LIMIT 500"
        ).fetchall()
    return jsonify({"ok": True, "history": [_serialize_history_entry(r) for r in rows]})
