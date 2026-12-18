"""Tests for Pantry Manager CRUD, upsert behavior, and Pantry History log."""

from __future__ import annotations

import pytest

from tests.conftest import extract_csrf


def _csrf(authed_client) -> str:
    return extract_csrf(authed_client.get("/pantry").data)


def _create_ingredient(authed_client, headers, name="All-Purpose Flour", unit="cup"):
    return authed_client.post(
        "/api/ingredients",
        headers=headers,
        json={
            "name": name,
            "serving_size": 1,
            "serving_measurement": unit,
            "calories": 455,
            "protein": 13,
            "carbs": 95,
            "sugar": 0.3,
            "cost_per_unit": 0.40,
        },
    ).get_json()["ingredient"]


def test_pantry_page_renders_with_history_section(authed_client):
    resp = authed_client.get("/pantry")
    assert resp.status_code == 200
    assert b"My Pantry" in resp.data
    assert b"pantry-history-container" in resp.data


def test_pantry_upsert_update_delete_and_history(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    flour = _create_ingredient(authed_client, headers, "All-Purpose Flour", "cup")
    sugar = _create_ingredient(authed_client, headers, "Sugar", "cup")

    # Add new pantry item
    add_resp = authed_client.post(
        "/api/pantry",
        headers=headers,
        json={
            "ingredient_id": flour["id"],
            "quantity": 5,
            "measurement": "lbs",
            "brand": "King Arthur",
            "product": "Unbleached AP Flour",
            "store": "Costco",
            "lot_number": "LOT-101",
            "cost": 6.99,
        },
    )
    assert add_resp.status_code == 201
    body = add_resp.get_json()
    assert body["action"] == "added"
    item = body["item"]
    pid = item["id"]
    assert item["brand"] == "King Arthur"
    assert item["calories"] == pytest.approx(455.0)

    # Upsert same ingredient updates existing row rather than duplicating
    upsert_resp = authed_client.post(
        "/api/pantry",
        headers=headers,
        json={
            "ingredient_id": flour["id"],
            "quantity": 3.5,
            "measurement": "lbs",
            "brand": "King Arthur",
            "product": "Unbleached AP Flour",
            "store": "Costco",
            "lot_number": "LOT-101",
            "cost": 6.99,
        },
    )
    assert upsert_resp.status_code == 200
    assert upsert_resp.get_json()["action"] == "updated"
    assert upsert_resp.get_json()["item"]["id"] == pid
    assert len(authed_client.get("/api/pantry").get_json()["items"]) == 1

    # Add second ingredient, then verify PUT conflict check
    sugar_pantry = authed_client.post(
        "/api/pantry",
        headers=headers,
        json={"ingredient_id": sugar["id"], "quantity": 2, "measurement": "cup"},
    ).get_json()["item"]

    conflict = authed_client.put(
        f"/api/pantry/{sugar_pantry['id']}",
        headers=headers,
        json={"ingredient_id": flour["id"], "quantity": 2, "measurement": "cup"},
    )
    assert conflict.status_code == 409

    # PUT update succeeds
    upd = authed_client.put(
        f"/api/pantry/{pid}",
        headers=headers,
        json={
            "ingredient_id": flour["id"],
            "quantity": 2,
            "measurement": "lbs",
            "brand": "Bob's Red Mill",
            "cost": 7.50,
        },
    )
    assert upd.status_code == 200
    assert upd.get_json()["item"]["brand"] == "Bob's Red Mill"

    # Delete logs a delete event
    del_resp = authed_client.delete(f"/api/pantry/{pid}", headers=headers)
    assert del_resp.status_code == 200
    assert authed_client.get(f"/api/pantry/{pid}").status_code == 404

    # History contains add (flour), update (flour), add (sugar), update (flour), delete (flour)
    history = authed_client.get("/api/pantry/history").get_json()["history"]
    assert len(history) == 5
    actions = [h["action"] for h in history]
    assert actions[0] == "delete"
    assert actions.count("add") == 2
    assert actions.count("update") == 2

    # History search filters by ingredient name
    sugar_hist = authed_client.get("/api/pantry/history?q=sugar").get_json()["history"]
    assert len(sugar_hist) == 1
    assert sugar_hist[0]["ingredient_name"] == "Sugar"


def test_pantry_validation_errors(authed_client):
    headers = {"X-CSRF-Token": _csrf(authed_client)}
    flour = _create_ingredient(authed_client, headers)

    bad_payloads = [
        {"ingredient_id": 99999, "quantity": 1, "measurement": "cup"},
        {"ingredient_id": flour["id"], "quantity": -2, "measurement": "cup"},
        {"ingredient_id": flour["id"], "quantity": 2, "measurement": "gallons"},
        {"ingredient_id": flour["id"], "quantity": 2, "measurement": "cup", "cost": -5},
        {"ingredient_id": flour["id"], "quantity": "", "measurement": "cup"},
    ]
    for payload in bad_payloads:
        resp = authed_client.post("/api/pantry", headers=headers, json=payload)
        assert resp.status_code == 400, f"Expected 400 for {payload}, got {resp.status_code}"
