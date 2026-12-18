"""Tests for Baking Plans, mixed-unit shopping lists, pantry subtraction, print views, and expiry."""

from __future__ import annotations

import pytest

from recipe_manager import baking_plans, db
from tests.conftest import extract_csrf


def _csrf(authed_client) -> str:
    return extract_csrf(authed_client.get("/baking-plan").data)


def _seed_bake_scenario(authed_client, headers):
    def add_ing(name, unit="cup", cal=100):
        return authed_client.post(
            "/api/ingredients",
            headers=headers,
            json={"name": name, "serving_size": 1, "serving_measurement": unit, "calories": cal},
        ).get_json()["ingredient"]

    flour = add_ing("Flour", "cup", 455)
    sugar = add_ing("Sugar", "cup", 773)
    butter = add_ing("Butter", "grams", 7)
    eggs = add_ing("Eggs", "whole", 72)

    # Pantry:
    # - Sugar: 2 cups (covers 1.5 cups needed)
    # - Flour: 16 tbsp (= 1 cup; partially covers 1.5 cups needed -> 0.5 cup to buy)
    # - Butter: 1 lb (= 453.592g; Recipe 1 uses 250g + Recipe 2 uses 0.5 lb -> 1.05 lbs needed -> 0.05 lbs to buy)
    # - Eggs: stored in incompatible unit? No, let's test incompatible unit with a 5th ingredient.
    cocoa = add_ing("Cocoa Powder", "cup", 196)

    for payload in (
        {"ingredient_id": sugar["id"], "quantity": 2, "measurement": "cup"},
        {"ingredient_id": flour["id"], "quantity": 16, "measurement": "tbsp"},
        {"ingredient_id": butter["id"], "quantity": 1, "measurement": "lbs"},
        {"ingredient_id": cocoa["id"], "quantity": 500, "measurement": "grams"},
    ):
        resp = authed_client.post("/api/pantry", headers=headers, json=payload)
        assert resp.status_code in (200, 201)

    r1 = authed_client.post(
        "/api/recipes",
        headers=headers,
        json={
            "name": "Chocolate Cake",
            "servings": 8,
            "ingredients": [
                {"ingredient_id": flour["id"], "quantity": 1, "measurement": "cup"},
                {"ingredient_id": sugar["id"], "quantity": 1, "measurement": "cup"},
                {"ingredient_id": butter["id"], "quantity": 250, "measurement": "grams"},
                {"ingredient_id": eggs["id"], "quantity": 2, "measurement": "whole"},
                {"ingredient_id": cocoa["id"], "quantity": 0.5, "measurement": "cup"},
            ],
            "instructions": ["Whisk dry ingredients.", "Bake at 350F."],
        },
    ).get_json()["recipe"]

    r2 = authed_client.post(
        "/api/recipes",
        headers=headers,
        json={
            "name": "Sugar Cookies",
            "servings": 12,
            "ingredients": [
                {"ingredient_id": flour["id"], "quantity": 8, "measurement": "tbsp"},
                {"ingredient_id": sugar["id"], "quantity": 8, "measurement": "tbsp"},
                {"ingredient_id": butter["id"], "quantity": 0.5, "measurement": "lbs"},
                {"ingredient_id": eggs["id"], "quantity": 1, "measurement": "whole"},
            ],
            "instructions": ["Roll dough.", "Bake 10 minutes."],
        },
    ).get_json()["recipe"]

    return r1, r2


def test_baking_plan_page_renders(authed_client):
    resp = authed_client.get("/baking-plan")
    assert resp.status_code == 200
    assert b"Baking Plan" in resp.data


