"""Tests for the companion app.  python app/test_app.py"""
import os
import json
import re
import sys
import tempfile
import csv
import sqlite3
import threading
from pathlib import Path
from io import BytesIO, StringIO
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import app as app_module
from app import create_app, load_foods, nutrition, seed
from test_glasses_client import JPEG, Fake, serve

TODAY = date(2026, 10, 14)


def make(glasses=None, seeded=True, analyse="off", recognizer="legacy"):
    d = tempfile.mkdtemp()
    app = create_app(os.path.join(d, "t.db"), today=TODAY, meals_root=os.path.join(d, "meals"), glasses=glasses)
    app.config["ANALYSE"] = analyse
    app.config["LEGACY_PORTION"] = recognizer == "legacy"
    if recognizer is not None:
        app.config["FOOD_RECOGNIZER"] = recognizer
    if seeded:
        seed(app, TODAY)
    return app, app.test_client()


def test_food_catalog_nutrition():
    foods = load_foods(os.path.join(os.path.dirname(__file__), "..", "data", "foods.csv"))
    idli = next(food for food in foods if food["name"] == "idli")
    assert set(idli) == {"name", "serving_g", "g_per_cm2", "kcal_100g", "protein_100g",
                         "carbs_100g", "fat_100g"}
    assert nutrition(idli, 82) == {
        "grams": 80, "kcal": 116, "protein_g": 3.6, "carbs_g": 24.0, "fat_g": 0.4}
    assert nutrition(idli, 1)["grams"] == 5
    dragon_fruit = next(food for food in foods if food["name"] == "dragon fruit")
    assert dragon_fruit["g_per_cm2"] is None
    assert nutrition(dragon_fruit, dragon_fruit["serving_g"]) == {
        "grams": 100, "kcal": 58, "protein_g": 1.4, "carbs_g": 13.2, "fat_g": 0.4}


def test_pages_render():
    _app, c = make()
    assert c.get("/").status_code == 302 and c.get("/").headers["Location"].endswith("/r/1")
    for url in ["/r/1", "/r/1/report", "/api/residents/1/summary"]:
        assert c.get(url).status_code == 200, url
    assert c.get("/r/2").status_code == 404 and c.get("/r/99").status_code == 404


def test_demo_has_one_resident_and_variable_daily_entries():
    app, _client = make()
    with app.app_context():
        d = app.db()
        people = d.execute("SELECT name, age, weight_kg FROM residents").fetchall()
        assert len(people) == 1 and tuple(people[0]) == ("Lakshmi Narayanan", 78, 46.0)
        counts = [row[0] for row in d.execute(
            "SELECT COUNT(*) FROM meals GROUP BY substr(served_at, 1, 10) ORDER BY substr(served_at, 1, 10)")]
        assert len(counts) == 14 and all(1 <= count <= 6 for count in counts)
        assert any(count != 3 for count in counts)
        assert d.execute("SELECT COUNT(*) FROM meal_items WHERE kcal IS NOT NULL AND grams IS NOT NULL").fetchone()[0] > 0


def test_api_posts_and_alerts_once():
    app, c = make()
    with app.app_context():
        rid = app.db().execute("INSERT INTO residents (name) VALUES ('Alert test')").lastrowid
        app.db().commit()
    for k in range(3):
        r = c.post("/api/meals", json={"resident_id": rid, "when": f"2026-10-14T2{k}:00", "served_g": 300, "left_g": 240})
        assert r.status_code == 201
    assert r.get_json()["alert"]["meals"] == 3
    with app.app_context():
        n = app.db().execute("SELECT COUNT(*) FROM alerts WHERE resident_id = ? AND message NOT LIKE '%protein%'", (rid,)).fetchone()[0]
    assert n == 1
    assert c.post("/api/meals", json={"resident_id": rid}).status_code == 400


