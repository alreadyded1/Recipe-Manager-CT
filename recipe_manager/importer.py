"""Import WordPress Recipe Book Manager export JSON into SQLite."""

from __future__ import annotations

import html
import math
import sqlite3
from typing import Any

from . import units

UNIT_ALIASES: dict[str, str] = {
    "cup": "cup",
    "cups": "cup",
    "c": "cup",
    "tbsp": "tbsp",
    "tablespoon": "tbsp",
    "tablespoons": "tbsp",
    "tbs": "tbsp",
    "tsp": "tsp",
    "teaspoon": "tsp",
    "teaspoons": "tsp",
    "fl oz": "fl oz",
    "fl. oz": "fl oz",
    "fl oz.": "fl oz",
    "floz": "fl oz",
    "fluid oz": "fl oz",
    "oz": "fl oz",
    "grams": "grams",
    "gram": "grams",
    "g": "grams",
    "lbs": "lbs",
    "lb": "lbs",
    "pound": "lbs",
    "pounds": "lbs",
    "whole": "whole",
    "each": "whole",
    "ea": "whole",
    "piece": "whole",
    "pieces": "whole",
}


class ImportValidationError(ValueError):
    """Raised when an uploaded/supplied WordPress export file is malformed."""


def _clean_text(value: Any, max_len: int = 255) -> str:
    if value is None:
        return ""
    # WordPress often stores HTML entities in titles/fields.
    decoded = html.unescape(str(value)).strip()
    return decoded[:max_len]


def _clean_notes(value: Any) -> str:
    if value is None:
        return ""
    return html.unescape(str(value)).strip()


def _safe_float(value: Any, default: float = 0.0, *, allow_negative: bool = False) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    if not allow_negative and num < 0:
        return default
    return num


def _normalize_unit(raw: Any, warnings: list[str], context: str) -> str:
    cleaned = _clean_text(raw, 50).lower()
    if cleaned in units.SUPPORTED_MEASUREMENTS:
        return cleaned
    if cleaned in UNIT_ALIASES:
        return UNIT_ALIASES[cleaned]
    warnings.append(f"{context}: unrecognized measurement '{raw}', defaulted to 'whole'.")
    return "whole"


def validate_export_payload(payload: Any) -> dict[str, Any]:
    """Validate basic structure of a Recipe Book Exporter JSON payload."""
    if not isinstance(payload, dict):
        raise ImportValidationError("Export file must contain a JSON object.")

    required_any = ("ingredients", "recipes", "pantry_items", "pantry_history")
    if not any(k in payload for k in required_any):
        raise ImportValidationError(
            "JSON does not look like a Recipe Book Manager export (missing expected sections)."
        )

    for key in required_any:
        val = payload.get(key, [])
        if val is not None and not isinstance(val, list):
            raise ImportValidationError(f"Expected '{key}' to be a JSON array.")

    return payload


