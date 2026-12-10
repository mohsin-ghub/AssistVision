"""Persistent registration and claim leases for physical ESP32 uploads."""

import json
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


UPLOAD_NAME = re.compile(r"esp32-(\d{8}T\d{6}\.\d{6}Z)-([0-9a-f]{32})\.jpg")
CAPTURE_ID = re.compile(r"esp32-[0-9a-f]{32}")
SOURCE = "esp32-button"

SCHEMA = """
CREATE TABLE IF NOT EXISTS esp32_upload_jobs (
    upload_id TEXT PRIMARY KEY,
    capture_id TEXT NOT NULL UNIQUE,
    image_path TEXT NOT NULL UNIQUE,
    received_at TEXT NOT NULL,
    resident_id INTEGER,
    status TEXT NOT NULL CHECK (
        status IN ('awaiting_assignment', 'queued', 'processing', 'failed', 'done')
    ),
    error TEXT,
    claim_token TEXT,
    claim_until INTEGER
);
CREATE INDEX IF NOT EXISTS esp32_upload_jobs_ready
    ON esp32_upload_jobs (status, received_at, upload_id);
"""


def pending_dir(inbox):
    return inbox.with_name("esp32-pending")


def journal_path(image_path):
    return pending_dir(image_path.parent) / (image_path.name + ".json")


def journal_upload(image_path, configured_resident):
    """Record the intake configuration before the JPEG becomes visible."""
    journal = journal_path(image_path)
    journal.parent.mkdir(parents=True, exist_ok=True)
    with journal.open("x", encoding="utf-8") as stream:
        json.dump({"resident_id": None if configured_resident is None else str(configured_resident)}, stream)


def register(db, image_path):
    """Commit the job before clearing its recovery journal. Safe to replay."""
    match = UPLOAD_NAME.fullmatch(image_path.name)
    if match is None:
        raise ValueError("Invalid ESP32 upload filename")
    timestamp, upload_id = match.groups()
    received_at = datetime.strptime(timestamp, "%Y%m%dT%H%M%S.%fZ").replace(tzinfo=timezone.utc)
    journal = journal_path(image_path)
    try:
        configured = str(json.loads(journal.read_text(encoding="utf-8"))["resident_id"]).strip()
    except FileNotFoundError:
        # Another process can finish registration and remove the journal first.
        if db.execute("SELECT 1 FROM esp32_upload_jobs WHERE upload_id = ?", (upload_id,)).fetchone():
            return
        raise
    resident_id = configured if re.fullmatch(r"[0-9]{1,19}", configured) else None
    with db:
        db.execute(
            """INSERT INTO esp32_upload_jobs
                   (upload_id, capture_id, image_path, received_at, resident_id, status)
               SELECT ?, ?, ?, ?, r.id,
                      CASE WHEN r.id IS NULL THEN 'awaiting_assignment' ELSE 'queued' END
                 FROM (SELECT 1) LEFT JOIN residents r ON r.id = ? AND r.id > 0
                WHERE 1
               ON CONFLICT(upload_id) DO NOTHING""",
            (upload_id, "esp32-" + upload_id, str(image_path.resolve()),
             received_at.isoformat(timespec="microseconds"), resident_id),
        )
    journal.unlink(missing_ok=True)


def recover_registrations(db, meals_root, logger):
    """Reconcile published JPEGs whose SQLite registration was interrupted."""
    inbox = Path(meals_root) / ".incoming" / "esp32"
    try:
        journals = list(pending_dir(inbox).glob("esp32-*.jpg.json"))
    except OSError:
        logger.exception("Could not read pending ESP32 upload registrations")
        return
    for journal in journals:
        image_path = inbox / journal.name.removesuffix(".json")
        try:
            if image_path.is_file():
                register(db, image_path)
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
            logger.exception("Could not recover ESP32 upload registration for %s", image_path.name)


