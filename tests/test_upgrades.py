"""Tests for v1->v2 SQLite migration and the 5 High-Impact Kitchen & Baking upgrades."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from recipe_manager import db, units
from tests.conftest import extract_csrf


def _csrf(authed_client, path="/recipes") -> str:
    return extract_csrf(authed_client.get(path).data)


# ---------------------------------------------------------------------------
# 1. Live v1 -> v2 Schema Migration Safety
# ---------------------------------------------------------------------------

def test_v1_to_v2_migration_preserves_existing_data(tmp_path: Path):
    """Simulate an existing v1 database on a live Proxmox CT and verify seamless v2 upgrade."""
    db_path = tmp_path / "legacy_v1.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO app_settings (key, value) VALUES ('schema_version', '1');
        INSERT INTO app_settings (key, value) VALUES ('password_hash', 'existing-hash');

        CREATE TABLE ingredients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            serving_size REAL NOT NULL,
            serving_measurement TEXT NOT NULL,
            calories REAL NOT NULL DEFAULT 0,
            protein REAL NOT NULL DEFAULT 0,
            carbs REAL NOT NULL DEFAULT 0,
            sugar REAL NOT NULL DEFAULT 0,
            cost_per_unit REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO ingredients (name, serving_size, serving_measurement, calories) VALUES ('AP Flour', 1, 'cup', 455);

        CREATE TABLE pantry_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ingredient_id INTEGER NOT NULL UNIQUE REFERENCES ingredients(id) ON DELETE CASCADE,
            ingredient_name TEXT NOT NULL,
            quantity REAL NOT NULL DEFAULT 0,
            measurement TEXT NOT NULL DEFAULT 'whole',
            cost REAL NOT NULL DEFAULT 0,
            store TEXT NOT NULL DEFAULT '',
            brand TEXT NOT NULL DEFAULT '',
            product TEXT NOT NULL DEFAULT '',
            lot_number TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO pantry_items (ingredient_id, ingredient_name, quantity, measurement, brand)
        VALUES (1, 'AP Flour', 5, 'lbs', 'King Arthur');

        CREATE TABLE pantry_history (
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
        INSERT INTO pantry_history (ingredient_id, ingredient_name, action, quantity, measurement, created_at)
        VALUES (1, 'AP Flour', 'add', 5, 'lbs', '2026-06-01 12:00:00');

        CREATE TABLE recipes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            servings INTEGER NOT NULL,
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
        INSERT INTO recipes (name, servings) VALUES ('Bread', 8);

        CREATE TABLE baking_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at TEXT NOT NULL
        );
        INSERT INTO baking_plans (name, expires_at) VALUES ('Weekend', '2099-01-01 00:00:00');

        CREATE TABLE baking_plan_recipes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL REFERENCES baking_plans(id) ON DELETE CASCADE,
            recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
            UNIQUE (plan_id, recipe_id)
        );
        INSERT INTO baking_plan_recipes (plan_id, recipe_id) VALUES (1, 1);
        """
    )
    conn.commit()
    conn.close()

    # Run v2 init_db (and a second time to verify idempotency)
    db.init_db(db_path)
    db.init_db(db_path)

    upgraded = db.connect(db_path)
    try:
        assert upgraded.execute("SELECT value FROM app_settings WHERE key='schema_version'").fetchone()["value"] == "2"
        assert upgraded.execute("SELECT value FROM app_settings WHERE key='password_hash'").fetchone()["value"] == "existing-hash"

        ing = upgraded.execute("SELECT * FROM ingredients WHERE id=1").fetchone()
        assert ing["name"] == "AP Flour"
        assert ing["grams_per_cup"] is None

        pantry_row = upgraded.execute("SELECT * FROM pantry_items WHERE id=1").fetchone()
        assert pantry_row["brand"] == "King Arthur"
        assert pantry_row["expiration_date"] == ""
        assert pantry_row["low_stock_threshold"] is None

        bpr = upgraded.execute("SELECT multiplier FROM baking_plan_recipes WHERE plan_id=1").fetchone()
        assert bpr["multiplier"] == pytest.approx(1.0)

        # Existing history row preserved AND new 'bake' action + notes accepted
        hist = upgraded.execute("SELECT * FROM pantry_history").fetchall()
        assert len(hist) == 1
        assert hist[0]["created_at"] == "2026-06-01 12:00:00"
        upgraded.execute(
            "INSERT INTO pantry_history (ingredient_id, ingredient_name, action, quantity, measurement, notes) "
            "VALUES (1, 'AP Flour', 'bake', 1, 'lbs', 'Baked: Bread')"
        )
        upgraded.commit()
        assert upgraded.execute("SELECT COUNT(*) FROM pantry_history").fetchone()[0] == 2
    finally:
        upgraded.close()