def test_baking_plan_shopping_list_mixed_units_pantry_and_print(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    r1, r2 = _seed_bake_scenario(authed_client, headers)

    resp = authed_client.post(
        "/api/baking-plans",
        headers=headers,
        json={"name": "Holiday Bake", "recipe_ids": [r1["id"], r2["id"]]},
    )
    assert resp.status_code == 201
    plan = resp.get_json()["plan"]
    pid = plan["id"]

    assert plan["name"] == "Holiday Bake"
    assert [r["name"] for r in plan["recipes"]] == ["Chocolate Cake", "Sugar Cookies"]

    by_name = {row["ingredient_name"]: row for row in plan["shopping_list"]}

    # Flour: 1 cup + 8 tbsp = 1.5 cup needed; 16 tbsp = 1.0 cup in pantry -> 0.5 cup to buy
    assert by_name["Flour"]["measurement"] == "cup"
    assert by_name["Flour"]["total_quantity"] == pytest.approx(1.5)
    assert by_name["Flour"]["pantry_quantity"] == pytest.approx(1.0)
    assert by_name["Flour"]["to_buy"] == pytest.approx(0.5)

    # Sugar: 1 cup + 8 tbsp = 1.5 cup needed; 2.0 cup in pantry -> 0 to buy
    assert by_name["Sugar"]["measurement"] == "cup"
    assert by_name["Sugar"]["total_quantity"] == pytest.approx(1.5)
    assert by_name["Sugar"]["pantry_quantity"] == pytest.approx(2.0)
    assert by_name["Sugar"]["to_buy"] == pytest.approx(0.0)

    # Butter: 250g + 0.5 lb = 476.796g = 1.05 lbs needed; 1.0 lb in pantry -> 0.05 lbs to buy
    assert by_name["Butter"]["measurement"] == "lbs"
    assert by_name["Butter"]["total_quantity"] == pytest.approx(1.05)
    assert by_name["Butter"]["pantry_quantity"] == pytest.approx(1.0)
    assert by_name["Butter"]["to_buy"] == pytest.approx(0.05)

    # Eggs: 2 + 1 = 3 whole; none in pantry -> 3 to buy
    assert by_name["Eggs"]["measurement"] == "whole"
    assert by_name["Eggs"]["total_quantity"] == pytest.approx(3.0)
    assert by_name["Eggs"]["to_buy"] == pytest.approx(3.0)

    # Cocoa Powder: needed in volume (8 tbsp), pantry in weight (500g) -> mismatch flagged cleanly
    assert by_name["Cocoa Powder"]["unit_mismatch"] is True
    assert "500 grams in pantry" in by_name["Cocoa Powder"]["pantry_note"]
    assert by_name["Cocoa Powder"]["to_buy"] == pytest.approx(by_name["Cocoa Powder"]["total_quantity"])

    # All 3 print modes render cleanly
    for mode in ("shopping", "recipes", "all"):
        pr = authed_client.get(f"/baking-plan/{pid}/print?mode={mode}")
        assert pr.status_code == 200, f"Print mode {mode} failed"
        assert b"Holiday Bake" in pr.data

    shopping_only = authed_client.get(f"/baking-plan/{pid}/print?mode=shopping").data
    assert b"Flour" in shopping_only
    assert b"Have enough" in shopping_only

    recipes_only = authed_client.get(f"/baking-plan/{pid}/print?mode=recipes").data
    assert b"Chocolate Cake" in recipes_only
    assert b"Sugar Cookies" in recipes_only

    # Deleting plan does NOT delete recipes
    assert authed_client.delete(f"/api/baking-plans/{pid}", headers=headers).status_code == 200
    assert authed_client.get(f"/api/baking-plans/{pid}").status_code == 404
    assert authed_client.get(f"/api/recipes/{r1['id']}").status_code == 200
    assert authed_client.get(f"/api/recipes/{r2['id']}").status_code == 200


def test_expired_baking_plans_cleanup(app, authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    r1, _ = _seed_bake_scenario(authed_client, headers)

    created = authed_client.post(
        "/api/baking-plans",
        headers=headers,
        json={"name": "Old Plan", "recipe_ids": [r1["id"]]},
    ).get_json()["plan"]
    pid = created["id"]

    # Force expires_at into the past
    with app.app_context():
        conn = db.get_db()
        conn.execute(
            "UPDATE baking_plans SET expires_at = '2020-01-01 00:00:00' WHERE id = ?",
            (pid,),
        )
        conn.commit()
        removed = baking_plans.cleanup_expired_plans(conn)
        assert removed == 1

    assert authed_client.get(f"/api/baking-plans/{pid}").status_code == 404
    # Underlying recipe remains intact
    assert authed_client.get(f"/api/recipes/{r1['id']}").status_code == 200
