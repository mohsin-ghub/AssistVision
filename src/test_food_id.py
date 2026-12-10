"""Fast food_id tests; set FOOD_ID_REAL=1 for the cached-model smoke test."""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import food_id


def test_crops_count():
    assert len(food_id.crops(Image.new("RGB", (100, 100)))) == 26


def test_identify_threshold_top1_sort_and_cap():
    original = food_id.scores
    try:
        food_id.scores = lambda images, names: np.array([
            [0.70, 0.40, 0.20, 0.10],
            [0.60, 0.94, 0.50, 0.80],
            [0.30, 0.88, 0.96, 0.70],
        ])
        got = food_id.identify(Image.new("RGB", (12, 12)), ["rice", "dal", "idli", "dosa"],
                               threshold=0.85, max_items=3)
        assert [x["name"] for x in got] == ["idli", "dal", "rice"]
        assert [x["score"] for x in got] == [0.96, 0.94, 0.7]
        capped = food_id.identify(Image.new("RGB", (12, 12)), ["rice", "dal", "idli", "dosa"],
                                  threshold=0.85, max_items=2)
        assert [x["name"] for x in capped] == ["idli", "rice"]
    finally:
        food_id.scores = original


def test_strong_crop_replaces_weak_full_frame_guess():
    original = food_id.scores
    try:
        food_id.scores = lambda images, names: np.array([
            [0.01, 0.001],
            [0.013, 0.747],
        ])
        assert food_id.identify(Image.new("RGB", (12, 12)), ["apple", "dragon fruit"]) == [
            {"name": "dragon fruit", "score": 0.747}]
    finally:
        food_id.scores = original


def test_classify_regions_uses_best_name():
    original = food_id.scores
    try:
        food_id.scores = lambda images, names: np.array([[0.2, 0.8], [0.7, 0.3]])
        assert food_id.classify_regions([Image.new("RGB", (8, 8))] * 2, ["rice", "dal"]) == ["dal", "rice"]
    finally:
        food_id.scores = original


def test_classify_regions_converts_bgr_to_rgb():
    original = food_id.scores
    seen = []
    try:
        def fake_scores(images, names):
            seen.extend(images)
            return np.array([[0.8, 0.2]])

        food_id.scores = fake_scores
        bgr = np.array([[[255, 0, 0]]], dtype=np.uint8)
        assert food_id.classify_regions([bgr], ["blue", "red"]) == ["blue"]
        assert isinstance(seen[0], Image.Image) and seen[0].getpixel((0, 0)) == (0, 0, 255)
    finally:
        food_id.scores = original


def test_real_model():
    if os.environ.get("FOOD_ID_REAL") != "1":
        return
    image = Image.open(os.path.expanduser("~/fid_eval/idli.jpg")).convert("RGB")
    foods = food_id.identify(image, ["idli", "dosa", "sambar", "rice", "chapati"])
    assert foods[0]["name"] == "idli", foods
    print("real food identification:", foods)


if __name__ == "__main__":
    tests = [test_crops_count, test_identify_threshold_top1_sort_and_cap,
             test_strong_crop_replaces_weak_full_frame_guess, test_classify_regions_uses_best_name,
             test_classify_regions_converts_bgr_to_rgb]
    if os.environ.get("FOOD_ID_REAL") == "1":
        tests.append(test_real_model)
    for test in tests:
        test()
    print(f"{len(tests)}/{len(tests)} passed")
