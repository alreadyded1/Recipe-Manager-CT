"""Pantry Manager, expiry/low-stock tracking, bake deduction, and Pantry History API."""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from flask import Blueprint, jsonify, render_template, request

from . import db, units

bp = Blueprint("pantry", __name__)

EXPIRING_SOON_DAYS = 7


def _compute_expiry_info(expiration_date: str) -> tuple[str, int | None]:
    if not expiration_date:
        return "none", None
    try:
        exp = date.fromisoformat(expiration_date)
    except ValueError:
        return "none", None
    days = (exp - date.today()).days
    if days < 0:
        return "expired", days
    if days <= EXPIRING_SOON_DAYS:
        return "expiring_soon", days
    return "ok", days


def _serialize_pantry_item(row: sqlite3.Row) -> dict[str, Any]:
    exp_date = row["expiration_date"] or ""
    low_thresh = row["low_stock_threshold"]
    qty = float(row["quantity"])
    expiry_status, days_until_expiry = _compute_expiry_info(exp_date)
    is_low_stock = low_thresh is not None and qty <= float(low_thresh)

    return {
        "id": row["id"],
        "ingredient_id": row["ingredient_id"],
        "ingredient_name": row["ingredient_name"],
        "quantity": qty,
        "measurement": row["measurement"],
        "cost": row["cost"],
        "store": row["store"],
        "brand": row["brand"],
        "product": row["product"],
        "lot_number": row["lot_number"],
        "expiration_date": exp_date,
        "low_stock_threshold": low_thresh,
        "is_low_stock": is_low_stock,
        "expiry_status": expiry_status,
        "days_until_expiry": days_until_expiry,
        "updated_at": row["updated_at"],
        "serving_size": row["serving_size"],
        "serving_measurement": row["serving_measurement"],
        "calories": row["calories"],
        "protein": row["protein"],
        "carbs": row["carbs"],
        "sugar": row["sugar"],
        "grams_per_cup": row["grams_per_cup"],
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
        "notes": row["notes"],
        "created_at": row["created_at"],
    }


def _fetch_pantry_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT pi.*, i.serving_size, i.serving_measurement,
               i.calories, i.protein, i.carbs, i.sugar, i.grams_per_cup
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
               i.calories, i.protein, i.carbs, i.sugar, i.grams_per_cup
        FROM pantry_items pi
        INNER JOIN ingredients i ON i.id = pi.ingredient_id
        WHERE pi.id = ?
        """,
        (pantry_id,),
    ).fetchone()
    return _serialize_pantry_item(row) if row else None


def log_history(
    conn: sqlite3.Connection,
    action: str,
    data: Mapping[str, Any],
    *,
    notes: str = "",
) -> None:
    """Append an audit row to pantry_history."""
    conn.execute(
        """
        INSERT INTO pantry_history
            (ingredient_id, ingredient_name, action, quantity, measurement,
             brand, product, store, lot_number, cost, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            data.get("ingredient_id"),
            data["ingredient_name"],
            action,
            float(data.get("quantity", 0)),
            str(data.get("measurement", "")),
            str(data.get("brand", "")),
            str(data.get("product", "")),
            str(data.get("store", "")),
            str(data.get("lot_number", "")),
            float(data.get("cost", 0)),
            notes[:255],
        ),
    )


