"""Tests for SQLite schema initialization, constraints, and cascades."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from recipe_manager import db

EXPECTED_TABLES = {
    "app_settings",
    "ingredients",
    "recipes",
    "recipe_ingredients",
    "recipe_instructions",
    "pantry_items",
    "pantry_history",
    "baking_plans",
    "baking_plan_recipes",
}


def test_init_db_creates_all_tables_and_is_idempotent(tmp_path: Path):
    db_path = tmp_path / "recipes.db"
    db.init_db(db_path)
    db.init_db(db_path)  # Second run must not fail or reset data.

    conn = db.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        table_names = {row["name"] for row in rows}
        assert EXPECTED_TABLES.issubset(table_names)

        version = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'schema_version'"
        ).fetchone()
        assert version is not None
        assert version["value"] == db.SCHEMA_VERSION
    finally:
        conn.close()


def test_foreign_key_cascades_and_set_null(tmp_path: Path):
    db_path = tmp_path / "fk.db"
    db.init_db(db_path)
    conn = db.connect(db_path)
    try:
        cur = conn.execute(
            """
            INSERT INTO ingredients (name, serving_size, serving_measurement, calories)
            VALUES ('All-Purpose Flour', 1, 'cup', 455)
            """
        )
        ing_id = cur.lastrowid

        cur = conn.execute(
            "INSERT INTO recipes (name, servings) VALUES ('Sourdough Loaf', 8)"
        )
        recipe_id = cur.lastrowid

        conn.execute(
            """
            INSERT INTO recipe_ingredients
                (recipe_id, ingredient_id, ingredient_name, quantity, measurement, calories)
            VALUES (?, ?, 'All-Purpose Flour', 3, 'cup', 1365)
            """,
            (recipe_id, ing_id),
        )
        conn.execute(
            "INSERT INTO recipe_instructions (recipe_id, step_number, instruction) VALUES (?, 1, 'Mix well')",
            (recipe_id,),
        )
        conn.execute(
            """
            INSERT INTO pantry_history (ingredient_id, ingredient_name, action, quantity, measurement)
            VALUES (?, 'All-Purpose Flour', 'add', 5, 'lbs')
            """,
            (ing_id,),
        )
        conn.commit()

        # Deleting the ingredient preserves recipe_ingredients and pantry_history with NULL ingredient_id.
        conn.execute("DELETE FROM ingredients WHERE id = ?", (ing_id,))
        conn.commit()

        ri = conn.execute("SELECT ingredient_id, ingredient_name FROM recipe_ingredients").fetchone()
        assert ri["ingredient_id"] is None
        assert ri["ingredient_name"] == "All-Purpose Flour"

        hist = conn.execute("SELECT ingredient_id, ingredient_name FROM pantry_history").fetchone()
        assert hist["ingredient_id"] is None
        assert hist["ingredient_name"] == "All-Purpose Flour"

        # Deleting the recipe cascades to recipe_ingredients and recipe_instructions.
        conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        conn.commit()

        assert conn.execute("SELECT COUNT(*) FROM recipe_ingredients").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM recipe_instructions").fetchone()[0] == 0
    finally:
        conn.close()


def test_schema_constraints(tmp_path: Path):
    db_path = tmp_path / "constraints.db"
    db.init_db(db_path)
    conn = db.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO ingredients (name, serving_size, serving_measurement, calories) VALUES ('Sugar', 1, 'cup', 773)"
        )
        conn.commit()

        # Case-insensitive duplicate ingredient name must fail.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO ingredients (name, serving_size, serving_measurement, calories) VALUES ('sugar', 1, 'cup', 773)"
            )

        # Invalid pantry_history action must fail.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO pantry_history (ingredient_name, action) VALUES ('Sugar', 'invalid')"
            )

        # Serving size <= 0 must fail.
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO ingredients (name, serving_size, serving_measurement, calories) VALUES ('Salt', 0, 'tsp', 0)"
            )
    finally:
        conn.close()