def test_api_accepts_glasses_volumes():
    app, c = make()
    r = c.post("/api/meals", json={"resident_id": 1, "when": "2026-10-14T13:00", "served_ml": 400, "left_ml": 100})
    assert r.status_code == 201
    assert abs(r.get_json()["intake"]["eaten_pct"] - 75.0) < 1e-6
    with app.app_context():
        src = app.db().execute("SELECT source FROM meals ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert src == "glasses"
    assert c.post("/api/meals", json={"resident_id": 1, "served_ml": 2, "left_ml": 0}).status_code == 422
    assert c.post("/api/meals", json={"resident_id": 1, "served_ml": 400}).status_code == 400


def test_protein_gap_alert_names_left_item():
    app, c = make()
    with app.app_context():
        rid = app.db().execute("INSERT INTO residents (name, age, weight_kg) VALUES ('T', 80, 50)").lastrowid
        app.db().commit()
    items = [{"name": "Rice", "protein_g": 5, "eaten_pct": 90}, {"name": "Dal", "protein_g": 9, "eaten_pct": 10}]
    for d in (1, 2, 3, 4):
        r = c.post("/api/meals", json={"resident_id": rid, "when": f"2026-10-0{d}T13:00",
                                       "served_ml": 300, "left_ml": 120, "items": items})
        assert r.status_code == 201
    p = c.get(f"/api/residents/{rid}/summary").get_json()["protein"]
    assert p["alert"]["most_left"]["name"] == "Dal" and p["target_g"] == 50
    with app.app_context():
        msgs = [m[0] for m in app.db().execute("SELECT message FROM alerts WHERE resident_id = ?", (rid,))]
    assert sum("protein" in m and "Dal" in m for m in msgs) == 1
    bad = {"resident_id": rid, "served_g": 300, "left_g": 10, "items": [{"name": "Dal"}]}
    assert c.post("/api/meals", json=bad).status_code == 400
    assert c.get(f"/r/{rid}").status_code == 200


def test_capture_page_and_glasses_proxy():
    srv, base = serve(Fake(frames=13))
    app, c = make(glasses=base)
    page = c.get("/capture")
    assert page.status_code == 200 and b"glassesFeed" in page.data and b"getUserMedia" in page.data
    assert c.get("/capture/glasses/status").get_json()["sensor"] == "OV3660"
    f = c.get("/capture/glasses/frame")
    assert f.status_code == 200 and f.mimetype == "image/jpeg" and f.data == JPEG
    r = c.post("/capture/glasses/burst", json={"meal_id": "2026-10-14-lunch", "phase": "served",
                                                "resident_id": 1, "label": "Rice, dal"})
    assert r.status_code == 201 and r.get_json()["meta"]["frames"] == 13 and len(r.get_json()["frames"]) == 13
    assert c.get(r.get_json()["frames"][0]).data == JPEG
    assert c.post("/capture/glasses/burst", json={"meal_id": "2026-10-14-lunch", "phase": "served"}).status_code == 409
    assert c.post("/capture/glasses/burst", json={"meal_id": "2026-10-14-lunch", "phase": "cleared",
                                                  "resident_id": 1}).status_code == 201
    [m] = c.get("/api/captures").get_json()
    assert m["resident_id"] == 1 and m["cleared"]["resident_id"] == 1 and m["label"] == "Rice, dal"
    assert m["served"]["frames"] == 13 and m["cleared"]["source"] == "glasses"
    assert b"2026-10-14-lunch" in c.get("/capture").data and b"2026-10-14-lunch" in c.get("/capture/table").data
    assert c.get("/r/1").status_code == 200
    page = c.get("/capture/m/2026-10-14-lunch")
    assert page.status_code == 200 and page.data.count(b"/capture/meals/2026-10-14-lunch/") >= 26
    srv.shutdown()


def test_capture_glasses_offline():
    _app, c = make(glasses="127.0.0.1:9")
    assert c.get("/capture/glasses/frame").status_code == 502
    assert c.get("/capture/glasses/status").get_json()["ok"] is False
    assert c.post("/capture/settings", json={"glasses": "192.168.1.42"}).get_json()["glasses"] == "192.168.1.42"
    assert c.post("/capture/settings", json={"glasses": ""}).status_code == 400


def test_capture_webcam_upload():
    from io import BytesIO
    _app, c = make()

    def up(meal_id, phase, data=JPEG, n=3):
        return c.post("/capture/upload", content_type="multipart/form-data", data={
            "meal_id": meal_id, "phase": phase, "frames": [(BytesIO(data), f"f{i}.jpg") for i in range(n)]})
    assert up("m1", "cleared").status_code == 409            # cleared before served
    r = up("m1", "served")
    assert r.status_code == 201 and r.get_json()["meta"]["fw"] == "browser-webcam" and len(r.get_json()["frames"]) == 3
    assert up("m1", "served").status_code == 409             # duplicate
    assert up("m1", "cleared").status_code == 201
    assert up("../x", "served").status_code == 400
    assert up("m2", "lunch").status_code == 400
    assert up("m2", "served", data=b"png").status_code == 400
    assert up("m2", "served", n=0).status_code == 400
    assert up("m3", "served").status_code == 201
    assert {m["meal_id"] for m in c.get("/api/captures").get_json()} == {"m1", "m3"}
    assert c.get("/capture/m/nope").status_code == 404
    assert c.post("/capture/m/m3/delete").status_code == 302
    assert [m["meal_id"] for m in c.get("/api/captures").get_json()] == ["m1"]
    assert not os.path.exists(os.path.join(_app.config["MEALS"], "m3"))


def test_capture_index_picks_up_cli_bursts():
    """Bursts saved by glasses_client.py (outside the app) appear in the table; deleted folders disappear."""
    import shutil
    import glasses_client as gc
    app, c = make()
    gc.save_meal_phase(app.config["MEALS"], "cli-meal", "served", {"burst_id": 4, "frames": 2, "firmware": "glasses-1.1"},
                       [JPEG, JPEG])
    [m] = c.get("/api/captures").get_json()
    assert m["meal_id"] == "cli-meal" and m["served"]["frames"] == 2 and m["served"]["source"] == "glasses"
    shutil.rmtree(os.path.join(app.config["MEALS"], "cli-meal"))
    assert c.get("/api/captures").get_json() == []


def test_records_api_and_csv_exports():
    app, c = make()
    records = c.get("/api/records").get_json()
    total = records["total"]
    assert records["tiles"]["meals_total"] == total and 14 <= total <= 84
    assert records["filters"]["page"] == 1 and records["per_page"] == 50
    assert c.get("/api/records?resident=1").get_json()["total"] == total
    q = c.get("/api/records", query_string={"q": records["meals"][0]["label"]}).get_json()
    assert q["total"] >= 1
    assert len(c.get("/api/records?page=2").get_json()["meals"]) == max(0, total - 50)
    assert len(c.get("/api/records?page=0").get_json()["meals"]) == min(total, 50)

    meals_csv = c.get("/records/meals.csv")
    rows = list(csv.reader(StringIO(meals_csv.get_data(as_text=True))))
    assert meals_csv.mimetype == "text/csv" and len(rows) == total + 1
    assert rows[0] == ["id", "served_at", "resident", "label", "served_g", "left_g", "eaten_pct",
                       "kcal", "protein_g", "carbs_g", "fat_g", "source", "capture_id", "items"]
    unsafe_meal = c.post("/api/meals", json={"resident_id": 1, "when": "2026-10-14T23:59",
                                             "served_g": 200, "left_g": 100,
                                             "label": "=HYPERLINK(1)"})
    assert unsafe_meal.status_code == 201
    unsafe_rows = list(csv.reader(StringIO(c.get("/records/meals.csv").get_data(as_text=True))))
    assert unsafe_rows[1][3] == "'=HYPERLINK(1)"
    cap = c.post("/capture/upload", content_type="multipart/form-data", data={
        "meal_id": "csv-cap", "phase": "served", "resident_id": "1", "label": "=HYPERLINK(1)",
        "frames": [(BytesIO(JPEG), "f.jpg")]})
    assert cap.status_code == 201
    captures_csv = c.get("/records/captures.csv")
    cap_rows = list(csv.reader(StringIO(captures_csv.get_data(as_text=True))))
    assert captures_csv.mimetype == "text/csv" and len(cap_rows) == 2
    assert cap_rows[0] == ["meal_id", "phase", "resident", "label", "created", "frames", "source", "framesize",
                           "sensor", "folder"]
    assert cap_rows[1][3] == "'=HYPERLINK(1)"


def test_empty_app_demo_and_resident_management():
    app, c = make(seeded=False)
    home = c.get("/")
    assert home.status_code == 302 and home.headers["Location"].endswith("/r/1")
    with app.app_context():
        assert tuple(app.db().execute("SELECT name, low_pct, streak FROM residents").fetchone()) == ("Me", 50, 3)
    assert c.post("/demo").status_code == 302
    residents = c.get("/api/records").get_json()["residents"]
    assert len(residents) == 1 and residents[0]["name"] == "Lakshmi Narayanan"
    assert c.post("/demo").status_code == 409

    app, c = make(seeded=False)
    assert c.get("/residents/new").status_code == 200
    assert c.post("/residents", data={"name": "  "}).status_code == 400
    created = c.post("/residents", data={"name": "Test Person", "age": "70", "weight_kg": "62.5",
                                         "notes": "Care notes", "low_pct": "150", "streak": "0"})
    assert created.status_code == 302 and created.headers["Location"].endswith("/r/1")
    with app.app_context():
        person = app.db().execute("SELECT * FROM residents WHERE id = 1").fetchone()
        assert person["low_pct"] == 100 and person["streak"] == 1
    assert c.post("/r/1/edit", data={"name": "Edited", "age": "71", "low_pct": "25", "streak": "11"}).status_code == 302
    assert c.post("/r/1/contacts", data={"name": "Carer", "role": "family", "reach": "555"}).status_code == 302
    assert c.post("/r/1/contacts", data={"name": "Bad", "role": "other"}).status_code == 400
    with app.app_context():
        contact = app.db().execute("SELECT id FROM contacts WHERE resident_id = 1").fetchone()[0]
    assert c.post(f"/r/1/contacts/{contact}/delete").status_code == 302

    assert c.post("/api/meals", json={"resident_id": 1, "served_g": 200, "left_g": 50, "label": "Soup",
                                      "items": [{"name": "Soup", "protein_g": 0, "eaten_pct": 75}]}).status_code == 201
    cap = c.post("/capture/upload", content_type="multipart/form-data", data={
        "meal_id": "resident-cap", "phase": "served", "resident_id": "1",
        "frames": [(BytesIO(JPEG), "f.jpg")]})
    assert cap.status_code == 201
    with app.app_context():
        app.db().execute("INSERT INTO alerts (resident_id, created, message, notified) VALUES (1,?,?,?)",
                         ("2026-10-14T12:00", "Test alert", ""))
        app.db().commit()
    assert c.post("/r/1/delete").status_code == 302
    with app.app_context():
        d = app.db()
        assert d.execute("SELECT COUNT(*) FROM residents").fetchone()[0] == 0
        assert d.execute("SELECT COUNT(*) FROM meals").fetchone()[0] == 0
        assert d.execute("SELECT COUNT(*) FROM meal_items").fetchone()[0] == 0
        assert d.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0
        assert d.execute("SELECT resident_id FROM captures WHERE meal_id = 'resident-cap'").fetchone()[0] is None


def test_resident_delete_confirmation_escapes_name():
    _app, c = make(seeded=False)
    assert c.post("/residents", data={"name": "');alert(1);//"}).status_code == 302
    page = c.get("/r/1/edit").data
    assert b"');alert(1)" not in page
    assert b"\\u0027);alert(1);//" in page


def test_capture_to_meal_recording():
    srv, base = serve(Fake(frames=13))
    app, c = make(glasses=base)

    def burst(meal_id, phase, resident_id=None):
        return c.post("/capture/glasses/burst", json={"meal_id": meal_id, "phase": phase,
                                                       "resident_id": resident_id, "label": "Rice, dal"})

    assert burst("record-flow", "served", 1).status_code == 201
    assert b"Record manually" in c.get("/capture/m/record-flow").data
    recorded = c.post("/capture/m/record-flow/record", data={
        "eaten_pct": "60", "items": "rIcE, Dal, Unknown"})
    assert recorded.status_code == 302
    with app.app_context():
        meal = app.db().execute("SELECT * FROM meals WHERE capture_id = 'record-flow'").fetchone()
        assert meal and meal["source"] == "photo" and meal["served_g"] == 300 and meal["left_g"] == 120
        items = app.db().execute("SELECT name, grams, kcal, protein_g, carbs_g, fat_g, quantity, eaten_pct "
                                 "FROM meal_items WHERE meal_id = ? ORDER BY id",
                                 (meal["id"],)).fetchall()
        actual_items = [(i["name"], i["grams"], i["kcal"], i["protein_g"], i["quantity"], i["eaten_pct"])
                        for i in items]
        assert actual_items == [
            ("Rice", 150, 195, 4.1, "serving", 60),
            ("Dal", 150, 174, 10.5, "serving", 60),
        ("Unknown", None, None, None, "serving", 60)], actual_items
        try:
            app.db().execute("INSERT INTO meals (resident_id, served_at, label, served_g, left_g, source, capture_id) "
                             "VALUES (1, '2026-10-14T12:00', 'duplicate', 100, 50, 'camera', 'record-flow')")
        except sqlite3.IntegrityError:
            app.db().rollback()
        else:
            raise AssertionError("duplicate capture_id insert was accepted")
    [capture] = c.get("/api/captures").get_json()
    assert capture["recorded"] == 60
    assert c.post("/capture/m/record-flow/record", data={"eaten_pct": "60"}).status_code == 409
    assert b"60% eaten" in c.get("/capture/m/record-flow").data

    assert burst("scale-precedence", "served", 1).status_code == 201
    assert c.post("/capture/m/scale-precedence/record", data={
        "served_g": "250", "left_g": "50", "eaten_pct": "20"}).status_code == 302
    with app.app_context():
        meal = app.db().execute("SELECT served_g, left_g, source FROM meals "
                                "WHERE capture_id = 'scale-precedence'").fetchone()
        assert tuple(meal) == (250, 50, "scale")

    assert burst("record-no-resident", "served").status_code == 201
    assert c.post("/capture/m/record-no-resident/record", data={"eaten_pct": "50"}).status_code == 302
    with app.app_context():
        assert app.db().execute("SELECT resident_id FROM meals WHERE capture_id = 'record-no-resident'").fetchone()[0] == 1
    assert burst("record-no-clear", "served", 1).status_code == 201
    assert c.post("/capture/m/record-no-clear/record", data={"eaten_pct": "50"}).status_code == 302
    with app.app_context():
        app.db().execute(
            "CREATE TRIGGER reject_manual_capture BEFORE INSERT ON meals WHEN NEW.capture_id = 'record-race' "
            "BEGIN SELECT RAISE(ABORT, 'duplicate capture id'); END")
        app.db().commit()
    assert burst("record-race", "served", 1).status_code == 201
    assert c.post("/capture/m/record-race/record", data={"eaten_pct": "50"}).status_code == 409
    srv.shutdown()


def test_explicit_pct_capture_is_a_measured_photo_meal():
    app, c = make(seeded=False)
    with app.app_context():
        rid = app.db().execute("INSERT INTO residents (name) VALUES ('Photo record')").lastrowid
        app.db().commit()
    response = c.post("/capture/upload", content_type="multipart/form-data", data={
        "meal_id": "photo-measured", "phase": "served", "resident_id": str(rid),
        "frames": [(BytesIO(JPEG), f"frame-{index}.jpg") for index in range(3)]})
    assert response.status_code == 201
    assert c.post("/capture/m/photo-measured/record",
                  data={"eaten_pct": "100", "items": "rice"}).status_code == 302

    with app.app_context():
        meal = app.db().execute(
            "SELECT source, left_g, served_at FROM meals WHERE capture_id = 'photo-measured'").fetchone()
        assert meal and meal["source"] == "photo" and meal["left_g"] == 0
        day = meal["served_at"][:10]
    assert len(c.get("/api/records?source=photo").get_json()["meals"]) == 1
    fragment = c.get(f"/r/{rid}/data?day={day}").data
    assert b'<div class="big">100%</div><div class="muted">eaten</div>' in fragment


def test_capture_analysis_auto_records_and_unrecords():
    import cv2
    import json
    import numpy as np
    import food_id
    import plate_items

    originals = (food_id.available, food_id.identify, food_id.classify_regions, plate_items.items_on_plate,
                 plate_items.items_eaten, plate_items.plate_eaten, plate_items.view)
    food_id.available = lambda: True
    identify_calls = []

    def identify(_image, _names):
        identify_calls.append(1)
        return [{"name": "rice", "score": 0.9}, {"name": "dal", "score": 0.88}, {"name": "curd", "score": 0.86}]

    food_id.identify = identify
    food_id.classify_regions = lambda _regions, _names: ["rice", "rice"]
    plate_items.items_on_plate = lambda _image, _k: [
        {"x": -0.02, "y": 0.0, "area_cm2": 10, "method": "mat"},
        {"x": 0.02, "y": 0.0, "area_cm2": 5, "method": "mat"}]
    plate_items.items_eaten = lambda _served, _cleared, _k: [
        {"x": -0.02, "y": 0.0, "served_cm2": 10, "eaten_pct": 80, "method": "mat"},
        {"x": 0.02, "y": 0.0, "served_cm2": 5, "eaten_pct": 40, "method": "mat"}]
    plate_items.plate_eaten = lambda _served, _cleared: {
        "method": "mat", "eaten_pct": 50, "served_cm2": 10, "left_cm2": 5, "eaten_area_pct": 50}
    plate_items.view = lambda _image: (np.full((300, 300, 3), 100, np.uint8), "plate")
    app, c = make(analyse="sync")
    ok, encoded = cv2.imencode(".jpg", np.full((100, 120, 3), 100, np.uint8))
    assert ok
    jpeg = encoded.tobytes()

    def burst(mid, phase, resident_id="1", label=""):
        return c.post("/capture/upload", content_type="multipart/form-data", data={
            "meal_id": mid, "phase": phase, "resident_id": resident_id, "label": label,
            "frames": [(BytesIO(jpeg), f"f{i}.jpg") for i in range(3)]})

    try:
        assert burst("analysis-ok", "served").status_code == 201
        with app.app_context():
            a = app.db().execute("SELECT * FROM analyses WHERE meal_id = 'analysis-ok'").fetchone()
            meal = app.db().execute("SELECT * FROM meals WHERE capture_id = 'analysis-ok'").fetchone()
            recorded_id = meal["id"]
            assert a["status"] == "done" and a["method"] == "mat" and a["eaten_pct"] == 100
            assert a["grams"] == 270 and a["kcal"] == 260 and a["carbs_g"] == 35.6
            assert len(json.loads(a["foods"])) == 3
            assert meal and meal["source"] == "camera" and meal["label"] == "Rice, Dal, Curd"
            assert meal["served_g"] == 270 and meal["left_g"] == 0
            items = app.db().execute("SELECT name, grams, kcal, protein_g, carbs_g, fat_g, quantity, eaten_pct "
                                     "FROM meal_items "
                                     "WHERE meal_id = ? ORDER BY id", (meal["id"],)).fetchall()
            assert [(i["name"], i["grams"], i["kcal"], i["protein_g"], i["quantity"], i["eaten_pct"])
                    for i in items] == [
                ("Rice", 20, 26, 0.5, "mat", 100),
                ("Dal", 150, 174, 10.5, "serving", 100),
                ("Curd", 100, 60, 3.2, "serving", 100)]
        records = c.get("/api/records?source=camera").get_json()
        assert any(m["capture_id"] == "analysis-ok" and len(m["items"]) == 3 for m in records["meals"])
        assert b"rice" in c.get("/capture/table").data
        assert c.get("/api/captures").get_json()[0]["analysis"]["status"] == "done"

        assert burst("analysis-ok", "cleared").status_code == 201
        with app.app_context():
            a = app.db().execute("SELECT eaten_pct, items FROM analyses WHERE meal_id = 'analysis-ok'").fetchone()
            meal = app.db().execute("SELECT id, served_g, left_g FROM meals WHERE capture_id = 'analysis-ok'").fetchone()
            assert meal["id"] == recorded_id and abs(meal["left_g"] - 90) < 0.1
            updated_items = json.loads(a["items"])
            assert abs(a["eaten_pct"] - (200 / 3)) < 0.1
            assert [item["eaten_pct"] for item in updated_items] == [66.7, 66.7, 66.7]
            assert app.db().execute("SELECT COUNT(*) FROM meals WHERE capture_id = 'analysis-ok'").fetchone()[0] == 1
            stored = app.db().execute("SELECT eaten_pct FROM meal_items WHERE meal_id = ? ORDER BY id",
                                      (recorded_id,)).fetchall()
            assert [item[0] for item in stored] == [66.7, 66.7, 66.7]

        assert burst("analysis-no-resident", "served", "").status_code == 201
        with app.app_context():
            status = app.db().execute("SELECT status FROM analyses WHERE meal_id = 'analysis-no-resident'").fetchone()[0]
            assert status == "done"
            fallback_meal = app.db().execute("SELECT resident_id, source FROM meals "
                                             "WHERE capture_id = 'analysis-no-resident'").fetchone()
            assert tuple(fallback_meal) == (1, "camera")

        assert c.post("/capture/m/analysis-ok/unrecord").status_code == 302
        with app.app_context():
            assert app.db().execute("SELECT COUNT(*) FROM meals WHERE capture_id = 'analysis-ok'").fetchone()[0] == 0
            assert app.db().execute("SELECT COUNT(*) FROM meal_items WHERE meal_id = ?", (recorded_id,)).fetchone()[0] == 0

        calls_before_retake = len(identify_calls)
        assert c.post("/capture/m/analysis-ok/delete").status_code == 302
        with app.app_context():
            assert app.db().execute("SELECT 1 FROM analyses WHERE meal_id = 'analysis-ok'").fetchone() is None
        assert burst("analysis-ok", "served", 1).status_code == 201
        assert len(identify_calls) == calls_before_retake + 1
        assert burst("analysis-ok", "cleared", 1).status_code == 201
        with app.app_context():
            status = app.db().execute("SELECT status FROM analyses WHERE meal_id = 'analysis-ok'").fetchone()
            assert status["status"] == "done"
            linked_meal = app.db().execute("SELECT id FROM meals WHERE capture_id = 'analysis-ok'").fetchone()
            assert linked_meal
            assert app.db().execute("SELECT COUNT(*) FROM meal_items WHERE meal_id = ?",
                                    (linked_meal["id"],)).fetchone()[0] > 0
            app.db().execute("INSERT INTO alerts (resident_id, created, message, notified) "
                             "VALUES (1, '2026-11-29T12:00', 'Keep this alert', '')")
            app.db().commit()
        assert b"dashboard entry too?" in c.get("/capture/m/analysis-ok").data
        assert c.post("/capture/m/analysis-ok/delete").status_code == 302
        with app.app_context():
            assert app.db().execute("SELECT 1 FROM meals WHERE capture_id = 'analysis-ok'").fetchone() is None
            assert app.db().execute("SELECT 1 FROM meal_items WHERE meal_id = ?",
                                    (linked_meal["id"],)).fetchone() is None
            assert app.db().execute("SELECT COUNT(*) FROM alerts WHERE message = 'Keep this alert'").fetchone()[0] == 1

        with app.app_context():
            app.db().execute(
                "CREATE TRIGGER reject_auto_capture BEFORE INSERT ON meals WHEN NEW.capture_id = 'analysis-race' "
                "BEGIN SELECT RAISE(ABORT, 'duplicate capture id'); END")
            app.db().commit()
        assert burst("analysis-race", "served", 1).status_code == 201
        assert burst("analysis-race", "cleared", 1).status_code == 201
        with app.app_context():
            status = app.db().execute("SELECT status FROM analyses WHERE meal_id = 'analysis-race'").fetchone()
            assert status["status"] == "done"
            assert app.db().execute("SELECT 1 FROM meals WHERE capture_id = 'analysis-race'").fetchone() is None
    finally:
        (food_id.available, food_id.identify, food_id.classify_regions, plate_items.items_on_plate,
         plate_items.items_eaten, plate_items.plate_eaten, plate_items.view) = originals


def test_capture_analysis_uses_typical_serving_when_clustering_fails():
    import cv2
    import json
    import numpy as np
    import food_id
    import plate_items

    originals = food_id.available, food_id.identify, plate_items.items_on_plate
    food_id.available = lambda: True
    food_id.identify = lambda _image, _names: [{"name": "idli", "score": 0.95}]

    def no_clusters(_image, _k):
        raise ValueError("too little food found")

    plate_items.items_on_plate = no_clusters
    app, c = make(analyse="sync")
    ok, encoded = cv2.imencode(".jpg", np.full((100, 120, 3), 100, np.uint8))
    assert ok
    try:
        response = c.post("/capture/upload", content_type="multipart/form-data", data={
            "meal_id": "serving-fallback", "phase": "served", "resident_id": "1",
            "frames": [(BytesIO(encoded.tobytes()), f"{index}.jpg") for index in range(3)]})
        assert response.status_code == 201
        with app.app_context():
            analysis = app.db().execute("SELECT * FROM analyses WHERE meal_id = 'serving-fallback'").fetchone()
            [item] = json.loads(analysis["items"])
            assert analysis["status"] == "done" and analysis["method"] == "serving"
            assert (item["grams"], item["kcal"], item["protein_g"], item["carbs_g"], item["fat_g"],
                    item["quantity"], item["eaten_pct"]) == (80, 116, 3.6, 24.0, 0.4, "serving", 100.0)
            meal = app.db().execute("SELECT source, served_g, left_g FROM meals "
                                    "WHERE capture_id = 'serving-fallback'").fetchone()
            assert tuple(meal) == ("camera", 80, 0)
    finally:
        food_id.available, food_id.identify, plate_items.items_on_plate = originals


def test_banana_screen_estimate_can_be_refreshed_and_weighed():
    from unittest.mock import patch

    import cv2
    import numpy as np
    import food_id
    import plate_items

    app, c = make(analyse="sync")
    image = np.full((600, 800, 3), 45, np.uint8)
    cv2.rectangle(image, (220, 100), (580, 520), (230, 230, 230), -1)
    cv2.ellipse(image, (400, 310), (120, 32), 15, 0, 360, (40, 200, 230), -1)
    ok, jpeg = cv2.imencode(".jpg", image)
    assert ok
    capture = {
        "meal_id": "banana-screen", "phase": "served", "resident_id": "1",
        "frames": [(BytesIO(jpeg.tobytes()), "banana.jpg")],
    }
    with patch.object(food_id, "available", return_value=True), \
         patch.object(food_id, "identify", return_value=[{"name": "banana", "score": 0.96}]), \
         patch.object(food_id, "classify_regions", return_value=["banana"]), \
         patch.object(plate_items, "items_on_plate", return_value=[
            {"x": 0, "y": 0, "area_cm2": 350, "method": "plate"}]), \
         patch.object(plate_items, "view", return_value=(image, "plate")):
        assert c.post("/capture/upload", data=capture).status_code == 201

    with app.app_context():
        before = app.db().execute("SELECT id, served_g FROM meals WHERE capture_id = 'banana-screen'").fetchone()
        assert before["served_g"] == 525
        app.db().execute("UPDATE meals SET left_g = 262.5 WHERE id = ?", (before["id"],))
        app.db().execute("UPDATE meal_items SET eaten_pct = 50 WHERE meal_id = ?", (before["id"],))
        app.db().commit()

    detail = "/capture/m/banana-screen"
    with patch.object(food_id, "available", return_value=True), \
         patch.object(food_id, "identify", return_value=[{"name": "banana", "score": 0.96}]):
        assert c.post(detail + "/analyse").status_code == 302
    with app.app_context():
        db = app.db()
        meal = db.execute("SELECT id, served_g, left_g FROM meals WHERE capture_id = 'banana-screen'").fetchone()
        item = db.execute("SELECT grams, kcal, quantity, eaten_pct FROM meal_items WHERE meal_id = ?",
                          (meal["id"],)).fetchone()
        analysis = db.execute("SELECT grams, method FROM analyses WHERE meal_id = 'banana-screen'").fetchone()
        assert tuple(meal) == (before["id"], 120, 60)
        assert tuple(item) == (120, 107, "serving", 50)
        assert tuple(analysis) == (120, "serving")
    assert b"typical serving" in c.get(detail).data

    assert c.post(detail + "/unrecord").status_code == 302
    assert c.post(detail + "/record", data={"items": "Banana", "served_g": "137", "left_g": "0"}).status_code == 302
    assert c.post(detail + "/analyse").status_code == 302
    with app.app_context():
        item = app.db().execute("SELECT i.grams, i.kcal, i.quantity FROM meal_items i JOIN meals m ON m.id = i.meal_id "
                                "WHERE m.capture_id = 'banana-screen'").fetchone()
        assert tuple(item) == (137, 122, "scale")
    assert b"137.0 g" in c.get(detail).data and b"measured (scale)" in c.get(detail).data


def test_leftovers_uses_grams_weighted_intake():
    import cv2
    import numpy as np
    import food_id
    import plate_items

    originals = (food_id.available, food_id.identify, food_id.classify_regions, plate_items.items_on_plate,
                 plate_items.items_eaten, plate_items.view)
    foods = {food["name"]: food for food in load_foods(os.path.join(
        os.path.dirname(__file__), "..", "data", "foods.csv"))}
    assert foods["rice"]["g_per_cm2"] != foods["dal"]["g_per_cm2"]
    food_id.available = lambda: True
    food_id.identify = lambda _image, _names: [
        {"name": "rice", "score": 0.9}, {"name": "dal", "score": 0.88}]
    food_id.classify_regions = lambda _regions, _names: ["rice", "dal"]
    plate_items.items_on_plate = lambda _image, _k: [
        {"x": -0.02, "y": 0, "area_cm2": 10, "method": "mat"},
        {"x": 0.02, "y": 0, "area_cm2": 10, "method": "mat"}]
    plate_items.items_eaten = lambda _served, _cleared, _k: [
        {"x": -0.02, "y": 0, "served_cm2": 10, "eaten_pct": 0, "method": "mat"},
        {"x": 0.02, "y": 0, "served_cm2": 10, "eaten_pct": 100, "method": "mat"}]
    plate_items.view = lambda _image: (np.full((300, 300, 3), 100, np.uint8), "mat")
    app, c = make(analyse="sync")
    ok, encoded = cv2.imencode(".jpg", np.full((100, 120, 3), 100, np.uint8))
    assert ok
    jpeg = encoded.tobytes()

    def burst(meal_id, phase):
        return c.post("/capture/upload", content_type="multipart/form-data", data={
            "meal_id": meal_id, "phase": phase, "resident_id": "1",
            "frames": [(BytesIO(jpeg), f"{phase}-{index}.jpg") for index in range(3)]})

    try:
        assert burst("weighted-left", "served").status_code == 201
        assert burst("weighted-left", "cleared").status_code == 201
        expected_grams = {
            name: nutrition(foods[name], 10 * foods[name]["g_per_cm2"])["grams"] for name in ("rice", "dal")}
        expected_served = sum(expected_grams.values())
        expected_left = expected_grams["rice"]
        expected_eaten_pct = 100 * (1 - expected_left / expected_served)
        with app.app_context():
            meal = app.db().execute("SELECT served_g, left_g FROM meals WHERE capture_id = 'weighted-left'").fetchone()
            analysis = app.db().execute("SELECT eaten_pct, items FROM analyses WHERE meal_id = 'weighted-left'").fetchone()
            assert meal["served_g"] == expected_served
            assert abs(meal["left_g"] - expected_left) < 1e-9
            assert abs(analysis["eaten_pct"] - expected_eaten_pct) < 1e-9

        assert burst("scale-left", "served").status_code == 201
        with app.app_context():
            scale_meal = app.db().execute(
                "SELECT id FROM meals WHERE capture_id = 'scale-left'").fetchone()
            app.db().execute("UPDATE meals SET served_g = 300, source = 'scale' WHERE id = ?",
                             (scale_meal["id"],))
            app.db().execute("UPDATE meal_items SET grams = CASE lower(name) "
                             "WHEN 'rice' THEN 400 WHEN 'dal' THEN 125 END WHERE meal_id = ?",
                             (scale_meal["id"],))
            app.db().commit()
        assert burst("scale-left", "cleared").status_code == 201
        with app.app_context():
            scale_meal = app.db().execute(
                "SELECT id, served_g, left_g FROM meals WHERE capture_id = 'scale-left'").fetchone()
            scale_items = app.db().execute(
                "SELECT grams, eaten_pct FROM meal_items WHERE meal_id = ? ORDER BY id",
                (scale_meal["id"],)).fetchall()
            weighted_pct = sum(item["grams"] * item["eaten_pct"] for item in scale_items) / sum(
                item["grams"] for item in scale_items)
            assert scale_meal["served_g"] == 300
            assert 0 <= scale_meal["left_g"] <= 300
            assert abs(scale_meal["left_g"] - 300 * (1 - weighted_pct / 100)) < 1e-9
    finally:
        (food_id.available, food_id.identify, food_id.classify_regions,
         plate_items.items_on_plate, plate_items.items_eaten, plate_items.view) = originals


def test_low_intake_alert_created_when_leftovers_complete_streak():
    import cv2
    import numpy as np
    import food_id
    import plate_items

    originals = (food_id.available, food_id.identify, food_id.classify_regions, plate_items.items_on_plate,
                 plate_items.items_eaten, plate_items.view)
    food_id.available = lambda: True
    food_id.identify = lambda _image, _names: [{"name": "rice", "score": 0.9}]
    food_id.classify_regions = lambda _regions, _names: ["rice"]

    def no_clusters(_image, _k):
        raise ValueError("too little food found")

    plate_items.items_on_plate = no_clusters
    plate_items.items_eaten = lambda _served, _cleared, _k: [
        {"x": 0, "y": 0, "served_cm2": 10, "eaten_pct": 20, "method": "mat"}]
    plate_items.view = lambda _image: (np.full((300, 300, 3), 100, np.uint8), "mat")
    app, c = make(seeded=False, analyse="sync")
    ok, encoded = cv2.imencode(".jpg", np.full((100, 120, 3), 100, np.uint8))
    assert ok
    jpeg = encoded.tobytes()
    try:
        with app.app_context():
            rid = app.db().execute(
                "INSERT INTO residents (name, low_pct, streak) VALUES ('Alert test', 50, 3)").lastrowid
            app.record_meal(rid, "2026-10-14T10:00", "Earlier 1", 100, 60, "manual")
            app.record_meal(rid, "2026-10-14T11:00", "Earlier 2", 100, 60, "manual")
            assert app.db().execute("SELECT COUNT(*) FROM alerts WHERE resident_id = ?", (rid,)).fetchone()[0] == 0

        def burst(phase):
            return c.post("/capture/upload", content_type="multipart/form-data", data={
                "meal_id": "leftovers-alert", "phase": phase, "resident_id": str(rid),
                "frames": [(BytesIO(jpeg), f"{phase}-{index}.jpg") for index in range(3)]})

        assert burst("served").status_code == 201
        with app.app_context():
            assert app.db().execute("SELECT COUNT(*) FROM alerts WHERE resident_id = ?", (rid,)).fetchone()[0] == 0
        assert burst("cleared").status_code == 201
        with app.app_context():
            alerts = app.db().execute(
                "SELECT message FROM alerts WHERE resident_id = ? AND message NOT LIKE '%protein%'", (rid,)).fetchall()
            assert len(alerts) == 1 and "ate under 50%" in alerts[0]["message"]
    finally:
        (food_id.available, food_id.identify, food_id.classify_regions,
         plate_items.items_on_plate, plate_items.items_eaten, plate_items.view) = originals


def test_leftovers_alert_state_excludes_current_meal():
    import cv2
    import numpy as np
    import food_id
    import plate_items

    originals = (food_id.available, food_id.identify, food_id.classify_regions, plate_items.items_on_plate,
                 plate_items.items_eaten, plate_items.view)
    food_id.available = lambda: True
    food_id.identify = lambda _image, _names: [{"name": "rice", "score": 0.9}]
    food_id.classify_regions = lambda _regions, _names: ["rice"]

    def no_clusters(_image, _k):
        raise ValueError("too little food found")

    plate_items.items_on_plate = no_clusters
    plate_items.items_eaten = lambda _served, _cleared, _k: [
        {"x": 0, "y": 0, "served_cm2": 10, "eaten_pct": 40, "method": "mat"}]
    plate_items.view = lambda _image: (np.full((300, 300, 3), 100, np.uint8), "mat")
    app, c = make(seeded=False, analyse="sync")
    ok, encoded = cv2.imencode(".jpg", np.full((100, 120, 3), 100, np.uint8))
    assert ok
    jpeg = encoded.tobytes()
    try:
        with app.app_context():
            prior_rid = app.db().execute(
                "INSERT INTO residents (name, low_pct, streak) VALUES ('Prior streak', 50, 2)").lastrowid
            new_rid = app.db().execute(
                "INSERT INTO residents (name, low_pct, streak) VALUES ('New streak', 50, 2)").lastrowid
            app.record_meal(prior_rid, "2026-10-14T10:00", "A", 100, 60, "manual")
            _, alert = app.record_meal(prior_rid, "2026-10-14T11:00", "B", 100, 60, "manual")
            assert alert and app.db().execute(
                "SELECT COUNT(*) FROM alerts WHERE resident_id = ?", (prior_rid,)).fetchone()[0] == 1

        def burst(meal_id, phase, resident_id):
            return c.post("/capture/upload", content_type="multipart/form-data", data={
                "meal_id": meal_id, "phase": phase, "resident_id": str(resident_id),
                "frames": [(BytesIO(jpeg), f"{meal_id}-{phase}-{index}.jpg") for index in range(3)]})

        assert burst("prior-streak", "served", prior_rid).status_code == 201
        assert burst("prior-streak", "cleared", prior_rid).status_code == 201
        with app.app_context():
            assert app.db().execute(
                "SELECT COUNT(*) FROM alerts WHERE resident_id = ?", (prior_rid,)).fetchone()[0] == 1

        assert burst("leftovers-a", "served", new_rid).status_code == 201
        assert burst("leftovers-a", "cleared", new_rid).status_code == 201
        with app.app_context():
            assert app.db().execute(
                "SELECT COUNT(*) FROM alerts WHERE resident_id = ?", (new_rid,)).fetchone()[0] == 0
        assert burst("leftovers-b", "served", new_rid).status_code == 201
        assert burst("leftovers-b", "cleared", new_rid).status_code == 201
        with app.app_context():
            assert app.db().execute(
                "SELECT COUNT(*) FROM alerts WHERE resident_id = ?", (new_rid,)).fetchone()[0] == 1
    finally:
        (food_id.available, food_id.identify, food_id.classify_regions,
         plate_items.items_on_plate, plate_items.items_eaten, plate_items.view) = originals


def test_dashboard_eaten_percent_excludes_unmeasured_camera_meals():
    app, c = make(seeded=False)
    with app.app_context():
        rid = app.db().execute("INSERT INTO residents (name) VALUES ('Dashboard test')").lastrowid
        app.record_meal(rid, "2026-10-14T12:00", "Served only", 100, 0, "camera")

    fragment = c.get(f"/r/{rid}/data?day={TODAY.isoformat()}").data
    assert b'<div class="muted">eaten</div>' not in fragment
    assert b'<div class="big">1</div><div class="muted">meals logged</div>' in fragment


def test_dashboard_nutrition_totals_are_eaten_weighted():
    app, c = make(seeded=False)
    with app.app_context():
        rid = app.db().execute("INSERT INTO residents (name) VALUES ('Nutrition dashboard')").lastrowid
        app.record_meal(rid, "2026-10-14T12:00", "Rice", 100, 50, "manual", items=[{
            "name": "Rice", "grams": 100, "kcal": 100, "protein_g": 10, "carbs_g": 20, "fat_g": 5,
            "quantity": "serving", "eaten_pct": 50}])

    fragment = c.get(f"/r/{rid}/data?day={TODAY.isoformat()}").data
    assert re.search(rb'<div class="goal-label">Calories</div>\s*<div class="goal-value"><span class="big">50</span>', fragment)
    assert b"1750 kcal to go" in fragment
    assert re.search(rb'<tr class="total">.*?<th class="num">100</th>', fragment, re.S)


def test_goals_from_profile_form():
    app, c = make(seeded=False)
    with app.app_context():
        rid = app.db().execute("INSERT INTO residents (name, weight_kg) VALUES ('Goals', 60)").lastrowid
        app.db().commit()
    fragment = c.get(f"/r/{rid}/data?day={TODAY.isoformat()}").data
    assert b"/ 60 g" in fragment and b"/ 1800 kcal" in fragment
    c.post(f"/r/{rid}/edit", data={"name": "Goals", "weight_kg": "60", "kcal_goal": "1500", "protein_goal": "",
                                   "carbs_goal": "180", "fat_goal": "50"})
    fragment = c.get(f"/r/{rid}/data?day={TODAY.isoformat()}").data
    assert b"/ 1500 kcal" in fragment and b"/ 180 g" in fragment and b"/ 50 g" in fragment and b"/ 60 g" in fragment


def test_old_meals_get_macros_from_food_list():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "old.db")
    old = sqlite3.connect(path)
    old.executescript("""
CREATE TABLE residents (id INTEGER PRIMARY KEY, name TEXT NOT NULL, age INTEGER, notes TEXT,
  low_pct REAL NOT NULL DEFAULT 50, streak INTEGER NOT NULL DEFAULT 3, weight_kg REAL);
CREATE TABLE meals (id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL, served_at TEXT NOT NULL,
  label TEXT, served_g REAL NOT NULL, left_g REAL NOT NULL, source TEXT NOT NULL DEFAULT 'manual');
CREATE TABLE meal_items (id INTEGER PRIMARY KEY, meal_id INTEGER NOT NULL, name TEXT NOT NULL,
  protein_g REAL NOT NULL, eaten_pct REAL NOT NULL);
INSERT INTO residents (name) VALUES ('Old');
INSERT INTO meals (resident_id, served_at, label, served_g, left_g, source) VALUES (1, '2026-10-14T08:00', 'Idli', 200, 0, 'camera');
INSERT INTO meal_items (meal_id, name, protein_g, eaten_pct) VALUES (1, 'Idli', 4, 100);
INSERT INTO meals (resident_id, served_at, label, served_g, left_g, source) VALUES (1, '2026-10-14T13:00', 'Mixed', 300, 0, 'camera');
INSERT INTO meal_items (meal_id, name, protein_g, eaten_pct) VALUES (2, 'Idli', 4, 100), (2, 'Unknown dish', 1, 100);
INSERT INTO meals (resident_id, served_at, label, served_g, left_g, source) VALUES (1, '2026-10-14T19:00', 'Glasses', 100, 40, 'glasses');
INSERT INTO meal_items (meal_id, name, protein_g, eaten_pct) VALUES (3, 'Idli', 4, 60);
""")
    old.commit()
    old.close()
    app = create_app(path, today=TODAY, meals_root=os.path.join(d, "meals"))
    idli = next(f for f in load_foods(app.config["FOODS"]) if f["name"].lower() == "idli")
    with app.app_context():
        rows = app.db().execute("SELECT name, grams, kcal, carbs_g, fat_g, protein_g FROM meal_items ORDER BY id").fetchall()
    backup, = Path(d).glob("old.db.pre-task7-*.bak")
    original = sqlite3.connect(backup)
    try:
        assert original.execute("SELECT count(*), sum(protein_g) FROM meal_items").fetchone() == (4, 13)
        assert original.execute("SELECT count(*) FROM meals").fetchone()[0] == 3
        assert "grams" not in [column[1] for column in original.execute("PRAGMA table_info(meal_items)")]
    finally:
        original.close()
    assert rows[0]["grams"] == 200 and rows[0]["kcal"] == nutrition(idli, 200)["kcal"] and rows[0]["carbs_g"] is not None
    assert rows[0]["protein_g"] == 4
    typical = sum(f["serving_g"] for f in load_foods(app.config["FOODS"])) / len(load_foods(app.config["FOODS"]))
    assert rows[1]["grams"] == nutrition(idli, 300 * idli["serving_g"] / (idli["serving_g"] + typical))["grams"]
    assert rows[2]["kcal"] is None
    assert rows[3]["grams"] == nutrition(idli, idli["serving_g"])["grams"]


