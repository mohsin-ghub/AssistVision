"""Resident-scoped, explicitly opted-in whole-image SigLIP references."""
import hashlib
from datetime import datetime

import numpy as np


SCHEMA = """
CREATE TABLE IF NOT EXISTS food_memory (
  capture_id TEXT PRIMARY KEY, resident_id INTEGER NOT NULL, food_id TEXT NOT NULL,
  food_name TEXT NOT NULL, embedding BLOB NOT NULL, image_sha256 TEXT NOT NULL,
  encoder TEXT NOT NULL, confirmed_at TEXT NOT NULL, source TEXT NOT NULL)
"""
MIN_SIMILARITY = .88
MIN_MARGIN = .04
DUPLICATE_SIMILARITY = .995


def unit(values):
    vector = np.asarray(values, dtype="<f4")
    norm = np.linalg.norm(vector)
    if vector.ndim != 1 or not np.isfinite(norm) or norm <= 0:
        raise ValueError("The photo embedding is unavailable.")
    return vector / norm


def similarity(blob, vector):
    if len(blob) != vector.nbytes:
        return -1.0
    return float(np.frombuffer(blob, dtype="<f4") @ vector)


def remember(db, capture_id, resident_id, food, image, embedding, encoder, limit):
    vector = unit(embedding)
    digest = hashlib.sha256(image.tobytes()).hexdigest()
    if db.execute("SELECT 1 FROM food_memory WHERE resident_id = ? AND image_sha256 = ? AND food_id != ? "
                  "AND capture_id != ? LIMIT 1", (resident_id, digest, food["food_id"], capture_id)).fetchone():
        return "This photo is already remembered under another food. Remove that reference to relabel it."
    stored = db.execute("SELECT capture_id, image_sha256, embedding FROM food_memory "
                        "WHERE resident_id = ? AND food_id = ? AND encoder = ? ORDER BY confirmed_at, capture_id",
                        (resident_id, food["food_id"], encoder)).fetchall()
    for reference in stored:
        if reference["capture_id"] != capture_id and (
            reference["image_sha256"] == digest or similarity(reference["embedding"], vector) >= DUPLICATE_SIMILARITY
        ):
            return "A matching reference is already remembered."
    db.execute("INSERT OR REPLACE INTO food_memory VALUES (?,?,?,?,?,?,?,?,?)",
               (capture_id, resident_id, food["food_id"], food["name"], vector.tobytes(), digest,
                encoder, datetime.now().isoformat(), "single-food confirmation"))
    db.execute("DELETE FROM food_memory WHERE resident_id = ? AND food_id = ? AND capture_id NOT IN "
               "(SELECT capture_id FROM food_memory WHERE resident_id = ? AND food_id = ? "
               "ORDER BY confirmed_at DESC, capture_id DESC LIMIT ?)",
               (resident_id, food["food_id"], resident_id, food["food_id"], limit))
    return "Food photo remembered."


def suggest(db, resident_id, embedding, encoder, allowed_ids):
    vector = unit(embedding)
    strongest = {}
    for row in db.execute("SELECT food_id, food_name, embedding FROM food_memory "
                          "WHERE resident_id = ? AND encoder = ?", (resident_id, encoder)):
        if row["food_id"] not in allowed_ids:
            continue
        score = similarity(row["embedding"], vector)
        if score > strongest.get(row["food_id"], {}).get("similarity", -1):
            strongest[row["food_id"]] = dict(id=row["food_id"], name=row["food_name"], similarity=score)
    ranked = sorted(strongest.values(), key=lambda food: -food["similarity"])
    if not ranked or ranked[0]["similarity"] < MIN_SIMILARITY:
        return []
    if len(ranked) > 1 and ranked[0]["similarity"] - ranked[1]["similarity"] < MIN_MARGIN:
        return []
    return ranked[:1]
