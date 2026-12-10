"""Run the frozen, paired Khana held-out evaluation offline."""
import csv
from collections import Counter
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from khana_features import BASE, OUT as VALIDATION, baseline, food_id, picture, records
from khana_recognition import recognize, state

OUT = baseline.LOCAL / "siglip_task5"
CONF = {"crop": "whole", "enhanced": False, "method": "text", "weight": 0,
        "thresholds": [0.10, 0.05]}


def frozen_config():
    import torch
    import transformers
    from huggingface_hub import try_to_load_from_cache

    source = json.loads((BASE / "provenance.json").read_text())
    config_path = Path(try_to_load_from_cache(food_id.MODEL, "config.json"))
    fingerprint = {
        "catalog_sha256": baseline.digest(baseline.CATALOG.read_bytes()),
        "recognizer_sha256": baseline.digest(baseline.SOURCE.read_bytes()),
        "model_revision": config_path.parent.name,
        "torch": torch.__version__, "transformers": transformers.__version__,
        "opencv": cv2.__version__, "cpu_threads": torch.get_num_threads(),
    }
    if any(source[k] != v for k, v in fingerprint.items()):
        raise ValueError("The environment differs from the validation baseline")
    if json.loads((VALIDATION / "selected.json").read_text()) != CONF:
        raise ValueError("The selected validation configuration differs from Task 5")
    frozen = dict(A={"views": 26}, B=CONF, model=food_id.MODEL, **fingerprint,
                  checkpoint_sha256=baseline.digest((config_path.parent / "model.safetensors").read_bytes()),
                  assets={p.name: baseline.digest(p.read_bytes()) for p in config_path.parent.iterdir()
                          if p.suffix in {".json", ".model"}},
                  code={name: baseline.digest(Path(__file__).with_name(name).read_bytes()) for name in (
                      "evaluate_khana_siglip.py", "khana_features.py", "khana_recognition.py", Path(__file__).name)})
    OUT.mkdir(exist_ok=True)
    path = OUT / "frozen.json"
    if not path.exists():
        with path.open("x", encoding="utf-8") as stream:
            json.dump(frozen, stream, indent=2)
    if json.loads(path.read_text()) != frozen:
        raise ValueError("Frozen Task 5 configuration differs")
    return source["catalog_labels"]


def test_rows():
    seen = records("reference") + records("validation")
    manifest = (baseline.DATASET / "test.jsonl").read_bytes()
    rows = [json.loads(line) for line in manifest.splitlines()]
    rows = [r for r in rows if r["mapping_status"] == "direct"]
    expected = Counter(r["catalog_key"] for r in records("validation"))
    if Counter(r["catalog_key"] for r in rows) != Counter({k: 50 for k in expected}) or len(rows) != 450:
        raise ValueError("Expected 450 direct test images")
    for field in ("sha256", "group_id", "normalized_pixel_sha256"):
        keys = {r[field] for r in rows}
        if len(keys) != len(rows) or keys.intersection(r[field] for r in seen):
            raise ValueError(f"Duplicate or overlap in {field}")
    stamp = OUT / "test_manifest.sha256"
    digest = baseline.digest(manifest)
    if not stamp.exists():
        with stamp.open("x") as stream:
            stream.write(digest)
    if stamp.read_text() != digest:
        raise ValueError("Test manifest differs from the original run")
    return sorted(rows, key=lambda r: r["sha256"])


def prediction(row, result, seconds):
    truth = row["catalog_key"]
    return dict(image_sha256=row["sha256"], ground_truth=truth, validation_path=row["path"],
                prediction=result["food"], score=result["score"], margin=result["margin"],
                status=result["status"], app_top3=json.dumps(result["shortlist"]),
                raw_top3=json.dumps(result["raw_top3"]), returned_labels=len(result["shortlist"]),
                top1_correct=int(truth == result["food"]),
                app_top3_correct=int(truth in result["shortlist"]),
                raw_top3_correct=int(truth in result["raw_top3"]), inference_seconds=seconds)


def compare(row, image, labels, runtime, improved_first):
    rows = {}
    for method in ("BA" if improved_first else "AB"):
        if method == "A":
            result, scores, elapsed = baseline.observed_identify(image, labels)
            args = dict(food=result[0]["name"], score=result[0]["score"], margin=None, status="identified",
                        shortlist=[r["name"] for r in result[:3]], raw_top3=baseline.raw_ranking(scores, labels)[0])
        else:
            start = time.perf_counter()
            args = recognize(image, CONF, runtime)
            elapsed = time.perf_counter() - start
        rows[method] = prediction(row, args, elapsed)
    rows["A"]["returned_labels"] = len(result)
    return rows


def save_results(pairs, labels):
    metrics = {}
    for method in "AB":
        rows = [pair[method] for pair in pairs]
        result, matrix, headers = baseline.results(rows, labels)
        kept = [r for r in rows if r["status"] == "identified"]
        result.update(accepted=len(kept), coverage=len(kept)/len(rows),
                      confirmation_required=len(rows)-len(kept),
                      accepted_accuracy=sum(r["top1_correct"] for r in kept)/len(kept) if kept else None)
        metrics[method] = result
        with (OUT / f"{method}_predictions.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        with (OUT / f"{method}_confusion.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["ground_truth", *headers])
            writer.writerows(matrix)
    baseline.write_json(OUT / "metrics.json", metrics)


def main():
    baseline.offline()
    labels = frozen_config()
    if sys.argv[1:] == ["--freeze"]:
        print("Frozen before held-out access", flush=True)
        return
    if sys.argv[1:]:
        raise SystemExit("Use --freeze or no arguments")
    rows = test_rows()
    folder = OUT / "pairs"
    folder.mkdir(exist_ok=True)
    for index, row in enumerate(rows):
        target = folder / (row["sha256"] + ".json")
        if target.exists():
            continue
        if "runtime" not in locals():
            runtime = state(CONF)
            if runtime[0] != labels:
                raise ValueError("Catalog labels differ")
        pair = compare(row, picture(row, "test"), labels, runtime, index % 2)
        tmp = target.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as stream:
            json.dump(pair, stream)
            stream.flush()
            import os
            os.fsync(stream.fileno())
        # An exclusive rename on Windows preserves existing pairs on a concurrent resume.
        tmp.rename(target)
        if (index + 1) % 10 == 0:
            print(f"Completed {index+1}/{len(rows)} paired images", flush=True)
    pairs = [json.loads((folder / (r["sha256"] + ".json")).read_text()) for r in rows]
    for pair, row in zip(pairs, rows):
        for method in "AB":
            result = pair[method]
            if (result["image_sha256"], result["ground_truth"]) != (row["sha256"], row["catalog_key"]):
                raise ValueError("Invalid checkpoint")
    save_results(pairs, labels)
    print("Saved final 450-image comparison", flush=True)


if __name__ == "__main__":
    main()