# ---------------------------------------------------------------------------
# 2. Weight <-> Volume Conversion (grams_per_cup)
# ---------------------------------------------------------------------------

def test_density_weight_volume_conversion_and_aggregation():
    # Flour: 120g per cup
    assert units.units_compatible("cup", "grams", grams_per_cup=120) is True
    assert units.units_compatible("lbs", "tbsp", grams_per_cup=120) is True
    assert units.convert_measurement(2, "cup", "grams", grams_per_cup=120) == pytest.approx(240.0)
    assert units.convert_measurement(240, "grams", "cup", grams_per_cup=120) == pytest.approx(2.0)
    assert units.convert_measurement(8, "tbsp", "grams", grams_per_cup=120) == pytest.approx(60.0)

    # Aggregation consolidates volume + weight into a single weight row when density is known
    rows = [
        {"ingredient_name": "Flour", "quantity": 2.0, "measurement": "cup"},     # 240g
        {"ingredient_name": "Flour", "quantity": 160.0, "measurement": "grams"}, # 160g -> 400g total
    ]
    agg = units.aggregate_ingredients(rows, grams_per_cup_by_name={"Flour": 120.0})
    assert len(agg) == 1
    assert agg[0]["measurement"] == "grams"
    assert agg[0]["total_quantity"] == pytest.approx(400.0)


# ---------------------------------------------------------------------------
# 3. Pantry Expiry & Low-Stock Warnings
# ---------------------------------------------------------------------------

def test_pantry_expiry_and_low_stock_flags(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client, "/pantry")}
    flour = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={"name": "Flour", "serving_size": 1, "serving_measurement": "cup", "calories": 455, "grams_per_cup": 120},
    ).get_json()["ingredient"]
    yeast = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={"name": "Yeast", "serving_size": 1, "serving_measurement": "tsp", "calories": 10},
    ).get_json()["ingredient"]
    milk = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={"name": "Milk", "serving_size": 1, "serving_measurement": "cup", "calories": 150},
    ).get_json()["ingredient"]

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    in_three_days = (date.today() + timedelta(days=3)).isoformat()
    next_year = (date.today() + timedelta(days=365)).isoformat()

    p_milk = authed_client.post(
        "/api/pantry",
        headers=headers,
        json={"ingredient_id": milk["id"], "quantity": 1, "measurement": "cup", "expiration_date": yesterday},
    ).get_json()["item"]
    assert p_milk["expiry_status"] == "expired"
    assert p_milk["is_low_stock"] is False

    p_yeast = authed_client.post(
        "/api/pantry",
        headers=headers,
        json={
            "ingredient_id": yeast["id"],
            "quantity": 1.5,
            "measurement": "tsp",
            "expiration_date": in_three_days,
            "low_stock_threshold": 2.0,
        },
    ).get_json()["item"]
    assert p_yeast["expiry_status"] == "expiring_soon"
    assert p_yeast["days_until_expiry"] == 3
    assert p_yeast["is_low_stock"] is True

    p_flour = authed_client.post(
        "/api/pantry",
        headers=headers,
        json={
            "ingredient_id": flour["id"],
            "quantity": 5,
            "measurement": "lbs",
            "expiration_date": next_year,
            "low_stock_threshold": 1.0,
        },
    ).get_json()["item"]
    assert p_flour["expiry_status"] == "ok"
    assert p_flour["is_low_stock"] is False

    # Invalid date rejected with 400
    bad = authed_client.post(
        "/api/pantry",
        headers=headers,
        json={"ingredient_id": flour["id"], "quantity": 5, "measurement": "lbs", "expiration_date": "12/31/2026"},
    )
    assert bad.status_code == 400