def test_three_served_captures_appear_on_dashboard_and_in_records():
    import cv2
    import food_id
    import numpy as np
    import plate_items

    originals = food_id.available, food_id.identify, food_id.classify_regions, plate_items.items_on_plate, plate_items.view
    food_id.available = lambda: True
    food_id.identify = lambda _image, _names: [{"name": "rice", "score": 0.9}]
    food_id.classify_regions = lambda _regions, _names: ["rice"]
    plate_items.items_on_plate = lambda _image, _k: [
        {"x": 0, "y": 0, "area_cm2": 10, "method": "mat"}]
    plate_items.view = lambda _image: (np.full((300, 300, 3), 100, np.uint8), "mat")
    app, c = make(analyse="sync")
    ok, encoded = cv2.imencode(".jpg", np.full((100, 120, 3), 100, np.uint8))
    assert ok
    labels = [f"Dashboard test {index}" for index in range(3)]
    try:
        for index, label in enumerate(labels):
            response = c.post("/capture/upload", content_type="multipart/form-data", data={
                "meal_id": f"dashboard-{index}", "phase": "served", "resident_id": "1", "label": label,
                "frames": [(BytesIO(encoded.tobytes()), f"{index}-{frame}.jpg") for frame in range(3)]})
            assert response.status_code == 201
        with app.app_context():
            day = app.db().execute(
                "SELECT substr(served_at, 1, 10) FROM meals WHERE capture_id = 'dashboard-0'").fetchone()[0]
            assert app.db().execute(
                "SELECT COUNT(*) FROM meals WHERE capture_id LIKE 'dashboard-%' AND substr(served_at, 1, 10) = ?",
                (day,)).fetchone()[0] == 3
        page = c.get(f"/r/1?day={day}")
        fragment = c.get(f"/r/1/data?day={day}")
        assert page.status_code == fragment.status_code == 200
        assert all(label.encode() in fragment.data for label in labels)
        assert b"Last 7 days" not in page.data and b"Last 7 days" not in fragment.data
        records = c.get("/records/meals.csv").data
        assert all(label.encode() in records for label in labels)
        assert b"kcal,protein_g,carbs_g,fat_g" in c.get("/records/meals.csv").data
    finally:
        (food_id.available, food_id.identify, food_id.classify_regions,
         plate_items.items_on_plate, plate_items.view) = originals


