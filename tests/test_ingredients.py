"""Tests for the Ingredient Database page and REST API."""

from __future__ import annotations

import pytest

from recipe_manager import db
from tests.conftest import extract_csrf


def _csrf(authed_client) -> str:
    return extract_csrf(authed_client.get("/ingredients").data)


def test_ingredients_page_renders(authed_client):
    resp = authed_client.get("/ingredients")
    assert resp.status_code == 200
    assert b"Ingredient Database" in resp.data
    assert b"ingredient-form" in resp.data


def test_ingredient_crud_lifecycle(authed_client):
    token = _csrf(authed_client)
    headers = {"X-CSRF-Token": token}

    # Create
    create_resp = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={
            "name": "All-Purpose Flour",
            "serving_size": 1,
            "serving_measurement": "cup",
            "calories": 455,
            "protein": 12.9,
            "carbs": 95.4,
            "sugar": 0.3,
            "cost_per_unit": 0.45,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.get_json()["ingredient"]
    ing_id = created["id"]
    assert created["name"] == "All-Purpose Flour"
    assert created["cost_per_unit"] == pytest.approx(0.45)

    # Duplicate name (case-insensitive) rejected with 409
    dup = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={
            "name": "all-purpose flour",
            "serving_size": 1,
            "serving_measurement": "cup",
            "calories": 400,
        },
    )
    assert dup.status_code == 409
    assert dup.get_json()["ok"] is False

    # List & search
    list_resp = authed_client.get("/api/ingredients")
    assert list_resp.status_code == 200
    assert len(list_resp.get_json()["ingredients"]) == 1

    search_hit = authed_client.get("/api/ingredients?q=flour")
    assert len(search_hit.get_json()["ingredients"]) == 1
    search_miss = authed_client.get("/api/ingredients?q=sugar")
    assert len(search_miss.get_json()["ingredients"]) == 0

    # Get single
    get_resp = authed_client.get(f"/api/ingredients/{ing_id}")
    assert get_resp.status_code == 200
    assert get_resp.get_json()["ingredient"]["calories"] == pytest.approx(455.0)

    # Update
    upd_resp = authed_client.put(
        f"/api/ingredients/{ing_id}",
        headers=headers,
        json={
            "name": "King Arthur AP Flour",
            "serving_size": 120,
            "serving_measurement": "grams",
            "calories": 440,
            "protein": 14,
            "carbs": 92,
            "sugar": 0,
            "cost_per_unit": 0.55,
        },
    )
    assert upd_resp.status_code == 200
    updated = upd_resp.get_json()["ingredient"]
    assert updated["name"] == "King Arthur AP Flour"
    assert updated["serving_measurement"] == "grams"
    assert updated["cost_per_unit"] == pytest.approx(0.55)

    # Delete
    del_resp = authed_client.delete(f"/api/ingredients/{ing_id}", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.get_json()["deleted_id"] == ing_id

    # Gone
    assert authed_client.get(f"/api/ingredients/{ing_id}").status_code == 404
    assert authed_client.delete(f"/api/ingredients/{ing_id}", headers=headers).status_code == 404


def test_ingredient_validation_errors(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}

    bad_payloads = [
        {"name": "", "serving_size": 1, "serving_measurement": "cup", "calories": 100},
        {"name": "Salt", "serving_size": 0, "serving_measurement": "tsp", "calories": 0},
        {"name": "Salt", "serving_size": -1, "serving_measurement": "tsp", "calories": 0},
        {"name": "Salt", "serving_size": 1, "serving_measurement": "gallons", "calories": 0},
        {"name": "Salt", "serving_size": 1, "serving_measurement": "tsp", "calories": -5},
        {"name": "Salt", "serving_size": 1, "serving_measurement": "tsp", "calories": 0, "cost_per_unit": -1},
        {"name": "Salt", "serving_size": "abc", "serving_measurement": "tsp", "calories": 0},
    ]
    for payload in bad_payloads:
        resp = authed_client.post("/api/ingredients", headers=headers, json=payload)
        assert resp.status_code == 400, f"Expected 400 for {payload}, got {resp.status_code}"
        assert resp.get_json()["ok"] is False


def test_rename_ingredient_syncs_pantry_name(app, authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    created = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={
            "name": "White Sugar",
            "serving_size": 1,
            "serving_measurement": "cup",
            "calories": 773,
        },
    ).get_json()["ingredient"]
    ing_id = created["id"]

    with app.app_context():
        conn = db.get_db()
        conn.execute(
            """
            INSERT INTO pantry_items (ingredient_id, ingredient_name, quantity, measurement)
            VALUES (?, 'White Sugar', 2, 'lbs')
            """,
            (ing_id,),
        )
        conn.commit()

    upd = authed_client.put(
        f"/api/ingredients/{ing_id}",
        headers=headers,
        json={
            "name": "Granulated Sugar",
            "serving_size": 1,
            "serving_measurement": "cup",
            "calories": 773,
        },
    )
    assert upd.status_code == 200

    with app.app_context():
        row = db.get_db().execute(
            "SELECT ingredient_name FROM pantry_items WHERE ingredient_id = ?",
            (ing_id,),
        ).fetchone()
        assert row["ingredient_name"] == "Granulated Sugar"


def test_calculate_nutrition_endpoint(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    created = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={
            "name": "Unsalted Butter",
            "serving_size": 1,
            "serving_measurement": "tbsp",
            "calories": 102,
            "protein": 0.1,
            "carbs": 0,
            "sugar": 0,
            "cost_per_unit": 0.25,
        },
    ).get_json()["ingredient"]

    # 0.5 cup == 8 tbsp -> 8x values
    calc = authed_client.post(
        "/api/calculate-nutrition",
        headers=headers,
        json={
            "ingredient_id": created["id"],
            "quantity": 0.5,
            "measurement": "cup",
        },
    )
    assert calc.status_code == 200
    body = calc.get_json()
    assert body["ok"] is True
    assert body["units_compatible"] is True
    assert body["nutrition"]["calories"] == pytest.approx(816.0)
    assert body["nutrition"]["cost"] == pytest.approx(2.0)

    # Incompatible units still calculates without error and flags units_compatible=False
    incompat = authed_client.post(
        "/api/calculate-nutrition",
        headers=headers,
        json={
            "ingredient_id": created["id"],
            "quantity": 2,
            "measurement": "grams",
        },
    )
    assert incompat.status_code == 200
    assert incompat.get_json()["units_compatible"] is False