# ---------------------------------------------------------------------------
# 4. Mark Recipe as Baked -> Auto-Deduct Pantry (with Weight <-> Volume!)
# ---------------------------------------------------------------------------

def test_mark_recipe_as_baked_deducts_pantry_using_density(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client, "/recipes")}

    # Flour has grams_per_cup = 120; Pantry tracks Flour in grams (500g), low_stock_threshold = 300g
    flour = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={"name": "Flour", "serving_size": 1, "serving_measurement": "cup", "calories": 455, "grams_per_cup": 120},
    ).get_json()["ingredient"]
    salt = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={"name": "Salt", "serving_size": 1, "serving_measurement": "tsp", "calories": 0},
    ).get_json()["ingredient"]

    pantry_flour = authed_client.post(
        "/api/pantry",
        headers=headers,
        json={"ingredient_id": flour["id"], "quantity": 500, "measurement": "grams", "low_stock_threshold": 300},
    ).get_json()["item"]

    # Recipe uses 1 cup flour (120g) for 4 servings
    recipe = authed_client.post(
        "/api/recipes",
        headers=headers,
        json={
            "name": "Flatbread",
            "servings": 4,
            "ingredients": [
                {"ingredient_id": flour["id"], "quantity": 1, "measurement": "cup"},
                {"ingredient_id": salt["id"], "quantity": 1, "measurement": "tsp"},
            ],
            "instructions": ["Mix and cook."],
        },
    ).get_json()["recipe"]

    # Bake scaled to 8 servings (2x) -> 2 cups flour = 240g deducted from 500g -> 260g left (triggers low_stock_alert!)
    bake_resp = authed_client.post(
        f"/api/recipes/{recipe['id']}/bake",
        headers=headers,
        json={"servings": 8},
    )
    assert bake_resp.status_code == 200
    result = bake_resp.get_json()["result"]
    assert len(result["deducted"]) == 1
    assert result["deducted"][0]["deducted"] == pytest.approx(240.0)
    assert result["deducted"][0]["remaining"] == pytest.approx(260.0)
    assert result["not_in_pantry"] == ["Salt"]
    assert len(result["low_stock_alerts"]) == 1
    assert result["low_stock_alerts"][0]["ingredient_name"] == "Flour"

    # Pantry quantity updated and 'bake' history logged with notes
    updated_pantry = authed_client.get(f"/api/pantry/{pantry_flour['id']}").get_json()["item"]
    assert updated_pantry["quantity"] == pytest.approx(260.0)
    assert updated_pantry["is_low_stock"] is True

    history = authed_client.get("/api/pantry/history").get_json()["history"]
    assert history[0]["action"] == "bake"
    assert history[0]["quantity"] == pytest.approx(240.0)
    assert "Flatbread" in history[0]["notes"]


# ---------------------------------------------------------------------------
# 5. Baking Plan Multipliers, Interactive Checklist, Restock Pantry & Bake Plan
# ---------------------------------------------------------------------------