def test_thread_analysis_queues_phases_and_deduplicates():
    import cv2
    import food_id
    import numpy as np
    import plate_items

    originals = food_id.available, food_id.identify, plate_items.plate_eaten
    original_thread = app_module.threading.Thread
    served_identify_started, release_served_identify = threading.Event(), threading.Event()
    reidentify_started, release_reidentify = threading.Event(), threading.Event()
    calls, calls_lock, threads = [], threading.Lock(), []

    def identify(_image, _names):
        with calls_lock:
            calls.append(len(calls) + 1)
            call_number = len(calls)
        if call_number == 1:
            served_identify_started.set()
            if not release_served_identify.wait(10):
                raise TimeoutError("served identify timed out")
        elif call_number == 2:
            reidentify_started.set()
            if not release_reidentify.wait(10):
                raise TimeoutError("reanalysis identify timed out")
        return [{"name": "rice", "score": 0.9}]

    food_id.available = lambda: True
    food_id.identify = identify
    plate_items.plate_eaten = lambda *_: {
        "method": "plate", "eaten_pct": 50, "served_cm2": 10, "left_cm2": 5, "eaten_area_pct": 50}
    app, c = make(analyse="thread")

    def tracked_thread(*args, **kwargs):
        thread = original_thread(*args, **kwargs)
        threads.append(thread)
        return thread

    app_module.threading.Thread = tracked_thread

    ok, encoded = cv2.imencode(".jpg", np.full((100, 120, 3), 100, np.uint8))
    assert ok
    jpeg = encoded.tobytes()

    def burst(phase):
        return c.post("/capture/upload", content_type="multipart/form-data", data={
            "meal_id": "thread-pending", "phase": phase, "resident_id": "1",
            "frames": [(BytesIO(jpeg), f"{i}.jpg") for i in range(3)]})

    try:
        assert burst("served").status_code == 201
        assert served_identify_started.wait(5)
        assert len(threads) == 1
        assert burst("cleared").status_code == 201
        assert len(threads) == 2

        release_served_identify.set()
        for thread in tuple(threads):
            thread.join(10)
            assert not thread.is_alive()
        with app.app_context():
            analysis = app.db().execute(
                "SELECT status FROM analyses WHERE meal_id = 'thread-pending'").fetchone()
            meal = app.db().execute(
                "SELECT source FROM meals WHERE capture_id = 'thread-pending'").fetchone()
            assert analysis and analysis["status"] == "done"
            assert meal and meal["source"] == "camera"

        assert c.post("/capture/m/thread-pending/analyse").status_code == 302
        assert reidentify_started.wait(5)
        assert len(threads) == 3
        assert c.post("/capture/m/thread-pending/analyse").status_code == 302
        assert len(threads) == 3
        release_reidentify.set()
        threads[-1].join(10)
        assert not threads[-1].is_alive()
        assert len(calls) == 2
        with app.app_context():
            analysis = app.db().execute(
                "SELECT status FROM analyses WHERE meal_id = 'thread-pending'").fetchone()
            assert analysis and analysis["status"] == "done"
    finally:
        release_served_identify.set()
        release_reidentify.set()
        for thread in tuple(threads):
            thread.join(10)
        app_module.threading.Thread = original_thread
        food_id.available, food_id.identify, plate_items.plate_eaten = originals


