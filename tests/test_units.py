"""Tests for measurement conversions, nutrition math, and shopping-list aggregation."""

from __future__ import annotations

import pytest

from recipe_manager import units


def test_convert_measurement_volume():
    assert units.convert_measurement(1, "cup", "tbsp") == pytest.approx(16.0)
    assert units.convert_measurement(1, "cup", "tsp") == pytest.approx(48.0)
    assert units.convert_measurement(1, "cup", "fl oz") == pytest.approx(8.0)
    assert units.convert_measurement(3, "tsp", "tbsp") == pytest.approx(1.0)
    assert units.convert_measurement(8, "tbsp", "cup") == pytest.approx(0.5)
    assert units.convert_measurement(4, "fl oz", "cup") == pytest.approx(0.5)


def test_convert_measurement_weight():
    assert units.convert_measurement(1, "lbs", "grams") == pytest.approx(453.592)
    assert units.convert_measurement(453.592, "grams", "lbs") == pytest.approx(1.0)
    assert units.convert_measurement(226.796, "grams", "lbs") == pytest.approx(0.5)


def test_convert_measurement_identity_whole_and_incompatible():
    assert units.convert_measurement(2.5, "cup", "cup") == pytest.approx(2.5)
    assert units.convert_measurement(3, "whole", "cup") == pytest.approx(3.0)
    assert units.convert_measurement(3, "cup", "whole") == pytest.approx(3.0)
    # Cross-family falls back unchanged (same behavior as WP plugin)
    assert units.convert_measurement(2, "cup", "grams") == pytest.approx(2.0)

    assert units.units_compatible("cup", "tbsp") is True
    assert units.units_compatible("grams", "lbs") is True
    assert units.units_compatible("whole", "whole") is True
    assert units.units_compatible("cup", "grams") is False
    assert units.units_compatible("whole", "cup") is False


def test_display_unit_formatting():
    assert units.tbsp_to_display(32) == (2.0, "cup")
    assert units.tbsp_to_display(16) == (1.0, "cup")
    assert units.tbsp_to_display(4) == (4.0, "tbsp")
    assert units.tbsp_to_display(0.5) == (1.5, "tsp")

    assert units.grams_to_display(907.184) == (2.0, "lbs")
    assert units.grams_to_display(453.592) == (1.0, "lbs")
    assert units.grams_to_display(250) == (250.0, "grams")


def test_calculate_ingredient_nutrition_with_conversion():
    flour = {
        "serving_size": 1.0,
        "serving_measurement": "cup",
        "calories": 455.0,
        "protein": 12.9,
        "carbs": 95.4,
        "sugar": 0.3,
        "cost_per_unit": 0.40,
    }
    # 8 tbsp == 0.5 cup -> half of every value
    result = units.calculate_ingredient_nutrition(flour, 8, "tbsp")
    assert result["calories"] == pytest.approx(227.5)
    assert result["protein"] == pytest.approx(6.45)
    assert result["carbs"] == pytest.approx(47.7)
    assert result["sugar"] == pytest.approx(0.15)
    assert result["cost"] == pytest.approx(0.20)

    # Zero quantity yields zeroes
    zero = units.calculate_ingredient_nutrition(flour, 0, "cup")
    assert all(v == 0.0 for v in zero.values())


def test_aggregate_ingredients_mixed_units():
    rows = [
        {"ingredient_name": "Flour", "quantity": 1.0, "measurement": "cup"},
        {"ingredient_name": "Flour", "quantity": 8.0, "measurement": "tbsp"},
        {"ingredient_name": "Butter", "quantity": 250.0, "measurement": "grams"},
        {"ingredient_name": "Butter", "quantity": 0.5, "measurement": "lbs"},
        {"ingredient_name": "Eggs", "quantity": 2.0, "measurement": "whole"},
        {"ingredient_name": "Eggs", "quantity": 3.0, "measurement": "whole"},
        {"ingredient_name": "Vanilla", "quantity": 2.0, "measurement": "tsp"},
    ]
    agg = units.aggregate_ingredients(rows)
    by_name = {(r["ingredient_name"], r["measurement"]): r["total_quantity"] for r in agg}

    # 1 cup + 8 tbsp = 24 tbsp = 1.5 cup
    assert by_name[("Flour", "cup")] == pytest.approx(1.5)
    # 250g + 226.796g = 476.796g = 1.05 lbs
    assert by_name[("Butter", "lbs")] == pytest.approx(1.05)
    # 2 + 3 = 5 whole
    assert by_name[("Eggs", "whole")] == pytest.approx(5.0)
    # 2 tsp = 2/3 tbsp (< 1 tbsp) -> 2.0 tsp
    assert by_name[("Vanilla", "tsp")] == pytest.approx(2.0)
