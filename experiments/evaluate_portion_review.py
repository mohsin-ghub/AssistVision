"""Evaluate before/after review on scale-weighed, single-food pairs.

Input CSV columns: served_image, leftover_image, served_g, remaining_g.
Use plate-tared weights. Exclude trials with discarded food from the CSV.
Use unchanged portions, partial removals, empty leftovers, and different camera poses.
"""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import mean
import sys

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from plate_items import review_pair


def evaluate(manifest):
    rows = []
    with manifest.open(newline="", encoding="utf-8-sig") as source:
        for index, row in enumerate(csv.DictReader(source), 2):
            served, remaining = float(row["served_g"]), float(row["remaining_g"])
            if not math.isfinite(served) or not math.isfinite(remaining) or not 0 <= remaining <= served:
                raise ValueError(f"Invalid ground truth on CSV line {index}")
            images = [cv2.imread(str(manifest.parent / row[key])) for key in ("served_image", "leftover_image")]
            if any(image is None for image in images):
                raise ValueError(f"Unreadable image on CSV line {index}")
            prediction = review_pair(*images) if served else {"status": "empty before meal"}
            if prediction["status"] == "estimated":
                predicted_fraction = (100 - prediction["remaining_pct"]) / 100
                ground_fraction = (served - remaining) / served
                prediction["absolute_error_g"] = abs(predicted_fraction * served - (served - remaining))
                prediction["absolute_error_pct_points"] = abs(predicted_fraction - ground_fraction) * 100
            rows.append(dict(line=index, **prediction))
    usable = [row for row in rows if row["status"] == "estimated"]
    return {
        "pairs": len(rows), "estimated_pairs": len(usable),
        "coverage": len(usable) / len(rows) if rows else None,
        "mae_g": mean(row["absolute_error_g"] for row in usable) if usable else None,
        "mae_pct_points": mean(row["absolute_error_pct_points"] for row in usable) if usable else None,
        "results": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    print(json.dumps(evaluate(parser.parse_args().manifest), indent=2))