def test_capture_analysis_error_and_unavailable():
    import cv2
    import numpy as np
    import food_id
    import plate_items

    originals = (food_id.available, food_id.identify, plate_items.items_eaten, plate_items.plate_eaten)
    app, c = make(analyse="sync")
    ok, encoded = cv2.imencode(".jpg", np.full((100, 120, 3), 100, np.uint8))
    assert ok
    jpeg = encoded.tobytes()

    def burst(mid, phase):
        return c.post("/capture/upload", content_type="multipart/form-data", data={
            "meal_id": mid, "phase": phase, "resident_id": "1",
            "frames": [(BytesIO(jpeg), "f.jpg")]})

    try:
        food_id.available = lambda: True
        food_id.identify = lambda _image, _names: [{"name": "rice", "score": 0.9}, {"name": "dal", "score": 0.88}]
        plate_items.items_eaten = lambda *_: (_ for _ in ()).throw(ValueError("segmentation failed"))
        plate_items.plate_eaten = lambda *_: (_ for _ in ()).throw(ValueError("no plate found"))
        assert burst("analysis-error", "served").status_code == 201
        assert burst("analysis-error", "cleared").status_code == 201
        with app.app_context():
            status = app.db().execute("SELECT status, error FROM analyses WHERE meal_id = 'analysis-error'").fetchone()
            assert status["status"] == "error" and status["error"] == "no plate found"
            meal = app.db().execute("SELECT id, source, left_g FROM meals WHERE capture_id = 'analysis-error'").fetchone()
            assert meal and meal["source"] == "camera" and meal["left_g"] == 0
            assert app.db().execute("SELECT eaten_pct FROM meal_items WHERE meal_id = ?", (meal["id"],)).fetchall()[0][0] == 100

        food_id.available = lambda: False
        assert burst("analysis-unavailable", "served").status_code == 201
        with app.app_context():
            status = app.db().execute("SELECT status, error FROM analyses WHERE meal_id = 'analysis-unavailable'").fetchone()
            assert status["status"] == "unavailable"
            assert status["error"] == "install requirements-food.txt to identify food"
    finally:
        (food_id.available, food_id.identify, plate_items.items_eaten, plate_items.plate_eaten) = originals