def test_baking_plan_multipliers_checklist_restock_and_bake(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client, "/baking-plan")}

    flour = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={"name": "Flour", "serving_size": 1, "serving_measurement": "cup", "calories": 455, "grams_per_cup": 120},
    ).get_json()["ingredient"]
    sugar = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={"name": "Sugar", "serving_size": 1, "serving_measurement": "cup", "calories": 773},
    ).get_json()["ingredient"]

    # Pantry has 240g flour (= 2 cups via grams_per_cup=120), no sugar
    authed_client.post(
        "/api/pantry",
        headers=headers,
        json={"ingredient_id": flour["id"], "quantity": 240, "measurement": "grams"},
    )

    cookies = authed_client.post(
        "/api/recipes",
        headers=headers,
        json={
            "name": "Cookies",
            "servings": 12,
            "ingredients": [
                {"ingredient_id": flour["id"], "quantity": 2, "measurement": "cup"},
                {"ingredient_id": sugar["id"], "quantity": 1, "measurement": "cup"},
            ],
            "instructions": ["Bake cookies."],
        },
    ).get_json()["recipe"]

    # Create plan with 2x batch multiplier -> needs 4 cups flour (2 in pantry -> 2 to buy) and 2 cups sugar (2 to buy)
    plan_resp = authed_client.post(
        "/api/baking-plans",
        headers=headers,
        json={
            "name": "Double Cookie Day",
            "recipes": [{"recipe_id": cookies["id"], "multiplier": 2.0}],
        },
    )
    assert plan_resp.status_code == 201
    plan = plan_resp.get_json()["plan"]
    pid = plan["id"]

    assert plan["recipes"][0]["multiplier"] == pytest.approx(2.0)
    assert plan["recipes"][0]["scaled_servings"] == pytest.approx(24.0)

    by_name = {i["ingredient_name"]: i for i in plan["shopping_list"]}
    assert by_name["Flour"]["total_quantity"] == pytest.approx(4.0)
    assert by_name["Flour"]["pantry_quantity"] == pytest.approx(2.0)  # converted from 240g!
    assert by_name["Flour"]["to_buy"] == pytest.approx(2.0)
    assert by_name["Sugar"]["total_quantity"] == pytest.approx(2.0)
    assert by_name["Sugar"]["to_buy"] == pytest.approx(2.0)

    # Print page reflects 2x batch badge and scaled ingredient amounts
    print_html = authed_client.get(f"/baking-plan/{pid}/print?mode=all").data
    assert b"2&times; Batch" in print_html
    assert b"4 cup Flour" in print_html

    # Check both items on the interactive checklist (persisted!)
    for key in (by_name["Flour"]["item_key"], by_name["Sugar"]["item_key"]):
        chk = authed_client.patch(
            f"/api/baking-plans/{pid}/items/check",
            headers=headers,
            json={"item_key": key, "checked": True},
        )
        assert chk.status_code == 200
        assert chk.get_json()["checked"] is True

    # Reload plan and verify checked state persisted
    reloaded = authed_client.get(f"/api/baking-plans/{pid}").get_json()["plan"]
    assert all(item["checked"] is True for item in reloaded["shopping_list"])

    # One-click Restock Pantry adds 2 cups flour (= 240g -> 480g total!) and 2 cups sugar (new pantry item!)
    restock = authed_client.post(
        f"/api/baking-plans/{pid}/restock",
        headers=headers,
        json={},
    )
    assert restock.status_code == 200
    restock_body = restock.get_json()
    assert len(restock_body["restocked"]) == 2

    pantry_items = {i["ingredient_name"]: i for i in authed_client.get("/api/pantry").get_json()["items"]}
    assert pantry_items["Flour"]["quantity"] == pytest.approx(480.0)
    assert pantry_items["Flour"]["measurement"] == "grams"
    assert pantry_items["Sugar"]["quantity"] == pytest.approx(2.0)
    assert pantry_items["Sugar"]["measurement"] == "cup"

    # Calling restock again does NOT double-add already restocked items
    second_restock = authed_client.post(f"/api/baking-plans/{pid}/restock", headers=headers, json={})
    assert len(second_restock.get_json()["restocked"]) == 0

    # Mark entire plan as baked -> deducts 4 cups flour (480g -> 0g) and 2 cups sugar (2 -> 0)
    bake_plan = authed_client.post(f"/api/baking-plans/{pid}/bake", headers=headers, json={})
    assert bake_plan.status_code == 200
    bake_res = bake_plan.get_json()["result"]
    assert len(bake_res["deducted"]) == 2

    pantry_after = {i["ingredient_name"]: i for i in authed_client.get("/api/pantry").get_json()["items"]}
    assert pantry_after["Flour"]["quantity"] == pytest.approx(0.0)
    assert pantry_after["Sugar"]["quantity"] == pytest.approx(0.0)
