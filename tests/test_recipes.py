"""Tests for Recipe Manager pages, print scaling, and REST API."""

from __future__ import annotations

import pytest

from tests.conftest import extract_csrf


def _csrf(authed_client) -> str:
    return extract_csrf(authed_client.get("/recipes").data)


def _create_sample_ingredients(authed_client, headers):
    flour = authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={
            "name": "All-Purpose Flour",
            "serving_size": 1,
            "serving_measurement": "cup",
            "calories": 455,
            "protein": 13,
            "carbs": 95,
            "sugar": 0.3,
            "cost_per_unit": 0.40,
        },
    ).get_json()["ingredient"]

    butter = authed_client.post(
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

    return flour, butter


def test_recipe_pages_render(authed_client):
    assert authed_client.get("/recipes").status_code == 200
    assert authed_client.get("/recipes/new").status_code == 200
    assert authed_client.get("/recipes/999/edit").status_code == 404
    assert authed_client.get("/recipes/999/print").status_code == 404


def test_recipe_crud_and_nutrition_cost_calculation(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    flour, butter = _create_sample_ingredients(authed_client, headers)

    # 2 cups flour (910 cal, $0.80) + 0.5 cup butter = 8 tbsp (816 cal, $2.00)
    # Total = 1726 cal, $2.80 across 4 servings -> 431.5 cal/serving, $0.70/serving
    create = authed_client.post(
        "/api/recipes",
        headers=headers,
        json={
            "name": "Shortbread Biscuits",
            "servings": 4,
            "notes": "Chill dough 20 minutes before baking.",
            "ingredients": [
                {"ingredient_id": flour["id"], "quantity": 2, "measurement": "cup"},
                {"ingredient_id": butter["id"], "quantity": 0.5, "measurement": "cup"},
            ],
            "instructions": [
                "Cream the butter.",
                "Fold in the flour.",
                "Bake at 350F for 18 minutes.",
            ],
        },
    )
    assert create.status_code == 201
    recipe = create.get_json()["recipe"]
    rid = recipe["id"]

    assert recipe["name"] == "Shortbread Biscuits"
    assert recipe["servings"] == 4
    assert recipe["total_calories"] == pytest.approx(1726.0)
    assert recipe["calories_per_serving"] == pytest.approx(431.5)
    assert recipe["total_cost"] == pytest.approx(2.80)
    assert recipe["cost_per_serving"] == pytest.approx(0.70)
    assert len(recipe["ingredients"]) == 2
    assert [s["step_number"] for s in recipe["instructions"]] == [1, 2, 3]

    # List & search
    assert len(authed_client.get("/api/recipes").get_json()["recipes"]) == 1
    assert len(authed_client.get("/api/recipes?q=shortbread").get_json()["recipes"]) == 1
    assert len(authed_client.get("/api/recipes?q=brownie").get_json()["recipes"]) == 0

    # Edit page renders pre-populated
    edit_page = authed_client.get(f"/recipes/{rid}/edit")
    assert edit_page.status_code == 200
    assert b"Shortbread Biscuits" in edit_page.data

    # Print page renders original & scaled versions
    print_page = authed_client.get(f"/recipes/{rid}/print")
    assert print_page.status_code == 200
    assert b"Shortbread Biscuits" in print_page.data
    assert b"2.00 cup" in print_page.data
    assert b"$2.80" in print_page.data

    scaled_print = authed_client.get(f"/recipes/{rid}/print?servings=8")
    assert scaled_print.status_code == 200
    assert b"Scaled to 8 servings" in scaled_print.data
    assert b"4.00 cup" in scaled_print.data
    assert b"$5.60" in scaled_print.data

    # Update: reorder instructions and change servings to 8
    upd = authed_client.put(
        f"/api/recipes/{rid}",
        headers=headers,
        json={
            "name": "Butter Shortbread",
            "servings": 8,
            "notes": "",
            "ingredients": [
                {"ingredient_id": flour["id"], "quantity": 2, "measurement": "cup"},
            ],
            "instructions": [
                "Preheat oven to 350F.",
                "Mix dough and bake.",
            ],
        },
    )
    assert upd.status_code == 200
    updated = upd.get_json()["recipe"]
    assert updated["name"] == "Butter Shortbread"
    assert updated["total_calories"] == pytest.approx(910.0)
    assert updated["calories_per_serving"] == pytest.approx(113.75)
    assert [s["instruction"] for s in updated["instructions"]] == [
        "Preheat oven to 350F.",
        "Mix dough and bake.",
    ]

    # Delete
    deleted = authed_client.delete(f"/api/recipes/{rid}", headers=headers)
    assert deleted.status_code == 200
    assert authed_client.get(f"/api/recipes/{rid}").status_code == 404


def test_edit_recipe_preserves_orphaned_ingredient_snapshot(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    flour, _ = _create_sample_ingredients(authed_client, headers)

    recipe = authed_client.post(
        "/api/recipes",
        headers=headers,
        json={
            "name": "Simple Dough",
            "servings": 2,
            "ingredients": [
                {"ingredient_id": flour["id"], "quantity": 1, "measurement": "cup"},
            ],
            "instructions": ["Mix."],
        },
    ).get_json()["recipe"]
    rid = recipe["id"]

    # Delete the ingredient from the Ingredient Database
    assert authed_client.delete(f"/api/ingredients/{flour['id']}", headers=headers).status_code == 200

    # Recipe still loads cleanly with ingredient_id=None and snapshot name intact
    fetched = authed_client.get(f"/api/recipes/{rid}").get_json()["recipe"]
    assert fetched["ingredients"][0]["ingredient_id"] is None
    assert fetched["ingredients"][0]["ingredient_name"] == "All-Purpose Flour"

    # Updating instructions while keeping the unlinked ingredient succeeds and preserves nutrition
    upd = authed_client.put(
        f"/api/recipes/{rid}",
        headers=headers,
        json={
            "name": "Simple Dough",
            "servings": 2,
            "ingredients": fetched["ingredients"],
            "instructions": ["Mix.", "Knead for 5 minutes."],
        },
    )
    assert upd.status_code == 200
    updated = upd.get_json()["recipe"]
    assert updated["total_calories"] == pytest.approx(455.0)
    assert len(updated["instructions"]) == 2


def test_recipe_validation_errors(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    flour, _ = _create_sample_ingredients(authed_client, headers)

    bad_payloads = [
        {"name": "", "servings": 2, "ingredients": [{"ingredient_id": flour["id"], "quantity": 1, "measurement": "cup"}], "instructions": ["Mix"]},
        {"name": "Cake", "servings": 0, "ingredients": [{"ingredient_id": flour["id"], "quantity": 1, "measurement": "cup"}], "instructions": ["Mix"]},
        {"name": "Cake", "servings": 2, "ingredients": [], "instructions": ["Mix"]},
        {"name": "Cake", "servings": 2, "ingredients": [{"ingredient_id": 99999, "quantity": 1, "measurement": "cup"}], "instructions": ["Mix"]},
        {"name": "Cake", "servings": 2, "ingredients": [{"ingredient_id": flour["id"], "quantity": -1, "measurement": "cup"}], "instructions": ["Mix"]},
        {"name": "Cake", "servings": 2, "ingredients": [{"ingredient_id": flour["id"], "quantity": 1, "measurement": "gallons"}], "instructions": ["Mix"]},
        {"name": "Cake", "servings": 2, "ingredients": [{"ingredient_id": flour["id"], "quantity": 1, "measurement": "cup"}], "instructions": ["   "]},
    ]
    for payload in bad_payloads:
        resp = authed_client.post("/api/recipes", headers=headers, json=payload)
        assert resp.status_code == 400, f"Expected 400 for {payload}, got {resp.status_code}"
        assert resp.get_json()["ok"] is False