def test_whole_image_confirmation_and_catalog_correction():
    from unittest.mock import patch
    import cv2
    import numpy as np
    import food_id

    with patch.dict(os.environ, {"FOOD_RECOGNIZER": "whole"}):
        app, c = make(analyse="sync", recognizer=None)
    ok, jpeg = cv2.imencode(".jpg", np.zeros((120, 160, 3), np.uint8))
    assert ok

    def uncertain(views, names):
        assert len(views) == 1 and len(names) == 61
        scores = np.zeros((1, len(names)), dtype=np.float32)
        scores[0, names.index("idli")] = .70
        scores[0, names.index("dosa")] = .67
        scores[0, names.index("poha")] = .6
        return scores

    with patch.object(food_id, "available", return_value=True), patch.object(food_id, "scores", side_effect=uncertain) as scoring:
        assert c.post("/capture/upload", data={"meal_id": "confirm-test", "phase": "served",
                      "frames": [(BytesIO(jpeg.tobytes()), "frame.jpg")]}).status_code == 201
        entry = next(x for x in c.get("/api/captures").json if x["meal_id"] == "confirm-test")
        assert entry["analysis"]["status"] == "confirmation_required"
        assert [f["name"] for f in entry["analysis"]["foods"]] == ["idli", "dosa", "poha"]
        detail = c.get("/capture/m/confirm-test").get_data(as_text=True)
        assert "Confirm the food before saving nutrition" in detail and "Save entry" not in detail
        with app.app_context():
            assert app.db().execute("SELECT 1 FROM meals WHERE capture_id='confirm-test'").fetchone() is None
        assert c.post("/capture/m/confirm-test/record", data={"items": "idli"}).status_code == 409
        assert c.post("/capture/m/confirm-test/confirm-food", data={"food": "new food"}).status_code == 400
        custom = c.post("/api/custom-foods", data={"name": "Family idli", "serving_g": "60"}).json
        manual = c.post("/capture/m/confirm-test/confirm-food", data={"food": custom["id"]})
        assert manual.status_code == 302 and "/manual?food=" in manual.location
        assert custom["id"].encode() in c.get(manual.location).data
        legacy_choice = c.post("/capture/m/confirm-test/confirm-food", data={"food": "chapati"})
        assert legacy_choice.status_code == 302 and "/manual?food=" in legacy_choice.location
        assert c.post("/capture/m/confirm-test/manual", data={"food_id": "legacy:chapati", "grams": "40"}).status_code == 200
        assert c.post("/capture/m/confirm-test/confirm-food", data={"food": "idli"}).status_code == 409
        assert scoring.call_count == 1
        with app.app_context():
            item = app.db().execute("SELECT i.* FROM meal_items i JOIN meals m ON i.meal_id=m.id "
                                    "WHERE m.capture_id='confirm-test'").fetchone()
            chapati = next(f for f in load_foods(app.config["FOODS"]) if f["name"] == "chapati")
            assert item["name"] == "Chapati"
            assert item["kcal"] == round(chapati["kcal_100g"] * .4, 6)


