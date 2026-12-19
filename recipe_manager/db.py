"""SQLite database connection management, schema initialization, and migrations."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from flask import Flask, current_app, g

SCHEMA_VERSION = "2"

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
    grams_per_cup REAL DEFAULT NULL CHECK (grams_per_cup IS NULL OR grams_per_cup > 0),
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
    expiration_date TEXT NOT NULL DEFAULT '',
    low_stock_threshold REAL DEFAULT NULL CHECK (low_stock_threshold IS NULL OR low_stock_threshold >= 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS pantry_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ingredient_id INTEGER REFERENCES ingredients(id) ON DELETE SET NULL,
    ingredient_name TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('add', 'update', 'delete', 'bake')),
    quantity REAL NOT NULL DEFAULT 0,
    measurement TEXT NOT NULL DEFAULT '',
    brand TEXT NOT NULL DEFAULT '',
    product TEXT NOT NULL DEFAULT '',
    store TEXT NOT NULL DEFAULT '',
    lot_number TEXT NOT NULL DEFAULT '',
    cost REAL NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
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
    multiplier REAL NOT NULL DEFAULT 1.0 CHECK (multiplier > 0),
    UNIQUE (plan_id, recipe_id)
);

CREATE TABLE IF NOT EXISTS baking_plan_checked_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES baking_plans(id) ON DELETE CASCADE,
    item_key TEXT NOT NULL,
    checked INTEGER NOT NULL DEFAULT 1,
    restocked INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (plan_id, item_key)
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


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row["name"] for row in rows}


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """Upgrade an existing v1 database cleanly to v2 without losing any data."""
    # 1. ingredients.grams_per_cup
    ing_cols = _table_columns(conn, "ingredients")
    if "grams_per_cup" not in ing_cols:
        conn.execute(
            "ALTER TABLE ingredients ADD COLUMN grams_per_cup REAL DEFAULT NULL "
            "CHECK (grams_per_cup IS NULL OR grams_per_cup > 0)"
        )

    # 2. pantry_items.expiration_date & low_stock_threshold
    pantry_cols = _table_columns(conn, "pantry_items")
    if "expiration_date" not in pantry_cols:
        conn.execute(
            "ALTER TABLE pantry_items ADD COLUMN expiration_date TEXT NOT NULL DEFAULT ''"
        )
    if "low_stock_threshold" not in pantry_cols:
        conn.execute(
            "ALTER TABLE pantry_items ADD COLUMN low_stock_threshold REAL DEFAULT NULL "
            "CHECK (low_stock_threshold IS NULL OR low_stock_threshold >= 0)"
        )

    # 3. baking_plan_recipes.multiplier
    bpr_cols = _table_columns(conn, "baking_plan_recipes")
    if "multiplier" not in bpr_cols:
        conn.execute(
            "ALTER TABLE baking_plan_recipes ADD COLUMN multiplier REAL NOT NULL DEFAULT 1.0 "
            "CHECK (multiplier > 0)"
        )

    # 4. baking_plan_checked_items table
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS baking_plan_checked_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL REFERENCES baking_plans(id) ON DELETE CASCADE,
            item_key TEXT NOT NULL,
            checked INTEGER NOT NULL DEFAULT 1,
            restocked INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (plan_id, item_key)
        )
        """
    )

    # 5. Rebuild pantry_history to relax action CHECK ('bake') and add notes column.
    hist_cols = _table_columns(conn, "pantry_history")
    hist_sql_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'pantry_history'"
    ).fetchone()
    hist_sql = (hist_sql_row["sql"] or "") if hist_sql_row else ""
    if "notes" not in hist_cols or "'bake'" not in hist_sql:
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF;")
        try:
            conn.execute("BEGIN")
            conn.execute(
                """
                CREATE TABLE pantry_history_v2 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ingredient_id INTEGER REFERENCES ingredients(id) ON DELETE SET NULL,
                    ingredient_name TEXT NOT NULL,
                    action TEXT NOT NULL CHECK (action IN ('add', 'update', 'delete', 'bake')),
                    quantity REAL NOT NULL DEFAULT 0,
                    measurement TEXT NOT NULL DEFAULT '',
                    brand TEXT NOT NULL DEFAULT '',
                    product TEXT NOT NULL DEFAULT '',
                    store TEXT NOT NULL DEFAULT '',
                    lot_number TEXT NOT NULL DEFAULT '',
                    cost REAL NOT NULL DEFAULT 0,
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            notes_expr = "notes" if "notes" in hist_cols else "''"
            conn.execute(
                f"""
                INSERT INTO pantry_history_v2
                    (id, ingredient_id, ingredient_name, action, quantity, measurement,
                     brand, product, store, lot_number, cost, notes, created_at)
                SELECT id, ingredient_id, ingredient_name, action, quantity, measurement,
                       brand, product, store, lot_number, cost, {notes_expr}, created_at
                FROM pantry_history
                """
            )
            conn.execute("DROP TABLE pantry_history")
            conn.execute("ALTER TABLE pantry_history_v2 RENAME TO pantry_history")
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pantry_history_created
                    ON pantry_history (created_at DESC)
                """
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON;")

    conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_at)
        VALUES ('schema_version', ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = CURRENT_TIMESTAMP
        """,
        (SCHEMA_VERSION,),
    )
    conn.commit()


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
    """Initialize schema and apply any pending migrations idempotently."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        row = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'schema_version'"
        ).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )
            conn.commit()
        elif int(row["value"]) < int(SCHEMA_VERSION):
            _migrate_v1_to_v2(conn)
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
    db_conn = get_db()
    db_conn.execute(
        """
        INSERT INTO app_settings (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = CURRENT_TIMESTAMP
        """,
        (key, value),
    )
    db_conn.commit()


def init_app(app: Flask) -> None:
    """Register DB teardown and ensure the schema exists on startup."""
    app.teardown_appcontext(close_db)
    init_db(app.config["DATABASE"])
