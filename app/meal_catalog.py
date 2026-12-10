"""Local catalog records and calculations for manually logged nutrition."""

import csv
import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from functools import lru_cache
from uuid import uuid4


MACROS = {"kcal": "kcal_100g", "protein_g": "protein_100g",
          "carbs_g": "carbs_100g", "fat_g": "fat_100g"}
INDB_MACROS = {"kcal": "energy_kcal", "protein_g": "protein_g", "carbs_g": "carb_g", "fat_g": "fat_g"}
INDB_MICROS = {
    "calcium_mg": "Calcium", "phosphorus_mg": "Phosphorus", "magnesium_mg": "Magnesium",
    "sodium_mg": "Sodium", "potassium_mg": "Potassium", "iron_mg": "Iron", "copper_mg": "Copper",
    "selenium_ug": "Selenium", "chromium_mg": "Chromium", "manganese_mg": "Manganese",
    "molybdenum_mg": "Molybdenum", "zinc_mg": "Zinc", "vita_ug": "Vitamin A", "vite_mg": "Vitamin E",
    "vitd2_ug": "Vitamin D2", "vitd3_ug": "Vitamin D3", "vitk1_ug": "Vitamin K1", "vitk2_ug": "Vitamin K2",
    "folate_ug": "Folate", "vitb1_mg": "Thiamine", "vitb2_mg": "Riboflavin", "vitb3_mg": "Niacin",
    "vitb5_mg": "Pantothenic acid", "vitb6_mg": "Vitamin B6", "vitb7_ug": "Biotin", "vitc_mg": "Vitamin C",
    "carotenoids_ug": "Carotenoids",
}
INDB_SOURCE = "Anuvaad Indian Nutrient Databank, November 2024"

MEAL_ITEMS_SCHEMA = """
CREATE TABLE IF NOT EXISTS meal_items (
  id INTEGER PRIMARY KEY, meal_id INTEGER NOT NULL, name TEXT NOT NULL,
  protein_g REAL, eaten_pct REAL NOT NULL, grams REAL, kcal REAL, carbs_g REAL,
  fat_g REAL, quantity TEXT, food_id TEXT, micronutrients TEXT, nutrition_source TEXT)
"""

CUSTOM_FOODS_SCHEMA = """
CREATE TABLE IF NOT EXISTS custom_foods (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
  serving_g REAL NOT NULL, kcal REAL, protein_g REAL, carbs_g REAL, fat_g REAL,
  micronutrients TEXT NOT NULL, nutrition_source TEXT)
"""


def backup_database(path, task):
    if os.fspath(path) != ":memory:":
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = f"{path}.pre-{task}-{stamp}-{uuid4().hex[:8]}.bak"
        with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(backup)) as target:
            source.backup(target)


def migrate_meal_items(db, path):
    """Back up the old database before making protein nullable and adding provenance."""
    columns = {column["name"] for column in db.execute("PRAGMA table_info(meal_items)")}
    if not columns or "food_id" in columns:
        return
    backup_database(path, "task7")
    db.execute("ALTER TABLE meal_items RENAME TO meal_items_before_task7")
    db.execute(MEAL_ITEMS_SCHEMA)
    shared = [key for key in ("id", "meal_id", "name", "protein_g", "eaten_pct", "grams",
                              "kcal", "carbs_g", "fat_g", "quantity") if key in columns]
    fields = ", ".join(shared)
    db.execute(f"INSERT INTO meal_items ({fields}) SELECT {fields} FROM meal_items_before_task7")
    db.execute("DROP TABLE meal_items_before_task7")


def legacy_catalog(foods):
    return [{"id": "legacy:" + food["name"].casefold(), "name": food["name"].capitalize(),
             "serving_g": food["serving_g"], "reference_g": 100, "micronutrients": [],
             "alias": "samber sambhar" if food["name"].casefold() == "sambar" else "",
             "nutrition_source": "AssistVision food catalog",
             **{key: food[column] for key, column in MACROS.items()}} for food in foods]


def custom_catalog(db):
    return [dict(row, id=f"custom:{row['id']}", reference_g=row["serving_g"],
                 micronutrients=json.loads(row["micronutrients"]))
            for row in db.execute("SELECT id, name, serving_g, kcal, protein_g, carbs_g, fat_g, "
                                  "micronutrients, nutrition_source FROM custom_foods")]