def test_recognition_logs_unrounded_scores_for_uploaded_jpeg(caplog):
    from unittest.mock import patch
    from PIL import Image
    import numpy as np
    import food_id

    with patch.dict(os.environ, {"LOG_FOOD_RECOGNITION": "1"}):
        app, client = make(analyse="sync", recognizer="whole")
    photo = BytesIO()
    Image.new("RGB", (160, 120)).save(photo, format="JPEG")
    photo.seek(0)

    def scores(views, names):
        values = np.zeros((len(views), len(names)), dtype=np.float32)
        values[0, names.index("apple")] = 0.027961
        values[0, names.index("pickle")] = 0.000054
        return values

    with patch.object(food_id, "available", return_value=True), patch.object(food_id, "scores", side_effect=scores):
        response = client.post("/capture/upload", data={
            "meal_id": "uploaded-photo", "phase": "served", "source": "upload", "frames": [(photo, "photo.jpg")],
        })
    assert response.status_code == 201
    assert response.json["meta"]["fw"] == "manual-upload"
    [entry] = client.get("/api/captures").json
    assert entry["served"]["source"] == "upload"
    assert entry["analysis"]["status"] == "confirmation_required"
    [log] = [json.loads(message.removeprefix("Food recognition ")) for message in caplog.messages
             if message.startswith("Food recognition ")]
    assert log["meal_id"] == "uploaded-photo" and log["source"] == "upload"
    assert log["image_size"] == [160, 120] and log["candidate_count"] == 61
    [whole] = log["scores"]
    assert whole["stage"] == "whole" and len(whole["top5"]) == 5
    assert whole["top5"][0] == {"name": "apple", "score": float(np.float32(0.027961))}
    assert whole["margin"] == float(np.float32(0.027961) - np.float32(0.000054))
    assert log["result"] == entry["analysis"]["foods"] and log["needs_confirmation"] is True


def test_records_pages_render():
    _app, c = make()
    for url in ("/records", "/records/data", "/records?resident=1&q=dal&page=2"):
        assert c.get(url).status_code == 200, url


def test_manual_meal_catalog_custom_food_photos_and_restart():
    import json
    from unittest.mock import patch
    import cv2
    import numpy as np
    from werkzeug.datastructures import MultiDict
    from meal_catalog import INDB_MACROS, INDB_MICROS

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        with (root / "indb.csv").open("w", newline="", encoding="utf-8") as f:
            fields = ["food_code", "food_name", "normalized_food_name", *INDB_MACROS.values(), *INDB_MICROS]
            writer = csv.DictWriter(f, fields)
            writer.writeheader()
            writer.writerow({"food_code": "TEST01", "food_name": "Fixture puttu",
                             "normalized_food_name": "fixture_puttu", "energy_kcal": 80,
                             "protein_g": 4, "carb_g": 18, "fat_g": 0, "iron_mg": 2})
        with (
            patch.dict(os.environ, {"INDB_CSV": str(root / "indb.csv"), "ANALYSE": "off"}),
            patch("socket.create_connection", side_effect=AssertionError("offline")),
        ):
            app = create_app(root / "care.db", today=TODAY, meals_root=root / "meals")
            c = app.test_client()
            assert c.get("/").status_code == 302
            assert b"Add meal manually" in c.get("/r/1").data
            url = "/r/1/meals/new"
            assert b"legacy:idli" in c.get(url).data and b"indb:TEST01" in c.get(url).data
            invalid = {"served_at": "2026-10-14T11:10", "food_id": "indb:TEST01", "grams": "-1"}
            assert c.post(url, data=invalid).status_code == 400
            manual = {"served_at": "2026-10-14T11:11", "food_id": "legacy:idli", "grams": "80.25"}
            assert c.post(url, data=manual).json["location"].endswith("day=2026-10-14")
            custom = {"name": "Home stew", "serving_g": "50", "kcal": "40", "fat_g": "0",
                      "micro_name": "Iron", "micro_unit": "µg", "micro_value": "500", "nutrition_source": "Package"}
            supplied = c.post("/api/custom-foods", data=custom)
            assert supplied.status_code == 201 and supplied.json["protein_g"] is None
            assert c.post("/api/custom-foods", data=dict(custom, name="HOME STEW")).status_code == 409
            assert supplied.json["id"].encode() in c.get(url).data

            image = np.zeros((8, 8, 3), np.uint8)
            jpeg = cv2.imencode(".jpg", image)[1].tobytes()
            png = cv2.imencode(".png", image)[1].tobytes()
            submission = MultiDict([("served_at", "2026-10-14T11:12"), ("food_id", "indb:TEST01"),
                                    ("food_id", supplied.json["id"]), ("grams", "150"), ("grams", "25"),
                                    ("photos", (BytesIO(jpeg), "served.jpg")), ("photos", (BytesIO(png), "other.png"))])
            assert c.post(url, data=submission).status_code == 200

            restarted = create_app(root / "care.db", today=TODAY, meals_root=root / "meals")
            c = restarted.test_client()
            with restarted.app_context():
                d = restarted.db()
                meals = d.execute("SELECT * FROM meals ORDER BY id").fetchall()
                assert len(meals) == 2 and not meals[0]["capture_id"] and meals[1]["served_g"] == 175
                rows = d.execute("SELECT * FROM meal_items WHERE meal_id = ? ORDER BY id", (meals[1]["id"],)).fetchall()
                assert [(row["kcal"], row["protein_g"], row["fat_g"]) for row in rows] == [(120, 6, 0), (20, None, 0)]
                assert json.loads(rows[1]["micronutrients"])[0]["value"] == 250
                assert rows[1]["nutrition_source"] == "Package"
                capture_id = meals[1]["capture_id"]
            detail = c.get(f"/capture/m/{capture_id}").data
            assert b"140" in detail and b"3.25 mg" in detail and b"Home stew" in detail
            for frame in ("frame_00.jpg", "frame_01.jpg"):
                assert c.get(f"/capture/meals/{capture_id}/served/{frame}").data.startswith(b"\xff\xd8")
            assert supplied.json["id"].encode() in c.get(url).data


def test_manual_weight_combinations_match_preview_and_saved_nutrition():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        app = create_app(root / "care.db", today=TODAY, meals_root=root / "photos")
        c = app.test_client()
        assert c.get("/").status_code == 302
        url = "/r/1/meals/new"
        page = c.get(url).text
        assert "full served portion as consumed" in page
        assert "Remaining weight (g, optional)" in page and "Consumed weight (g, optional)" in page
        food = c.post("/api/custom-foods", data={"name": "Test meal food", "serving_g": "100", "kcal": "100",
                      "micro_name": "Iron", "micro_unit": "mg", "micro_value": "100"}).json
        cases = [
            (("100", "", ""), (100, 0, 100)),
            (("100", "25", ""), (100, 25, 75)),
            (("100", "", "35"), (100, 65, 35)),
            (("100", "25", "75"), (100, 25, 75)),
            (("", "", "35"), (35, 0, 35)),
            (("", "25", "35"), (60, 25, 35)),
            (("100", "", "0"), (100, 100, 0)),
            (("100", "100", "0"), (100, 100, 0)),
            (("100", "0", ""), (100, 0, 100)),
            (("0", "", ""), (0, 0, 0)),
            (("", "", "0"), (0, 0, 0)),
            (("0.3", "0.2", "0.1"), (0.3, 0.2, 0.1)),
            (("", "25", ""), None),
            (("", "", ""), None),
            (("-1", "", ""), None),
            (("100", "-1", ""), None),
            (("100", "", "-1"), None),
            (("100", "101", ""), None),
            (("100", "", "101"), None),
            (("0", "0", "1"), None),
            (("100", "25", "60"), None),
            (("100", "25", "80"), None),
            (("inf", "", ""), None),
            (("1000001", "", ""), None),
        ]
        for index, ((served, remaining, consumed), expected) in enumerate(cases):
            form = dict(food_id=food["id"], served_at=f"{TODAY}T12:00", label=f"Case {index}",
                        served_weight=served, remaining_weight=remaining, grams=consumed)
            preview = c.post("/api/meals/micronutrient-preview", data=form)
            saved = c.post(url, data=form)
            assert preview.status_code == saved.status_code == (400 if expected is None else 200), form
            if expected is None:
                assert preview.json == saved.json
            else:
                assert preview.json["total"][0]["value"] == expected[2]
                with app.app_context():
                    row = app.db().execute("SELECT m.served_g, m.left_g, i.grams, i.kcal FROM meals m "
                                           "JOIN meal_items i ON i.meal_id=m.id WHERE m.label=?",
                                           (form["label"],)).fetchone()
                    assert tuple(row) == (*expected, expected[2])
        with app.app_context():
            assert app.db().execute("SELECT count(*) FROM meals").fetchone()[0] == sum(
                expected is not None for _, expected in cases)


def test_manual_meal_with_photo_calculates_and_edits_each_food_independently():
    from PIL import Image
    from werkzeug.datastructures import MultiDict

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        app = create_app(root / "care.db", today=TODAY, meals_root=root / "photos")
        c = app.test_client()
        assert c.get("/").status_code == 302
        photo = BytesIO()
        Image.new("RGB", (32, 24), "green").save(photo, format="JPEG")
        photo.seek(0)
        form = MultiDict({"food_id": ["legacy:apple", "legacy:banana", "legacy:idli"],
                          "served_weight": ["100", "120", ""], "remaining_weight": ["", "30", ""],
                          "grams": ["", "", "0"], "served_at": f"{TODAY}T12:00"})
        form.add("photos", (photo, "meal.jpg"))
        response = c.post("/r/1/meals/new", data=form)
        assert response.status_code == 200, response.json
        with app.app_context():
            db = app.db()
            meal_id, capture_id, served, left = db.execute("SELECT id,capture_id,served_g,left_g FROM meals").fetchone()
            assert (served, left) == (220, 30)
            items = db.execute("SELECT id,grams FROM meal_items ORDER BY id").fetchall()
            assert [item["grams"] for item in items] == [100, 90, 0]
        capture = "/capture/m/" + capture_id
        detail = c.get(capture).text
        assert "Served 120 g" in detail and "Remaining 30 g" in detail
        form = MultiDict({"food_id": ["legacy:apple", "legacy:banana", "legacy:idli"],
                          "meal_item_id": [str(item["id"]) for item in items],
                          "served_weight": ["60", "", ""], "remaining_weight": ["", "", ""],
                          "grams": ["", "30", ""]})
        assert c.post(capture + "/manual", data=form).status_code == 200
        with app.app_context():
            db = app.db()
            assert [tuple(row) for row in db.execute("SELECT id,served_g,left_g FROM meals")] == [(meal_id, 90, 0)]
            assert [row[0] for row in db.execute("SELECT grams FROM meal_items ORDER BY id")] == [60, 30, 0]


