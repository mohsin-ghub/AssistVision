"""AssistVision Care: companion app for recording meal intake.

One page per older adult for family members and the doctor: what was served,
how much was eaten, the two-week trend, low-intake alerts and a printable
weekly report. A served-photo capture is recorded automatically; a leftovers
photo can update the same meal later.

    python app/app.py --seed      # one fictional demo resident, then serve on :5000
    python app/app.py             # serve existing data
    python app/app.py --glasses 192.168.1.42   # camera glasses address for the Capture page

The Capture page (/capture) shows a live feed from the camera glasses, a webcam
or an ESP32-CAM and saves served/leftovers JPEGs to data/meals/<id>/<phase>/.

Prototype: notifications are recorded in the app, not sent (no SMS/email
provider is configured).
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import json
import math
import random
import re
import shutil
import sqlite3
import threading
import urllib.error
import sys
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from hmac import compare_digest
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv4Network, ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4

from flask import Flask, Response, abort, g, jsonify, make_response, redirect, render_template, request, send_from_directory, url_for
from PIL import Image
from werkzeug.exceptions import ClientDisconnected, RequestEntityTooLarge
from werkzeug.serving import make_server
import meal_catalog
import portion_review
import food_memory
import esp32_queue
from esp32_discovery import CameraObservation, DiscoveryResponder

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import glasses_client
from intake import (
    photo_intake,
    PROTEIN_G_PER_KG,
    most_left,
    protein_eaten,
    protein_gap_alert,
    LOW_MEAL_PCT,
    LOW_STREAK,
    Meal,
    daily_totals,
    low_intake_alert,
    meal_intake,
    trend_g_per_day,
)

CAMERA_NETWORKS = tuple(IPv4Network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
CAMERA_TIMEOUT = 5
CAMERA_JPEG_LIMIT = 4 * 1024 * 1024
CAMERA_JPEG_PIXEL_LIMIT = 12_000_000
SERVED_WEIGHT_ESTIMATES = {"serving", "mat", "plate", "overhead marker", "apple marker"}

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS residents (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER, notes TEXT,
  low_pct REAL NOT NULL DEFAULT 50, streak INTEGER NOT NULL DEFAULT 3, weight_kg REAL,
  kcal_goal REAL, protein_goal REAL, carbs_goal REAL, fat_goal REAL);
CREATE TABLE IF NOT EXISTS contacts (id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('family', 'doctor')), reach TEXT);
CREATE TABLE IF NOT EXISTS meals (id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL, served_at TEXT NOT NULL,
  label TEXT, served_g REAL NOT NULL, left_g REAL NOT NULL, source TEXT NOT NULL DEFAULT 'manual');
CREATE TABLE IF NOT EXISTS alerts (id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL, created TEXT NOT NULL,
  message TEXT NOT NULL, notified TEXT NOT NULL);
{meal_catalog.MEAL_ITEMS_SCHEMA};
{meal_catalog.CUSTOM_FOODS_SCHEMA};
CREATE TABLE IF NOT EXISTS captures (id INTEGER PRIMARY KEY, meal_id TEXT NOT NULL, phase TEXT NOT NULL,
  resident_id INTEGER, label TEXT, created TEXT NOT NULL, frames INTEGER NOT NULL, source TEXT NOT NULL,
  framesize TEXT, sensor TEXT, folder TEXT NOT NULL, UNIQUE (meal_id, phase));
CREATE TABLE IF NOT EXISTS analyses (meal_id TEXT PRIMARY KEY, updated TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('identifying', 'identified', 'analysing', 'done', 'error', 'unavailable')),
  foods TEXT, items TEXT, method TEXT, eaten_pct REAL, protein_g REAL, error TEXT,
  kcal REAL, carbs_g REAL, fat_g REAL, grams REAL);
CREATE TABLE IF NOT EXISTS capture_reviews (meal_id TEXT PRIMARY KEY, served_empty INTEGER NOT NULL DEFAULT 0,
  cleared_empty INTEGER NOT NULL DEFAULT 0, estimate TEXT, portions TEXT, suggestions TEXT, draft TEXT);
{food_memory.SCHEMA};
{esp32_queue.SCHEMA}
CREATE INDEX IF NOT EXISTS food_memory_resident ON food_memory (resident_id, encoder, food_id);
"""

DEFAULT_GOALS = {"kcal": 1800, "protein_g": 50, "carbs_g": 225, "fat_g": 60}
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ESP32_UPLOAD_CONFIG = Path(ROOT) / "firmware" / "AssistVision_Firmware" / "upload_config.h"
MEAL_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
GLASSES_ERRORS = (OSError, urllib.error.URLError, ValueError, KeyError, glasses_client.GlassesError)


