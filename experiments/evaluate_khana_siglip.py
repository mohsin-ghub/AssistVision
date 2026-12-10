"""Run the unchanged AssistVision recognizer on the strict Khana validation set."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "data" / "khana_local"
DATASET = LOCAL / "pilot_v1"
CATALOG = ROOT / "data" / "foods.csv"
SOURCE = ROOT / "src" / "food_id.py"
sys.path.insert(0, str(SOURCE.parent))
import food_id  # noqa: E402

UNKNOWN = "<unknown>"
FIELDS = [
    "image_sha256", "validation_path", "ground_truth", "source_label",
    "prediction", "prediction_score", "app_top3", "raw_top3", "raw_max_scores",
    "returned_labels", "top1_correct", "app_top3_correct", "raw_top3_correct", "inference_seconds",
]


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def offline():
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

    def block_network(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto"}:
            raise RuntimeError(f"offline evaluation blocked {event}")

    sys.addaudithook(block_network)


def read_inputs():
    manifest = (DATASET / "validation.jsonl").read_bytes()
    records = [json.loads(line) for line in manifest.splitlines() if line]
    with CATALOG.open(encoding="utf-8-sig", newline="") as stream:
        labels = [row["name"].strip() for row in csv.DictReader(stream) if row["name"].strip()]
    if len(labels) != 61 or len(set(labels)) != 61:
        raise ValueError("expected the full 61-label AssistVision catalog")
    if any(row["split"] != "validation" or row["catalog_key"] not in labels for row in records):
        raise ValueError("validation manifest contains unexpected splits or catalog labels")
    direct = [row for row in records if row["mapping_status"] == "direct"]
    excluded = Counter(row["catalog_key"] for row in records if row["mapping_status"] != "direct")
    counts = Counter(row["catalog_key"] for row in direct)
    if len(counts) != 9 or set(counts.values()) != {30}:
        raise ValueError(f"expected 30 validation images per direct class; got {counts}")
    if len({row["sha256"] for row in direct}) != len(direct):
        raise ValueError("validation manifest repeats image hashes")
    # Interleave classes rather than benchmarking each class in a thermal/time block.
    direct.sort(key=lambda row: row["sha256"])
    return direct, labels, dict(excluded), digest(manifest)


def decode(row):
    path = (DATASET / row["path"]).resolve()
    if not path.is_relative_to((DATASET / "images" / "validation").resolve()):
        raise ValueError(f"image path is outside the validation split: {row['path']}")
    payload = path.read_bytes()
    if digest(payload) != row["sha256"]:
        raise ValueError(f"image hash mismatch: {row['path']}")
    image = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"cannot decode {row['path']}")
    return image


def observed_identify(image, labels):
    """Observe the original score matrix without recomputing or changing predictions."""
    scoring = food_id.scores
    observed = []

    def observe(images, names):
        result = scoring(images, names)
        observed.append(result)
        return result

    with patch.object(food_id, "scores", observe):
        begin = time.perf_counter()
        result = food_id.identify(image, labels)
        elapsed = time.perf_counter() - begin
    if len(observed) != 1 or observed[0].shape != (26, len(labels)) or not np.isfinite(observed[0]).all():
        raise ValueError("unexpected SigLIP score matrix")
    return result, observed[0], elapsed


def raw_ranking(scores, labels):
    best = scores.max(axis=0)
    indices = np.argsort(-best, kind="stable")
    return [labels[i] for i in indices[:3]], best.tolist()


def predict(row, labels, result, matrix, elapsed):
    truth = row["catalog_key"]
    shortlist = [found["name"] for found in result[:3]]
    raw_top3, best = raw_ranking(matrix, labels)
    prediction = result[0]["name"] if result else UNKNOWN
    return {
        "image_sha256": row["sha256"], "validation_path": row["path"], "ground_truth": truth,
        "source_label": row["source_label"], "prediction": prediction,
        "prediction_score": result[0]["score"] if result else "",
        "app_top3": json.dumps(shortlist), "raw_top3": json.dumps(raw_top3),
        "raw_max_scores": json.dumps(best), "returned_labels": len(result),
        "top1_correct": int(prediction == truth), "app_top3_correct": int(truth in shortlist),
        "raw_top3_correct": int(truth in raw_top3), "inference_seconds": elapsed,
    }


def batch_probe(probes, labels):
    """Measure two-image batches on validation only. The canonical run stays serial."""
    batch_seconds = []
    max_delta = 0.0
    arrays_match = ranks_match = app_match = True
    exact_arrays = 0
    for offset in range(0, len(probes), 2):
        pair = probes[offset:offset + 2]
        begin = time.perf_counter()
        combined = food_id.scores(list(itertools.chain.from_iterable(
            food_id.crops(food_id._image(image)) for image, *_ in pair)), labels)
        batch_seconds.append(time.perf_counter() - begin)
        for (image, original, expected, _), matrix in zip(pair, np.split(combined, len(pair))):
            max_delta = max(max_delta, float(np.max(np.abs(matrix - expected))))
            arrays_match &= bool(np.allclose(matrix, expected, atol=2e-5, rtol=1e-5))
            exact_arrays += int(np.array_equal(matrix, expected))
            ranks_match &= raw_ranking(matrix, labels)[0] == raw_ranking(expected, labels)[0]
            with patch.object(food_id, "scores", return_value=matrix):
                app_match &= food_id.identify(image, labels) == original
    return {
        "images": len(probes), "batch_size": 2, "max_absolute_score_difference": max_delta,
        "score_matrices_within_tolerance": arrays_match, "exact_score_matrices": exact_arrays,
        "ordered_raw_top3_match": ranks_match, "app_predictions_and_rounded_scores_match": app_match,
        "serial_seconds_per_image": sum(x[3] for x in probes) / len(probes),
        "batched_seconds_per_image": sum(batch_seconds) / len(probes),
        "used_for_baseline": False,
        "note": "Validation-only spot check. Baseline uses the original per-image call and its in-process text cache.",
    }


def divide(numerator, denominator):
    return numerator / denominator if denominator else 0.0


def results(rows, labels):
    classes = sorted({row["ground_truth"] for row in rows})
    columns = [*labels, UNKNOWN]
    matrix = Counter((row["ground_truth"], row["prediction"]) for row in rows)
    per_class = {}
    for name in classes:
        support = sum(matrix[name, col] for col in columns)
        true_positive = matrix[name, name]
        predicted = sum(matrix[truth, name] for truth in classes)
        precision = divide(true_positive, predicted)
        recall = divide(true_positive, support)
        per_class[name] = dict(support=support, correct=true_positive, accuracy=recall,
                               precision=precision, recall=recall, f1=divide(2 * precision * recall, precision + recall))
    latencies = np.array([float(row["inference_seconds"]) for row in rows])
    correct = sum(int(row["top1_correct"]) for row in rows)
    unknown = sum(row["prediction"] == UNKNOWN for row in rows)
    stats = {
        "samples": len(rows), "top1_correct": correct, "top1_accuracy": correct / len(rows),
        "app_top3_correct": sum(int(row["app_top3_correct"]) for row in rows),
        "raw_top3_correct": sum(int(row["raw_top3_correct"]) for row in rows),
        "at_least_three_app_labels": sum(int(row["returned_labels"]) >= 3 for row in rows),
        "shortlist_sizes": dict(Counter(int(row["returned_labels"]) for row in rows)),
        **{f"macro_{field}": sum(row[field] for row in per_class.values()) / len(classes)
           for field in ("precision", "recall", "f1")},
        "incorrect_known": len(rows) - correct - unknown, "unknown": unknown,
        "outside_evaluated_classes": sum(row["prediction"] not in per_class and row["prediction"] != UNKNOWN
                                         for row in rows),
        "latency_seconds": dict(mean=float(latencies.mean()), median=float(np.median(latencies)),
                                p95=float(np.percentile(latencies, 95)), total=float(latencies.sum())),
        "per_class": per_class,
        "top_confusions": [{"truth": truth, "prediction": guess, "count": count}
                           for (truth, guess), count in sorted(matrix.items(), key=lambda x: (-x[1], x[0]))
                           if truth != guess][:15],
    }
    stats["app_top3_accuracy"] = stats["app_top3_correct"] / len(rows)
    stats["raw_top3_accuracy"] = stats["raw_top3_correct"] / len(rows)
    return stats, [[truth, *(matrix[truth, column] for column in columns)] for truth in classes], columns


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def read_checkpoint(path, inputs, labels):
    if not path.exists():
        return {}
    if not path.read_bytes().endswith(b"\n"):
        raise ValueError(f"checkpoint ends with an incomplete record: {path}")
    expected = {row["sha256"]: row for row in inputs}
    done = {}
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != FIELDS:
            raise ValueError(f"unexpected predictions header: {path}")
        for row in reader:
            key = row["image_sha256"]
            source = expected.get(key)
            try:
                if None in row or None in row.values() or not source or key in done:
                    raise ValueError
                truth = row["ground_truth"]
                if (row["validation_path"], truth, row["source_label"]) != (
                    source["path"], source["catalog_key"], source["source_label"]
                ):
                    raise ValueError
                shortlist, top3, scores = (
                    json.loads(row[field]) for field in ("app_top3", "raw_top3", "raw_max_scores")
                )
                count = int(row["returned_labels"])
                elapsed = float(row["inference_seconds"])
                if not (
                    len(scores) == len(labels) and all(math.isfinite(v) and 0 <= v <= 1 for v in scores)
                    and top3 == sorted(labels, key=dict(zip(labels, scores)).get, reverse=True)[:3]
                    and 0 <= count <= food_id.MAX_ITEMS and len(shortlist) == min(count, 3)
                    and len(set(shortlist)) == len(shortlist) and set(shortlist) <= set(labels)
                    and math.isfinite(elapsed) and elapsed > 0
                ):
                    raise ValueError
                guess = shortlist[0] if shortlist else UNKNOWN
                score = row["prediction_score"]
                if row["prediction"] != guess or bool(shortlist) != bool(score):
                    raise ValueError
                if score and not 0 <= float(score) <= 1:
                    raise ValueError
                for field, correct in (("top1_correct", truth == guess),
                                       ("app_top3_correct", truth in shortlist),
                                       ("raw_top3_correct", truth in top3)):
                    if row[field] != str(int(correct)):
                        raise ValueError
            except (TypeError, ValueError) as error:
                raise ValueError(f"invalid, incomplete or duplicate prediction on line {reader.line_num}") from error
            done[key] = row
    return done


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="siglip_baseline_v1", help="output directory name under data/khana_local")
    parser.add_argument("--check-progress", action="store_true", help="validate the checkpoint without inference")
    args = parser.parse_args()
    target = (LOCAL / args.run).resolve()
    if target.parent != LOCAL.resolve():
        parser.error("--run must name a directory directly under data/khana_local")
    offline()
    from huggingface_hub import try_to_load_from_cache

    inputs, labels, excluded, manifest_hash = read_inputs()
    cached_config = try_to_load_from_cache(food_id.MODEL, "config.json")
    if not isinstance(cached_config, str):
        raise ValueError("SigLIP config is missing from the offline model cache")
    provenance = {
        "model": food_id.MODEL, "model_revision": Path(cached_config).parent.name,
        "recognizer_sha256": digest(SOURCE.read_bytes()), "catalog_sha256": digest(CATALOG.read_bytes()),
        "validation_manifest_sha256": manifest_hash, "catalog_labels": labels, "excluded_subtypes": excluded,
        "opencv": cv2.__version__,
    }
    meta = target / "provenance.json"
    saved = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else None
    predictions = target / "predictions.csv"
    if (predictions.exists() and saved is None) or (
        saved is not None and any(saved.get(key) != value for key, value in provenance.items())
    ):
        raise ValueError("output directory belongs to a different or unverified evaluation")
    by_hash = read_checkpoint(predictions, inputs, labels)
    pending = [row for row in inputs if row["sha256"] not in by_hash]
    print(f"Checkpoint: {len(by_hash)} complete, {len(pending)} remaining of {len(inputs)}.", flush=True)
    if args.check_progress:
        return

    import torch
    import transformers

    start = time.perf_counter()
    model, _ = food_id._load()
    model_load_seconds = time.perf_counter() - start
    provenance.update(torch=torch.__version__, transformers=transformers.__version__,
                      device=str(next(model.parameters()).device), cpu_threads=torch.get_num_threads())
    if saved is not None and saved != provenance:
        raise ValueError("inference environment differs from the saved evaluation")
    start = time.perf_counter()
    food_id._text_embeddings(labels)
    text_cache_seconds = time.perf_counter() - start
    target.mkdir(exist_ok=True)
    if saved is None:
        write_json(meta, provenance)
    print(f"Offline model ready. Running {len(pending)} strict validation images against {len(labels)} labels.", flush=True)
    probe_path = target / "batch_probe.json"
    probes = []
    needs_header = not predictions.exists()
    with predictions.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        if needs_header:
            writer.writeheader()
            stream.flush()
        for row in pending:
            image = decode(row)
            found, matrix, elapsed = observed_identify(image, labels)
            recorded = predict(row, labels, found, matrix, elapsed)
            writer.writerow(recorded)
            stream.flush()
            by_hash[row["sha256"]] = recorded
            if not probe_path.exists() and len(probes) < 6:
                probes.append((image, found, matrix, elapsed))
            if len(by_hash) % 10 == 0 or len(by_hash) == len(inputs):
                print(f"Completed {len(by_hash)}/{len(inputs)} validation images", flush=True)
    stats, matrix, columns = results([by_hash[x["sha256"]] for x in inputs], labels)
    stats["model_load_seconds"] = model_load_seconds
    stats["text_cache_build_seconds"] = text_cache_seconds
    with (target / "confusion_matrix.csv").open("w", encoding="utf-8", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(["ground_truth", *columns])
        w.writerows(matrix)
    write_json(target / "metrics.json", stats)
    if len(probes) >= 2:
        if len(probes) % 2:
            probes.pop()
        write_json(probe_path, batch_probe(probes, labels))
    print(json.dumps({"output": str(target), "samples": stats["samples"],
                      "top1_accuracy": stats["top1_accuracy"], "macro_f1": stats["macro_f1"]}), flush=True)


if __name__ == "__main__":
    main()