def test_dashboard_edits_standalone_meal_in_place():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        app = create_app(root / "care.db", today=TODAY, meals_root=root / "photos")
        c = app.test_client()
        assert c.get("/").status_code == 302
        form = {"food_id": "legacy:apple", "served_weight": "100", "remaining_weight": "40",
                "served_at": f"{TODAY}T12:00", "label": "Lunch"}
        assert c.post("/r/1/meals/new", data=form).status_code == 200
        with app.app_context():
            db = app.db()
            meal_id = db.execute("SELECT id FROM meals").fetchone()[0]
            original = tuple(db.execute("SELECT * FROM meal_items").fetchone())
        url = f"/r/1/meals/{meal_id}/edit"
        assert f'href="{url}">Edit entry' in c.get("/r/1").text
        editor = c.get(url).text
        assert "Edit meal foods" in editor and 'value="Lunch"' in editor
        assert c.post(url, data={"food_id": "legacy:apple", "meal_item_id": original[0],
                                 "served_at": form["served_at"], "label": "Renamed lunch"}).status_code == 200
        with app.app_context():
            db = app.db()
            assert tuple(db.execute("SELECT * FROM meal_items").fetchone()) == original
            assert tuple(db.execute("SELECT label, served_g, left_g FROM meals").fetchone()) == ("Renamed lunch", 100, 40)
        assert c.post(url, data={**form, "grams": "25", "served_weight": "", "remaining_weight": "",
                                 "meal_item_id": original[0]}).status_code == 200
        with app.app_context():
            db = app.db()
            assert [tuple(row) for row in db.execute("SELECT id, served_g, left_g FROM meals")] == [(meal_id, 25, 0)]
            assert tuple(db.execute("SELECT grams,kcal FROM meal_items").fetchone()) == (25, 13)


def test_manual_correction_updates_confident_capture_and_survives_reanalysis():
    from unittest.mock import patch
    import cv2
    import numpy as np
    import food_id
    from werkzeug.datastructures import MultiDict

    app, c = make(analyse="sync", recognizer="whole")
    jpeg = cv2.imencode(".jpg", np.zeros((120, 160, 3), np.uint8))[1].tobytes()

    def confident(views, names):
        assert len(views) == 1 and len(names) == 61
        scores = np.zeros((1, len(names)), dtype=np.float32)
        scores[0, names.index("idli")] = .95
        return scores

    with patch.object(food_id, "available", return_value=True), patch.object(food_id, "scores", side_effect=confident) as scoring:
        for mid in ("correct", "failed"):
            if mid == "failed":
                app.config["ANALYSE"] = "off"
            assert c.post("/capture/upload", data={"meal_id": mid, "phase": "served",
                          "frames": [(BytesIO(jpeg), "frame.jpg")]}).status_code == 201
        assert c.post("/capture/m/correct/manual", data={"food_id": "legacy:idli", "grams": "80"}).status_code == 200
        with app.app_context():
            original = app.db().execute("SELECT id FROM meals WHERE capture_id = 'correct'").fetchone()["id"]
        assert b"Edit foods and quantities" in c.get("/capture/m/correct").data
        for mid in ("correct", "failed"):
            path = f"/capture/m/{mid}/manual"
            data = MultiDict([("served_at", "2026-10-14T11:12"), ("food_id", "legacy:dosa"), ("grams", "75.5"),
                              ("food_id", "legacy:idli"), ("grams", "35")])
            assert c.post(path, data=data).status_code == 200
        app.config["ANALYSE"] = "sync"
        assert c.post("/capture/m/correct/analyse").status_code == 302
        assert scoring.call_count == 1
        assert b"Foods and consumed weights entered manually" in c.get("/capture/m/correct").data
        for url in ("/capture", "/capture/table"):
            page = c.get(url)
            assert page.status_code == 200 and b"Recorded manually" in page.data
        with app.app_context():
            d = app.db()
            assert d.execute("SELECT id, served_g, source FROM meals WHERE capture_id = 'correct'").fetchone()[:] == (
                original, 110.5, "manual")
            items = d.execute("SELECT name, grams FROM meal_items WHERE meal_id = ? ORDER BY id", (original,)).fetchall()
            assert [item[:] for item in items] == [("Dosa", 75.5), ("Idli", 35)]


def test_inline_capture_confirmation_replaces_food_items_and_preserves_capture_metadata():
    import json
    from unittest.mock import patch
    import cv2
    import numpy as np
    import food_id
    from meal_catalog import INDB_MACROS, INDB_MICROS
    from werkzeug.datastructures import MultiDict

    with tempfile.TemporaryDirectory() as folder, patch("socket.create_connection", side_effect=AssertionError("offline")):
        root = Path(folder)
        with (root / "indb.csv").open("w", newline="", encoding="utf-8") as f:
            fields = ["food_code", "food_name", "normalized_food_name", *INDB_MACROS.values(), *INDB_MICROS]
            writer = csv.DictWriter(f, fields)
            writer.writeheader()
            writer.writerow({"food_code": "TEST-PUTTU", "food_name": "Fixture puttu", "normalized_food_name": "puttu",
                             "energy_kcal": 80, "protein_g": 4, "carb_g": 18, "fat_g": 0, "iron_mg": 2})
        app = create_app(root / "care.db", today=TODAY, meals_root=root / "photos")
        app.config.update(INDB=str(root / "indb.csv"), ANALYSE="sync", FOOD_RECOGNIZER="whole")
        c = app.test_client()
        assert c.get("/").status_code == 302
        assert b"Add meal manually" in c.get("/r/1").data
        custom = c.post("/api/custom-foods", data={"name": "Family stew", "serving_g": "50", "kcal": "20",
                        "micro_name": "Iron", "micro_unit": "µg", "micro_value": "500"}).json

        photos = [cv2.imencode(".jpg", np.full((32, 40, 3), level, np.uint8))[1].tobytes() for level in (0, 15, 55)]

        def uncertain(views, names):
            assert len(views) == 1 and len(names) == 61
            scores = np.zeros((1, len(names)), dtype=np.float32)
            for name, score in (("idli", .70), ("dosa", .67), ("poha", .60)):
                scores[0, names.index(name)] = score
            return scores

        with patch.object(food_id, "available", return_value=True), patch.object(food_id, "scores", side_effect=uncertain):
            for meal_id in ("three-foods", "one-food"):
                for phase, frames in (("served", photos[:2]), ("cleared", photos[2:])):
                    upload = {"meal_id": meal_id, "phase": phase, "resident_id": "1",
                              "frames": [(BytesIO(frame), "food.jpg") for frame in frames]}
                    assert c.post("/capture/upload", data=upload).status_code == 201

        def portions(*pairs):
            return MultiDict([("food_id", food) for food, _ in pairs] + [("grams", grams) for _, grams in pairs])

        detail = c.get("/capture/m/three-foods").text
        assert "Alternative recognition suggestions for the same food" in detail
        assert "Add another food item" in detail and "Confirm and save meal nutrition" in detail
        assert 'id="initialFoods" type="application/json">[]' in detail
        assert json.loads(re.search(r'id="suggestedFoods"[^>]*>(.*?)<', detail)[1]) == ["idli", "dosa", "poha"]
        with app.app_context():
            d = app.db()
            captures = [tuple(row) for row in d.execute(
                "SELECT id, phase, resident_id, created FROM captures WHERE meal_id='three-foods' ORDER BY id")]
            assert d.execute("SELECT count(*) FROM meals").fetchone()[0] == 0

        url = "/capture/m/three-foods/manual"
        assert c.post(url, data=portions(("indb:TEST-PUTTU", ""), ("legacy:banana", "60"))).status_code == 400
        preview = c.post("/api/meals/micronutrient-preview", data=portions(
            ("indb:TEST-PUTTU", "125"), (custom["id"], "25"))).json
        item_iron = next(nutrient["value"] for nutrient in preview["items"][0] if nutrient["name"] == "Iron")
        total_iron = next(nutrient["value"] for nutrient in preview["total"] if nutrient["name"] == "Iron")
        assert (item_iron, total_iron) == (2.5, 2.75)
        assert c.post("/capture/m/one-food/manual", data=portions(("legacy:idli", "80"))).status_code == 200
        original = portions(("indb:TEST-PUTTU", "125"), ("legacy:banana", "60"), (custom["id"], "25"))
        assert c.post(url, data=original).json["location"] == "/capture/m/three-foods"
        with app.app_context():
            d = app.db()
            meal = d.execute("SELECT * FROM meals WHERE capture_id='three-foods'").fetchone()
            mid = meal["id"]
            assert (meal["resident_id"], meal["served_at"], meal["served_g"]) == (1, captures[0][3], 210)
            rows = d.execute("SELECT grams, kcal, protein_g FROM meal_items WHERE meal_id=? ORDER BY id", (mid,)).fetchall()
            assert [tuple(row) for row in rows] == [(125, 100, 5), (60, 53.4, .66), (25, 10, None)]

        edited = portions(("indb:TEST-PUTTU", "100"), ("legacy:banana", "50"))
        edited.add("served_at", "2020-01-01T00:00")
        for _ in range(2):
            assert c.post(url, data=edited).status_code == 200
        with app.app_context():
            d = app.db()
            row = d.execute("SELECT id, resident_id, served_at, served_g FROM meals WHERE capture_id='three-foods'").fetchone()
            assert tuple(row) == (mid, 1, captures[0][3], 150)
            assert d.execute("SELECT count(*) FROM meals").fetchone()[0] == 2
            assert d.execute("SELECT sum(kcal), count(*) FROM meal_items WHERE meal_id=?", (mid,)).fetchone()[:] == (124.5, 2)
            assert [tuple(row) for row in d.execute(
                "SELECT id, phase, resident_id, created FROM captures WHERE meal_id='three-foods' ORDER BY id")] == captures
        for index, (phase, frame) in enumerate(zip(("served", "served", "cleared"), photos)):
            assert c.get(f"/capture/meals/three-foods/{phase}/frame_{index if phase == 'served' else 0:02}.jpg").data == frame
        detail = c.get("/capture/m/three-foods").text
        assert "Alternative recognition suggestions" in detail and "Edit foods and quantities" in detail


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)}/{len(tests)} passed")