def deduct_ingredients_from_pantry(
    conn: sqlite3.Connection,
    usages: Iterable[Mapping[str, Any]],
    *,
    note: str,
) -> dict[str, Any]:
    """Subtract used recipe ingredients from matching pantry stock and log 'bake' history.

    Each usage item must provide 'ingredient_name', 'quantity', 'measurement',
    and optionally 'ingredient_id'.
    """
    deducted: list[dict[str, Any]] = []
    not_in_pantry: list[str] = []
    unit_mismatches: list[dict[str, Any]] = []
    low_stock_alerts: list[dict[str, Any]] = []

    # Aggregate multiple usages of the same ingredient within a bake (e.g. multi-recipe plan).
    pantry_rows = conn.execute(
        """
        SELECT pi.*, i.grams_per_cup
        FROM pantry_items pi
        INNER JOIN ingredients i ON i.id = pi.ingredient_id
        """
    ).fetchall()
    pantry_by_id = {r["ingredient_id"]: dict(r) for r in pantry_rows}
    pantry_by_name = {r["ingredient_name"].casefold(): dict(r) for r in pantry_rows}

    for usage in usages:
        qty = float(usage["quantity"])
        if qty <= 0:
            continue
        ing_name = str(usage["ingredient_name"])
        used_unit = str(usage["measurement"])
        ing_id = usage.get("ingredient_id")

        pantry_row = None
        if ing_id is not None and int(ing_id) in pantry_by_id:
            pantry_row = pantry_by_id[int(ing_id)]
        elif ing_name.casefold() in pantry_by_name:
            pantry_row = pantry_by_name[ing_name.casefold()]

        if pantry_row is None:
            if ing_name not in not_in_pantry:
                not_in_pantry.append(ing_name)
            continue

        pantry_unit = str(pantry_row["measurement"])
        density = pantry_row["grams_per_cup"]

        if not units.units_compatible(used_unit, pantry_unit, density):
            unit_mismatches.append(
                {
                    "ingredient_name": pantry_row["ingredient_name"],
                    "used": f"{qty:g} {used_unit}",
                    "pantry_unit": pantry_unit,
                }
            )
            continue

        converted_used = units.convert_measurement(qty, used_unit, pantry_unit, density)
        before_qty = float(pantry_row["quantity"])
        after_qty = round(max(0.0, before_qty - converted_used), 2)
        actual_deducted = round(before_qty - after_qty, 2)

        # Keep in-memory state in sync if the same ingredient appears multiple times in one plan.
        pantry_row["quantity"] = after_qty
        pantry_by_id[pantry_row["ingredient_id"]]["quantity"] = after_qty
        pantry_by_name[pantry_row["ingredient_name"].casefold()]["quantity"] = after_qty

        conn.execute(
            """
            UPDATE pantry_items
            SET quantity = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (after_qty, pantry_row["id"]),
        )
        log_history(
            conn,
            "bake",
            {
                "ingredient_id": pantry_row["ingredient_id"],
                "ingredient_name": pantry_row["ingredient_name"],
                "quantity": round(converted_used, 2),
                "measurement": pantry_unit,
                "brand": pantry_row["brand"],
                "product": pantry_row["product"],
                "store": pantry_row["store"],
                "lot_number": pantry_row["lot_number"],
                "cost": 0.0,
            },
            notes=note,
        )

        deducted.append(
            {
                "ingredient_name": pantry_row["ingredient_name"],
                "deducted": round(converted_used, 2),
                "actual_deducted": actual_deducted,
                "measurement": pantry_unit,
                "remaining": after_qty,
            }
        )

        low_thresh = pantry_row["low_stock_threshold"]
        if (low_thresh is not None and after_qty <= float(low_thresh)) or after_qty == 0:
            low_stock_alerts.append(
                {
                    "ingredient_name": pantry_row["ingredient_name"],
                    "remaining": after_qty,
                    "measurement": pantry_unit,
                }
            )

    conn.commit()
    return {
        "deducted": deducted,
        "not_in_pantry": not_in_pantry,
        "unit_mismatches": unit_mismatches,
        "low_stock_alerts": low_stock_alerts,
    }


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

    raw_exp = str(payload.get("expiration_date", "") or "").strip()
    if raw_exp:
        try:
            date.fromisoformat(raw_exp)
        except ValueError:
            return None, "Expiration date must be a valid YYYY-MM-DD date."

    raw_thresh = payload.get("low_stock_threshold")
    if raw_thresh is None or (isinstance(raw_thresh, str) and raw_thresh.strip() == ""):
        low_stock_threshold = None
    else:
        try:
            low_stock_threshold = float(raw_thresh)
        except (TypeError, ValueError):
            return None, "Low-stock threshold must be a valid number."
        if not math.isfinite(low_stock_threshold) or low_stock_threshold < 0:
            return None, "Low-stock threshold cannot be negative."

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
        "expiration_date": raw_exp,
        "low_stock_threshold": low_stock_threshold,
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
            "grams_per_cup": r["grams_per_cup"],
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
                expiration_date = ?,
                low_stock_threshold = ?,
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
                data["expiration_date"],
                data["low_stock_threshold"],
                pantry_id,
            ),
        )
        log_history(conn, "update", data)
        conn.commit()
        return jsonify(
            {"ok": True, "action": "updated", "item": _fetch_pantry_item(conn, pantry_id)}
        ), 200

    cur = conn.execute(
        """
        INSERT INTO pantry_items
            (ingredient_id, ingredient_name, quantity, measurement,
             cost, store, brand, product, lot_number, expiration_date, low_stock_threshold)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            data["expiration_date"],
            data["low_stock_threshold"],
        ),
    )
    pantry_id = cur.lastrowid
    assert pantry_id is not None
    log_history(conn, "add", data)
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
                expiration_date = ?,
                low_stock_threshold = ?,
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
                data["expiration_date"],
                data["low_stock_threshold"],
                pantry_id,
            ),
        )
        log_history(conn, "update", data)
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
    log_history(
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