@lru_cache(maxsize=4)
def indb_catalog(path):
    foods = {}
    with open(path, newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        required = {"food_code", "food_name", "normalized_food_name", *INDB_MACROS.values(), *INDB_MICROS}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("The Anuvaad catalog is missing required columns.")
        for row in reader:
            code, name = row["food_code"].strip(), row["food_name"].strip()
            if not code or not name or code in foods:
                raise ValueError("The Anuvaad catalog contains an invalid or duplicate food code.")
            kcal = number(row["energy_kcal"], "Energy")
            serving_kcal = number(row.get("unit_serving_energy_kcal") or "", "Serving energy")
            serving_g = round(100 * serving_kcal / kcal, 1) if kcal and serving_kcal else None
            foods[code] = {
                "id": f"indb:{code}", "name": name, "alias": row["normalized_food_name"].replace("_", " "),
                "serving_g": None, "estimated_serving_g": serving_g, "serving_unit": row.get("servings_unit") or "",
                "reference_g": 100, "nutrition_source": INDB_SOURCE,
                **{key: number(row[column], column) for key, column in INDB_MACROS.items()},
                "micronutrients": [{"name": label, "unit": "µg" if column.endswith("_ug") else "mg",
                                    "value": number(row[column], column)}
                                   for column, label in INDB_MICROS.items()],
            }
    return list(foods.values())


def number(value, label, *, required=False, minimum=0):
    if value == "" and not required:
        return None
    try:
        result = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"Enter a valid {label.lower()}.") from None
    if not math.isfinite(result) or not minimum <= result <= 1_000_000:
        raise ValueError(f"{label} must be between {minimum:g} and 1,000,000.")
    return result


def custom_food(form):
    name = form.get("name", "").strip()
    source = form.get("nutrition_source", "").strip()
    if not name or len(name) > 160:
        raise ValueError("Enter a food name with up to 160 characters.")
    if len(source) > 300:
        raise ValueError("Use up to 300 characters for the nutrition source.")
    serving = number(form.get("serving_g", ""), "Reference serving weight", required=True, minimum=.001)
    macros = [number(form.get(key, "").strip(), key.replace("_g", "")) for key in MACROS]
    micros = {}
    for label, unit, value in zip(form.getlist("micro_name"), form.getlist("micro_unit"),
                                   form.getlist("micro_value"), strict=True):
        label, value = label.strip(), value.strip()
        if not label and not value:
            continue
        if not label or len(label) > 60 or unit not in {"g", "mg", "µg"}:
            raise ValueError("Enter a micronutrient name and choose its unit.")
        key = label.casefold()
        if key in micros:
            raise ValueError("Enter each micronutrient once.")
        micros[key] = {"name": label, "unit": unit, "value": number(value, label)}
    return (name, name.casefold(), serving, *macros, json.dumps(list(micros.values())), source or None)


def portion(food, grams):
    scale = grams / food["reference_g"]
    return {"name": food["name"], "grams": grams, "food_id": food["id"], "quantity": "manual",
            "eaten_pct": 100.0, "nutrition_source": food["nutrition_source"],
            **{key: round(food[key] * scale, 6) if food[key] is not None else None for key in MACROS},
            "micronutrients": [{**micro, "value": round(micro["value"] * scale, 6)
                                if micro["value"] is not None else None}
                               for micro in food["micronutrients"]]}


def total(items, key, *, eaten=False):
    if not items or any(item[key] is None or (eaten and item["eaten_pct"] is None) for item in items):
        return None
    return sum(item[key] * (item["eaten_pct"] / 100 if eaten else 1) for item in items)


def micronutrient_totals(items):
    scales = {"g": 1000, "mg": 1, "µg": .001}
    nutrients = {}
    for item in items:
        for nutrient in item["micronutrients"]:
            nutrients.setdefault(nutrient["name"].casefold(), []).append(nutrient)
    result = []
    for entries in nutrients.values():
        first = entries[0]
        complete = len(entries) == len(items) and all(entry["value"] is not None for entry in entries)
        value = (sum(entry["value"] * scales[entry["unit"]] for entry in entries) / scales[first["unit"]]
                 if complete else None)
        result.append({**first, "value": value})
    return sorted(result, key=lambda nutrient: nutrient["name"].casefold())
