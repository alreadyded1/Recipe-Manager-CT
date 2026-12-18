"""Tests for WordPress JSON export/import engine, web upload API, CLI, and exporter zip."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

from migration import build_exporter_zip, import_wp
from recipe_manager import db, importer
from tests.conftest import extract_csrf


def _sample_wp_export() -> dict:
    return {
        "format_version": 1,
        "exported_at": "2026-12-17T22:00:00Z",
        "source_site": "https://baking.example.com",
        "wp_user_filter": "all",
        "ingredients": [
            {
                "id": "10",
                "ingredient_name": "All-Purpose Flour",
                "serving_size": "1.00",
                "serving_measurement": "cup",
                "calories": "455.00",
                "protein": "12.90",
                "carbs": "95.40",
                "sugar": "0.30",
                "cost_per_unit": "0.40",
                "created_at": "2026-01-15 10:00:00",
            },
            {
                "id": "11",
                "ingredient_name": "Unsalted Butter",
                "serving_size": "1.00",
                "serving_measurement": "tablespoon",  # alias -> tbsp
                "calories": "102.00",
                "protein": "0.10",
                "carbs": "0.00",
                "sugar": "0.00",
                "cost_per_unit": "0.25",
                "created_at": "2026-01-15 10:05:00",
            },
            {
                "id": "12",
                "ingredient_name": "Brown Sugar",
                "serving_size": "0",  # invalid -> should default to 1 with warning
                "serving_measurement": "cups",  # alias -> cup
                "calories": "829.00",
                "protein": "0.00",
                "carbs": "213.00",
                "sugar": "212.00",
                "cost_per_unit": "0.60",
            },
        ],
        "recipes": [
            {
                "wp_post_id": 101,
                "name": "Grandma&#8217;s Shortbread &amp; Cookies",
                "meta": {
                    "servings": "8",
                    "notes": "Chill &amp; slice thinly.",
                    "total_calories": "1726.00",
                    "total_protein": "26.60",
                    "total_carbs": "190.80",
                    "total_sugar": "0.60",
                    "total_cost": "2.80",
                },
                "ingredients": [
                    {
                        "ingredient_name": "All-Purpose Flour",
                        "quantity": "2.00",
                        "measurement": "cup",
                        "calories": "910.00",
                        "protein": "25.80",
                        "carbs": "190.80",
                        "sugar": "0.60",
                    },
                    {
                        "ingredient_name": "Unsalted Butter",
                        "quantity": "0.50",
                        "measurement": "cup",
                        "calories": "816.00",
                        "protein": "0.80",
                        "carbs": "0.00",
                        "sugar": "0.00",
                    },
                ],
                "instructions": [
                    {"step_number": "2", "instruction": "Bake at 350F for 18 minutes."},
                    {"step_number": "1", "instruction": "Cream butter &amp; flour together."},
                ],
            }
        ],
        "pantry_items": [
            {
                "id": "5",
                "ingredient_id": "10",
                "ingredient_name": "All-Purpose Flour",
                "quantity": "5.00",
                "measurement": "lbs",
                "cost": "6.50",
                "store": "Costco",
                "brand": "King Arthur",
                "product": "Unbleached AP Flour",
                "lot_number": "KA-2026",
            },
            {
                "id": "6",
                "ingredient_id": "999",
                "ingredient_name": "Orphaned Spice",
                "quantity": "1.00",
                "measurement": "tbsp",
            },
        ],
        "pantry_history": [
            {
                "id": "1",
                "ingredient_id": "10",
                "ingredient_name": "All-Purpose Flour",
                "action": "add",
                "quantity": "5.00",
                "measurement": "lbs",
                "brand": "King Arthur",
                "product": "Unbleached AP Flour",
                "store": "Costco",
                "lot_number": "KA-2026",
                "cost": "6.50",
                "created_at": "2026-06-19 14:30:00",
            }
        ],
    }


def test_import_dry_run_and_commit_idempotency(tmp_path: Path):
    db_path = tmp_path / "import.db"
    db.init_db(db_path)
    conn = db.connect(db_path)
    payload = _sample_wp_export()

    try:
        # 1. Dry run previews exact counts and warnings without writing anything
        preview = importer.import_wp_export(conn, payload, dry_run=True)
        assert preview["dry_run"] is True
        assert preview["ingredients_imported"] == 3
        assert preview["recipes_imported"] == 1
        assert preview["pantry_imported"] == 1
        assert preview["pantry_skipped"] == 1  # Orphaned Spice
        assert preview["history_imported"] == 1
        assert len(preview["warnings"]) >= 2  # serving_size=0 + Orphaned Spice

        # Database must still be completely empty after dry run
        assert conn.execute("SELECT COUNT(*) FROM ingredients").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM pantry_items").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM pantry_history").fetchone()[0] == 0

        # 2. Real import persists everything and normalizes/links properly
        result = importer.import_wp_export(conn, payload, dry_run=False)
        assert result["dry_run"] is False
        assert result["ingredients_imported"] == 3
        assert result["recipes_imported"] == 1
        assert result["pantry_imported"] == 1
        assert result["history_imported"] == 1

        butter = conn.execute(
            "SELECT * FROM ingredients WHERE name = 'Unsalted Butter'"
        ).fetchone()
        assert butter["serving_measurement"] == "tbsp"

        recipe = conn.execute("SELECT * FROM recipes").fetchone()
        assert recipe["name"] == "Grandma’s Shortbread & Cookies"
        assert recipe["notes"] == "Chill & slice thinly."
        assert recipe["total_cost"] == pytest.approx(2.80)

        # Recipe ingredients must be linked to real SQLite ingredient_ids with computed per-row cost
        r_ings = conn.execute(
            "SELECT * FROM recipe_ingredients WHERE recipe_id = ? ORDER BY sort_order",
            (recipe["id"],),
        ).fetchall()
        assert len(r_ings) == 2
        assert r_ings[0]["ingredient_id"] is not None
        assert r_ings[0]["cost"] == pytest.approx(0.80)
        assert r_ings[1]["ingredient_id"] == butter["id"]
        assert r_ings[1]["cost"] == pytest.approx(2.00)

        # Instructions must be sorted by step_number (1 then 2) and entity-decoded
        steps = conn.execute(
            "SELECT step_number, instruction FROM recipe_instructions WHERE recipe_id = ? ORDER BY step_number",
            (recipe["id"],),
        ).fetchall()
        assert [s["instruction"] for s in steps] == [
            "Cream butter & flour together.",
            "Bake at 350F for 18 minutes.",
        ]

        # Pantry history preserves original created_at timestamp
        hist = conn.execute("SELECT * FROM pantry_history").fetchone()
        assert hist["created_at"] == "2026-06-19 14:30:00"
        assert hist["ingredient_id"] is not None

        # 3. Re-importing with skip_existing=True skips all duplicates cleanly
        second = importer.import_wp_export(conn, payload, dry_run=False, skip_existing=True)
        assert second["ingredients_imported"] == 0
        assert second["ingredients_skipped"] == 3
        assert second["recipes_imported"] == 0
        assert second["recipes_skipped"] == 1
        assert second["pantry_imported"] == 0
        assert second["pantry_skipped"] == 2
        assert second["history_imported"] == 0
        assert second["history_skipped"] == 1
    finally:
        conn.close()


def test_web_api_multipart_upload_dry_run_and_import(authed_client):
    settings_page = authed_client.get("/settings")
    assert settings_page.status_code == 200
    assert b"wp-import-form" in settings_page.data
    token = extract_csrf(settings_page.data)
    headers = {"X-CSRF-Token": token}

    raw_json = json.dumps(_sample_wp_export()).encode("utf-8")

    # Dry run via multipart upload
    dry = authed_client.post(
        "/api/import/wordpress",
        headers=headers,
        data={
            "dry_run": "1",
            "file": (io.BytesIO(raw_json), "recipe-book-export.json"),
        },
        content_type="multipart/form-data",
    )
    assert dry.status_code == 200
    dry_body = dry.get_json()
    assert dry_body["ok"] is True
    assert dry_body["summary"]["dry_run"] is True
    assert dry_body["stats"]["recipes"] == 0

    # Real import via multipart upload
    real = authed_client.post(
        "/api/import/wordpress",
        headers=headers,
        data={
            "dry_run": "0",
            "file": (io.BytesIO(raw_json), "recipe-book-export.json"),
        },
        content_type="multipart/form-data",
    )
    assert real.status_code == 200
    real_body = real.get_json()
    assert real_body["ok"] is True
    assert real_body["stats"]["ingredients"] == 3
    assert real_body["stats"]["recipes"] == 1
    assert real_body["stats"]["pantry_items"] == 1

    # Invalid JSON rejected cleanly
    bad = authed_client.post(
        "/api/import/wordpress",
        headers=headers,
        data={"file": (io.BytesIO(b"not-json"), "bad.json")},
        content_type="multipart/form-data",
    )
    assert bad.status_code == 400


def test_cli_importer_and_wp_exporter_zip(tmp_path: Path):
    export_file = tmp_path / "export.json"
    export_file.write_text(json.dumps(_sample_wp_export()), encoding="utf-8")
    db_file = tmp_path / "cli.db"

    assert import_wp.main([str(export_file), "--db", str(db_file), "--dry-run"]) == 0
    assert import_wp.main([str(export_file), "--db", str(db_file)]) == 0

    conn = db.connect(db_file)
    try:
        assert conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM ingredients").fetchone()[0] == 3
    finally:
        conn.close()

    # Verify packaged WordPress Admin plugin zip has the right layout and plugin header
    zip_path = build_exporter_zip.build_zip(tmp_path / "recipe-book-exporter.zip")
    assert zip_path.exists()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = zf.namelist()
        assert "recipe-book-exporter/recipe-book-exporter.php" in names
        php_src = zf.read("recipe-book-exporter/recipe-book-exporter.php").decode("utf-8")
        assert "Plugin Name: Recipe Book Manager" in php_src
        assert "manage_options" in php_src
        assert "check_admin_referer" in php_src