def import_wp_export(
    conn: sqlite3.Connection,
    payload: dict[str, Any],
    *,
    dry_run: bool = False,
    skip_existing: bool = True,
) -> dict[str, Any]:
    """Import WordPress Recipe Book Manager export JSON into SQLite.

    When dry_run=True, executes all validation, mapping, and conflict checks
    inside a rolled-back savepoint so the summary reflects the exact real outcome
    without modifying the database.
    """
    validate_export_payload(payload)

    warnings: list[str] = []
    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "source_site": _clean_text(payload.get("source_site"), 255),
        "exported_at": _clean_text(payload.get("exported_at"), 64),
        "ingredients_imported": 0,
        "ingredients_skipped": 0,
        "recipes_imported": 0,
        "recipes_skipped": 0,
        "pantry_imported": 0,
        "pantry_skipped": 0,
        "history_imported": 0,
        "history_skipped": 0,
        "warnings": warnings,
    }

    conn.execute("SAVEPOINT wp_import")
    try:
        # Pre-load existing ingredient map (casefold name -> row)
        existing_ings = conn.execute("SELECT * FROM ingredients").fetchall()
        ing_by_name: dict[str, dict[str, Any]] = {
            r["name"].casefold(): dict(r) for r in existing_ings
        }
        wp_ing_id_map: dict[int, dict[str, Any]] = {}

        # ------------------------------------------------------------------
        # 1. Ingredients
        # ------------------------------------------------------------------
        for idx, raw in enumerate(payload.get("ingredients") or [], start=1):
            if not isinstance(raw, dict):
                warnings.append(f"Ingredient #{idx}: skipped invalid record.")
                continue

            name = _clean_text(raw.get("ingredient_name") or raw.get("name"), 255)
            if not name:
                warnings.append(f"Ingredient #{idx}: skipped empty ingredient name.")
                continue

            wp_id = None
            try:
                if raw.get("id") is not None:
                    wp_id = int(raw["id"])
            except (TypeError, ValueError):
                wp_id = None

            key = name.casefold()
            if key in ing_by_name:
                if wp_id is not None:
                    wp_ing_id_map[wp_id] = ing_by_name[key]
                if skip_existing:
                    summary["ingredients_skipped"] += 1
                    continue

            serving_size = _safe_float(raw.get("serving_size"), default=0.0)
            if serving_size <= 0:
                serving_size = 1.0
                warnings.append(f"Ingredient '{name}': invalid serving_size defaulted to 1.")

            serving_unit = _normalize_unit(
                raw.get("serving_measurement"), warnings, f"Ingredient '{name}'"
            )
            calories = _safe_float(raw.get("calories"), 0.0)
            protein = _safe_float(raw.get("protein"), 0.0)
            carbs = _safe_float(raw.get("carbs"), 0.0)
            sugar = _safe_float(raw.get("sugar"), 0.0)
            cost_per_unit = _safe_float(raw.get("cost_per_unit"), 0.0)
            created_at = _clean_text(raw.get("created_at"), 32) or None

            if key in ing_by_name and not skip_existing:
                existing_id = ing_by_name[key]["id"]
                conn.execute(
                    """
                    UPDATE ingredients
                    SET serving_size = ?, serving_measurement = ?,
                        calories = ?, protein = ?, carbs = ?, sugar = ?,
                        cost_per_unit = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        serving_size,
                        serving_unit,
                        calories,
                        protein,
                        carbs,
                        sugar,
                        cost_per_unit,
                        existing_id,
                    ),
                )
                row = dict(
                    conn.execute("SELECT * FROM ingredients WHERE id = ?", (existing_id,)).fetchone()
                )
            else:
                if created_at:
                    cur = conn.execute(
                        """
                        INSERT INTO ingredients
                            (name, serving_size, serving_measurement, calories,
                             protein, carbs, sugar, cost_per_unit, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            name,
                            serving_size,
                            serving_unit,
                            calories,
                            protein,
                            carbs,
                            sugar,
                            cost_per_unit,
                            created_at,
                        ),
                    )
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO ingredients
                            (name, serving_size, serving_measurement, calories,
                             protein, carbs, sugar, cost_per_unit)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            name,
                            serving_size,
                            serving_unit,
                            calories,
                            protein,
                            carbs,
                            sugar,
                            cost_per_unit,
                        ),
                    )
                row = dict(
                    conn.execute(
                        "SELECT * FROM ingredients WHERE id = ?", (cur.lastrowid,)
                    ).fetchone()
                )

            ing_by_name[key] = row
            if wp_id is not None:
                wp_ing_id_map[wp_id] = row
            summary["ingredients_imported"] += 1

        # ------------------------------------------------------------------
        # 2. Recipes (+ ingredients & instructions)
        # ------------------------------------------------------------------
        existing_recipe_names = {
            r["name"].casefold(): r["id"]
            for r in conn.execute("SELECT id, name FROM recipes").fetchall()
        }

        for idx, raw in enumerate(payload.get("recipes") or [], start=1):
            if not isinstance(raw, dict):
                warnings.append(f"Recipe #{idx}: skipped invalid record.")
                continue

            name = _clean_text(raw.get("name") or raw.get("post_title"), 255)
            if not name:
                warnings.append(f"Recipe #{idx}: skipped empty recipe name.")
                continue

            rkey = name.casefold()
            if rkey in existing_recipe_names:
                if skip_existing:
                    summary["recipes_skipped"] += 1
                    continue
                # Replace existing recipe with same name when skip_existing=False
                conn.execute("DELETE FROM recipes WHERE id = ?", (existing_recipe_names[rkey],))

            meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
            try:
                servings = max(1, int(meta.get("servings") or raw.get("servings") or 1))
            except (TypeError, ValueError):
                servings = 1
                warnings.append(f"Recipe '{name}': invalid servings defaulted to 1.")

            notes = _clean_notes(meta.get("notes") if "notes" in meta else raw.get("notes"))

            raw_ings = raw.get("ingredients") if isinstance(raw.get("ingredients"), list) else []
            resolved_ings: list[dict[str, Any]] = []
            sum_cal = sum_pro = sum_carb = sum_sug = sum_cost = 0.0

            for order_idx, ing in enumerate(raw_ings):
                if not isinstance(ing, dict):
                    continue
                ing_name = _clean_text(ing.get("ingredient_name") or ing.get("name"), 255)
                if not ing_name:
                    continue
                qty = _safe_float(ing.get("quantity"), 0.0)
                unit = _normalize_unit(
                    ing.get("measurement"), warnings, f"Recipe '{name}' ingredient '{ing_name}'"
                )

                matched = ing_by_name.get(ing_name.casefold())
                matched_id = matched["id"] if matched else None

                cal = _safe_float(ing.get("calories"), 0.0)
                pro = _safe_float(ing.get("protein"), 0.0)
                carb = _safe_float(ing.get("carbs"), 0.0)
                sug = _safe_float(ing.get("sugar"), 0.0)

                # WP recipe_ingredients didn't store per-row cost; compute from matched ingredient if available.
                if "cost" in ing and ing.get("cost") is not None:
                    row_cost = _safe_float(ing.get("cost"), 0.0)
                elif matched is not None:
                    row_cost = units.calculate_ingredient_nutrition(matched, qty, unit)["cost"]
                else:
                    row_cost = 0.0

                sum_cal += cal
                sum_pro += pro
                sum_carb += carb
                sum_sug += sug
                sum_cost += row_cost

                resolved_ings.append(
                    {
                        "ingredient_id": matched_id,
                        "ingredient_name": matched["name"] if matched else ing_name,
                        "quantity": qty,
                        "measurement": unit,
                        "calories": cal,
                        "protein": pro,
                        "carbs": carb,
                        "sugar": sug,
                        "cost": row_cost,
                        "sort_order": order_idx,
                    }
                )

            total_cal = _safe_float(meta.get("total_calories"), sum_cal) or sum_cal
            total_pro = _safe_float(meta.get("total_protein"), sum_pro) or sum_pro
            total_carb = _safe_float(meta.get("total_carbs"), sum_carb) or sum_carb
            total_sug = _safe_float(meta.get("total_sugar"), sum_sug) or sum_sug
            total_cost = _safe_float(meta.get("total_cost"), sum_cost) or sum_cost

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
                    name,
                    servings,
                    notes,
                    total_cal,
                    total_cal / servings,
                    total_pro,
                    total_pro / servings,
                    total_carb,
                    total_carb / servings,
                    total_sug,
                    total_sug / servings,
                    total_cost,
                    total_cost / servings,
                ),
            )
            recipe_id = cur.lastrowid
            assert recipe_id is not None

            for ing in resolved_ings:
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

            raw_steps = raw.get("instructions") if isinstance(raw.get("instructions"), list) else []
            # Sort by step_number if present while maintaining input order as tie-breaker.
            sortable_steps: list[tuple[int, int, str]] = []
            for s_idx, step in enumerate(raw_steps):
                if isinstance(step, dict):
                    text = _clean_notes(step.get("instruction"))
                    try:
                        step_num = int(step.get("step_number", s_idx + 1))
                    except (TypeError, ValueError):
                        step_num = s_idx + 1
                else:
                    text = _clean_notes(step)
                    step_num = s_idx + 1
                if text:
                    sortable_steps.append((step_num, s_idx, text))
            sortable_steps.sort(key=lambda t: (t[0], t[1]))

            for final_step_num, (_, _, text) in enumerate(sortable_steps, start=1):
                conn.execute(
                    """
                    INSERT INTO recipe_instructions (recipe_id, step_number, instruction)
                    VALUES (?, ?, ?)
                    """,
                    (recipe_id, final_step_num, text),
                )

            existing_recipe_names[rkey] = recipe_id
            summary["recipes_imported"] += 1

        # ------------------------------------------------------------------
        # 3. Pantry Items
        # ------------------------------------------------------------------
        existing_pantry_ing_ids = {
            r["ingredient_id"]
            for r in conn.execute("SELECT ingredient_id FROM pantry_items").fetchall()
        }

        for idx, raw in enumerate(payload.get("pantry_items") or [], start=1):
            if not isinstance(raw, dict):
                continue

            matched = None
            try:
                if raw.get("ingredient_id") is not None:
                    matched = wp_ing_id_map.get(int(raw["ingredient_id"]))
            except (TypeError, ValueError):
                matched = None

            if matched is None:
                p_name = _clean_text(raw.get("ingredient_name"), 255)
                if p_name:
                    matched = ing_by_name.get(p_name.casefold())

            if matched is None:
                warnings.append(
                    f"Pantry item #{idx} ('{raw.get('ingredient_name', '')}'): "
                    "no matching ingredient found in Ingredient Database; skipped."
                )
                summary["pantry_skipped"] += 1
                continue

            ing_id = matched["id"]
            qty = _safe_float(raw.get("quantity"), 0.0)
            unit = _normalize_unit(
                raw.get("measurement"), warnings, f"Pantry '{matched['name']}'"
            )
            cost = _safe_float(raw.get("cost"), 0.0)
            brand = _clean_text(raw.get("brand"), 255)
            product = _clean_text(raw.get("product"), 255)
            store = _clean_text(raw.get("store"), 255)
            lot = _clean_text(raw.get("lot_number"), 100)

            if ing_id in existing_pantry_ing_ids:
                if skip_existing:
                    summary["pantry_skipped"] += 1
                    continue
                conn.execute(
                    """
                    UPDATE pantry_items
                    SET ingredient_name = ?, quantity = ?, measurement = ?,
                        cost = ?, store = ?, brand = ?, product = ?, lot_number = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE ingredient_id = ?
                    """,
                    (matched["name"], qty, unit, cost, store, brand, product, lot, ing_id),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO pantry_items
                        (ingredient_id, ingredient_name, quantity, measurement,
                         cost, store, brand, product, lot_number)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (ing_id, matched["name"], qty, unit, cost, store, brand, product, lot),
                )
                existing_pantry_ing_ids.add(ing_id)

            summary["pantry_imported"] += 1

        # ------------------------------------------------------------------
        # 4. Pantry History
        # ------------------------------------------------------------------
        existing_history_keys = {
            (
                r["ingredient_name"].casefold(),
                r["action"],
                round(float(r["quantity"]), 4),
                r["measurement"],
                r["created_at"],
            )
            for r in conn.execute(
                "SELECT ingredient_name, action, quantity, measurement, created_at FROM pantry_history"
            ).fetchall()
        }

        for raw in payload.get("pantry_history") or []:
            if not isinstance(raw, dict):
                continue

            h_name = _clean_text(raw.get("ingredient_name"), 255)
            if not h_name:
                continue

            action = _clean_text(raw.get("action"), 20).lower()
            if action not in ("add", "update", "delete"):
                action = "update"

            qty = _safe_float(raw.get("quantity"), 0.0)
            unit = _clean_text(raw.get("measurement"), 50)
            brand = _clean_text(raw.get("brand"), 255)
            product = _clean_text(raw.get("product"), 255)
            store = _clean_text(raw.get("store"), 255)
            lot = _clean_text(raw.get("lot_number"), 100)
            cost = _safe_float(raw.get("cost"), 0.0)
            created_at = _clean_text(raw.get("created_at"), 32) or None

            matched = None
            try:
                if raw.get("ingredient_id") is not None:
                    matched = wp_ing_id_map.get(int(raw["ingredient_id"]))
            except (TypeError, ValueError):
                matched = None
            if matched is None:
                matched = ing_by_name.get(h_name.casefold())

            dedup_key = (h_name.casefold(), action, round(qty, 4), unit, created_at or "")
            if skip_existing and created_at and dedup_key in existing_history_keys:
                summary["history_skipped"] += 1
                continue

            if created_at:
                conn.execute(
                    """
                    INSERT INTO pantry_history
                        (ingredient_id, ingredient_name, action, quantity, measurement,
                         brand, product, store, lot_number, cost, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        matched["id"] if matched else None,
                        matched["name"] if matched else h_name,
                        action,
                        qty,
                        unit,
                        brand,
                        product,
                        store,
                        lot,
                        cost,
                        created_at,
                    ),
                )
                existing_history_keys.add(dedup_key)
            else:
                conn.execute(
                    """
                    INSERT INTO pantry_history
                        (ingredient_id, ingredient_name, action, quantity, measurement,
                         brand, product, store, lot_number, cost)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        matched["id"] if matched else None,
                        matched["name"] if matched else h_name,
                        action,
                        qty,
                        unit,
                        brand,
                        product,
                        store,
                        lot,
                        cost,
                    ),
                )
            summary["history_imported"] += 1

        if dry_run:
            conn.execute("ROLLBACK TO SAVEPOINT wp_import")
            conn.execute("RELEASE SAVEPOINT wp_import")
        else:
            conn.execute("RELEASE SAVEPOINT wp_import")
            conn.commit()
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT wp_import")
        conn.execute("RELEASE SAVEPOINT wp_import")
        raise

    return summary