def assign(db, upload_id, resident_id):
    """Assign a waiting upload to an existing resident."""
    with db:
        changed = db.execute(
            """UPDATE esp32_upload_jobs SET resident_id = ?, status = 'queued', error = NULL
               WHERE upload_id = ? AND status = 'awaiting_assignment'
                 AND EXISTS (SELECT 1 FROM residents WHERE id = ?)""",
            (resident_id, upload_id, resident_id),
        )
        if changed.rowcount:
            db.execute("""UPDATE captures SET resident_id = ? WHERE source = ? AND meal_id =
                          (SELECT capture_id FROM esp32_upload_jobs WHERE upload_id = ?)""",
                       (resident_id, SOURCE, upload_id))
    return changed.rowcount == 1


def clear_resident(db, resident_id):
    """Remove assignments and cancel active leases as part of resident deletion."""
    db.execute(
        """UPDATE esp32_upload_jobs SET resident_id = NULL, claim_token = NULL, claim_until = NULL,
               status = CASE WHEN status IN ('queued', 'processing') THEN 'awaiting_assignment' ELSE status END
           WHERE resident_id = ?""",
        (resident_id,),
    )


def claim(db, *, lease_seconds=300, now=None):
    """Atomically claim one queued or expired job and give it a fresh lease token."""
    if lease_seconds <= 0:
        raise ValueError("The job lease must be positive")
    now = int(time.time()) if now is None else now
    token = uuid4().hex
    with db:
        db.execute(
            """UPDATE esp32_upload_jobs SET resident_id = NULL, status = 'awaiting_assignment',
                   claim_token = NULL, claim_until = NULL
               WHERE (status = 'queued' OR (status = 'processing' AND claim_until <= ?))
                 AND NOT EXISTS (SELECT 1 FROM residents WHERE id = esp32_upload_jobs.resident_id)""",
            (now,),
        )
        db.execute(
            """UPDATE esp32_upload_jobs SET status = 'processing', claim_token = ?, claim_until = ?
               WHERE upload_id = (
                   SELECT upload_id FROM esp32_upload_jobs
                   WHERE (status = 'queued' OR (status = 'processing' AND claim_until <= ?))
                     AND NOT EXISTS (SELECT 1 FROM esp32_upload_jobs
                                     WHERE status = 'processing' AND claim_until > ?)
                   ORDER BY received_at, upload_id LIMIT 1
               )""",
            (token, now + lease_seconds, now, now),
        )
        job = db.execute("SELECT * FROM esp32_upload_jobs WHERE claim_token = ?", (token,)).fetchone()
    return job


def renew(db, upload_id, claim_token, *, lease_seconds=300):
    now = int(time.time())
    with db:
        updated = db.execute(
            """UPDATE esp32_upload_jobs SET claim_until = ?
               WHERE upload_id = ? AND claim_token = ? AND status = 'processing' AND claim_until > ?""",
            (now + lease_seconds, upload_id, claim_token, now),
        )
    return updated.rowcount == 1


@contextmanager
def keep_lease(app, job):
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(30):
            try:
                with app.app_context():
                    if not renew(app.db(), job["upload_id"], job["claim_token"]):
                        return
            except sqlite3.Error:
                app.logger.exception("Could not renew ESP32 upload lease")

    thread = threading.Thread(target=heartbeat, name="esp32-upload-lease", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def finish(db, upload_id, claim_token, *, error=None, now=None, publish=None):
    """Settle an active claim. An expired or superseded claimant cannot write its result."""
    now = int(time.time()) if now is None else now
    with db:
        changed = db.execute(
            """UPDATE esp32_upload_jobs SET status = ?, error = ?, claim_token = NULL, claim_until = NULL
               WHERE upload_id = ? AND status = 'processing' AND claim_token = ? AND claim_until > ?""",
            ("done" if error is None else "failed", error, upload_id, claim_token, now),
        )
        if changed.rowcount and publish is not None:
            publish()
    return changed.rowcount == 1


def retry(db, capture_id):
    with db:
        updated = db.execute(
            """UPDATE esp32_upload_jobs SET status = 'queued', error = NULL
               WHERE capture_id = ? AND status = 'failed'
                 AND EXISTS (SELECT 1 FROM residents WHERE id = esp32_upload_jobs.resident_id)
                 AND NOT EXISTS (SELECT 1 FROM meals WHERE meals.capture_id = esp32_upload_jobs.capture_id)""",
            (capture_id,),
        )
    return updated.rowcount == 1
