"""Measurement unit conversions, nutrition calculation, and shopping-list aggregation."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

SUPPORTED_MEASUREMENTS: tuple[str, ...] = (
    "cup",
    "tbsp",
    "tsp",
    "fl oz",
    "grams",
    "lbs",
    "whole",
)

MEASUREMENT_LABELS: dict[str, str] = {
    "cup": "Cup",
    "tbsp": "Tbsp",
    "tsp": "Tsp",
    "fl oz": "Fl Oz",
    "grams": "Grams",
    "lbs": "Lbs",
    "whole": "Whole",
}

VOLUME_TO_TBSP: dict[str, float] = {
    "tsp": 1.0 / 3.0,
    "tbsp": 1.0,
    "fl oz": 2.0,
    "cup": 16.0,
}

WEIGHT_TO_GRAMS: dict[str, float] = {
    "grams": 1.0,
    "lbs": 453.592,
}


def unit_family(unit: str) -> str:
    """Return the measurement family ('volume', 'weight', 'whole', or 'other')."""
    if unit in VOLUME_TO_TBSP:
        return "volume"
    if unit in WEIGHT_TO_GRAMS:
        return "weight"
    if unit == "whole":
        return "whole"
    return "other"


def units_compatible(from_unit: str, to_unit: str) -> bool:
    """Return True if two units can be converted directly into one another."""
    if from_unit == to_unit:
        return True
    fam_a = unit_family(from_unit)
    fam_b = unit_family(to_unit)
    return fam_a == fam_b and fam_a in ("volume", "weight")


def convert_measurement(quantity: float, from_unit: str, to_unit: str) -> float:
    """Convert quantity between compatible volume or weight measurements.

    Matches the Recipe Book Manager WordPress plugin behavior:
    - Same unit or involving 'whole' returns quantity unchanged.
    - Volume units convert via tablespoons (tsp, tbsp, fl oz, cup).
    - Weight units convert via grams (grams, lbs).
    - Cross-family conversions (e.g. cup <-> grams) fall back to quantity unchanged.
    """
    if from_unit == to_unit:
        return float(quantity)
    if from_unit == "whole" or to_unit == "whole":
        return float(quantity)

    if from_unit in VOLUME_TO_TBSP and to_unit in VOLUME_TO_TBSP:
        return float(quantity) * VOLUME_TO_TBSP[from_unit] / VOLUME_TO_TBSP[to_unit]

    if from_unit in WEIGHT_TO_GRAMS and to_unit in WEIGHT_TO_GRAMS:
        return float(quantity) * WEIGHT_TO_GRAMS[from_unit] / WEIGHT_TO_GRAMS[to_unit]

    return float(quantity)


def tbsp_to_display(tbsp: float) -> tuple[float, str]:
    """Convert a tablespoon total into the most readable volume unit."""
    if tbsp >= 16.0:
        return (round(tbsp / 16.0, 2), "cup")
    if tbsp >= 1.0:
        return (round(tbsp, 2), "tbsp")
    return (round(tbsp * 3.0, 2), "tsp")


def grams_to_display(grams: float) -> tuple[float, str]:
    """Convert a gram total into the most readable weight unit."""
    if grams >= 453.592:
        return (round(grams / 453.592, 2), "lbs")
    return (round(grams, 2), "grams")


def calculate_ingredient_nutrition(
    ingredient: Mapping[str, Any],
    quantity: float,
    measurement: str,
) -> dict[str, float]:
    """Calculate calories, macros, and cost for a given ingredient quantity and unit."""
    serving_size = float(ingredient["serving_size"])
    if serving_size <= 0 or quantity <= 0:
        return {
            "calories": 0.0,
            "protein": 0.0,
            "carbs": 0.0,
            "sugar": 0.0,
            "cost": 0.0,
        }

    converted_qty = convert_measurement(
        float(quantity),
        measurement,
        str(ingredient["serving_measurement"]),
    )
    servings_used = converted_qty / serving_size

    return {
        "calories": float(ingredient["calories"]) * servings_used,
        "protein": float(ingredient["protein"]) * servings_used,
        "carbs": float(ingredient["carbs"]) * servings_used,
        "sugar": float(ingredient["sugar"]) * servings_used,
        "cost": float(ingredient["cost_per_unit"]) * servings_used,
    }


def aggregate_ingredients(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Consolidate mixed-unit ingredient rows into readable totals per ingredient.

    Each input row must provide 'ingredient_name', 'quantity', and 'measurement'.
    Volume units sum in tbsp, weight units sum in grams, and 'whole' sums by count.
    """
    by_name: dict[str, dict[str, Any]] = {}

    for row in rows:
        name = str(row["ingredient_name"])
        qty = float(row["quantity"])
        unit = str(row["measurement"])

        if name not in by_name:
            by_name[name] = {
                "volume_tbsp": 0.0,
                "weight_grams": 0.0,
                "whole": 0.0,
                "other": {},
            }

        bucket = by_name[name]
        if unit in VOLUME_TO_TBSP:
            bucket["volume_tbsp"] += qty * VOLUME_TO_TBSP[unit]
        elif unit in WEIGHT_TO_GRAMS:
            bucket["weight_grams"] += qty * WEIGHT_TO_GRAMS[unit]
        elif unit == "whole":
            bucket["whole"] += qty
        else:
            bucket["other"][unit] = bucket["other"].get(unit, 0.0) + qty

    aggregated: list[dict[str, Any]] = []
    for name in sorted(by_name.keys(), key=str.casefold):
        totals = by_name[name]
        if totals["volume_tbsp"] > 0:
            qty, unit = tbsp_to_display(totals["volume_tbsp"])
            aggregated.append(
                {
                    "ingredient_name": name,
                    "measurement": unit,
                    "total_quantity": qty,
                }
            )
        if totals["weight_grams"] > 0:
            qty, unit = grams_to_display(totals["weight_grams"])
            aggregated.append(
                {
                    "ingredient_name": name,
                    "measurement": unit,
                    "total_quantity": qty,
                }
            )
        if totals["whole"] > 0:
            aggregated.append(
                {
                    "ingredient_name": name,
                    "measurement": "whole",
                    "total_quantity": round(totals["whole"], 2),
                }
            )
        for unit, qty in sorted(totals["other"].items()):
            if qty > 0:
                aggregated.append(
                    {
                        "ingredient_name": name,
                        "measurement": unit,
                        "total_quantity": round(qty, 2),
                    }
                )

    return aggregated