def csv_safe(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def load_foods(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{"name": row["name"].strip(),
                 "g_per_cm2": float(row["g_per_cm2"]) if row["g_per_cm2"].strip() else None,
                 **{key: float(row[key]) for key in
                    ("serving_g", "kcal_100g", "protein_100g", "carbs_100g", "fat_100g")}}
                for row in csv.DictReader(f) if row.get("name", "").strip()]


def nutrition(food: dict, grams: float, *, round_estimate: bool = True) -> dict:
    if round_estimate:
        grams = max(5, int(math.floor(float(grams) / 5 + 0.5)) * 5)
    scale = grams / 100
    return {"grams": grams, "kcal": round(food["kcal_100g"] * scale),
            "protein_g": round(food["protein_100g"] * scale, 1),
            "carbs_g": round(food["carbs_100g"] * scale, 1),
            "fat_g": round(food["fat_100g"] * scale, 1)}


def esp32_upload_token():
    override = os.environ.get("ESP32_UPLOAD_TOKEN")
    if override is not None:
        return override.strip()
    try:
        config = ESP32_UPLOAD_CONFIG.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""
    match = re.search(r'^#define[ \t]+ESP32_UPLOAD_TOKEN[ \t]+"([A-Za-z0-9_-]+)"[ \t]*$', config, re.MULTILINE)
    return match.group(1) if match else ""


def create_app(db_path: str | None = None, today: date | None = None, meals_root: str | None = None,
               glasses: str | None = None, *, start_esp32_worker: bool | None = None) -> Flask:
    if start_esp32_worker is None:
        start_esp32_worker = db_path is None and meals_root is None
    app = Flask(__name__)
    esp32_camera = app.extensions["esp32_camera"] = CameraObservation()
    app.config["DB"] = db_path or os.environ.get("CARE_DB", os.path.join(os.path.dirname(__file__), "care.db"))
    app.config["TODAY"] = today
    app.config["MEALS"] = meals_root or os.environ.get("MEALS_ROOT", os.path.join(ROOT, "data", "meals"))
    app.config["ESP32_UPLOAD_TOKEN"] = esp32_upload_token()
    app.config["GLASSES"] = glasses or os.environ.get("GLASSES_HOST", "assistvision-glasses.local")
    app.config["FOODS"] = os.environ.get("FOODS_CSV", os.path.join(ROOT, "data", "foods.csv"))
    app.config["INDB"] = os.environ.get("INDB_CSV", os.path.join(ROOT, "data", "nutrition_database.csv"))
    app.config["ANALYSE"] = os.environ.get("ANALYSE", "thread")
    app.config["FOOD_RECOGNIZER"] = os.environ.get("FOOD_RECOGNIZER", "whole")
    app.config["LOG_FOOD_RECOGNITION"] = os.environ.get("LOG_FOOD_RECOGNITION") == "1"
    if app.config["LOG_FOOD_RECOGNITION"]:
        app.logger.setLevel("INFO")
    app.config["LEGACY_PORTION"] = False
    if app.config["FOOD_RECOGNIZER"] not in {"whole", "legacy"}:
        raise ValueError("FOOD_RECOGNIZER must be whole or legacy")

    schema_lock = threading.Lock()

    def db(*, timeout=5, recover_esp32=True):
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DB"], timeout=timeout)
            g.db.row_factory = sqlite3.Row
            if not app.config.get("DB_READY") or app.config["DB"] == ":memory:":
                with schema_lock:
                    if not app.config.get("DB_READY") or app.config["DB"] == ":memory:":
                        initialize_db(g.db)
                        app.config["DB_READY"] = True
        if recover_esp32 and not app.config.get("ESP32_QUEUE_RECOVERED"):
            esp32_queue.recover_registrations(g.db, app.config["MEALS"], app.logger)
            app.config["ESP32_QUEUE_RECOVERED"] = True
        return g.db

    def claim_esp32_upload(**options):
        connection = db(recover_esp32=False)
        esp32_queue.recover_registrations(connection, app.config["MEALS"], app.logger)
        return esp32_queue.claim(connection, **options)

    def initialize_db(d):
        with d:
            d.execute("BEGIN IMMEDIATE")
            tables = {row[0] for row in d.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if "meals" in tables and not {"capture_reviews", "food_memory"} <= tables:
                meal_catalog.backup_database(app.config["DB"], "task9")
            meal_catalog.migrate_meal_items(d, app.config["DB"])
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    d.execute(statement)
            for table, definitions in (
                ("residents", ("weight_kg REAL", "kcal_goal REAL", "protein_goal REAL", "carbs_goal REAL", "fat_goal REAL")),
                ("meals", ("capture_id TEXT",)),
                ("analyses", ("kcal REAL", "carbs_g REAL", "fat_g REAL", "grams REAL",
                              "needs_confirmation INTEGER NOT NULL DEFAULT 0")),
            ):
                columns = {row["name"] for row in d.execute(f"PRAGMA table_info({table})")}
                for definition in definitions:
                    if definition.split()[0] not in columns:
                        d.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")
            d.execute("CREATE UNIQUE INDEX IF NOT EXISTS meals_capture ON meals(capture_id) "
                      "WHERE capture_id IS NOT NULL")
            backfill_nutrition(d)

    def backfill_nutrition(d):
        """Meals saved before calories/carbs/fat existed: estimate them from the food list."""
        rows = d.execute("SELECT i.id, i.meal_id, i.name, i.grams, m.served_g, m.source FROM meal_items i "
                         "JOIN meals m ON m.id = i.meal_id WHERE i.kcal IS NULL AND i.food_id IS NULL "
                         "AND coalesce(i.quantity, '') != 'manual'").fetchall()
        if not rows:
            return
        try:
            catalog = {food["name"].lower(): food for food in load_foods(app.config["FOODS"])}
        except (OSError, KeyError, ValueError):
            return
        typical = sum(food["serving_g"] for food in catalog.values()) / len(catalog) if catalog else 0
        by_meal = {}
        for row in rows:
            by_meal.setdefault(row["meal_id"], []).append(row)
        for items in by_meal.values():
            known = [(row, catalog[row["name"].lower()]) for row in items if row["name"].lower() in catalog]
            unweighed = [row for row in items if row["grams"] is None]
            # glasses/photo meals store a nominal 100-unit serving, not grams
            weighed = items[0]["source"] not in ("glasses", "photo")
            servings = sum(catalog[row["name"].lower()]["serving_g"] if row["name"].lower() in catalog else typical
                           for row in unweighed)
            share = items[0]["served_g"] - sum(row["grams"] for row in items if row["grams"] is not None)
            for row, food in known:
                grams = row["grams"]
                if grams is None:
                    grams = (share * food["serving_g"] / servings if weighed and servings and share > 0
                             else food["serving_g"])
                n = nutrition(food, grams)
                d.execute("UPDATE meal_items SET grams = ?, kcal = ?, carbs_g = ?, fat_g = ?, "
                          "quantity = coalesce(quantity, 'serving') WHERE id = ?",
                          (n["grams"], n["kcal"], n["carbs_g"], n["fat_g"], row["id"]))
    def goals(r):
        weight = r["weight_kg"]
        return {"kcal": r["kcal_goal"] or DEFAULT_GOALS["kcal"],
                "protein_g": r["protein_goal"] or (round(PROTEIN_G_PER_KG * weight) if weight else DEFAULT_GOALS["protein_g"]),
                "carbs_g": r["carbs_goal"] or DEFAULT_GOALS["carbs_g"],
                "fat_g": r["fat_goal"] or DEFAULT_GOALS["fat_g"]}

    @app.teardown_appcontext
    def close(_):
        d = g.pop("db", None)
        if d is not None:
            d.close()

    def now() -> date:
        return app.config["TODAY"] or date.today()

    def resident(rid):
        r = db().execute("SELECT * FROM residents WHERE id = ?", (rid,)).fetchone()
        if r is None:
            abort(404)
        return r

    def food_catalog():
        foods = meal_catalog.legacy_catalog(load_foods(app.config["FOODS"]))
        if os.path.isfile(app.config["INDB"]):
            foods.extend(meal_catalog.indb_catalog(app.config["INDB"]))
        foods.extend(meal_catalog.custom_catalog(db()))
        return sorted(foods, key=lambda food: food["name"].casefold())

    def item_details(row):
        return dict(row, micronutrients=json.loads(row["micronutrients"]) if row["micronutrients"] else [])

    def meals_of(rid, since: date | None = None):
        q, args = "SELECT * FROM meals WHERE resident_id = ?", [rid]
        if since:
            q += " AND served_at >= ?"
            args.append(since.isoformat())
        rows = db().execute(q + " ORDER BY served_at", args).fetchall()
        return [Meal(r["served_at"], r["served_g"], r["left_g"], label=r["label"] or "") for r in rows], rows

    def protein_days(rid, before: str):
        """Itemised protein per finished day (days before `before`, ISO date)."""
        rows = db().execute("SELECT substr(m.served_at, 1, 10) AS day, i.name, i.protein_g, i.eaten_pct "
                            "FROM meal_items i JOIN meals m ON m.id = i.meal_id WHERE m.resident_id = ? "
                            "AND m.served_at < ? ORDER BY m.served_at", (rid, before)).fetchall()
        days = {}
        for x in rows:
            days.setdefault(x["day"], []).append({"name": x["name"], "protein_g": x["protein_g"],
                                                  "eaten_pct": x["eaten_pct"]})
        return [{"day": d, "protein_g": protein_eaten(v) if all(item["protein_g"] is not None for item in v) else None,
                 "items": v} for d, v in days.items()]

    def summary(r, days=14):
        start = now() - timedelta(days=days - 1)
        meals, rows = meals_of(r["id"], start)
        daily = daily_totals(meals, start, days)
        week = daily[-7:]
        served = sum(d["served_g"] for d in week)
        eaten = sum(d["eaten_g"] for d in week)
        return {
            "resident": dict(r), "daily": daily, "meals": [dict(x, **meal_intake(x["served_g"], x["left_g"])) for x in rows],
            "week_eaten_pct": 100 * eaten / served if served else None,
            "week_eaten_g_per_day": eaten / 7,
            "trend_g_per_day": trend_g_per_day(week),
            "alert": low_intake_alert(meals, r["low_pct"], r["streak"]),
            "protein": protein_summary(r),
        }

    def protein_summary(r):
        done = protein_days(r["id"], now().isoformat())
        week = [d for d in done if d["day"] >= (now() - timedelta(days=7)).isoformat()]
        return {"target_g": PROTEIN_G_PER_KG * r["weight_kg"] if r["weight_kg"] else None,
                "last_day": done[-1] if done else None,
                "alert": protein_gap_alert(done, r["weight_kg"]),
                "most_left": most_left([i for d in week for i in d["items"] if i["protein_g"] is not None])}

    def save_low_intake_alert(r, before, created):
        alert = low_intake_alert(meals_of(r["id"])[0], r["low_pct"], r["streak"])
        if alert and not before:
            who = [c["name"] for c in db().execute("SELECT name FROM contacts WHERE resident_id = ?", (r["id"],))]
            msg = f"{r['name']} ate under {r['low_pct']:.0f}% of the last {alert['meals']} meals (average {alert['mean_eaten_pct']:.0f}%)."
            db().execute("INSERT INTO alerts (resident_id, created, message, notified) VALUES (?,?,?,?)",
                         (r["id"], created, msg, ", ".join(who)))
        return alert

    def insert_meal_items(meal_id, items):
        db().executemany("INSERT INTO meal_items (meal_id, name, protein_g, eaten_pct, grams, kcal, carbs_g, fat_g, "
                         "quantity, food_id, micronutrients, nutrition_source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         ((meal_id, item["name"], item["protein_g"], item["eaten_pct"], item.get("grams"),
                           item.get("kcal"), item.get("carbs_g"), item.get("fat_g"), item.get("quantity"),
                           item.get("food_id"), json.dumps(item["micronutrients"]) if "micronutrients" in item else None,
                           item.get("nutrition_source"))
                          for item in items))

    def record_meal(rid, served_at, label, served_g, left_g, source, items=None, capture_id=None):
        r = resident(rid)
        before = low_intake_alert(meals_of(rid)[0], r["low_pct"], r["streak"])
        prev = db().execute("SELECT max(served_at) FROM meals WHERE resident_id = ?", (rid,)).fetchone()[0]
        p_before = protein_gap_alert(protein_days(rid, prev[:10]), r["weight_kg"]) if prev else None
        mid = db().execute("INSERT INTO meals (resident_id, served_at, label, served_g, left_g, source, capture_id) "
                           "VALUES (?,?,?,?,?,?,?)",
                           (rid, served_at, label, served_g, left_g, source, capture_id)).lastrowid
        insert_meal_items(mid, items or [])
        p_alert = protein_gap_alert(protein_days(rid, served_at[:10]), r["weight_kg"])
        if p_alert and not p_before:
            who = [c["name"] for c in db().execute("SELECT name FROM contacts WHERE resident_id = ?", (rid,))]
            msg = (f"{r['name']} ate under {p_alert['target_g']:.0f} g protein on each of the last {p_alert['days']} "
                   f"days (average {p_alert['mean_protein_g']:.0f} g).")
            if p_alert["most_left"]:
                ml = p_alert["most_left"]
                msg += f" Most often left: {ml['name']} ({ml['mean_eaten_pct']:.0f}% eaten)."
            else:
                msg += " Most of each dish was eaten, so the menu itself is short on protein."
            db().execute("INSERT INTO alerts (resident_id, created, message, notified) VALUES (?,?,?,?)",
                         (rid, served_at, msg, ", ".join(who)))
        alert = save_low_intake_alert(r, before, served_at)
        db().commit()
        return meal_intake(served_g, left_g), alert

    def records_sql(args):
        filters = {key: str(args.get(key, "") or "") for key in ("resident", "source", "q", "from", "to")}
        try:
            page = max(1, int(args.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        filters["page"] = page
        where, params, resident_id = [], [], None
        if filters["resident"]:
            try:
                resident_id = int(filters["resident"])
            except ValueError:
                resident_id = None
            if resident_id is not None:
                where.append("m.resident_id = ?")
                params.append(resident_id)
        if filters["source"]:
            where.append("m.source = ?")
            params.append(filters["source"])
        if filters["q"]:
            term = filters["q"].replace("!", "!!").replace("%", "!%").replace("_", "!_")
            where.append("lower(COALESCE(m.label, '')) LIKE lower(?) ESCAPE '!'")
            params.append(f"%{term}%")
        for key, op in (("from", ">="), ("to", "<=")):
            try:
                value = date.fromisoformat(filters[key])
                if value.isoformat() == filters[key]:
                    where.append(f"substr(m.served_at, 1, 10) {op} ?")
                    params.append(value.isoformat())
            except ValueError:
                pass
        return (" WHERE " + " AND ".join(where) if where else ""), params, filters, resident_id

    def records_meals(where, params, limit=None, offset=0):
        query = ("SELECT m.*, r.name AS resident, r.low_pct FROM meals m "
                 "JOIN residents r ON r.id = m.resident_id" + where + " ORDER BY m.served_at DESC, m.id DESC")
        values = list(params)
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            values.extend((limit, offset))
        rows = db().execute(query, values).fetchall()
        ids = [row["id"] for row in rows]
        items = {}
        if ids:
            marks = ",".join("?" for _ in ids)
            for row in db().execute(f"SELECT * FROM meal_items WHERE meal_id IN ({marks}) ORDER BY id", ids):
                entry = items.setdefault(row["meal_id"], {"names": [], "details": []})
                name = row["name"]
                entry["names"].append(f"{name} {row['grams']:g} g" if row["grams"] is not None else name)
                entry["details"].append(item_details(row))
        result = []
        for row in rows:
            intake = meal_intake(row["served_g"], row["left_g"])
            pct = intake.get("eaten_pct")
            result.append({"id": row["id"], "served_at": row["served_at"], "resident_id": row["resident_id"],
                           "resident": row["resident"], "label": row["label"], "served_g": row["served_g"],
                           "left_g": row["left_g"], "eaten_pct": pct, "source": row["source"],
                           "capture_id": row["capture_id"], "low": pct is not None and pct < row["low_pct"],
                           "items": items.get(row["id"], {}).get("names", []),
                           "item_details": items.get(row["id"], {}).get("details", []),
                           **{key: meal_catalog.total(items.get(row["id"], {}).get("details", []), key)
                              for key in meal_catalog.MACROS}})
        return result

    def records_context(args):
        where, params, filters, resident_id = records_sql(args)
        total = db().execute("SELECT COUNT(*) FROM meals m" + where, params).fetchone()[0]
        per_page = 50
        pages = max(1, (total + per_page - 1) // per_page)
        page = filters["page"]
        meals = records_meals(where, params, per_page, (page - 1) * per_page)
        start = (now() - timedelta(days=6)).isoformat()
        tiles = {
            "residents": db().execute("SELECT COUNT(*) FROM residents").fetchone()[0],
            "meals_total": db().execute("SELECT COUNT(*) FROM meals").fetchone()[0],
            "meals_today": db().execute("SELECT COUNT(*) FROM meals WHERE substr(served_at, 1, 10) = ?",
                                        (now().isoformat(),)).fetchone()[0],
            "eaten_pct_7d": db().execute(
                "SELECT 100.0 * SUM(served_g - left_g) / NULLIF(SUM(served_g), 0) FROM meals "
                "WHERE substr(served_at, 1, 10) >= ? AND substr(served_at, 1, 10) <= ?",
                (start, now().isoformat())).fetchone()[0],
            "alerts_7d": db().execute("SELECT COUNT(*) FROM alerts WHERE substr(created, 1, 10) >= ?",
                                      (start,)).fetchone()[0],
            "captures": len(capture_rows()),
            "alerting": [{"id": row["id"], "name": row["name"]}
                         for row in db().execute("SELECT * FROM residents ORDER BY name")
                         if summary(row)["alert"] is not None],
        }
        alert_where, alert_params = (" WHERE a.resident_id = ?", [resident_id]) if resident_id is not None else ("", [])
        alerts = [dict(row) for row in db().execute(
            "SELECT a.created, a.resident_id, r.name AS resident, a.message, a.notified "
            "FROM alerts a JOIN residents r ON r.id = a.resident_id" + alert_where +
            " ORDER BY a.created DESC, a.id DESC LIMIT 50", alert_params)]
        return {"filters": filters, "tiles": tiles, "meals": meals, "total": total, "page": page,
                "pages": pages, "per_page": per_page, "alerts": alerts,
                "captures": capture_rows(resident_id), "residents": [dict(r) for r in
                    db().execute("SELECT id, name FROM residents ORDER BY name")],
                "sources": [row[0] for row in db().execute(
                    "SELECT DISTINCT source FROM meals ORDER BY source")],
                "updated": datetime.now().strftime("%H:%M:%S")}

    def profile_id(*, commit=True):
        row = db().execute("SELECT id FROM residents ORDER BY id LIMIT 1").fetchone()
        if row:
            return row["id"]
        rid = db().execute("INSERT INTO residents (name, low_pct, streak) VALUES ('Me', 50, 3)").lastrowid
        if commit:
            db().commit()
        return rid

    app.profile_id = profile_id

    @app.get("/")
    def home():
        return redirect(url_for("dashboard", rid=profile_id()))

    @app.get("/records")
    def records():
        return render_template("records.html", today=now(), rec=records_context(request.args))

    @app.get("/records/data")
    def records_data():
        return render_template("_records.html", rec=records_context(request.args))

    @app.get("/api/records")
    def api_records():
        return jsonify(records_context(request.args))

    @app.get("/records/meals.csv")
    def records_meals_csv():
        where, params, _filters, _resident_id = records_sql(request.args)
        meals = records_meals(where, params)
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(csv_safe(value) for value in (
            "id", "served_at", "resident", "label", "served_g", "left_g", "eaten_pct", "kcal",
            "protein_g", "carbs_g", "fat_g", "source", "capture_id", "items"))
        for meal in meals:
            writer.writerow(csv_safe(value) for value in (
                meal["id"], meal["served_at"], meal["resident"], meal["label"], meal["served_g"],
                meal["left_g"], meal["eaten_pct"], meal["kcal"], meal["protein_g"], meal["carbs_g"],
                meal["fat_g"], meal["source"], meal["capture_id"],
                ";".join(meal["items"])))
        return Response(output.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=meals.csv"})

    @app.get("/records/captures.csv")
    def records_captures_csv():
        sync_captures()
        rows = db().execute("SELECT c.meal_id, c.phase, r.name AS resident, c.label, c.created, c.frames, "
                            "c.source, c.framesize, c.sensor, c.folder FROM captures c "
                            "LEFT JOIN residents r ON r.id = c.resident_id ORDER BY c.created DESC").fetchall()
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(csv_safe(value) for value in (
            "meal_id", "phase", "resident", "label", "created", "frames", "source", "framesize", "sensor", "folder"))
        for row in rows:
            writer.writerow(csv_safe(value) for value in row)
        return Response(output.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=captures.csv"})

    def resident_form_values():
        f = request.form
        name = f.get("name", "").strip()
        if not name:
            return None
        try:
            age = int(f["age"]) if f.get("age", "").strip() else None
            weight = float(f["weight_kg"]) if f.get("weight_kg", "").strip() else None
            low_pct = min(100.0, max(1.0, float(f.get("low_pct") or 50)))
            streak = min(10, max(1, int(f.get("streak") or 3)))
            targets = [max(1.0, float(f[key])) if f.get(key, "").strip() else None
                       for key in ("kcal_goal", "protein_goal", "carbs_goal", "fat_goal")]
        except (TypeError, ValueError):
            abort(400)
        return (name, age, weight, f.get("notes", "").strip(), low_pct, streak, *targets)

    @app.get("/residents/new")
    def resident_new():
        return render_template("resident_form.html", today=now(), r=None, contacts=[], action=url_for("residents_create"))

    @app.post("/residents")
    def residents_create():
        values = resident_form_values()
        if values is None:
            abort(400)
        rid = db().execute("INSERT INTO residents (name, age, weight_kg, notes, low_pct, streak, "
                           "kcal_goal, protein_goal, carbs_goal, fat_goal) VALUES (?,?,?,?,?,?,?,?,?,?)",
                           values).lastrowid
        db().commit()
        return redirect(url_for("dashboard", rid=rid))

    @app.get("/r/<int:rid>/edit")
    def resident_edit(rid):
        r = resident(rid)
        contacts = db().execute("SELECT * FROM contacts WHERE resident_id = ? ORDER BY role, name", (rid,)).fetchall()
        return render_template("resident_form.html", today=now(), r=r, contacts=contacts,
                               action=url_for("resident_edit_save", rid=rid))

    @app.post("/r/<int:rid>/edit")
    def resident_edit_save(rid):
        resident(rid)
        values = resident_form_values()
        if values is None:
            abort(400)
        db().execute("UPDATE residents SET name = ?, age = ?, weight_kg = ?, notes = ?, low_pct = ?, streak = ?, "
                     "kcal_goal = ?, protein_goal = ?, carbs_goal = ?, fat_goal = ? WHERE id = ?", (*values, rid))
        db().commit()
        return redirect(url_for("dashboard", rid=rid))

    @app.post("/r/<int:rid>/contacts")
    def resident_contact_add(rid):
        resident(rid)
        name, role = request.form.get("name", "").strip(), request.form.get("role", "")
        if not name or role not in ("family", "doctor"):
            abort(400)
        db().execute("INSERT INTO contacts (resident_id, name, role, reach) VALUES (?,?,?,?)",
                     (rid, name, role, request.form.get("reach", "").strip() or None))
        db().commit()
        return redirect(url_for("resident_edit", rid=rid))

    @app.post("/r/<int:rid>/contacts/<int:cid>/delete")
    def resident_contact_delete(rid, cid):
        resident(rid)
        db().execute("DELETE FROM contacts WHERE id = ? AND resident_id = ?", (cid, rid))
        db().commit()
        return redirect(url_for("resident_edit", rid=rid))

    @app.post("/r/<int:rid>/delete")
    def resident_delete(rid):
        resident(rid)
        d = db()
        d.execute("DELETE FROM food_memory WHERE resident_id = ?", (rid,))
        d.execute("DELETE FROM meal_items WHERE meal_id IN (SELECT id FROM meals WHERE resident_id = ?)", (rid,))
        d.execute("DELETE FROM meals WHERE resident_id = ?", (rid,))
        d.execute("DELETE FROM alerts WHERE resident_id = ?", (rid,))
        d.execute("DELETE FROM contacts WHERE resident_id = ?", (rid,))
        d.execute("UPDATE captures SET resident_id = NULL WHERE resident_id = ?", (rid,))
        esp32_queue.clear_resident(d, rid)
        d.execute("DELETE FROM residents WHERE id = ?", (rid,))
        d.commit()
        return redirect(url_for("home"))

    @app.post("/demo")
    def load_demo():
        if db().execute("SELECT 1 FROM meals LIMIT 1").fetchone():
            return "", 409
        me = db().execute("SELECT id FROM residents WHERE name = 'Me' ORDER BY id LIMIT 1").fetchone()
        if me:
            db().execute("DELETE FROM contacts WHERE resident_id = ?", (me["id"],))
            esp32_queue.clear_resident(db(), me["id"])
            db().execute("DELETE FROM residents WHERE id = ?", (me["id"],))
            db().commit()
        seed(app, now())
        return redirect(url_for("home"))

    @app.get("/r/<int:rid>")
    def dashboard(rid):
        r = resident(rid)
        try:
            selected = date.fromisoformat(request.args.get("day", "")) if request.args.get("day") else now()
        except ValueError:
            selected = now()
        return render_template("dashboard.html", r=r, today=now(), selected=selected,
                               previous=selected - timedelta(days=1), following=selected + timedelta(days=1),
                               day_data=dashboard_data(rid, selected))

    def dashboard_data(rid, selected):
        def totals(items, field, eaten=False):
            value = meal_catalog.total(items, field, eaten=eaten)
            if value is not None:
                return round(value) if field == "kcal" else round(value, 1)

        captures = {capture["meal_id"]: capture for capture in
                    capture_rows(rid, include_unassigned=rid == profile_id())}
        def meals_for(start_day, end_day):
            rows = db().execute(
                "SELECT * FROM meals WHERE resident_id = ? AND substr(served_at, 1, 10) >= ? "
                "AND substr(served_at, 1, 10) <= ? ORDER BY served_at DESC, id DESC",
                (rid, start_day.isoformat(), end_day.isoformat())).fetchall()
            meals = []
            for row in rows:
                meal = dict(row)
                meal["eaten_pct"] = meal_intake(row["served_g"], row["left_g"]).get("eaten_pct")
                meal["items"] = [item_details(item) for item in db().execute(
                    "SELECT * FROM meal_items WHERE meal_id = ? ORDER BY id", (row["id"],))]
                meal["kcal"] = totals(meal["items"], "kcal")
                meal["protein_g"] = totals(meal["items"], "protein_g")
                meal["carbs_g"] = totals(meal["items"], "carbs_g")
                meal["fat_g"] = totals(meal["items"], "fat_g")
                meal["micronutrients"] = meal_catalog.micronutrient_totals(meal["items"])
                known_grams = [item["grams"] for item in meal["items"] if item["grams"] is not None]
                meal["total_grams"] = sum(known_grams) if known_grams else meal["served_g"]
                meal["capture_thumb"] = captures.get(row["capture_id"], {}).get("served", {}).get("thumb")
                meals.append(meal)
            return meals

        day_meals = meals_for(selected, selected)
        incomplete = {
            meal["capture_id"] for meal in day_meals
            if meal["capture_id"] and (not meal["items"] or any(
                item["grams"] is None or item["eaten_pct"] is None for item in meal["items"]
            ))
        }
        day_meals = [meal for meal in day_meals if meal["capture_id"] not in incomplete]
        pending_count = len(pending_review_captures(captures.values()))
        all_items = [item for meal in day_meals for item in meal["items"]]
        def measured(meal):
            return (meal["source"] != "camera" or meal["left_g"] > 0
                    or captures.get(meal["capture_id"], {}).get("cleared"))

        day_measured = [meal for meal in day_meals if measured(meal)]
        served = sum(meal["served_g"] for meal in day_measured)
        eaten = sum(meal["served_g"] - meal["left_g"] for meal in day_measured)
        totals_day = {"entries": len(day_meals), "grams": sum(meal["served_g"] for meal in day_meals),
                      "kcal": totals(all_items, "kcal", eaten=True),
                      "protein_g": totals(all_items, "protein_g", eaten=True),
                      "carbs_g": totals(all_items, "carbs_g", eaten=True),
                      "fat_g": totals(all_items, "fat_g", eaten=True),
                      "eaten_pct": 100 * eaten / served if day_measured and served else None}
        contacts = [dict(row) for row in db().execute(
            "SELECT * FROM contacts WHERE resident_id = ? ORDER BY role, name", (rid,))]
        alerts = [dict(row) for row in db().execute(
            "SELECT * FROM alerts WHERE resident_id = ? ORDER BY created DESC, id DESC LIMIT 5", (rid,))]
        targets = goals(resident(rid))
        progress = [{"key": key, "label": label, "unit": unit,
                     "value": totals_day[key] if day_meals else 0, "goal": targets[key],
                     "pct": min(100, round(100 * (totals_day[key] or 0) / targets[key]))}
                    for key, label, unit in (("kcal", "Calories", "kcal"), ("protein_g", "Protein", "g"),
                                             ("carbs_g", "Carbs", "g"), ("fat_g", "Fat", "g"))]
        assignment_warnings = db().execute(
            "SELECT DISTINCT error FROM esp32_upload_jobs WHERE status = 'awaiting_assignment' ORDER BY error"
        ).fetchall()
        entries = [dict(meal, confirmed=True) for meal in day_meals]
        confirmed_captures = {meal["capture_id"] for meal in day_meals}
        for capture in captures.values():
            if (not has_served_estimate(capture) or capture["meal_id"] in confirmed_captures
                    or capture["served"]["created"][:10] != selected.isoformat()):
                continue
            served = capture["served"]
            analysis = capture["analysis"]
            items = [dict(item, micronutrients=item.get("micronutrients", [])) for item in analysis["items"]]
            entries.append(dict(analysis, confirmed=False, capture_id=capture["meal_id"], capture_thumb=served["thumb"],
                                label=capture["label"], served_at=served["created"], total_grams=analysis["grams"],
                                items=items, micronutrients=meal_catalog.micronutrient_totals(items)))
        entries.sort(key=lambda entry: datetime.fromisoformat(entry["served_at"]).astimezone(), reverse=True)
        return {"entries": entries, "is_today": selected == now(), "pending_count": pending_count,
                "assignment_warnings": assignment_warnings,
                "totals": totals_day, "progress": progress,
                "contacts": contacts, "alerts": alerts, "summary": summary(resident(rid))}

    @app.get("/r/<int:rid>/data")
    def dashboard_data_route(rid):
        try:
            selected = date.fromisoformat(request.args.get("day", "")) if request.args.get("day") else now()
        except ValueError:
            selected = now()
        day_data = dashboard_data(rid, selected)
        response = make_response(render_template("_dashboard_data.html", day_data=day_data, r=resident(rid)))
        response.headers["X-Pending-Review-Count"] = str(day_data["pending_count"])
        return response

    def has_served_estimate(capture):
        served = capture.get("served")
        return (served and not served["served_empty"] and served["recorded_source"] is None
                and (capture.get("analysis") or {}).get("status") == "served_estimate")

    def pending_review_captures(captures):
        return [capture for capture in captures
                if (served := capture.get("served")) and not served["served_empty"]
                and not has_served_estimate(capture)
                and (served["recorded_source"] is None or served["recorded_incomplete"])]

    @app.get("/r/<int:rid>/pending-review")
    def pending_review(rid):
        r = resident(rid)
        captures = capture_rows(rid, include_unassigned=rid == profile_id())
        return render_template("pending_review.html", r=r, today=now(),
                               pending=pending_review_captures(captures), day=request.args.get("day"))

    @app.post("/r/<int:rid>/meals")
    def add_meal(rid):
        f = request.form
        served_at = f.get("served_at") or datetime.now().strftime("%Y-%m-%dT%H:%M")
        record_meal(rid, served_at, f.get("label", ""), float(f["served_g"]), float(f["left_g"]), "manual")
        return redirect(url_for("dashboard", rid=rid))

    @app.post("/api/custom-foods")
    def add_custom_food():
        try:
            values = meal_catalog.custom_food(request.form)
            d = db()
            d.execute("BEGIN IMMEDIATE")
            if any(values[1] == food["name"].casefold() for food in food_catalog()):
                d.rollback()
                return jsonify(error="A food with this name already exists. Search for it in the catalog."), 409
            d.execute("INSERT INTO custom_foods (name, name_key, serving_g, kcal, protein_g, carbs_g, fat_g, "
                      "micronutrients, nutrition_source) VALUES (?,?,?,?,?,?,?,?,?)", values)
            food = next(food for food in meal_catalog.custom_catalog(d) if food["name"] == values[0])
            d.commit()
            return jsonify(food), 201
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.get("/r/<int:rid>/report")
    def report(rid):
        r = resident(rid)
        s = summary(r, days=7)
        return render_template("report.html", s=s, r=r, today=now())

    @app.post("/api/meals")
    def api_meal():
        j = request.get_json(force=True)
        source = j.get("source", "rig")
        try:
            rid = int(j["resident_id"])
            if "served_ml" in j:  # camera glasses: two reconstructed volumes, no scale
                photo = photo_intake(float(j["served_ml"]), float(j["left_ml"]))
                if photo["eaten_pct"] is None:
                    return jsonify(error=photo["status"]), 422
                # stored as a share of a nominal 100-unit serving; no grams are claimed
                served_g, left_g = 100.0, 100.0 - photo["eaten_pct"]
                source = j.get("source", "glasses")
            else:
                served_g, left_g = float(j["served_g"]), float(j["left_g"])
            items = []
            for i in j.get("items", []):
                item = {"name": str(i["name"]).strip(), "protein_g": float(i["protein_g"]),
                        "eaten_pct": min(max(float(i["eaten_pct"]), 0.0), 100.0)}
                for key in ("grams", "kcal", "carbs_g", "fat_g"):
                    if i.get(key) is not None:
                        item[key] = float(i[key])
                if i.get("quantity"):
                    item["quantity"] = str(i["quantity"])
                items.append(item)
        except (KeyError, TypeError, ValueError):
            return jsonify(error="resident_id plus served_g/left_g or served_ml/left_ml are required numbers; "
                                 "items need name, protein_g and eaten_pct"), 400
        intake, alert = record_meal(rid, j.get("when") or datetime.now().strftime("%Y-%m-%dT%H:%M"),
                                    j.get("label", ""), served_g, left_g, source, items)
        return jsonify(intake=intake, alert=alert), 201

    @app.get("/api/residents/<int:rid>/summary")
    def api_summary(rid):
        return jsonify(summary(resident(rid)))

    def glasses_base():
        h = app.config["GLASSES"].strip().rstrip("/")
        return h if h.startswith(("http://", "https://")) else f"http://{h}"

    def frame_urls(meal_id, phase):
        d = os.path.join(app.config["MEALS"], meal_id, phase)
        names = sorted(n for n in os.listdir(d) if n.endswith(".jpg")) if os.path.isdir(d) else []
        return [url_for("meal_frame", meal_id=meal_id, phase=phase, name=n) for n in names]

    def burst_target():
        f = request.form if request.form else (request.get_json(silent=True) or {})
        meal_id, phase = str(f.get("meal_id", "")).strip(), f.get("phase")
        if not MEAL_ID.match(meal_id):
            abort(make_response(jsonify(error="meal id: letters, digits, - and _ only (e.g. 2026-10-14-lunch)"), 400))
        if phase not in glasses_client.PHASES:
            abort(make_response(jsonify(error=f"phase must be one of {glasses_client.PHASES}"), 400))
        if phase == "served" and esp32_queue.CAPTURE_ID.fullmatch(meal_id):
            abort(make_response(jsonify(error="This capture ID is reserved for the physical camera."), 409))
        rid = f.get("resident_id")
        rid = int(rid) if str(rid or "").isdigit() else None
        if rid is not None and db().execute("SELECT 1 FROM residents WHERE id = ?", (rid,)).fetchone() is None:
            abort(make_response(jsonify(error="unknown resident"), 400))
        if phase == "served" and rid is None:
            rid = profile_id()
        label = str(f.get("label", "")).strip()[:200]
        if phase == "cleared":  # the cleared burst belongs to the served burst's resident and dish
            served = db().execute("SELECT resident_id, label FROM captures WHERE meal_id = ? AND phase = 'served'",
                                  (meal_id,)).fetchone()
            if served:
                rid, label = served["resident_id"] if served["resident_id"] is not None else rid, served["label"] or label
        return meal_id, phase, rid, label

    def capture_folder(meal_id, phase):
        return os.path.abspath(os.path.join(app.config["MEALS"], meal_id, phase))

    def store_capture(meta, rid, label, source, replace=True, *, commit=True):
        """One row per saved burst; the JPEGs stay in data/meals/<meal_id>/<phase>/."""
        folder = capture_folder(meta["meal_id"], meta["phase"])
        db().execute(f"INSERT OR {'REPLACE' if replace else 'IGNORE'} INTO captures (meal_id, phase, resident_id, label, created, frames, source, "
                     "framesize, sensor, folder) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (meta["meal_id"], meta["phase"], rid, label,
                      datetime.fromisoformat(meta["time_utc"]).astimezone().strftime("%Y-%m-%dT%H:%M:%S"),
                      meta["frames"], source, meta.get("framesize"), meta.get("sensor"), folder))
        if commit:
            db().commit()

    def sync_captures():
        """Index bursts saved outside the app (glasses_client.py) and drop rows whose folder was deleted."""
        root = app.config["MEALS"]
        known = {(r["meal_id"], r["phase"]): r["folder"] for r in db().execute("SELECT * FROM captures")}
        for (mid, ph), folder in known.items():
            if not os.path.exists(os.path.join(folder, "meta.json")):
                db().execute("DELETE FROM captures WHERE meal_id = ? AND phase = ?", (mid, ph))
        for mid in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            for ph in glasses_client.PHASES:
                mp = os.path.join(root, mid, ph, "meta.json")
                if MEAL_ID.match(mid) and (mid, ph) not in known and os.path.exists(mp):
                    try:
                        with open(mp) as fh:
                            meta = json.load(fh)
                        if ph == "served" and meta.get("fw") == esp32_queue.SOURCE:
                            continue  # The queue publishes the resident and result together.
                        source = {"browser-webcam": "webcam", "manual-upload": "upload",
                                  "esp32-cam": "esp32-cam"}.get(meta.get("fw"), "glasses")
                        store_capture(meta, None, "", source,
                                      replace=False)  # never overwrite a row the app saved meanwhile
                    except (OSError, ValueError, KeyError):
                        continue
        db().commit()

    analysis_locks, analysis_locks_lock = {}, threading.Lock()
    camera_save_lock = threading.Lock()
    pending_analyses, pending_analyses_lock = set(), threading.Lock()
    unavailable_message = "install requirements-food.txt to identify food"

    def analysis_lock(meal_id):
        with analysis_locks_lock:
            return analysis_locks.setdefault(meal_id, threading.Lock())

    def capture_is_manual(meal_id):
        return db().execute("SELECT 1 FROM meals WHERE capture_id = ? AND source = 'manual'",
                            (meal_id,)).fetchone() is not None

    def analysis_data(meal_id):
        row = db().execute("SELECT * FROM analyses WHERE meal_id = ?", (meal_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        for key in ("foods", "items"):
            result[key] = json.loads(result[key]) if result[key] else None
        return result

    def save_analysis(meal_id, status, foods=None, items=None, method=None, eaten_pct=None, protein_g=None,
                      error=None, kcal=None, carbs_g=None, fat_g=None, grams=None, needs_confirmation=False,
                      *, commit=True):
        db().execute("INSERT INTO analyses (meal_id, updated, status, foods, items, method, eaten_pct, protein_g, "
                     "error, kcal, carbs_g, fat_g, grams, needs_confirmation) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(meal_id) DO UPDATE SET "
                     "updated=excluded.updated, status=excluded.status, foods=excluded.foods, items=excluded.items, "
                     "method=excluded.method, eaten_pct=excluded.eaten_pct, protein_g=excluded.protein_g, "
                     "error=excluded.error, needs_confirmation=excluded.needs_confirmation, "
                     "kcal=COALESCE(excluded.kcal, analyses.kcal), "
                     "carbs_g=COALESCE(excluded.carbs_g, analyses.carbs_g), "
                     "fat_g=COALESCE(excluded.fat_g, analyses.fat_g), grams=COALESCE(excluded.grams, analyses.grams)",
                     (meal_id, datetime.now().isoformat(timespec="seconds"), status,
                      json.dumps(foods, ensure_ascii=False) if foods is not None else None,
                      json.dumps(items, ensure_ascii=False) if items is not None else None,
                      method, eaten_pct, protein_g, error, kcal, carbs_g, fat_g, grams, needs_confirmation))
        if commit:
            db().commit()

    def analysis_tools():
        try:
            import cv2
            import food_id
            import plate_items
            if not food_id.available():
                return None
            return cv2, food_id, plate_items
        except Exception:
            return None

    def centre_frame(cv2, meal_id, phase):
        folder = capture_folder(meal_id, phase)
        frames = sorted(name for name in os.listdir(folder) if name.endswith(".jpg"))
        if not frames:
            raise ValueError(f"no frames in {phase} burst")
        image = cv2.imread(os.path.join(folder, frames[len(frames) // 2]))
        if image is None:
            raise ValueError(f"could not read centre frame from {phase} burst")
        return image

    def review_of(meal_id):
        row = db().execute("SELECT * FROM capture_reviews WHERE meal_id = ?", (meal_id,)).fetchone()
        if row is None:
            return {}
        return dict(row, estimate=json.loads(row["estimate"] or "{}"), portions=json.loads(row["portions"] or "[]"),
                    suggestions=json.loads(row["suggestions"] or "[]"), draft=json.loads(row["draft"] or "[]"))

    def review_set(meal_id, **changes):
        db().execute("INSERT OR IGNORE INTO capture_reviews (meal_id) VALUES (?)", (meal_id,))
        for key, value in changes.items():
            db().execute(f"UPDATE capture_reviews SET {key} = ? WHERE meal_id = ?",
                         (json.dumps(value) if key in ("estimate", "portions", "suggestions", "draft") else value, meal_id))

    def refresh_portion_review(meal_id):
        review = review_of(meal_id)
        phases = {row[0] for row in db().execute("SELECT phase FROM captures WHERE meal_id = ?", (meal_id,))}
        if review.get("served_empty"):
            estimate = {"status": "empty before meal"}
        elif review.get("cleared_empty"):
            estimate = {"status": "empty after meal"}
        elif not {"served", "cleared"} <= phases:
            estimate = {"status": "waiting for leftovers"}
        else:
            try:
                import cv2
                from plate_items import review_pair
                estimate = review_pair(centre_frame(cv2, meal_id, "served"), centre_frame(cv2, meal_id, "cleared"))
            except (OSError, ValueError, ImportError) as error:
                estimate = {"status": "uncertain", "note": str(error)}
            except cv2.error as error:
                estimate = {"status": "uncertain", "note": str(error)}
        review_set(meal_id, estimate=estimate)
        db().commit()

    def recognize_foods(meal_id, image, food_id, rid):
        catalog = load_foods(app.config["FOODS"])
        names = [food["name"] for food in catalog]
        if not names:
            raise ValueError("food list is empty")
        diagnostics = [] if app.config["LOG_FOOD_RECOGNITION"] else None
        options = {"diagnostics": diagnostics} if diagnostics is not None else {}
        personalized = []
        if app.config["FOOD_RECOGNIZER"] == "legacy":
            foods, review = food_id.identify(image, names, **options), False
        else:
            from food_recognition import identify_whole
            if db().execute("SELECT 1 FROM food_memory WHERE resident_id = ? LIMIT 1", (rid,)).fetchone():
                def compare(embedding, encoder):
                    try:
                        personalized.extend(food_memory.suggest(db(), rid, embedding, encoder,
                                                              {food["id"] for food in food_catalog()}))
                    except (OSError, ValueError, sqlite3.Error):
                        app.logger.exception("Food memory lookup failed for %s", meal_id)
                foods, review = identify_whole(image, names, on_embedding=compare, **options)
            else:
                foods, review = identify_whole(image, names, **options)
        return foods, review, personalized, diagnostics, len(names)

    def log_recognition(meal_id, source, image, food_id, foods, pending, diagnostics, candidate_count):
        if diagnostics is not None:
            app.logger.info("Food recognition %s", json.dumps({
                "meal_id": meal_id,
                "source": source,
                "image_size": [image.shape[1], image.shape[0]],
                "model": food_id.MODEL,
                "recognizer": app.config["FOOD_RECOGNIZER"],
                "candidate_count": candidate_count,
                "scores": diagnostics,
                "result": foods,
                "needs_confirmation": pending,
            }))

    def identify_served(meal_id, cv2, food_id):
        previous = analysis_data(meal_id) or {}
        save_analysis(meal_id, "identifying", needs_confirmation=bool(previous.get("needs_confirmation")),
                      foods=previous.get("foods"), items=previous.get("items"))
        image = centre_frame(cv2, meal_id, "served")
        capture = db().execute("SELECT resident_id, source FROM captures WHERE meal_id = ? AND phase = 'served'",
                               (meal_id,)).fetchone()
        rid = capture["resident_id"] if capture else None
        if rid is None and app.config["FOOD_RECOGNIZER"] != "legacy":
            rid = profile_id()
        foods, review, personalized, diagnostics, count = recognize_foods(meal_id, image, food_id, rid)
        if app.config["FOOD_RECOGNIZER"] != "legacy":
            if capture and capture["resident_id"] is None:
                db().execute("UPDATE captures SET resident_id = ? WHERE meal_id = ?", (rid, meal_id))
            review_set(meal_id, suggestions=personalized)
        if not foods:
            raise ValueError("no food identified")
        pending = review or bool(review_of(meal_id).get("draft"))
        log_recognition(meal_id, capture["source"] if capture else None, image, food_id, foods, pending,
                        diagnostics, count)
        save_analysis(meal_id, "identified", foods=foods, needs_confirmation=pending,
                      items=previous.get("items") if review else None)
        return (None if pending else foods), image

    def item_regions(image, clusters, plate_items):
        plate_view, _method = plate_items.view(image)
        n = plate_view.shape[0]
        regions = []
        for item in clusters:
            cx, cy = n / 2 + item["x"] * 1000, n / 2 - item["y"] * 1000
            x, y = int(round(cx)), int(round(cy))
            regions.append(plate_view[max(0, y - 40):min(n, y + 40), max(0, x - 40):min(n, x + 40)])
        return regions

    def nutrition_totals(items):
        return {"grams": sum(item["grams"] for item in items), "kcal": sum(item["kcal"] for item in items),
                "protein_g": round(sum(item["protein_g"] for item in items), 1),
                "carbs_g": round(sum(item["carbs_g"] for item in items), 1),
                "fat_g": round(sum(item["fat_g"] for item in items), 1)}

    def single_food_photo_weight(image, food, items_on_plate):
        if food["name"].casefold() == "apple":
            from apple_portion import grams_from_marker
            grams = grams_from_marker(image)
            if grams is not None:
                return grams, "apple marker"
        if food["g_per_cm2"]:
            regions = items_on_plate(image, 1)
            if regions:
                return regions[0]["area_cm2"] * food["g_per_cm2"], regions[0]["method"]
        return None, None

    def photo_weights(image, foods, plate_items, food_id=None):
        from marker_portion import food_footprints

        names = list(foods)
        footprints = food_footprints(image)
        if footprints is not None:
            if len(footprints) != len(names):
                return {}, "overhead marker"
            assigned = names if len(names) == 1 else food_id.classify_regions(
                [region["image"] for region in footprints], names)
            if set(assigned) != set(names):
                return {}, "overhead marker"
            return {name: region["area_cm2"] * foods[name]["g_per_cm2"]
                    for name, region in zip(assigned, footprints)
                    if foods[name]["g_per_cm2"]}, "overhead marker"
        if len(names) == 1:
            name, = names
            grams, method = single_food_photo_weight(image, foods[name], plate_items.items_on_plate)
            return ({name: grams}, method) if grams is not None else ({}, None)

        clusters = plate_items.items_on_plate(image, len(names))
        if not clusters:
            return {}, None
        assigned = food_id.classify_regions(item_regions(image, clusters, plate_items), names)
        grouped = {}
        for cluster, name in zip(clusters, assigned):
            density = foods[name.casefold()]["g_per_cm2"]
            if density is not None:
                key = name.casefold()
                grouped[key] = grouped.get(key, 0.0) + float(cluster["area_cm2"]) * density
        return grouped, clusters[0]["method"]

    def served_weights(image, foods, food_id, plate_items):
        import cv2

        catalog = {food["name"].casefold(): food for food in load_foods(app.config["FOODS"])}
        names = [food["name"] for food in foods]
        try:
            grouped, method = photo_weights(image, {name.casefold(): catalog[name.casefold()] for name in names},
                                            plate_items, food_id)
        except (ValueError, cv2.error):
            grouped, method = {}, None
        grouped = {name: grams for name, grams in grouped.items() if math.isfinite(grams) and grams > 0}
        return catalog, names, grouped, method

    def serving_weight(food):
        return next((weight for weight in (food.get("serving_g"), food.get("estimated_serving_g"))
                     if weight is not None and math.isfinite(weight) and weight > 0), None)

    def button_served_item(food, grams, basis):
        if grams is None:
            grams = serving_weight(food)
            if grams is None and food["id"].startswith("legacy:") and os.path.isfile(app.config["INDB"]):
                name = food["name"].casefold()
                candidates = {serving_weight(entry) for entry in meal_catalog.indb_catalog(app.config["INDB"])
                              if name in (entry["name"].casefold(), entry["alias"].casefold())}
                candidates.discard(None)
                if len(candidates) == 1:
                    grams = candidates.pop()
            basis = "serving" if grams is not None else None
        if grams is None:
            return dict(name=food["name"], food_id=food["id"], grams=None, quantity=None, eaten_pct=None,
                        kcal=None, protein_g=None, carbs_g=None, fat_g=None)
        return dict(meal_catalog.portion(food, grams), quantity=basis, eaten_pct=None)

    def save_button_estimate(meal_id, foods, items):
        complete = all(item["grams"] is not None for item in items)
        save_analysis(meal_id, "identified", foods=foods, items=items,
                      method="served_estimate" if complete else "unavailable",
                      needs_confirmation=not complete, commit=False)

    def reconcile_button_estimates():
        d = db()
        with d:
            d.execute("BEGIN IMMEDIATE")
            jobs = d.execute(
                """SELECT a.meal_id, a.foods, a.items
                   FROM analyses a JOIN esp32_upload_jobs j ON j.capture_id = a.meal_id
                   JOIN captures c ON c.meal_id = a.meal_id AND c.phase = 'served'
                   JOIN residents r ON r.id = c.resident_id AND r.id = j.resident_id
                   LEFT JOIN capture_reviews cr ON cr.meal_id = a.meal_id
                   LEFT JOIN meals m ON m.capture_id = a.meal_id
                   WHERE j.status = 'done' AND c.source = ? AND a.status = 'identified'
                     AND a.method = 'unavailable' AND a.needs_confirmation = 1
                     AND m.id IS NULL AND coalesce(cr.served_empty, 0) = 0
                     AND coalesce(cr.draft, '[]') = '[]'""", (esp32_queue.SOURCE,),
            ).fetchall()
            if not jobs:
                return
            catalog = {f["id"]: f for f in meal_catalog.legacy_catalog(load_foods(app.config["FOODS"]))}
            for row in jobs:
                foods, previous = json.loads(row["foods"] or "[]"), json.loads(row["items"] or "[]")
                if not foods or len(foods) != len(previous):
                    continue
                food_ids = ["legacy:" + item["name"].casefold() for item in previous]
                if any(food_id not in catalog for food_id in food_ids):
                    continue
                items = [button_served_item(catalog[food_id], item["grams"], item["quantity"])
                         for food_id, item in zip(food_ids, previous)]
                if all(item["grams"] is not None for item in items):
                    save_button_estimate(row["meal_id"], foods, items)

    def analyse_served(meal_id, image, foods, food_id, plate_items, previous_items=None):
        catalog, names, grouped, method = served_weights(image, foods, food_id, plate_items)
        items = []
        for name in names:
            food = catalog[name.casefold()]
            grams = grouped.get(name.casefold(), food["serving_g"])
            values = nutrition(food, grams, round_estimate=name.casefold() in grouped)
            items.append({"name": name.capitalize(), **values,
                          "quantity": method if name.casefold() in grouped else "serving", "eaten_pct": 100.0})
        totals = nutrition_totals(items)
        label = ", ".join(name.capitalize() for name in names)
        served = db().execute("SELECT resident_id, label, created FROM captures "
                              "WHERE meal_id = ? AND phase = 'served'", (meal_id,)).fetchone()
        meal = db().execute("SELECT * FROM meals WHERE capture_id = ?", (meal_id,)).fetchone()
        eaten_pct = 100.0
        if meal and meal["source"] == "camera" and previous_items:
            recorded_items = db().execute("SELECT name, grams, quantity, eaten_pct FROM meal_items "
                                          "WHERE meal_id = ? ORDER BY id", (meal["id"],)).fetchall()
            fields = ("name", "grams", "quantity")
            if [tuple(row[key] for key in fields) for row in recorded_items] == [
                tuple(item.get(key) for key in fields) for item in previous_items
            ]:
                # Refresh linked estimates without discarding an existing intake measurement.
                recorded_pct = meal_intake(meal["served_g"], meal["left_g"])["eaten_pct"]
                shares = {row["name"].casefold(): row["eaten_pct"] for row in recorded_items}
                for item in items:
                    item["eaten_pct"] = shares.get(item["name"].casefold(), recorded_pct)
                eaten_g = sum(item["grams"] * item["eaten_pct"] / 100 for item in items)
                eaten_pct = 100 * eaten_g / totals["grams"]
                db().execute("UPDATE meals SET label = ?, served_g = ?, left_g = ? WHERE id = ?",
                             ((served and served["label"]) or label, totals["grams"],
                              totals["grams"] - eaten_g, meal["id"]))
                db().execute("DELETE FROM meal_items WHERE meal_id = ?", (meal["id"],))
                insert_meal_items(meal["id"], items)
        save_analysis(meal_id, "done", foods=foods, items=items, method=method if grouped else "serving", eaten_pct=eaten_pct,
                      protein_g=totals["protein_g"], kcal=totals["kcal"], carbs_g=totals["carbs_g"],
                      fat_g=totals["fat_g"], grams=totals["grams"])
        if served and meal is None:
            rid = served["resident_id"] if served["resident_id"] is not None else profile_id()
            if served["resident_id"] is None:
                db().execute("UPDATE captures SET resident_id = ? WHERE meal_id = ?", (rid, meal_id))
            try:
                record_meal(rid, served["created"][:16], served["label"] or label, totals["grams"], 0, "camera",
                            items, capture_id=meal_id)
            except sqlite3.IntegrityError:
                db().rollback()

    def analyse_leftovers(meal_id, served_image, cleared_image, food_id, plate_items):
        meal = db().execute("SELECT * FROM meals WHERE capture_id = ? ORDER BY id LIMIT 1", (meal_id,)).fetchone()
        if meal is None or meal["source"] in ("scale", "manual"):
            return
        item_rows = db().execute("SELECT * FROM meal_items WHERE meal_id = ? ORDER BY id", (meal["id"],)).fetchall()
        if not item_rows:
            return
        r = resident(meal["resident_id"])
        resident_meals, resident_rows = meals_of(r["id"])
        prior_meals = [entry for entry, row in zip(resident_meals, resident_rows) if row["id"] != meal["id"]]
        low_intake_before = low_intake_alert(prior_meals, r["low_pct"], r["streak"])
        current = analysis_data(meal_id) or {}
        names = [food["name"] for food in current.get("foods") or item_rows]
        save_analysis(meal_id, "analysing", foods=current.get("foods"), items=current.get("items"),
                      method=current.get("method"), eaten_pct=current.get("eaten_pct"),
                      protein_g=current.get("protein_g"), kcal=current.get("kcal"),
                      carbs_g=current.get("carbs_g"), fat_g=current.get("fat_g"), grams=current.get("grams"))
        try:
            clusters = plate_items.items_eaten(served_image, cleared_image, len(names))
            assigned = food_id.classify_regions(item_regions(served_image, clusters, plate_items), names)
            grouped = {}
            for cluster, name in zip(clusters, assigned):
                area = max(0.0, float(cluster["served_cm2"]))
                if area:
                    entry = grouped.setdefault(name.casefold(), {"area": 0.0, "eaten": 0.0})
                    entry["area"] += area
                    entry["eaten"] += area * min(max(float(cluster["eaten_pct"]), 0.0), 100.0)
            area = sum(entry["area"] for entry in grouped.values())
            if not area:
                raise ValueError("too little food found in the served photo")
            eaten_pct = sum(entry["eaten"] for entry in grouped.values()) / area
            eaten_by_name = {name: entry["eaten"] / entry["area"] for name, entry in grouped.items()}
            method = clusters[0].get("method", "mat")
        except ValueError:
            result = plate_items.plate_eaten(served_image, cleared_image)
            eaten_pct = float(result["eaten_pct"])
            eaten_by_name = {}
            method = result["method"]
        items = []
        for row in item_rows:
            item = dict(row)
            item["eaten_pct"] = round(eaten_by_name.get(row["name"].casefold(), eaten_pct), 1)
            items.append({key: item[key] for key in
                          ("name", "grams", "kcal", "protein_g", "carbs_g", "fat_g", "quantity", "eaten_pct")})
        if all(item["grams"] is not None for item in items):
            total_grams = sum(float(item["grams"]) for item in items)
            if total_grams > 0:
                eaten_pct = sum(float(item["grams"]) * item["eaten_pct"] for item in items) / total_grams
            left_g = meal["served_g"] * (1 - eaten_pct / 100)
        else:
            left_g = meal["served_g"] * (1 - eaten_pct / 100)
        db().execute("UPDATE meals SET left_g = ? WHERE id = ?",
                     (left_g, meal["id"]))
        for item in items:
            db().execute("UPDATE meal_items SET eaten_pct = ? WHERE meal_id = ? AND lower(name) = lower(?)",
                         (item["eaten_pct"], meal["id"], item["name"]))
        save_low_intake_alert(r, low_intake_before, datetime.now().isoformat(timespec="seconds"))
        current_items = current.get("items") or items
        updated = {item["name"].casefold(): item for item in items}
        current_items = [{**item, "eaten_pct": updated.get(item["name"].casefold(), item)["eaten_pct"]}
                         for item in current_items]
        save_analysis(meal_id, "done", foods=current.get("foods"), items=current_items,
                      method=method, eaten_pct=eaten_pct, protein_g=current.get("protein_g"),
                      kcal=current.get("kcal"), carbs_g=current.get("carbs_g"), fat_g=current.get("fat_g"),
                      grams=current.get("grams"))
        return eaten_pct

    def analyse_locked(meal_id, phase, force=False):
        button_capture = esp32_queue.CAPTURE_ID.fullmatch(meal_id)
        if phase == "served" and button_capture:
            return  # The button worker records recognition for review.
        if phase == "cleared" and (button_capture or not app.config["LEGACY_PORTION"] or capture_is_manual(meal_id)):
            refresh_portion_review(meal_id)
            return
        if db().execute("SELECT 1 FROM meals WHERE capture_id = ? AND source IN ('manual', 'scale')",
                        (meal_id,)).fetchone() or review_of(meal_id).get("served_empty"):
            return
        tools = analysis_tools()
        if tools is None:
            previous = analysis_data(meal_id) or {}
            save_analysis(meal_id, "unavailable", foods=previous.get("foods"), items=previous.get("items"),
                          error=unavailable_message, needs_confirmation=bool(previous.get("needs_confirmation")))
            return
        cv2, food_id, plate_items = tools
        if phase == "served":
            current = analysis_data(meal_id)
            if not force and current and current["status"] == "done":
                return
            foods, image = identify_served(meal_id, cv2, food_id)
            if foods:
                analyse_served(meal_id, image, foods, food_id, plate_items,
                               previous_items=current.get("items") if current and force else None)
        elif phase == "cleared":
            if (analysis_data(meal_id) or {}).get("needs_confirmation"):
                return
            if db().execute("SELECT 1 FROM meals WHERE capture_id = ?", (meal_id,)).fetchone() is None:
                return
            analyse_leftovers(meal_id, centre_frame(cv2, meal_id, "served"),
                              centre_frame(cv2, meal_id, "cleared"), food_id, plate_items)

    def save_analysis_error(meal_id, error):
        previous = analysis_data(meal_id)
        save_analysis(meal_id, "error", foods=previous.get("foods") if previous else None,
                      items=previous.get("items") if previous else None,
                      method=previous.get("method") if previous else None,
                      eaten_pct=previous.get("eaten_pct") if previous else None,
                      protein_g=previous.get("protein_g") if previous else None, error=str(error),
                      kcal=previous.get("kcal") if previous else None,
                      carbs_g=previous.get("carbs_g") if previous else None,
                      fat_g=previous.get("fat_g") if previous else None,
                      grams=previous.get("grams") if previous else None,
                      needs_confirmation=bool(previous and previous["needs_confirmation"]))

    def analyse(meal_id, phase):
        try:
            with analysis_lock(meal_id):
                analyse_locked(meal_id, phase)
        except Exception as error:
            app.logger.exception("Food analysis failed for capture %s", meal_id)
            try:
                save_analysis_error(meal_id, error)
            except Exception:
                app.logger.exception("Could not save food analysis error for capture %s", meal_id)

    def reanalyse(meal_id):
        if not app.config["LEGACY_PORTION"]:
            try:
                with analysis_lock(meal_id):
                    analyse_locked(meal_id, "served", force=True)
                    refresh_portion_review(meal_id)
            except Exception as error:
                app.logger.exception("Food analysis failed for capture %s", meal_id)
                save_analysis_error(meal_id, error)
            return
        try:
            with analysis_lock(meal_id):
                if db().execute("SELECT 1 FROM meals WHERE capture_id = ? AND source IN ('scale', 'manual')",
                                (meal_id,)).fetchone():
                    return
                tools = analysis_tools()
                if tools is None:
                    previous = analysis_data(meal_id) or {}
                    save_analysis(meal_id, "unavailable", foods=previous.get("foods"), items=previous.get("items"),
                                  error=unavailable_message, needs_confirmation=bool(previous.get("needs_confirmation")))
                    return
                cv2, food_id, plate_items = tools
                previous = analysis_data(meal_id) or {}
                foods, image = identify_served(meal_id, cv2, food_id)
                if not foods:
                    return
                analyse_served(meal_id, image, foods, food_id, plate_items,
                               previous_items=previous.get("items"))
                if db().execute("SELECT 1 FROM captures WHERE meal_id = ? AND phase = 'cleared'",
                                (meal_id,)).fetchone():
                    analyse_leftovers(meal_id, centre_frame(cv2, meal_id, "served"),
                                      centre_frame(cv2, meal_id, "cleared"), food_id, plate_items)
        except Exception as error:
            app.logger.exception("Food analysis failed for capture %s", meal_id)
            try:
                save_analysis_error(meal_id, error)
            except Exception:
                app.logger.exception("Could not save food analysis error for capture %s", meal_id)

    def start_analysis_thread(meal_id, target, *args):
        key = (meal_id, target.__name__, args)
        with pending_analyses_lock:
            if key in pending_analyses:
                return
            pending_analyses.add(key)

        def run():
            try:
                with app.app_context():
                    target(meal_id, *args)
            finally:
                with pending_analyses_lock:
                    pending_analyses.discard(key)

        try:
            threading.Thread(target=run, daemon=True).start()
        except Exception as error:
            with pending_analyses_lock:
                pending_analyses.discard(key)
            app.logger.exception("Could not start food analysis for capture %s", meal_id)
            try:
                save_analysis_error(meal_id, error)
            except Exception:
                app.logger.exception("Could not save food analysis error for capture %s", meal_id)

    def dispatch_analysis(meal_id, phase):
        mode = app.config.get("ANALYSE", "thread")
        if mode == "off":
            return
        if mode == "sync":
            analyse(meal_id, phase)
            return
        start_analysis_thread(meal_id, analyse, phase)

    def dispatch_reanalysis(meal_id):
        mode = app.config.get("ANALYSE", "thread")
        if mode == "off":
            return
        if mode == "sync":
            reanalyse(meal_id)
            return
        start_analysis_thread(meal_id, reanalyse)

    def publish_button_capture(job, jpeg, size):
        meal_id = job["capture_id"]
        folder = Path(capture_folder(meal_id, "served"))
        if not folder.exists():
            folder.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=folder.parent) as staging:
                meta = glasses_client.save_meal_phase(
                    staging, meal_id, "served",
                    {"burst_id": 0, "firmware": esp32_queue.SOURCE, "framesize": size}, [jpeg],
                )
                meta["time_utc"] = job["received_at"]
                staged = Path(staging) / meal_id / "served"
                (staged / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
                staged.rename(folder)
        else:
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            if meta["fw"] != esp32_queue.SOURCE or meta["meal_id"] != meal_id:
                raise ValueError("The capture folder belongs to a different source.")
        store_capture(meta, job["resident_id"], "", esp32_queue.SOURCE, replace=False, commit=False)

    def process_button_upload(job):
        meal_id = job["capture_id"]
        jpeg = size = error = None
        foods, personalized, items = [], [], []
        status = "identified"
        try:
            jpeg = Path(job["image_path"]).read_bytes()
            with Image.open(io.BytesIO(jpeg)) as photo:
                size = f"{photo.width}x{photo.height}"
            tools = analysis_tools()
            if tools is None:
                status, error = "unavailable", unavailable_message
            else:
                cv2, food_id, plate_items = tools
                image = cv2.imread(job["image_path"])
                if image is None:
                    raise ValueError("Could not decode the button capture.")
                foods, uncertain, personalized, diagnostics, count = recognize_foods(
                    meal_id, image, food_id, job["resident_id"],
                )
                if foods and not uncertain:
                    catalog, names, weights, basis = served_weights(image, foods, food_id, plate_items)
                    entries = meal_catalog.legacy_catalog(catalog[name.casefold()] for name in names)
                    for name, entry in zip(names, entries):
                        key = name.casefold()
                        grams = nutrition(catalog[key], weights[key])["grams"] if key in weights else None
                        items.append(button_served_item(entry, grams, basis))
                elif not foods:
                    error = "No food identified. Review the saved photo."
                pending = not items or any(item["grams"] is None for item in items)
                log_recognition(meal_id, esp32_queue.SOURCE, image, food_id, foods, pending, diagnostics, count)
        except Exception as exc:
            app.logger.exception("Button capture analysis failed for %s", meal_id)
            status, error = "error", str(exc) or type(exc).__name__

        def publish():
            if jpeg is None:
                return
            publish_button_capture(job, jpeg, size)
            review = review_of(meal_id)
            if (review.get("served_empty")
                    or db().execute("SELECT 1 FROM meals WHERE capture_id = ?", (meal_id,)).fetchone()):
                return
            review_set(meal_id, suggestions=personalized)
            if status == "identified" and items:
                save_button_estimate(meal_id, foods, items)
            else:
                save_analysis(meal_id, status, foods=foods, error=error, needs_confirmation=True, commit=False)

        # A no-match result is a completed review item. Runtime or model failures can be retried.
        failure = error if status in {"error", "unavailable"} else None
        try:
            esp32_queue.finish(db(), job["upload_id"], job["claim_token"], error=failure, publish=publish)
        except (OSError, ValueError, sqlite3.Error) as exc:
            app.logger.exception("Could not publish button capture %s", meal_id)
            esp32_queue.finish(db(), job["upload_id"], job["claim_token"], error=str(exc))

    worker_stop = threading.Event()
    worker_thread = None

    def run_button_worker():
        estimates_reconciled = False
        while not worker_stop.is_set():
            try:
                with app.app_context():
                    if not estimates_reconciled:
                        reconcile_button_estimates()
                        estimates_reconciled = True
                    job = claim_esp32_upload()
                    if job is not None:
                        with esp32_queue.keep_lease(app, job):
                            process_button_upload(job)
                        continue
            except Exception:
                app.logger.exception("Could not process the ESP32 upload queue")
            worker_stop.wait(0.5)

    def start_button_worker():
        nonlocal worker_thread
        if worker_thread is None or not worker_thread.is_alive():
            worker_stop.clear()
            worker_thread = threading.Thread(target=run_button_worker, name="esp32-upload-worker", daemon=True)
            worker_thread.start()

    def stop_button_worker():
        worker_stop.set()
        if worker_thread is not None:
            worker_thread.join()

    def capture_rows(rid=None, *, include_unassigned=False):
        sync_captures()
        q = ("SELECT c.*, r.id AS owner_id, r.name AS resident, linked.served_g AS recorded_served_g, "
             "linked.left_g AS recorded_left_g, linked.source AS recorded_source, "
             "linked.id IS NOT NULL AND (NOT EXISTS (SELECT 1 FROM meal_items WHERE meal_id = linked.id) "
             "OR EXISTS (SELECT 1 FROM meal_items WHERE meal_id = linked.id "
             "AND (grams IS NULL OR eaten_pct IS NULL))) AS recorded_incomplete, "
             "a.updated AS analysis_updated, a.status AS analysis_status, "
             "a.foods AS analysis_foods, a.items AS analysis_items, a.method AS analysis_method, "
             "a.eaten_pct AS analysis_eaten_pct, a.protein_g AS analysis_protein_g, a.kcal AS analysis_kcal, "
             "a.carbs_g AS analysis_carbs_g, a.fat_g AS analysis_fat_g, a.grams AS analysis_grams, "
             "a.error AS analysis_error, a.needs_confirmation, cr.estimate AS portion_review, cr.served_empty "
             "FROM captures c LEFT JOIN meals linked ON linked.capture_id = c.meal_id "
             "LEFT JOIN residents r ON r.id = coalesce(c.resident_id, linked.resident_id) "
             "LEFT JOIN analyses a ON a.meal_id = c.meal_id "
             "LEFT JOIN capture_reviews cr ON cr.meal_id = c.meal_id")
        if rid is not None:
            q += " WHERE r.id = ?"
            if include_unassigned:
                q += " OR (c.resident_id IS NULL AND linked.id IS NULL AND c.source <> 'esp32-button')"
        q += " ORDER BY c.created DESC"
        meals = {}
        for c in db().execute(q, (rid,) if rid else ()):
            m = meals.setdefault(c["meal_id"], {"meal_id": c["meal_id"], "resident": None, "resident_id": None,
                                                "label": "", "created": c["created"], "recorded": None,
                                                "analysis": None})
            urls = frame_urls(c["meal_id"], c["phase"])
            m[c["phase"]] = dict(c, thumb=urls[len(urls) // 2] if urls else None)
            if c["portion_review"]:
                m["portion_review"] = json.loads(c["portion_review"])
            if c["recorded_served_g"] is not None:
                m["recorded"] = meal_intake(c["recorded_served_g"], c["recorded_left_g"]).get("eaten_pct")
            if c["recorded_source"] == "manual":
                m["analysis"] = {"status": "done", "method": "manual", "items": [], "foods": []}
            elif c["analysis_status"] is not None:
                status = c["analysis_status"]
                method = c["analysis_method"]
                if status == "identified" and method == "served_estimate":
                    status = "served_estimate"
                elif status == "identified" and c["needs_confirmation"]:
                    status = "weight_required" if method == "unavailable" else "confirmation_required"
                m["analysis"] = {"updated": c["analysis_updated"],
                                 "status": status,
                                 "foods": json.loads(c["analysis_foods"]) if c["analysis_foods"] else [],
                                 "items": json.loads(c["analysis_items"]) if c["analysis_items"] else [],
                                 "method": None if method == "unavailable" else method, "eaten_pct": c["analysis_eaten_pct"],
                                 "protein_g": c["analysis_protein_g"], "kcal": c["analysis_kcal"],
                                 "carbs_g": c["analysis_carbs_g"], "fat_g": c["analysis_fat_g"],
                                 "grams": c["analysis_grams"], "error": c["analysis_error"]}
                if status == "served_estimate":
                    for key in ("grams", "kcal", "protein_g", "carbs_g", "fat_g"):
                        m["analysis"][key] = meal_catalog.total(m["analysis"]["items"], key)
            m["resident"] = m["resident"] or c["resident"]
            m["resident_id"] = m["resident_id"] or c["owner_id"]
            m["label"] = m["label"] or c["label"]
        return sorted(meals.values(), key=lambda m: m["created"], reverse=True)

    @app.get("/capture")
    def capture():
        rid = request.args.get("resident_id", type=int)
        if rid is not None:
            resident(rid)
        target = request.args.get("leftovers_for", "")
        resumed = db().execute("SELECT meal_id, label FROM captures WHERE meal_id = ? AND phase = 'served'",
                               (target,)).fetchone() if target else None
        if target and resumed is None:
            abort(404)
        return render_template("capture.html", today=now(), glasses=app.config["GLASSES"], resident_id=rid,
                               burst_frames=13, burst_gap_ms=350, captures=capture_rows(), resumed=dict(resumed) if resumed else {},
                               legacy_portion=app.config["LEGACY_PORTION"], analysis_enabled=app.config["ANALYSE"] != "off",
                               store=os.path.abspath(app.config["MEALS"]))

    @app.get("/capture/table")
    def capture_table():
        return render_template("_captures.html", captures=capture_rows())

    @app.get("/api/captures")
    def api_captures():
        return jsonify(capture_rows())

    def manual_items(form, catalog, review=None, saved=None):
        ids = form.getlist("food_id")
        if not 1 <= len(ids) <= 100:
            raise ValueError("Enter between one and 100 food items.")
        if any(food_id not in catalog for food_id in ids):
            raise ValueError("Select each food from the catalog.")
        portions = portion_review.quantities(form, len(ids), (review or {}).get("estimate", {}), saved)
        if review and review.get("cleared_empty") and any((part["remaining_g"] or 0) > 0 for part in portions):
            raise ValueError("Clear the empty leftovers confirmation before entering remaining food.")
        return [meal_catalog.portion(catalog[food_id], part["consumed_g"])
                for food_id, part in zip(ids, portions)], portions

    @app.post("/api/meals/micronutrient-preview")
    def micronutrient_preview():
        try:
            items, _ = manual_items(request.form, {food["id"]: food for food in food_catalog()})
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(items=[item["micronutrients"] for item in items],
                       total=meal_catalog.micronutrient_totals(items))

    @app.get("/capture/m/<meal_id>/portion-estimate")
    def capture_portion_estimate(meal_id):
        if not MEAL_ID.fullmatch(meal_id):
            abort(404)
        food_id = request.args.get("food_id", "")
        if food_id.startswith("legacy:"):
            name = food_id.removeprefix("legacy:")
            food = next((f for f in load_foods(app.config["FOODS"]) if f["name"].casefold() == name), None)
            if food:
                import cv2
                import plate_items
                try:
                    weights, method = photo_weights(centre_frame(cv2, meal_id, "served"), {name: food}, plate_items)
                    if name in weights:
                        return jsonify(grams=nutrition(food, weights[name])["grams"], method=method)
                except (OSError, ValueError, cv2.error):
                    pass
        return jsonify(grams=None)

    def meal_editor_context(*, capture=None, meal=None, items=(), suggestions=(), preferred_food=None):
        catalog = food_catalog()
        by_id = {food["id"]: food for food in catalog}
        label = (meal or capture)["label"] if meal or capture else ""
        initial = []
        review = review_of(capture["meal_id"]) if capture else {}
        if review.get("suggestions"):
            current = {row[0] for row in db().execute("SELECT food_id FROM food_memory WHERE resident_id = ?",
                                                     (capture["resident_id"],))}
            review["suggestions"] = [food for food in review["suggestions"]
                                     if food["id"] in current and food["id"] in by_id]
        saved_portions = review.get("portions", [])
        if preferred_food in by_id:
            initial.append({"id": preferred_food})
        elif not meal and review.get("draft"):
            initial = review["draft"]
        else:
            for index, item in enumerate(items):
                food_id = item["food_id"] or "legacy:" + item["name"].casefold()
                part = saved_portions[index] if len(saved_portions) == len(items) else {}
                weights = portion_review.saved_quantity(item, part)
                initial.append({"id": food_id, "name": item["name"], "item_id": item["id"],
                                **({**weights, "grams": weights["consumed_g"]} if weights else {})})
            if initial and label == ", ".join(item["name"] for item in initial):
                label = ""
        if capture and not meal and not initial and label:
            named_foods = [name.strip().casefold() for name in label.split(",")]
            exact = {}
            for food in catalog:
                if food["id"].startswith("legacy:"):
                    for name in (food["name"].casefold(), *food["alias"].split()):
                        exact[name] = food["id"]
            if all(name in exact for name in named_foods):
                initial = [{"id": food_id} for food_id in dict.fromkeys(exact[name] for name in named_foods)]
        if capture and not meal and not initial:
            analysis = analysis_data(capture["meal_id"]) or {}
            if analysis.get("status") == "identified" and analysis.get("method") in ("unavailable", "served_estimate"):
                estimates = ({item["name"].casefold(): item for item in analysis.get("items") or []}
                             if capture["source"] == esp32_queue.SOURCE else {})
                for food in analysis["foods"]:
                    name = food["name"].casefold()
                    food_id = "legacy:" + name
                    if food_id in by_id:
                        item = estimates.get(name, {})
                        row = {"id": food_id}
                        if item:
                            row.update(served_g=item["grams"], method=item["quantity"])
                        initial.append(row)
        return dict(capture=capture, initial=initial, label=label, suggestions=suggestions, review=review,
                    catalog=[{key: value for key, value in food.items() if key != "micronutrients"} for food in catalog])

    @app.route("/r/<int:rid>/meals/new", methods=["GET", "POST"])
    @app.route("/r/<int:rid>/meals/<int:entry_id>/edit", methods=["GET", "POST"])
    @app.route("/capture/m/<meal_id>/manual", methods=["GET", "POST"])
    def manual_meal(rid=None, meal_id=None, entry_id=None):
        d = db()
        capture = linked = None
        with analysis_lock(meal_id) if meal_id else nullcontext():
            if request.method == "POST":
                d.execute("BEGIN IMMEDIATE")
            if meal_id:
                capture = d.execute("SELECT * FROM captures WHERE meal_id = ? AND phase = 'served'",
                                    (meal_id,)).fetchone()
                if capture is None:
                    abort(404)
                if capture["source"] == esp32_queue.SOURCE and capture["resident_id"] is None:
                    abort(409, "Assign this button capture to a resident before recording it.")
                linked = d.execute("SELECT * FROM meals WHERE capture_id = ?", (meal_id,)).fetchone()
                rid = (linked["resident_id"] if linked else capture["resident_id"]) or profile_id(
                    commit=request.method == "GET")
            elif entry_id is not None:
                linked = d.execute("SELECT * FROM meals WHERE id = ? AND resident_id = ? AND capture_id IS NULL",
                                   (entry_id, rid)).fetchone()
                if linked is None:
                    abort(404)
            r = resident(rid)
            if request.method == "POST":
                try:
                    review = review_of(meal_id) if capture else {}
                    if review and review.get("served_empty"):
                        raise ValueError("Clear the empty served plate confirmation before recording food.")
                    by_id = {food["id"]: food for food in food_catalog()}
                    if request.form.get("save_draft") == "yes":
                        if not capture or linked:
                            raise ValueError("A served estimate can only be saved before intake is confirmed.")
                        food_ids = request.form.getlist("food_id")
                        amounts = request.form.getlist("served_weight") or [""] * len(food_ids)
                        if not 1 <= len(food_ids) <= 100 or len(food_ids) != len(amounts) or any(
                            food_id not in by_id for food_id in food_ids
                        ):
                            raise ValueError("Choose the foods served before saving them for later.")
                        draft = [{"id": food_id, "served_g": meal_catalog.number(weight, "Served weight")}
                                 for food_id, weight in zip(food_ids, amounts)]
                        if capture["source"] == esp32_queue.SOURCE:
                            bases = request.form.getlist("portion_basis") or [""] * len(draft)
                            if len(bases) != len(draft):
                                raise ValueError("Enter quantities separately for each food.")
                            served_items = [
                                button_served_item(by_id[row["id"]], row["served_g"],
                                                   basis if basis in SERVED_WEIGHT_ESTIMATES else "manual")
                                for row, basis in zip(draft, bases)
                            ]
                            draft = [dict(id=item["food_id"], served_g=item["grams"], method=item["quantity"])
                                     for item in served_items]
                            save_button_estimate(meal_id, [{"name": item["name"], "score": None}
                                                          for item in served_items], served_items)
                        review_set(meal_id, draft=draft)
                        d.execute("UPDATE captures SET resident_id = coalesce(resident_id, ?), label = ? WHERE meal_id = ?",
                                  (rid, request.form.get("label", "").strip() or capture["label"], meal_id))
                        d.commit()
                        return jsonify(location=url_for("capture_detail", meal_id=meal_id))
                    saved = None
                    current_items = []
                    item_ids = request.form.getlist("meal_item_id")
                    if linked and item_ids:
                        current_items = d.execute("SELECT * FROM meal_items WHERE meal_id = ? ORDER BY id",
                                                  (linked["id"],)).fetchall()
                        prior = review.get("portions", [])
                        current_weights = {
                            str(item["id"]): portion_review.saved_quantity(
                                item, prior[index] if len(prior) == len(current_items) else None)
                            for index, item in enumerate(current_items)
                        }
                        used_ids = [item_id for item_id in item_ids if item_id]
                        if (len(item_ids) != len(request.form.getlist("food_id"))
                                or len(used_ids) != len(set(used_ids))
                                or any(item_id not in current_weights for item_id in used_ids)):
                            raise ValueError("This meal has changed. Reopen the entry and try again.")
                        saved = [current_weights.get(item_id) for item_id in item_ids]
                    items, portions = manual_items(request.form, by_id, review, saved)
                    # Label and time edits preserve the saved nutrient snapshot and weights.
                    same_standalone_foods = (
                        entry_id is not None and saved is not None and len(items) == len(current_items)
                        and all(str(old["id"]) == item_id and previous is not None
                                and item["food_id"] == (old["food_id"] or "legacy:" + old["name"].casefold())
                                and all(math.isclose(part[key], previous[key], abs_tol=1e-6)
                                        if part[key] is not None and previous[key] is not None else part[key] == previous[key]
                                        for key in ("served_g", "remaining_g", "consumed_g"))
                                for old, item_id, item, part, previous in zip(current_items, item_ids, items, portions, saved))
                    )
                    if capture and capture["source"] == esp32_queue.SOURCE:
                        for part, basis in zip(portions, request.form.getlist("portion_basis")):
                            if part["served_g"] is not None and basis in SERVED_WEIGHT_ESTIMATES:
                                part["served_basis"] = basis
                    remember = request.form.get("remember_food") == "yes"
                    if remember and (not capture or len(items) != 1):
                        raise ValueError("Only a photo confirmed to show one food can be remembered.")
                    if capture:
                        served_at = linked["served_at"] if linked else capture["created"]
                    else:
                        try:
                            served_at = datetime.strptime(request.form.get("served_at", ""), "%Y-%m-%dT%H:%M")
                        except ValueError:
                            raise ValueError("Enter the meal date and time.") from None
                        served_at = served_at.isoformat(timespec="minutes")
                        if linked and served_at == linked["served_at"][:16]:
                            served_at = linked["served_at"]
                    label = request.form.get("label", "").strip() or ", ".join(item["name"] for item in items)
                    files = [upload for upload in request.files.getlist("photos") if upload.filename]
                    if len(files) > 8 or ((capture or linked) and files):
                        raise ValueError("A new manual meal accepts up to eight photos.")
                    photos = read_meal_photos(files)
                except ValueError as error:
                    return jsonify(error=str(error)), 400
                grams = sum(item["grams"] for item in items)
                served_grams = sum(part["served_g"] if part["served_g"] is not None else
                                   part["consumed_g"] + (part["remaining_g"] or 0) for part in portions)
                uneaten_grams = max(0.0, round(served_grams - grams, 6))
                photo_dir = None
                message = None
                try:
                    if photos:
                        meal_id = "manual-" + uuid4().hex
                        photo_dir = os.path.join(app.config["MEALS"], meal_id)
                        meta = glasses_client.save_meal_phase(app.config["MEALS"], meal_id, "served",
                                                             {"burst_id": 0, "firmware": "manual-upload"}, photos)
                        store_capture(meta, rid, label, "upload", commit=False)
                    elif capture:
                        d.execute("UPDATE captures SET resident_id = coalesce(resident_id, ?), label = ? WHERE meal_id = ?",
                                  (rid, label, meal_id))
                        previous = review.get("portions", [])
                        old_ids = [row[0] for row in d.execute("SELECT food_id FROM meal_items WHERE meal_id = ? ORDER BY id",
                                                              (linked["id"],))] if linked else []
                        if old_ids == [item["food_id"] for item in items] and len(previous) == len(portions):
                            for old, part in zip(previous, portions):
                                if all(old[key] == part[key] for key in ("served_g", "remaining_g", "consumed_g")):
                                    part["method"] = old["method"]
                                    if old.get("served_basis"):
                                        part.setdefault("served_basis", old["served_basis"])
                        if len(items) == 1:
                            d.execute("DELETE FROM food_memory WHERE capture_id = ? AND food_id != ?",
                                      (meal_id, items[0]["food_id"]))
                        else:
                            d.execute("DELETE FROM food_memory WHERE capture_id = ?", (meal_id,))
                        if remember:
                            try:
                                import cv2
                                import food_id
                                image = centre_frame(cv2, meal_id, "served")
                                vector = food_id.image_embeddings([image])[0].cpu().numpy()
                                limit = max(1, int(os.environ.get("FOOD_MEMORY_LIMIT", "5")))
                                message = food_memory.remember(d, meal_id, rid, items[0], image, vector,
                                                               food_id.embedding_key(), limit)
                            except Exception:
                                app.logger.exception("Could not remember food photo %s", meal_id)
                                message = "Meal saved. The food photo could not be remembered."
                    for item, part in zip(items, portions):
                        item["quantity"] = part["method"]
                    if meal_id:
                        review_set(meal_id, portions=portions, draft=[])
                    if linked:
                        if same_standalone_foods:
                            d.execute("UPDATE meals SET label = ?, served_at = ? WHERE id = ?",
                                      (label, served_at, linked["id"]))
                        else:
                            d.execute("UPDATE meals SET label = ?, served_at = ?, served_g = ?, left_g = ?, "
                                      "source = 'manual' WHERE id = ?",
                                      (label, served_at, served_grams, uneaten_grams, linked["id"]))
                            d.execute("DELETE FROM meal_items WHERE meal_id = ?", (linked["id"],))
                            insert_meal_items(linked["id"], items)
                        d.commit()
                    else:
                        record_meal(rid, served_at, label, served_grams, uneaten_grams, "manual", items, capture_id=meal_id)
                except Exception:
                    d.rollback()
                    if photo_dir:
                        shutil.rmtree(photo_dir, ignore_errors=True)
                    raise
                target = url_for("capture_detail", meal_id=meal_id, memory=message) if capture else url_for(
                    "dashboard", rid=rid, day=served_at[:10])
                return jsonify(location=target)

            try:
                selected = date.fromisoformat(request.args.get("day", ""))
            except ValueError:
                selected = now()
            items = d.execute("SELECT * FROM meal_items WHERE meal_id = ? ORDER BY id", (linked["id"],)).fetchall() if linked else []
            editor = meal_editor_context(capture=capture, meal=linked, items=items,
                                         suggestions=recognition_suggestions(meal_id),
                                         preferred_food=request.args.get("food"))
            return render_template("manual_meal.html", today=now(), r=r, meal=linked,
                                   served_at=linked["served_at"][:16] if linked else f"{selected}T{datetime.now():%H:%M}", **editor)

    def read_meal_photos(files):
        if not files:
            return []
        import cv2
        import numpy as np

        images = []
        for upload in files:
            data = upload.read(8 * 1024 * 1024 + 1)
            jpeg = data.startswith(b"\xff\xd8")
            if len(data) > 8 * 1024 * 1024 or not (jpeg or data.startswith(b"\x89PNG\r\n\x1a\n")):
                raise ValueError("Choose JPEG or PNG photos up to 8 MB each.")
            try:
                image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                if image is not None and not jpeg:
                    ok, encoded = cv2.imencode(".jpg", image)
                    if ok:
                        data = encoded.tobytes()
                    else:
                        image = None
            except cv2.error:
                image = None
            if image is None:
                raise ValueError("One of the photos could not be opened.")
            images.append(data)
        return images

    def recognition_suggestions(meal_id):
        results = (analysis_data(meal_id) or {}).get("foods") if meal_id else None
        return [food for food in results or [] if food.get("score") is not None]

    @app.get("/capture/m/<meal_id>")
    def capture_detail(meal_id):
        if request.args.get("processing"):
            with pending_analyses_lock:
                running = any(key[0] == meal_id for key in pending_analyses)
            if running:
                return render_template("analysis_progress.html", today=now())
            return redirect(url_for("capture_detail", meal_id=meal_id))
        m = next((x for x in capture_rows() if x["meal_id"] == meal_id), None)
        if m is None:
            abort(404)
        frames = {ph: frame_urls(meal_id, ph) for ph in glasses_client.PHASES}
        row = db().execute("SELECT m.*, r.name AS resident FROM meals m "
                           "JOIN residents r ON r.id = m.resident_id WHERE m.capture_id = ? ORDER BY m.id LIMIT 1",
                           (meal_id,)).fetchone()
        meal = dict(row, **meal_intake(row["served_g"], row["left_g"])) if row else None
        if meal:
            meal["items"] = [item_details(item) for item in db().execute(
                "SELECT * FROM meal_items WHERE meal_id = ? ORDER BY id", (meal["id"],))]
            for field in ("grams", "kcal", "protein_g", "carbs_g", "fat_g"):
                meal[field] = meal_catalog.total(meal["items"], field)
            if meal["source"] == "manual":
                meal["micronutrients"] = meal_catalog.micronutrient_totals(meal["items"])
                m["analysis"] = {**meal, "foods": [], "status": "done", "method": "manual"}
            elif meal["source"] == "scale" and len(meal["items"]) == 1 and meal["items"][0]["quantity"] == "scale":
                m["analysis"] = {**meal, "foods": [], "status": "done", "method": "scale"}
            elif m["analysis"]:
                for field in ("grams", "kcal", "protein_g", "carbs_g", "fat_g", "eaten_pct"):
                    if m["analysis"][field] is None:
                        m["analysis"][field] = meal[field]
        suggestions = recognition_suggestions(meal_id)
        editor = meal_editor_context(capture=m["served"], meal=meal, items=meal["items"] if meal else (),
                                     suggestions=suggestions) if m.get("served") else {"review": {}, "suggestions": []}
        return render_template("capture_detail.html", today=now(), m=m, frames=frames, meal=meal,
                               remembered=db().execute("SELECT food_name FROM food_memory WHERE capture_id = ?",
                                                       (meal_id,)).fetchone(), **editor)

    @app.route("/r/<int:rid>/food-memory", methods=["GET", "POST"])
    def resident_food_memory(rid):
        r = resident(rid)
        d = db()
        if request.method == "POST":
            d.execute("DELETE FROM food_memory WHERE resident_id = ? AND capture_id = ?",
                      (rid, request.form.get("capture_id")))
            d.commit()
            return redirect(url_for("resident_food_memory", rid=rid))
        refs = d.execute("SELECT capture_id, food_name, confirmed_at FROM food_memory WHERE resident_id = ? "
                         "ORDER BY confirmed_at DESC", (rid,)).fetchall()
        return render_template("food_memory.html", today=now(), r=r, references=refs)

    @app.post("/capture/m/<meal_id>/confirm-food")
    def capture_confirm_food(meal_id):
        if not MEAL_ID.fullmatch(meal_id):
            abort(404)
        catalog = food_catalog()
        choice = request.form.get("food", "").strip()
        food = next((food for food in catalog if food["id"] == choice), None)
        if food is None:
            food = next((food for food in catalog if food["id"] == "legacy:" + choice.casefold()), None)
        if food is None:
            abort(400, "Choose a food from the catalog.")
        choices = list(dict.fromkeys(value.strip().casefold() for value in request.form.getlist("food") if value.strip()))
        legacy_names = {item["name"].casefold() for item in load_foods(app.config["FOODS"])}
        estimate = request.form.get("estimate") == "yes"
        if estimate and (not 1 <= len(choices) <= 6 or any(name not in legacy_names for name in choices)):
            abort(400, "Choose foods from the catalog.")
        with analysis_lock(meal_id):
            current = analysis_data(meal_id)
            if not current or not current["needs_confirmation"] or capture_is_manual(meal_id):
                abort(409, "This capture is not awaiting confirmation.")
            if esp32_queue.CAPTURE_ID.fullmatch(meal_id) or (
                not estimate and (not app.config["LEGACY_PORTION"] or not food["id"].startswith("legacy:"))
            ):
                return redirect(url_for("manual_meal", meal_id=meal_id, food=food["id"]))
            name = food["id"].removeprefix("legacy:")
            tools = analysis_tools()
            if tools is None:
                abort(503, unavailable_message)
            cv2, food_id, plate_items = tools
            image = centre_frame(cv2, meal_id, "served")
            analyse_served(meal_id, image, [{"name": n, "score": None} for n in (choices if estimate else [name])], food_id, plate_items,
                           previous_items=current["items"])
            if db().execute("SELECT 1 FROM captures WHERE meal_id = ? AND phase = 'cleared'",
                            (meal_id,)).fetchone():
                try:
                    analyse_leftovers(meal_id, image, centre_frame(cv2, meal_id, "cleared"), food_id, plate_items)
                except Exception as error:
                    app.logger.exception("Leftovers analysis failed for confirmed capture %s", meal_id)
                    save_analysis_error(meal_id, error)
        return redirect(url_for("capture_detail", meal_id=meal_id))

    @app.post("/capture/m/<meal_id>/record")
    def capture_record(meal_id):
        if not MEAL_ID.match(meal_id):
            abort(404)
        if review_of(meal_id).get("served_empty"):
            abort(409, "The served plate was confirmed empty.")
        if (analysis_data(meal_id) or {}).get("needs_confirmation"):
            abort(409, "Confirm the food before recording this capture.")
        if esp32_queue.CAPTURE_ID.fullmatch(meal_id) or not app.config["LEGACY_PORTION"]:
            return redirect(url_for("manual_meal", meal_id=meal_id))
        bursts = {row["phase"]: row for row in db().execute(
            "SELECT * FROM captures WHERE meal_id = ? AND phase IN ('served', 'cleared')", (meal_id,))}
        if "served" not in bursts:
            return "", 409
        if db().execute("SELECT 1 FROM meals WHERE capture_id = ? LIMIT 1", (meal_id,)).fetchone():
            return "", 409
        served = bursts["served"]
        raw_rid = request.form.get("resident_id", "").strip()
        try:
            rid = int(raw_rid) if raw_rid else served["resident_id"] or profile_id()
        except ValueError:
            return "", 400
        if db().execute("SELECT 1 FROM residents WHERE id = ?", (rid,)).fetchone() is None:
            return "", 400
        label = request.form.get("label", "").strip() or served["label"] or ""
        pct_text = request.form.get("eaten_pct", "").strip()
        served_text, left_text = request.form.get("served_g", "").strip(), request.form.get("left_g", "").strip()
        items_text = request.form.get("items", "")
        names = [name.strip() for name in items_text.split(",") if name.strip()]
        scale = bool(served_text and left_text)
        if scale:
            try:
                served_g, left_g = float(served_text), float(left_text)
                if not (math.isfinite(served_g) and math.isfinite(left_g)
                        and 0 < served_g and 0 <= left_g <= served_g):
                    return "", 400
            except ValueError:
                return "", 400
            source = "scale"
            pct = meal_intake(served_g, left_g).get("eaten_pct")
        elif pct_text:
            try:
                pct = float(pct_text)
                if not 0 <= pct <= 100:
                    return "", 400
            except ValueError:
                return "", 400
        else:
            pct = 100.0
        catalog = {food["name"].casefold(): food for food in load_foods(app.config["FOODS"])}
        item_rows = []
        for name in names:
            food = catalog.get(name.casefold())
            weighed_item = scale and len(names) == 1 and food is not None
            if food:
                grams = served_g if weighed_item else food["serving_g"]
                values = nutrition(food, grams, round_estimate=not weighed_item)
            else:
                values = {"grams": None, **dict.fromkeys(meal_catalog.MACROS)}
            item_rows.append({"name": name.capitalize(), **values, "eaten_pct": pct,
                              "quantity": "scale" if weighed_item else "serving"})
        if not scale:
            served_g = sum(item["grams"] or 0 for item in item_rows) or 100.0
            left_g = served_g * (1 - pct / 100)
            source = "photo" if pct_text else "camera"
        if not label:
            label = ", ".join(name.capitalize() for name in names)
        try:
            record_meal(rid, served["created"][:16], label, served_g, left_g, source, item_rows,
                        capture_id=meal_id)
        except sqlite3.IntegrityError:
            db().rollback()
            return "", 409
        return redirect(url_for("capture_detail", meal_id=meal_id))

    @app.post("/capture/m/<meal_id>/analyse")
    def capture_analyse(meal_id):
        if esp32_queue.CAPTURE_ID.fullmatch(meal_id):
            if not esp32_queue.retry(db(), meal_id):
                abort(409, "Only failed button captures with an assigned resident can be retried.")
            return redirect(url_for("capture_detail", meal_id=meal_id, retry=1))
        if not MEAL_ID.match(meal_id) or db().execute("SELECT 1 FROM captures WHERE meal_id = ?", (meal_id,)).fetchone() is None:
            abort(404)
        dispatch_reanalysis(meal_id)
        return redirect(url_for("capture_detail", meal_id=meal_id, processing=1) if app.config["ANALYSE"] == "thread"
                        else url_for("capture_detail", meal_id=meal_id))

    @app.post("/capture/m/<meal_id>/unrecord")
    def capture_unrecord(meal_id):
        db().execute("DELETE FROM meal_items WHERE meal_id IN (SELECT id FROM meals WHERE capture_id = ?)",
                     (meal_id,))
        db().execute("DELETE FROM meals WHERE capture_id = ?", (meal_id,))
        db().execute("UPDATE capture_reviews SET portions = NULL WHERE meal_id = ?", (meal_id,))
        db().execute("DELETE FROM food_memory WHERE capture_id = ?", (meal_id,))
        db().commit()
        return redirect(url_for("capture_detail", meal_id=meal_id))

    @app.post("/capture/m/<meal_id>/delete")
    def capture_delete(meal_id):
        if not MEAL_ID.match(meal_id):
            abort(404)
        folder = os.path.join(app.config["MEALS"], meal_id)
        button_capture = esp32_queue.CAPTURE_ID.fullmatch(meal_id)
        if button_capture:
            db().execute("DELETE FROM esp32_upload_jobs WHERE capture_id = ?", (meal_id,))
        else:
            shutil.rmtree(folder, ignore_errors=True)
        db().execute("DELETE FROM meal_items WHERE meal_id IN (SELECT id FROM meals WHERE capture_id = ?)",
                     (meal_id,))
        db().execute("DELETE FROM meals WHERE capture_id = ?", (meal_id,))
        db().execute("DELETE FROM captures WHERE meal_id = ?", (meal_id,))
        db().execute("DELETE FROM analyses WHERE meal_id = ?", (meal_id,))
        db().execute("DELETE FROM capture_reviews WHERE meal_id = ?", (meal_id,))
        db().execute("DELETE FROM food_memory WHERE capture_id = ?", (meal_id,))
        db().commit()
        if button_capture:
            shutil.rmtree(folder, ignore_errors=True)
        return redirect(url_for("capture"))

    @app.post("/capture/m/<meal_id>/empty/<phase>")
    def capture_empty(meal_id, phase):
        if phase not in ("served", "cleared"):
            abort(404)
        with analysis_lock(meal_id):
            d = db()
            if not d.execute("SELECT 1 FROM captures WHERE meal_id = ? AND phase = 'served'", (meal_id,)).fetchone():
                abort(404)
            enabled = request.form.get("empty") == "yes"
            if enabled and phase == "served":
                existing = d.execute("SELECT id, source FROM meals WHERE capture_id = ?", (meal_id,)).fetchone()
                if existing and existing["source"] != "camera":
                    abort(409, "Undo the existing meal record before marking its served plate empty.")
                if existing:
                    d.execute("DELETE FROM meal_items WHERE meal_id = ?", (existing["id"],))
                    d.execute("DELETE FROM meals WHERE id = ?", (existing["id"],))
            review_set(meal_id, **{f"{phase}_empty": int(enabled)})
            refresh_portion_review(meal_id)
        return redirect(url_for("capture_detail", meal_id=meal_id))

    @app.post("/capture/settings")
    def capture_settings():
        host = (request.get_json(silent=True) or request.form).get("glasses", "").strip()
        if not host or any(c.isspace() for c in host):
            return jsonify(error="enter the glasses IP address or hostname"), 400
        app.config["GLASSES"] = host
        return jsonify(glasses=host)

    @app.get("/capture/glasses/status")
    def glasses_status():
        try:
            return jsonify(ok=True, host=app.config["GLASSES"], **glasses_client.status(glasses_base(), timeout=3))
        except GLASSES_ERRORS as e:
            return jsonify(ok=False, host=app.config["GLASSES"], error=str(e)), 502

    @app.get("/capture/glasses/frame")
    def glasses_frame():
        try:
            jpg = glasses_client.preview(glasses_base(), timeout=5)
        except GLASSES_ERRORS as e:
            return jsonify(error=f"glasses not reachable at {app.config['GLASSES']}: {e}"), 502
        return Response(jpg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.post("/capture/glasses/burst")
    def glasses_burst():
        meal_id, phase, rid, label = burst_target()
        try:
            glasses_client.check_meal_phase(app.config["MEALS"], meal_id, phase)
            st, frames = glasses_client.take_burst(glasses_base())
            meta = glasses_client.save_meal_phase(app.config["MEALS"], meal_id, phase, st, frames)
        except GLASSES_ERRORS as e:
            return jsonify(error=str(e)), 409 if isinstance(e, glasses_client.GlassesError) else 502
        store_capture(meta, rid, label, "glasses")
        dispatch_analysis(meal_id, phase)
        return jsonify(meta=meta, frames=frame_urls(meal_id, phase), folder=capture_folder(meal_id, phase)), 201

    def save_camera_frames(target, frames, source, firmware, framesize=None):
        meal_id, phase, rid, label = target
        st = {"burst_id": 0, "frames": len(frames), "burst_frames": len(frames),
              "firmware": firmware, "framesize": framesize}
        with camera_save_lock:
            try:
                meta = glasses_client.save_meal_phase(app.config["MEALS"], meal_id, phase, st, frames)
            except glasses_client.GlassesError as e:
                return jsonify(error=str(e)), 409
            store_capture(meta, rid, label, source)
        dispatch_analysis(meal_id, phase)
        return jsonify(meta=meta, frames=frame_urls(meal_id, phase), folder=capture_folder(meal_id, phase)), 201

    @app.post("/capture/upload")
    def capture_upload():
        """Receive webcam frames or uploaded JPEG photos in the `frames` field."""
        target = burst_target()
        frames = [f.read() for f in request.files.getlist("frames")]
        if not frames:
            return jsonify(error="no frames received"), 400
        if any(not f.startswith(b"\xff\xd8") for f in frames):
            return jsonify(error="frames must be JPEG"), 400
        if request.form.get("source") == "upload":
            return save_camera_frames(target, frames, "upload", "manual-upload")
        return save_camera_frames(target, frames, "webcam", "browser-webcam", request.form.get("framesize"))

    @app.get("/capture/esp32/discovery")
    def esp32_discovery_status():
        ip = esp32_camera.current()
        return jsonify(ip=str(ip) if ip is not None else None, fresh=ip is not None), 200, {"Cache-Control": "no-store"}

    def esp32_address(*, check_discovery=False):
        payload = request.get_json(silent=True)
        address = payload.get("ip") if isinstance(payload, dict) else None
        try:
            ip = IPv4Address(address.strip()) if isinstance(address, str) else None
        except ValueError:
            ip = None
        if ip is None or not any(ip in network for network in CAMERA_NETWORKS):
            abort(make_response(jsonify(error="Enter a local IPv4 camera address, such as 192.168.1.5."), 400))
        if check_discovery and payload.get("automatic") is True and ip != esp32_camera.current():
            abort(make_response(jsonify(error="The detected ESP32-CAM address changed or expired. Select Connect to check again."), 409))
        return str(ip)

    def esp32_response(ip, port, path, media_type):
        # HTTPConnection makes a direct request with no proxy lookup or redirect following.
        connection = HTTPConnection(ip, port, timeout=CAMERA_TIMEOUT)
        stage = "sending request"
        try:
            connection.request("GET", path)
            stage = "waiting for response headers"
            upstream = connection.getresponse()
            content_type = upstream.headers.get_content_type()
            if upstream.status == 200 and content_type == media_type:
                return connection, upstream
        except TimeoutError:
            connection.close()
            app.logger.warning("ESP32-CAM %s timed out while %s", path, stage)
            operation = "preview connection" if path == "/stream" else "still capture"
            abort(make_response(jsonify(error=f"ESP32-CAM {operation} timed out. Check its power and Wi-Fi."), 504))
        except (OSError, HTTPException):
            connection.close()
            abort(make_response(jsonify(error=f"Could not reach ESP32-CAM at {ip}. Check its IP, power and Wi-Fi."), 502))
        upstream.close()
        connection.close()
        abort(make_response(jsonify(error=f"No camera feed from {ip}{path}. Check that CameraWebServer is running."), 502))

    @app.post("/capture/esp32/stream")
    def esp32_stream():
        connection, upstream = esp32_response(esp32_address(check_discovery=True), 81, "/stream", "multipart/x-mixed-replace")

        def stream_frames():
            try:
                while chunk := upstream.read1(64 * 1024):
                    yield chunk
            except TimeoutError:
                app.logger.warning("ESP32-CAM /stream timed out while reading preview frames")
            except (OSError, HTTPException):
                pass  # A closed stream prompts the browser to reconnect manually.

        response = Response(stream_frames(), content_type="application/octet-stream",
                            headers={"Cache-Control": "no-store"})
        response.call_on_close(upstream.close)
        response.call_on_close(connection.close)
        return response

    @app.post("/capture/esp32/still")
    def esp32_still():
        ip = esp32_address()
        target = burst_target()
        try:
            glasses_client.check_meal_phase(app.config["MEALS"], *target[:2])
        except glasses_client.GlassesError as e:
            return jsonify(error=str(e)), 409
        connection, upstream = esp32_response(ip, 80, "/capture", "image/jpeg")
        try:
            with upstream:
                jpeg = upstream.read(CAMERA_JPEG_LIMIT + 1)
        except TimeoutError:
            app.logger.warning("ESP32-CAM /capture timed out while reading the JPEG body")
            return jsonify(error="ESP32-CAM timed out while taking the photo. Check its power and Wi-Fi."), 504
        except (OSError, HTTPException):
            return jsonify(error="ESP32-CAM disconnected while taking the photo. Reconnect and try again."), 502
        finally:
            connection.close()
        if len(jpeg) > CAMERA_JPEG_LIMIT or not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
            return jsonify(error="ESP32-CAM did not return a complete JPEG within the 4 MB limit."), 502
        return save_camera_frames(target, [jpeg], "esp32-cam", "esp32-cam")

    @app.post("/capture/esp32/upload")
    def esp32_upload():
        """Store a hardware JPEG and register it for later analysis."""
        try:
            sender = ip_address(request.remote_addr)
        except ValueError:
            return jsonify(error="ESP32 uploads require a local network connection."), 403
        if not (sender.is_loopback or any(sender in network for network in CAMERA_NETWORKS)):
            return jsonify(error="ESP32 uploads require a local network connection."), 403

        token = app.config["ESP32_UPLOAD_TOKEN"]
        if not token:
            return jsonify(error="ESP32 uploads are disabled until a token is configured."), 503
        auth = request.authorization
        if not auth or auth.type != "bearer" or not auth.token or not compare_digest(auth.token.encode(), token.encode()):
            return jsonify(error="A valid upload token is required."), 401, {"WWW-Authenticate": "Bearer"}
        if request.mimetype != "image/jpeg":
            return jsonify(error="Send one JPEG as the raw body with Content-Type: image/jpeg."), 415

        content_length = request.content_length
        try:
            if content_length is not None and content_length > CAMERA_JPEG_LIMIT:
                raise RequestEntityTooLarge()
            jpeg = request.stream.read(CAMERA_JPEG_LIMIT + 1)
            if len(jpeg) > CAMERA_JPEG_LIMIT:
                raise RequestEntityTooLarge()
            if content_length is not None and len(jpeg) != content_length:
                raise ClientDisconnected()
        except RequestEntityTooLarge:
            return jsonify(error="JPEG exceeds the 4 MiB upload limit."), 413
        except ClientDisconnected:
            return jsonify(error="The JPEG upload ended before the full body was received."), 400
        if not jpeg:
            return jsonify(error="No JPEG was received."), 400

        if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
            return jsonify(error="The upload is not a complete JPEG."), 400
        try:
            with Image.open(io.BytesIO(jpeg), formats=["JPEG"]) as image:
                if image.width * image.height > CAMERA_JPEG_PIXEL_LIMIT:
                    raise Image.DecompressionBombError()
                image.load()
        except Image.DecompressionBombError:
            return jsonify(error="JPEG exceeds the 12 megapixel image limit."), 413
        except (OSError, SyntaxError, ValueError):
            return jsonify(error="The JPEG could not be decoded."), 400

        received_at = datetime.now(timezone.utc)
        filename = f"esp32-{received_at:%Y%m%dT%H%M%S.%fZ}-{uuid4().hex}.jpg"
        folder = Path(app.config["MEALS"]) / ".incoming" / "esp32"
        image_path = folder / filename
        temporary_path = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(jpeg)
            esp32_queue.journal_upload(image_path)
            temporary_path.replace(image_path)
        except OSError:
            for path in (temporary_path, esp32_queue.journal_path(image_path)):
                if path is None:
                    continue
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    app.logger.exception("Could not clean up an unpublished ESP32 upload")
            app.logger.exception("Could not save ESP32 upload")
            return jsonify(error="The server could not save the JPEG."), 500
        receipt = dict(filename=filename, received_at=received_at.isoformat(), bytes=len(jpeg))
        try:
            warning = esp32_queue.register(db(timeout=0.25, recover_esp32=False), image_path)
            if warning:
                receipt["warning"] = f"ESP32 photo saved and awaiting resident assignment. {warning}"
                app.logger.warning("ESP32 JPEG %s is awaiting assignment. %s", filename, warning)
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
            app.logger.exception("ESP32 JPEG saved. Registration will be retried for %s", filename)
        return jsonify(receipt), 201

    @app.get("/capture/meals/<meal_id>/<phase>/<name>")
    def meal_frame(meal_id, phase, name):
        if not MEAL_ID.match(meal_id) or phase not in glasses_client.PHASES:
            abort(404)
        return send_from_directory(os.path.join(app.config["MEALS"], meal_id, phase), name)

    @app.template_filter("pct")
    def pct(v):
        return "–" if v is None else f"{v:.0f}%"

    @app.template_filter("hm")
    def hm(v):
        t = datetime.fromisoformat(v)  # no "%-I": Windows strftime rejects it
        return f"{t.hour % 12 or 12}:{t:%M %p}"

    @app.template_filter("dshort")
    def dshort(v):
        d = date.fromisoformat(v[:10])
        return f"{d:%a} {d.day}"

    @app.template_filter("dlong")
    def dlong(d):
        if isinstance(d, str):
            d = date.fromisoformat(d)
        return f"{d:%A}, {d.day} {d:%B %Y}"

    app.jinja_env.globals.update(LOW_MEAL_PCT=LOW_MEAL_PCT, LOW_STREAK=LOW_STREAK)
    app.record_meal = record_meal
    app.db = db
    app.claim_esp32_upload = claim_esp32_upload
    app.start_esp32_worker = start_button_worker
    app.stop_esp32_worker = stop_button_worker
    if start_esp32_worker and app.config["ANALYSE"] != "off":
        start_button_worker()
    return app


def seed(app: Flask, today: date, days: int = 14):
    """Create a fictional resident with varied nutrition-backed meal records."""
    rnd = random.Random(7)
    with app.app_context():
        d = app.db()
        d.execute("DELETE FROM meal_items")
        d.execute("DELETE FROM meals")
        d.execute("DELETE FROM alerts")
        d.execute("DELETE FROM contacts")
        for resident_row in d.execute("SELECT id FROM residents").fetchall():
            esp32_queue.clear_resident(d, resident_row["id"])
        d.execute("DELETE FROM residents")
        d.execute("UPDATE captures SET resident_id = NULL")
        resident_id = d.execute(
            "INSERT INTO residents (name, age, notes, weight_kg) VALUES (?,?,?,?)",
            ("Lakshmi Narayanan", 78, "Type 2 diabetes. Prefers soft food.", 46)).lastrowid
        contacts = [("Priya (daughter)", "family", "+91 98xxx xxx21"),
                    ("Dr. R. Meenakshi", "doctor", "Geriatric clinic")]
        for contact in contacts:
            d.execute("INSERT INTO contacts (resident_id, name, role, reach) VALUES (?,?,?,?)",
                      (resident_id, *contact))
        d.commit()
        foods = load_foods(app.config["FOODS"])
        for offset in range(days):
            day = today - timedelta(days=days - 1 - offset)
            times = sorted(rnd.sample(range(7 * 60, 21 * 60 + 31), rnd.randint(1, 6)))
            for minute in times:
                selected = rnd.sample(foods, rnd.randint(1, min(4, len(foods))))
                items = []
                for food in selected:
                    item = nutrition(food, food["serving_g"] * rnd.uniform(0.7, 1.3))
                    item.update(name=food["name"].capitalize(), eaten_pct=round(rnd.uniform(40, 100), 1),
                                quantity="serving")
                    items.append(item)
                served_g = sum(item["grams"] for item in items)
                left_g = sum(item["grams"] * (1 - item["eaten_pct"] / 100) for item in items)
                when = f"{day.isoformat()}T{minute // 60:02d}:{minute % 60:02d}"
                label = ", ".join(item["name"] for item in items)
                app.record_meal(resident_id, when, label, served_g, left_g, "camera", items)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", action="store_true")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to allow other devices on the network (no login)")
    ap.add_argument("--glasses", help="camera glasses IP/hostname (default: assistvision-glasses.local)")
    a = ap.parse_args()
    application = create_app(glasses=a.glasses, start_esp32_worker=False)
    if a.seed:
        seed(application, date.today())
    # Bind HTTP before advertising it, and stop both background workers on exit.
    with make_server(a.host, a.port, application, threaded=True) as server:
        server.log_startup()
        try:
            if application.config["ANALYSE"] != "off":
                application.start_esp32_worker()
            with DiscoveryResponder(server.socket.getsockname()[0], server.server_port, application.config["ESP32_UPLOAD_TOKEN"],
                                    application.logger, camera=application.extensions["esp32_camera"]):
                server.serve_forever()
        finally:
            application.stop_esp32_worker()
