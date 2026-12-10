import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from runpy import run_path
from threading import Barrier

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


def test_upload_registers_original_without_creating_meal_records(receiver, jpeg):
    app, inbox = receiver
    response = upload(app, jpeg, environ_overrides={"REMOTE_ADDR": "192.168.1.42"})
    assert response.status_code == 201
    result = response.get_json()
    assert set(result) == {"filename", "received_at", "bytes"}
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
        assert app.claim_esp32_upload() is None
        for table in ("meals", "captures", "analyses"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_repeated_uploads_get_unique_files(receiver, jpeg):
    app, inbox = receiver
    results = [upload(app, jpeg) for _ in range(3)]
    assert all(result.status_code == 201 for result in results)
    names = {result.get_json()["filename"] for result in results}
    assert len(names) == 3
    assert {saved.name for saved in inbox.iterdir()} == names
    assert all((inbox / name).read_bytes() == jpeg for name in names)
    with app.app_context():
        rows = app.db().execute("SELECT upload_id, capture_id, image_path FROM esp32_upload_jobs").fetchall()
        assert len({row["upload_id"] for row in rows}) == len({row["capture_id"] for row in rows}) == 3
        assert {Path(row["image_path"]).name for row in rows} == names


def add_residents(app):
    with app.app_context():
        with app.db() as db:
            db.executemany("INSERT INTO residents (id, name) VALUES (?, ?)", [(1, "First"), (2, "Assigned")])


@pytest.mark.parametrize("configured, expected", [("2", 2), (None, None), ("999", None), ("2.0", None)])
def test_host_resident_assignment(receiver, jpeg, monkeypatch, configured, expected):
    initial, inbox = receiver
    add_residents(initial)
    if configured is not None:
        monkeypatch.setenv("ESP32_RESIDENT_ID", configured)
    app = create_app(db_path=initial.config["DB"], meals_root=initial.config["MEALS"])
    accepted = upload(app, jpeg)
    assert accepted.status_code == 201
    with app.app_context():
        db = app.db()
        job = db.execute("SELECT * FROM esp32_upload_jobs").fetchone()
        assert job["resident_id"] == expected
        assert job["status"] == ("awaiting_assignment" if expected is None else "queued")
        if expected is None:
            assert app.claim_esp32_upload() is None
            assert not esp32_queue.assign(db, job["upload_id"], 999)
            assert esp32_queue.assign(db, job["upload_id"], 2)
        claimed = app.claim_esp32_upload()
        assert claimed["resident_id"] == 2
        assert Path(claimed["image_path"]).read_bytes() == jpeg


def test_only_one_concurrent_claim_for_an_upload(receiver, jpeg):
    app, _inbox = receiver
    add_residents(app)
    app.config["ESP32_RESIDENT_ID"] = "2"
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
    app.config["ESP32_RESIDENT_ID"] = "2"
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
    app.config["ESP32_RESIDENT_ID"] = "2"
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


def test_database_write_failure_recovers_published_jpeg_and_original_assignment(receiver, jpeg):
    app, inbox = receiver
    add_residents(app)
    app.config["ESP32_RESIDENT_ID"] = "2"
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
    restarted.config["ESP32_RESIDENT_ID"] = "1"
    with restarted.app_context():
        db = restarted.db()
        job = db.execute("SELECT * FROM esp32_upload_jobs").fetchone()
        assert job["resident_id"] == 2 and job["status"] == "queued"
        # A crash after committing the row but before clearing its journal is also replayable.
        esp32_queue.journal_upload(saved, "1")
        claimed = restarted.claim_esp32_upload(now=100)
        assert claimed["upload_id"] == job["upload_id"] and claimed["resident_id"] == 2
        assert restarted.claim_esp32_upload(now=101) is None
        assert db.execute("SELECT COUNT(*) FROM esp32_upload_jobs").fetchone()[0] == 1
    assert not journal.exists()
    assert saved.read_bytes() == jpeg


def test_queue_migration_preserves_existing_residents_and_meals(receiver, jpeg):
    app, inbox = receiver
    add_residents(app)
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
    monkeypatch.setattr("sys.argv", [str(script), "192.168.1.42", "--port", "5001"])
    run_path(str(script), run_name="__main__")
    settings = config.read_text()
    assert '"http://192.168.1.42:5001/capture/esp32/upload"' in settings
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
