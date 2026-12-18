"""SQLite database connection management and schema initialization."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from flask import Flask, current_app, g

SCHEMA_VERSION = "1"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ingredients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    serving_size REAL NOT NULL CHECK (serving_size > 0),
    serving_measurement TEXT NOT NULL,
    calories REAL NOT NULL DEFAULT 0 CHECK (calories >= 0),
    protein REAL NOT NULL DEFAULT 0 CHECK (protein >= 0),
    carbs REAL NOT NULL DEFAULT 0 CHECK (carbs >= 0),
    sugar REAL NOT NULL DEFAULT 0 CHECK (sugar >= 0),
    cost_per_unit REAL NOT NULL DEFAULT 0 CHECK (cost_per_unit >= 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    servings INTEGER NOT NULL CHECK (servings >= 1),
    notes TEXT NOT NULL DEFAULT '',
    total_calories REAL NOT NULL DEFAULT 0,
    calories_per_serving REAL NOT NULL DEFAULT 0,
    total_protein REAL NOT NULL DEFAULT 0,
    protein_per_serving REAL NOT NULL DEFAULT 0,
    total_carbs REAL NOT NULL DEFAULT 0,
    carbs_per_serving REAL NOT NULL DEFAULT 0,
    total_sugar REAL NOT NULL DEFAULT 0,
    sugar_per_serving REAL NOT NULL DEFAULT 0,
    total_cost REAL NOT NULL DEFAULT 0,
    cost_per_serving REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS recipe_ingredients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    ingredient_id INTEGER REFERENCES ingredients(id) ON DELETE SET NULL,
    ingredient_name TEXT NOT NULL,
    quantity REAL NOT NULL CHECK (quantity >= 0),
    measurement TEXT NOT NULL,
    calories REAL NOT NULL DEFAULT 0,
    protein REAL NOT NULL DEFAULT 0,
    carbs REAL NOT NULL DEFAULT 0,
    sugar REAL NOT NULL DEFAULT 0,
    cost REAL NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS recipe_instructions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    step_number INTEGER NOT NULL CHECK (step_number >= 1),
    instruction TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pantry_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ingredient_id INTEGER NOT NULL UNIQUE REFERENCES ingredients(id) ON DELETE CASCADE,
    ingredient_name TEXT NOT NULL,
    quantity REAL NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    measurement TEXT NOT NULL DEFAULT 'whole',
    cost REAL NOT NULL DEFAULT 0 CHECK (cost >= 0),
    store TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    lot_number TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pantry_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ingredient_id INTEGER REFERENCES ingredients(id) ON DELETE SET NULL,
    ingredient_name TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('add', 'update', 'delete')),
    quantity REAL NOT NULL DEFAULT 0,
    measurement TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    store TEXT NOT NULL DEFAULT '',
    lot_number TEXT NOT NULL DEFAULT '',
    cost REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS baking_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS baking_plan_recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES baking_plans(id) ON DELETE CASCADE,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    UNIQUE (plan_id, recipe_id)
);

CREATE INDEX IF NOT EXISTS idx_recipe_ingredients_recipe
    ON recipe_ingredients (recipe_id, sort_order);

CREATE INDEX IF NOT EXISTS idx_recipe_instructions_recipe
    ON recipe_instructions (recipe_id, step_number);

CREATE INDEX IF NOT EXISTS idx_pantry_history_created
    ON pantry_history (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_baking_plans_expires
    ON baking_plans (expires_at);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a configured SQLite connection."""
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def get_db() -> sqlite3.Connection:
    """Return the per-request SQLite connection, creating it if needed."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(error: BaseException | None = None) -> None:
    """Close the per-request SQLite connection on teardown."""
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(db_path: str | Path) -> None:
    """Initialize schema and record schema version if not yet present."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.execute(
            """
            INSERT INTO app_settings (key, value)
            VALUES ('schema_version', ?)
            ON CONFLICT(key) DO NOTHING
            """,
            (SCHEMA_VERSION,),
        )
        conn.commit()
    finally:
        conn.close()

    # Keep database file readable/writable only by the owning service user.
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def get_setting(key: str, default: str | None = None) -> str | None:
    """Read a string setting from app_settings."""
    row = get_db().execute(
        "SELECT value FROM app_settings WHERE key = ?",
        (key,),
    ).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    """Insert or update a setting in app_settings."""
    db = get_db()
    db.execute(
        """
        INSERT INTO app_settings (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = CURRENT_TIMESTAMP
        """,
        (key, value),
    )
    db.commit()


def init_app(app: Flask) -> None:
    """Register DB teardown and ensure the schema exists on startup."""
    app.teardown_appcontext(close_db)
    init_db(app.config["DATABASE"])
