import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from runpy import run_path
from threading import Barrier, Event

import pytest
from PIL import Image

from app import CAMERA_JPEG_LIMIT, create_app
import esp32_queue


ENDPOINT = "/capture/esp32/upload"
TOKEN = "test-esp32-upload-token"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def receiver(tmp_path, monkeypatch):
    monkeypatch.setenv("ESP32_UPLOAD_TOKEN", TOKEN)
    monkeypatch.delenv("ESP32_RESIDENT_ID", raising=False)
    meals = tmp_path / "meals"
    app = create_app(db_path=tmp_path / "test.db", meals_root=meals)
    return app, meals / ".incoming" / "esp32"


@pytest.fixture
def jpeg():
    buffer = BytesIO()
    Image.new("RGB", (32, 24), "green").save(buffer, format="JPEG")
    return buffer.getvalue()


def upload(app, data, **kwargs):
    kwargs.setdefault("headers", HEADERS)
    kwargs.setdefault("content_type", "image/jpeg")
    return app.test_client().post(ENDPOINT, data=data, **kwargs)


def test_upload_without_residents_preserves_original_and_warns(receiver, jpeg, caplog):
    app, inbox = receiver
    response = upload(app, jpeg, environ_overrides={"REMOTE_ADDR": "192.168.1.42"})
    assert response.status_code == 201
    result = response.get_json()
    reason = "No resident existed when the photo was registered."
    assert set(result) == {"filename", "received_at", "bytes", "warning"}
    assert reason in result["warning"]
    assert reason in caplog.text
    saved, = inbox.iterdir()
    assert saved.name == result["filename"]
    assert saved.suffix == ".jpg"
    assert saved.read_bytes() == jpeg
    assert result["bytes"] == len(jpeg)
    timestamp = datetime.fromisoformat(result["received_at"])
    assert timestamp.utcoffset() == timedelta(0)
    assert timestamp.strftime("%Y%m%dT%H%M%S.%fZ") in saved.name
    assert not esp32_queue.journal_path(saved).exists()
    with app.app_context():
        db = app.db()
        job = db.execute("SELECT * FROM esp32_upload_jobs").fetchone()
        assert job["upload_id"] == saved.stem.rsplit("-", 1)[1]
        assert job["capture_id"] == "esp32-" + job["upload_id"]
        assert Path(job["image_path"]) == saved
        assert datetime.fromisoformat(job["received_at"]) == timestamp
        assert job["resident_id"] is None and job["status"] == "awaiting_assignment"
        assert job["error"] == reason
        assert app.claim_esp32_upload() is None
        for table in ("meals", "captures", "analyses"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM residents").fetchone()[0] == 0
    # The existing home route creates a default profile. The waiting photo's
    # warning stays visible and the worker still leaves it unassigned.
    assert reason in app.test_client().get("/", follow_redirects=True).text
    with app.app_context():
        assert app.claim_esp32_upload() is None


@pytest.mark.parametrize("address", ["192.168.10.12", "192.168.4.1"])
def test_repeated_uploads_get_unique_files(receiver, jpeg, address):
    app, inbox = receiver
    results = [upload(app, jpeg, environ_overrides={"REMOTE_ADDR": address}) for _ in range(3)]
    assert all(result.status_code == 201 for result in results)
    names = {result.get_json()["filename"] for result in results}
    assert len(names) == 3
    assert {saved.name for saved in inbox.iterdir()} == names
    assert all((inbox / name).read_bytes() == jpeg for name in names)
    with app.app_context():
        rows = app.db().execute("SELECT upload_id, capture_id, image_path FROM esp32_upload_jobs").fetchall()
        assert len({row["upload_id"] for row in rows}) == len({row["capture_id"] for row in rows}) == 3
        assert {Path(row["image_path"]).name for row in rows} == names


def add_residents(app, ids=(2,)):
    with app.app_context():
        with app.db() as db:
            db.executemany("INSERT INTO residents (id, name) VALUES (?, ?)",
                           [(rid, f"Resident {rid}") for rid in ids])


def test_single_resident_assignment_after_startup_without_environment_setting(receiver, jpeg, monkeypatch):
    initial, _inbox = receiver
    add_residents(initial, (42,))
    stub_button_recognition(monkeypatch)
    for expected in (["done"], ["done", "done"]):
        app = create_app(db_path=initial.config["DB"], meals_root=initial.config["MEALS"], start_esp32_worker=True)
        try:
            accepted = upload(app, jpeg)
            assert accepted.status_code == 201
            assert set(accepted.json) == {"filename", "received_at", "bytes"}
            *_, job = wait_for_jobs(app, expected)
            assert job["resident_id"] == 42
            assert Path(job["image_path"]).name == accepted.json["filename"]
            dashboard = app.test_client().get("/r/42/data").text
            assert "awaiting resident assignment" not in dashboard
            assert dashboard.count("Consumption unconfirmed") == len(expected)
            with app.app_context():
                assert app.db().execute("SELECT count(*) FROM captures").fetchone()[0] == len(expected)
                assert app.db().execute("SELECT count(*) FROM meals").fetchone()[0] == 0
        finally:
            app.stop_esp32_worker()


def test_multiple_residents_preserve_upload_and_warn_even_with_legacy_setting(receiver, jpeg, monkeypatch):
    initial, inbox = receiver
    add_residents(initial, (1, 2))
    monkeypatch.setenv("ESP32_RESIDENT_ID", "2")
    app = create_app(db_path=initial.config["DB"], meals_root=initial.config["MEALS"])
    accepted = upload(app, jpeg)
    assert accepted.status_code == 201
    reason = "Multiple residents existed when the photo was registered."
    assert reason in accepted.json["warning"]
    assert (inbox / accepted.json["filename"]).read_bytes() == jpeg
    assert reason in app.test_client().get("/r/2/data").text
    with app.app_context():
        db = app.db()
        job = db.execute("SELECT * FROM esp32_upload_jobs").fetchone()
        assert job["resident_id"] is None and job["status"] == "awaiting_assignment"
        assert app.claim_esp32_upload() is None
        assert not esp32_queue.assign(db, job["upload_id"], 999)
        assert esp32_queue.assign(db, job["upload_id"], 2)
        claimed = app.claim_esp32_upload()
        assert claimed["resident_id"] == 2
        assert Path(claimed["image_path"]).read_bytes() == jpeg


def test_only_one_concurrent_claim_for_an_upload(receiver, jpeg):
    app, _inbox = receiver
    add_residents(app)
    assert upload(app, jpeg).status_code == 201
    barrier = Barrier(2, timeout=5)

    def claim():
        with app.app_context():
            barrier.wait()
            return app.claim_esp32_upload(now=100)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(claim), pool.submit(claim)
        jobs = [future.result(timeout=10) for future in (first, second)]
    [job] = [job for job in jobs if job is not None]
    assert job["status"] == "processing"


def test_deleting_a_resident_revokes_queue_assignment_even_if_id_is_reused(receiver, jpeg):
    app, _inbox = receiver
    add_residents(app)
    assert upload(app, jpeg).status_code == 201
    with app.app_context():
        job = app.claim_esp32_upload(now=100)
    assert app.test_client().post("/r/2/delete").status_code == 302
    with app.app_context():
        db = app.db()
        with db:
            db.execute("INSERT INTO residents (id, name) VALUES (2, 'Replacement')")
        assert app.claim_esp32_upload(now=101) is None
        assert not esp32_queue.finish(db, job["upload_id"], job["claim_token"], now=101)
        row = db.execute("SELECT resident_id, status, image_path FROM esp32_upload_jobs").fetchone()
        assert row["resident_id"] is None and row["status"] == "awaiting_assignment"
        assert Path(row["image_path"]).read_bytes() == jpeg


def test_expired_claim_recovers_after_restart_and_preserves_failed_image(receiver, jpeg):
    app, inbox = receiver
    add_residents(app)
    accept = upload(app, jpeg)
    with app.app_context():
        original = app.claim_esp32_upload(now=100, lease_seconds=10)

    restarted = create_app(db_path=app.config["DB"], meals_root=app.config["MEALS"])
    with restarted.app_context():
        assert restarted.claim_esp32_upload(now=109) is None
        db = restarted.db()
        assert not esp32_queue.finish(db, original["upload_id"], original["claim_token"], now=110)
        recovered = restarted.claim_esp32_upload(now=110)
        assert recovered["upload_id"] == original["upload_id"]
        assert recovered["capture_id"] == original["capture_id"]
        assert recovered["claim_token"] != original["claim_token"]
        assert not esp32_queue.finish(db, original["upload_id"], original["claim_token"], now=111)
        assert esp32_queue.finish(db, recovered["upload_id"], recovered["claim_token"],
                                  error="test processing failure", now=112)
        assert restarted.claim_esp32_upload(now=113) is None
        failed = db.execute("SELECT status, error, claim_token, claim_until FROM esp32_upload_jobs").fetchone()
        assert tuple(failed) == ("failed", "test processing failure", None, None)
    assert (inbox / accept.json["filename"]).read_bytes() == jpeg


def test_database_write_failure_recovers_published_jpeg_and_assigns_sole_resident(receiver, jpeg):
    app, inbox = receiver
    add_residents(app)
    # The real SQLite writer lock must not prevent the hardware's JPEG from being accepted.
    connection = sqlite3.connect(app.config["DB"])
    try:
        connection.execute("BEGIN IMMEDIATE")
        response = upload(app, jpeg)
        assert response.status_code == 201
        saved = inbox / response.json["filename"]
        assert saved.read_bytes() == jpeg
        journal = esp32_queue.journal_path(saved)
        assert journal.is_file()
        assert connection.execute("SELECT COUNT(*) FROM esp32_upload_jobs").fetchone()[0] == 0
    finally:
        connection.close()

    restarted = create_app(db_path=app.config["DB"], meals_root=app.config["MEALS"])
    with restarted.app_context():
        db = restarted.db()
        job = db.execute("SELECT * FROM esp32_upload_jobs").fetchone()
        assert job["resident_id"] == 2 and job["status"] == "queued"
        # A crash after committing the row but before clearing its journal is also replayable.
        esp32_queue.journal_upload(saved)
        claimed = restarted.claim_esp32_upload(now=100)
        assert claimed["upload_id"] == job["upload_id"] and claimed["resident_id"] == 2
        assert restarted.claim_esp32_upload(now=101) is None
        assert db.execute("SELECT COUNT(*) FROM esp32_upload_jobs").fetchone()[0] == 1
    assert not journal.exists()
    assert saved.read_bytes() == jpeg


def test_recovery_keeps_legacy_upload_waiting_if_its_resident_differs(receiver, jpeg):
    app, inbox = receiver
    add_residents(app)
    inbox.mkdir(parents=True)
    saved = inbox / "esp32-20261210T143116.220305Z-6a4534186c024229a9d113259048bb13.jpg"
    esp32_queue.journal_upload(saved)
    esp32_queue.journal_path(saved).write_text('{"resident_id": "1"}', encoding="utf-8")
    saved.write_bytes(jpeg)
    with app.app_context():
        assert app.claim_esp32_upload() is None
        db = app.db()
        job = db.execute("SELECT resident_id, status, error FROM esp32_upload_jobs").fetchone()
        assert job["resident_id"] is None and job["status"] == "awaiting_assignment"
        assert "no matching resident assignment" in job["error"]
    assert saved.read_bytes() == jpeg
    assert not esp32_queue.journal_path(saved).exists()


def test_queue_migration_preserves_existing_residents_and_meals(receiver, jpeg):
    app, inbox = receiver
    add_residents(app, (1, 2))
    inbox.mkdir(parents=True)
    existing = inbox / "esp32-20261210T143116.220305Z-6a4534186c024229a9d113259048bb13.jpg"
    existing.write_bytes(jpeg)
    with app.app_context():
        with app.db() as db:
            db.execute("DROP TABLE esp32_upload_jobs")
            db.execute("""INSERT INTO meals (id, resident_id, served_at, label, served_g, left_g)
                          VALUES (7, 1, '2026-12-10T13:00', 'Prior meal', 100, 20)""")
    restarted = create_app(db_path=app.config["DB"], meals_root=app.config["MEALS"])
    with restarted.app_context():
        db = restarted.db()
        assert db.execute("SELECT COUNT(*) FROM residents").fetchone()[0] == 2
        assert tuple(db.execute("SELECT id, label, served_g, left_g FROM meals").fetchone()) == (7, "Prior meal", 100, 20)
        assert db.execute("SELECT COUNT(*) FROM esp32_upload_jobs").fetchone()[0] == 0
    assert existing.read_bytes() == jpeg


def test_invalid_and_truncated_jpegs_are_rejected(receiver, jpeg):
    app, inbox = receiver
    for invalid in (b"not an image", b"\xff\xd8not an image\xff\xd9", jpeg[:-2]):
        response = upload(app, invalid)
        assert response.status_code == 400
        assert response.get_json()["error"]
    assert not inbox.exists()


def test_empty_body_and_unsupported_content_type(receiver, jpeg):
    app, inbox = receiver
    response = upload(app, b"")
    assert response.status_code == 400
    assert response.get_json()["error"] == "No JPEG was received."
    assert upload(app, jpeg, content_type="application/octet-stream").status_code == 415
    assert not inbox.exists()


def test_incomplete_request_body(receiver, jpeg):
    app, inbox = receiver
    response = upload(app, jpeg, environ_overrides={"CONTENT_LENGTH": str(len(jpeg) + 10)})
    assert response.status_code == 400
    assert response.get_json()["error"] == "The JPEG upload ended before the full body was received."
    assert not inbox.exists()


@pytest.mark.parametrize("streaming", [False, True])
def test_upload_byte_limit(receiver, streaming):
    app, inbox = receiver
    overrides = {"CONTENT_LENGTH": "", "wsgi.input_terminated": True} if streaming else {}
    response = upload(app, b"x" * (CAMERA_JPEG_LIMIT + 1), environ_overrides=overrides)
    assert response.status_code == 413
    assert response.get_json()["error"] == "JPEG exceeds the 4 MiB upload limit."
    assert not inbox.exists()


def test_upload_pixel_limit(receiver, jpeg, monkeypatch):
    app, inbox = receiver
    monkeypatch.setattr("app.CAMERA_JPEG_PIXEL_LIMIT", 32 * 24 - 1)
    assert upload(app, jpeg).status_code == 413
    assert not inbox.exists()


def test_requires_a_token_and_a_local_peer(receiver, jpeg):
    app, inbox = receiver
    assert upload(app, jpeg, headers={}).status_code == 401
    assert upload(app, jpeg, headers={"Authorization": "Bearer wrong"}).status_code == 401
    headers = {**HEADERS, "X-Forwarded-For": "192.168.1.42"}
    assert upload(app, jpeg, headers=headers, environ_overrides={"REMOTE_ADDR": "8.8.8.8"}).status_code == 403
    app.config["ESP32_UPLOAD_TOKEN"] = ""
    assert upload(app, jpeg).status_code == 503
    assert not inbox.exists()


def test_setup_persists_one_shared_upload_token(tmp_path, monkeypatch, capsys, jpeg):
    firmware = tmp_path / "firmware"
    config = firmware / "AssistVision_Firmware" / "upload_config.h"
    config.parent.mkdir(parents=True)
    script = firmware / "configure_esp32_upload.py"
    source = Path(__file__).resolve().parents[1] / "firmware" / script.name
    script.write_bytes(source.read_bytes())
    monkeypatch.setattr("sys.argv", [str(script)])
    run_path(str(script), run_name="__main__")
    settings = config.read_text()
    assert "ESP32_UPLOAD_URL" not in settings
    token = next(line.split('"')[1] for line in settings.splitlines() if line.startswith("#define ESP32_UPLOAD_TOKEN "))
    assert len(bytes.fromhex(token)) == 32
    run_path(str(script), run_name="__main__")
    assert config.read_text() == settings
    assert token not in capsys.readouterr().out

    monkeypatch.setattr("app.ESP32_UPLOAD_CONFIG", config)
    monkeypatch.delenv("ESP32_UPLOAD_TOKEN", raising=False)
    app = create_app(db_path=tmp_path / "test.db", meals_root=tmp_path / "meals")
    assert upload(app, jpeg, headers={"Authorization": f"Bearer {token}"}).status_code == 201

    monkeypatch.setenv("ESP32_UPLOAD_TOKEN", "")
    disabled = create_app(db_path=tmp_path / "test.db", meals_root=tmp_path / "meals")
    assert upload(disabled, jpeg, headers={"Authorization": f"Bearer {token}"}).status_code == 503


def test_failed_publish_does_not_leave_partial_file(receiver, jpeg, monkeypatch):
    app, inbox = receiver

    def fail_publish(path, destination):
        assert path.read_bytes() == jpeg
        assert not destination.exists()
        raise OSError("test write failure")

    monkeypatch.setattr(Path, "replace", fail_publish)
    response = upload(app, jpeg)
    assert response.status_code == 500
    assert response.get_json()["error"] == "The server could not save the JPEG."
    assert not list(inbox.iterdir())
    assert not list(esp32_queue.pending_dir(inbox).iterdir())


def stub_button_recognition(monkeypatch, *, score=0.9, area=None, before_scoring=None):
    import numpy as np
    import food_id
    import marker_portion
    import plate_items

    def scores(images, names, **options):
        if before_scoring:
            before_scoring()
        values = np.zeros((len(images), len(names)), dtype=np.float32)
        values[:, names.index("apple")] = score
        values[:, names.index("banana")] = 0.01
        return values

    monkeypatch.setattr(food_id, "available", lambda: True)
    monkeypatch.setattr(food_id, "scores", scores)
    monkeypatch.setattr(marker_portion, "food_footprints", lambda image: None)
    monkeypatch.setattr("apple_portion.grams_from_marker", lambda image: None)
    monkeypatch.setattr(plate_items, "items_on_plate",
                        lambda image, count: [] if area is None else [{"area_cm2": area, "method": "mat"}])


def wait_for_jobs(app, statuses, timeout=10):
    deadline = time.monotonic() + timeout
    jobs = []
    while time.monotonic() < deadline:
        with app.app_context():
            jobs = app.db().execute("SELECT * FROM esp32_upload_jobs ORDER BY received_at, upload_id").fetchall()
        if [job["status"] for job in jobs] == statuses:
            return jobs
        time.sleep(0.03)
    pytest.fail(f"Expected {statuses}, got {[job['status'] for job in jobs]}")


def button_receiver(receiver):
    app, inbox = receiver
    add_residents(app)
    return app, inbox


@pytest.mark.parametrize("area, expected_grams, expected_kcal, basis", [(60, 90, 47, "mat"), (None, 150, 78, "serving")])
def test_confident_button_food_waits_for_consumption_even_with_portion_estimate(
    receiver, jpeg, monkeypatch, area, expected_grams, expected_kcal, basis,
):
    app, inbox = button_receiver(receiver)
    stub_button_recognition(monkeypatch, area=area)
    app.start_esp32_worker()
    try:
        accepted = upload(app, jpeg)
        assert accepted.status_code == 201
        [job] = wait_for_jobs(app, ["done"])
        path = "/capture/m/" + job["capture_id"]
        client = app.test_client()
        dashboard = client.get("/r/2/data")
        assert dashboard.headers["X-Pending-Review-Count"] == "0"
        assert client.get("/r/1/data").status_code == 404
        assert "Today's Meals" in dashboard.text
        assert "Consumption unconfirmed" in dashboard.text
        assert f"{expected_kcal} kcal served (estimated)" in dashboard.text
        assert ("standard serving estimate" if basis == "serving" else "photo portion estimate") in dashboard.text
        assert job["capture_id"] not in client.get("/r/2/pending-review").text
        [entry] = client.get("/api/captures").json
        assert entry["analysis"]["foods"][0]["name"] == "apple"
        assert entry["analysis"]["status"] == "served_estimate"
        assert entry["analysis"]["items"][0]["grams"] == expected_grams
        assert entry["analysis"]["items"][0]["quantity"] == basis
        assert entry["analysis"]["items"][0]["eaten_pct"] is None
        assert entry["analysis"]["kcal"] == pytest.approx(expected_grams * 0.52)
        assert client.get(entry["served"]["thumb"]).data == jpeg
        assert (inbox / accepted.json["filename"]).read_bytes() == jpeg
        page = client.get(path)
        assert "data-button-capture" in page.text
        assert "Save served estimate" in page.text and "Confirm and save meal nutrition" in page.text
        confirm = {"food_id": "legacy:apple", "served_weight": str(expected_grams), "portion_basis": basis}
        draft = {**confirm, "save_draft": "yes"}
        assert client.post(path + "/manual", data=draft).status_code == 200
        with app.app_context():
            assert app.db().execute("SELECT count(*) FROM meals").fetchone()[0] == 0
        assert "Consumption unconfirmed" in client.get("/r/2/data").text
        assert client.post(path + "/manual", data=confirm).status_code == 200
        with app.app_context():
            db = app.db()
            assert tuple(db.execute("SELECT served_g, left_g FROM meals").fetchone()) == (expected_grams, 0)
            assert db.execute("SELECT grams FROM meal_items").fetchone()[0] == expected_grams
        detail = client.get(path).text
        assert ("standard serving estimate" if basis == "serving" else "photo portion estimate") in detail
        # A stale estimate-only submit cannot change the confirmed intake.
        assert client.post(path + "/manual", data={**draft, "served_weight": "300"}).status_code == 400
        assert client.post(path + "/manual", data={
            "food_id": "legacy:apple", "served_weight": "90", "remaining_weight": "40",
        }).status_code == 200
        with app.app_context():
            assert app.db().execute("SELECT count(*) FROM meals").fetchone()[0] == 1
            meal = app.db().execute("SELECT resident_id, served_g, left_g, source FROM meals").fetchone()
            assert tuple(meal) == (2, 90.0, 40.0, "manual")
            item = app.db().execute("SELECT grams, kcal FROM meal_items").fetchone()
            assert tuple(item) == (50.0, 26.0)
        assert client.get("/r/2/data").headers["X-Pending-Review-Count"] == "0"
        confirmed = client.get("/r/2/data").text
        assert "Consumption unconfirmed" not in confirmed
        assert confirmed.count(f'id="capture-{job["capture_id"]}"') == 1
        assert "Consumption confirmed" in confirmed and "Edit entry" in confirmed
    finally:
        app.stop_esp32_worker()


def test_dashboard_unifies_and_refreshes_meals_without_counting_served_estimates(receiver, jpeg, monkeypatch):
    from datetime import date
    import re

    app, _ = button_receiver(receiver)
    day = date(2026, 12, 11)
    app.config["TODAY"] = day
    client = app.test_client()
    stub_button_recognition(monkeypatch)
    app.start_esp32_worker()
    try:
        assert upload(app, jpeg).status_code == 201
        estimate, = wait_for_jobs(app, ["done"])
        stub_button_recognition(monkeypatch, score=0.02)
        assert upload(app, jpeg).status_code == 201
        assert upload(app, jpeg).status_code == 201
        _, review, waiting = wait_for_jobs(app, ["done", "done", "done"])
    finally:
        app.stop_esp32_worker()

    estimated_id, review_id, waiting_id = (job["capture_id"] for job in (estimate, review, waiting))
    with app.app_context():
        db = app.db()
        with db:
            db.executemany("UPDATE captures SET created=? WHERE meal_id=?", [
                (f"{day}T20:00:00", estimated_id), (f"{day}T22:00:00", review_id), (f"{day}T23:00:00", waiting_id),
            ])
        app.record_meal(2, f"{day}T17:00", "Earlier recorded meal", 100, 50, "scale", [
            dict(name="Apple", grams=100, kcal=52, protein_g=0.3, carbs_g=14, fat_g=0.2, quantity="scale", eaten_pct=50),
        ])
    for timestamp, label in ((f"{day}T21:00", "Manual meal today"), ("2026-12-10T18:00", "Manual meal yesterday")):
        assert client.post("/r/2/meals/new", data={"food_id": "legacy:apple", "grams": "50",
                                                  "served_at": timestamp, "label": label}).status_code == 200

    dashboard = f"/r/2?day={day}"
    data = f"/r/2/data?day={day}"
    before = client.get(dashboard).text
    assert before.count("<h2>Today's Meals</h2>") == 1
    assert before.index("Manual meal today") < before.index(f'id="capture-{estimated_id}"') < before.index("Earlier recorded meal")
    assert 'Consumption unconfirmed' in before and '78 kcal served (estimated)' in before
    assert review_id not in before and waiting_id not in before and "Manual meal yesterday" not in before
    pending = client.get("/r/2/pending-review").text
    assert review_id in pending and waiting_id in pending and estimated_id not in pending
    assert client.get(data).headers["X-Pending-Review-Count"] == "2"

    def calories(html):
        return re.search(r'class="goal goal-kcal">.*?class="big">(\d+)', html, re.S)[1]

    assert calories(before) == "52"  # 26 kcal manually logged plus half of the earlier 52 kcal meal.
    form = {"food_id": "legacy:banana", "served_weight": "100", "remaining_weight": "50"}
    for _ in range(2):
        assert client.post(f"/capture/m/{review_id}/manual", data=form).status_code == 200
    fragment = client.get(data)
    assert fragment.headers["X-Pending-Review-Count"] == "1"
    after = fragment.text
    assert after.count(f'id="capture-{review_id}"') == after.count(f'id="capture-{estimated_id}"') == 1
    assert after.count(f'/capture/meals/{review_id}/served/frame_00.jpg') == 1
    assert after.count('Consumption confirmed') == 3 and after.count('Consumption unconfirmed') == 1
    assert after.index(f'id="capture-{review_id}"') < after.index("Manual meal today")
    assert f'/capture/m/{review_id}?edit=1#food-editor">Edit entry' in after
    assert f'/capture/m/{estimated_id}?edit=1#food-editor">Review entry' in after
    assert "Banana" in after and "50 g" in after and calories(after) == "96"  # 52 + 44.5, using the existing rounding.
    historical = client.get("/r/2/data?day=2026-12-10").text
    assert "<h2>Meals</h2>" in historical and "Manual meal yesterday" in historical
    assert review_id not in historical and estimated_id not in historical

    restarted = create_app(db_path=app.config["DB"], meals_root=app.config["MEALS"], today=day)
    assert restarted.test_client().get(data).text == after
    with restarted.app_context():
        db = restarted.db()
        assert db.execute("SELECT count(*) FROM meals WHERE capture_id=?", (review_id,)).fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM meals WHERE capture_id=?", (estimated_id,)).fetchone()[0] == 0


@pytest.mark.parametrize("has_database_serving", [True, False])
def test_missing_catalog_serving_uses_database_or_requires_quantity_review(
    receiver, jpeg, monkeypatch, tmp_path, has_database_serving,
):
    app, _inbox = button_receiver(receiver)
    stub_button_recognition(monkeypatch)
    catalog = tmp_path / "foods.csv"
    catalog.write_text(Path(app.config["FOODS"]).read_text(encoding="utf-8").replace("apple,150,", "apple,0,"),
                       encoding="utf-8")
    app.config.update(FOODS=str(catalog), INDB=str(tmp_path / "indb.csv"))
    if has_database_serving:
        Path(app.config["INDB"]).touch()
        monkeypatch.setattr("meal_catalog.indb_catalog", lambda path: [{
            "id": "indb:a", "name": "Apple", "alias": "apple", "estimated_serving_g": 125,
        }])
    assert upload(app, jpeg).status_code == 201
    app.start_esp32_worker()
    try:
        [job] = wait_for_jobs(app, ["done"])
        client = app.test_client()
        [entry] = client.get("/api/captures").json
        assert entry["analysis"]["items"][0]["grams"] == (125 if has_database_serving else None)
        assert entry["analysis"]["status"] == ("served_estimate" if has_database_serving else "weight_required")
        assert entry["analysis"]["eaten_pct"] is None
        assert (job["capture_id"] in client.get("/r/2/pending-review").text) is not has_database_serving
    finally:
        app.stop_esp32_worker()


def test_button_served_food_and_weight_correction_recalculates_without_recording_intake(receiver, jpeg, monkeypatch):
    app, _inbox = button_receiver(receiver)
    stub_button_recognition(monkeypatch)
    app.start_esp32_worker()
    try:
        assert upload(app, jpeg).status_code == 201
        [job] = wait_for_jobs(app, ["done"])
        client = app.test_client()
        path = "/capture/m/" + job["capture_id"] + "/manual"
        assert client.post(path, data={"food_id": "legacy:banana", "served_weight": "100",
                                       "save_draft": "yes"}).status_code == 200
        [entry] = client.get("/api/captures").json
        assert entry["analysis"]["status"] == "served_estimate"
        assert entry["analysis"]["items"][0]["food_id"] == "legacy:banana"
        assert entry["analysis"]["items"][0]["grams"] == 100
        assert entry["analysis"]["kcal"] == 89
        assert entry["analysis"]["eaten_pct"] is None
        dashboard = client.get("/r/2/data").text
        assert "Banana" in dashboard and "89 kcal served (estimated)" in dashboard
        assert "Apple" not in dashboard
        with app.app_context():
            assert app.db().execute("SELECT count(*) FROM meals").fetchone()[0] == 0
            assert app.db().execute("SELECT count(*) FROM captures").fetchone()[0] == 1
    finally:
        app.stop_esp32_worker()


def test_previously_completed_confident_job_is_reconciled_without_reprocessing(receiver, jpeg, monkeypatch):
    import json

    app, _inbox = button_receiver(receiver)
    stub_button_recognition(monkeypatch)
    assert upload(app, jpeg).status_code == 201
    app.start_esp32_worker()
    [job] = wait_for_jobs(app, ["done"])
    app.stop_esp32_worker()
    with app.app_context(), app.db() as db:
        capture = db.execute("SELECT id FROM captures").fetchone()[0]
        old_items = json.dumps([dict(name="apple", grams=None, quantity=None)])
        db.execute("""UPDATE analyses SET method = 'unavailable', needs_confirmation = 1, items = ?
                      WHERE meal_id = ?""", (old_items, job["capture_id"]))
    restarted = create_app(db_path=app.config["DB"], meals_root=app.config["MEALS"], start_esp32_worker=True)
    try:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            with restarted.app_context():
                if restarted.db().execute("SELECT method FROM analyses").fetchone()[0] == "served_estimate":
                    break
            time.sleep(0.03)
        else:
            pytest.fail("Previous completed job was not reconciled")
        with restarted.app_context():
            db = restarted.db()
            assert [tuple(row) for row in db.execute("SELECT id FROM captures")] == [(capture,)]
            assert db.execute("SELECT count(*) FROM meals").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM esp32_upload_jobs WHERE status = 'done'").fetchone()[0] == 1
        assert "78 kcal served (estimated)" in restarted.test_client().get("/r/2/data").text
    finally:
        restarted.stop_esp32_worker()


def test_worker_processes_multiple_uploads_sequentially_without_delaying_http(receiver, jpeg, monkeypatch):
    app, inbox = button_receiver(receiver)
    started, release = Event(), Event()
    calls = []

    def before_scoring():
        calls.append("called")
        if len(calls) == 1:
            started.set()
            assert release.wait(timeout=8)

    stub_button_recognition(monkeypatch, score=0.02, before_scoring=before_scoring)
    app.start_esp32_worker()
    try:
        first = upload(app, jpeg)
        assert first.status_code == 201 and started.wait(timeout=8)
        second = upload(app, jpeg)
        assert second.status_code == 201
        assert calls == ["called"]
        with app.app_context():
            assert app.claim_esp32_upload() is None
        release.set()
        jobs = wait_for_jobs(app, ["done", "done"])
        assert len({job["capture_id"] for job in jobs}) == 2
        assert len(calls) == 2
        entries = app.test_client().get("/api/captures").json
        assert len(entries) == 2
        for entry in entries:
            assert entry["analysis"]["status"] == "confirmation_required"
            assert [food["name"] for food in entry["analysis"]["foods"][:2]] == ["apple", "banana"]
        assert app.test_client().get("/r/2/data").headers["X-Pending-Review-Count"] == "2"
        assert all((inbox / response.json["filename"]).read_bytes() == jpeg for response in (first, second))
    finally:
        release.set()
        app.stop_esp32_worker()


def test_worker_failure_preserves_image_and_allows_one_retry(receiver, jpeg, monkeypatch):
    app, inbox = button_receiver(receiver)
    fail = True

    def before_scoring():
        if fail:
            raise RuntimeError("test encoder failure")

    stub_button_recognition(monkeypatch, before_scoring=before_scoring)
    accepted = upload(app, jpeg)
    app.start_esp32_worker()
    try:
        [job] = wait_for_jobs(app, ["failed"])
        assert job["error"] == "test encoder failure"
        client = app.test_client()
        path = "/capture/m/" + job["capture_id"]
        assert "Retry recognition" in client.get(path).text
        [entry] = client.get("/api/captures").json
        assert client.get(entry["served"]["thumb"]).data == jpeg
        assert (inbox / accepted.json["filename"]).read_bytes() == jpeg
        fail = False
        assert client.post(path + "/analyse").status_code == 302
        assert client.post(path + "/analyse").status_code == 409
        [finished] = wait_for_jobs(app, ["done"])
        assert finished["capture_id"] == job["capture_id"] and finished["error"] is None
        with app.app_context():
            assert app.db().execute("SELECT COUNT(*) FROM captures").fetchone()[0] == 1
            assert app.db().execute("SELECT COUNT(*) FROM meals").fetchone()[0] == 0
    finally:
        app.stop_esp32_worker()


def test_worker_recovers_an_interrupted_job_on_startup_and_skips_unassigned_upload(
    receiver, jpeg, monkeypatch,
):
    import json
    import glasses_client

    app, _inbox = button_receiver(receiver)
    stub_button_recognition(monkeypatch)
    assert upload(app, jpeg).status_code == 201
    with app.app_context():
        abandoned = app.claim_esp32_upload(now=100, lease_seconds=1)
    # Simulate a crash after archiving the capture but before committing its database rows.
    meta = glasses_client.save_meal_phase(
        app.config["MEALS"], abandoned["capture_id"], "served",
        {"burst_id": 0, "firmware": esp32_queue.SOURCE, "framesize": "32x24"}, [jpeg],
    )
    meta["time_utc"] = abandoned["received_at"]
    (Path(app.config["MEALS"]) / abandoned["capture_id"] / "served" / "meta.json").write_text(
        json.dumps(meta), encoding="utf-8",
    )
    assert app.test_client().get("/api/captures").json == []
    add_residents(app, (1,))
    assert upload(app, jpeg).status_code == 201
    restarted = create_app(db_path=app.config["DB"], meals_root=app.config["MEALS"], start_esp32_worker=True)
    try:
        done, waiting = wait_for_jobs(restarted, ["done", "awaiting_assignment"])
        assert done["capture_id"] == abandoned["capture_id"]
        assert waiting["resident_id"] is None and waiting["claim_token"] is None
        with restarted.app_context():
            db = restarted.db()
            assert [row[0] for row in db.execute("SELECT meal_id FROM captures")] == [done["capture_id"]]
            assert not esp32_queue.finish(db, abandoned["upload_id"], abandoned["claim_token"])
    finally:
        restarted.stop_esp32_worker()


def test_unidentified_button_capture_enters_review(receiver, jpeg, monkeypatch):
    app, _inbox = button_receiver(receiver)
    stub_button_recognition(monkeypatch)
    monkeypatch.setattr("food_recognition.identify_whole", lambda *args, **kwargs: ([], True))
    assert upload(app, jpeg).status_code == 201
    app.start_esp32_worker()
    try:
        wait_for_jobs(app, ["done"])
        client = app.test_client()
        assert "Unidentified Food" in client.get("/r/2/pending-review").text
        [entry] = client.get("/api/captures").json
        assert entry["analysis"]["foods"] == []
        assert entry["analysis"]["kcal"] is None
        assert client.get(entry["served"]["thumb"]).data == jpeg
    finally:
        app.stop_esp32_worker()
