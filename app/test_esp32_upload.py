from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from runpy import run_path

import pytest
from PIL import Image

from app import CAMERA_JPEG_LIMIT, create_app


ENDPOINT = "/capture/esp32/upload"
TOKEN = "test-esp32-upload-token"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def receiver(tmp_path, monkeypatch):
    monkeypatch.setenv("ESP32_UPLOAD_TOKEN", TOKEN)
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


def test_upload_saves_original_without_creating_meal_records(receiver, jpeg):
    app, inbox = receiver
    response = upload(app, jpeg, environ_overrides={"REMOTE_ADDR": "192.168.1.42"})
    assert response.status_code == 201
    result = response.get_json()
    saved, = inbox.iterdir()
    assert saved.name == result["filename"]
    assert saved.suffix == ".jpg"
    assert saved.read_bytes() == jpeg
    assert result["bytes"] == len(jpeg)
    timestamp = datetime.fromisoformat(result["received_at"])
    assert timestamp.utcoffset() == timedelta(0)
    assert timestamp.strftime("%Y%m%dT%H%M%S.%fZ") in saved.name
    assert not Path(app.config["DB"]).exists()
    with app.app_context():
        db = app.db()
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
