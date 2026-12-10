"""Per-item leftover estimator on a drawn top-down mat (no Blender needed)."""
import cv2
import numpy as np

from plate_items import ARUCO, MAT_MARKERS, items_eaten, items_on_plate, plate_eaten, plate_view, top_down

S, CX, CY = 2000.0, 600, 450  # px per m, plate centre in the image


def px(x, y):
    return int(round(CX + S * x)), int(round(CY - S * y))


def scene(items):
    img = np.full((900, 1200, 3), 120, np.uint8)
    for i, c in MAT_MARKERS.items():
        (x0, y0), (x1, y1) = px(*c[0]), px(*c[2])
        cv2.rectangle(img, (x0 - 20, y0 - 20), (x1 + 20, y1 + 20), (255, 255, 255), -1)
        img[y0:y1, x0:x1] = cv2.cvtColor(cv2.aruco.generateImageMarker(ARUCO, i, x1 - x0), cv2.COLOR_GRAY2BGR)
    cv2.circle(img, (CX, CY), int(S * 0.13), (70, 70, 70), -1)
    for x, y, r, bgr in items:
        cv2.circle(img, px(x, y), int(S * r), bgr, -1)
    return img


DAL, CURRY = (40, 200, 230), (30, 60, 170)


def test_left_item_is_found():
    served = scene([(-0.05, 0.0, 0.04, DAL), (0.05, 0.03, 0.035, CURRY)])
    cleared = scene([(-0.05, 0.0, 0.02, DAL), (0.05, 0.03, 0.035, CURRY)])
    out = sorted(items_eaten(served, cleared, 2), key=lambda d: d["x"])
    assert abs(out[0]["eaten_area_pct"] - 75.0) < 5, out[0]
    assert out[1]["eaten_area_pct"] < 3, out[1]
    assert out[0]["eaten_pct"] > out[0]["eaten_area_pct"]


def test_clean_plate_is_all_eaten():
    served = scene([(0.0, 0.0, 0.05, DAL)])
    out = items_eaten(served, scene([]), 1)
    assert out[0]["eaten_pct"] > 99


def test_needs_both_markers():
    img = np.full((900, 1200, 3), 120, np.uint8)
    try:
        items_eaten(img, img, 1)
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_items_on_plate_mat_areas():
    served = scene([(-0.05, 0.0, 0.04, DAL), (0.05, 0.03, 0.035, CURRY)])
    out = sorted(items_on_plate(served, 2), key=lambda item: item["x"])
    expected = [np.pi * 4.0 ** 2, np.pi * 3.5 ** 2]
    assert all(item["method"] == "mat" for item in out)
    assert all(abs(item["area_cm2"] / area - 1) < 0.15 for item, area in zip(out, expected)), out


def test_plate_outline_estimates_eaten_area():
    served = np.full((600, 800, 3), (65, 65, 65), np.uint8)
    cv2.ellipse(served, (400, 300), (300, 200), 20, 0, 360, (175, 175, 175), -1)
    cv2.ellipse(served, (276, 255), (120, 80), 20, 0, 360, (30, 80, 210), -1)
    cv2.ellipse(served, (524, 345), (120, 80), 20, 0, 360, (30, 80, 210), -1)
    cleared = np.full_like(served, (65, 65, 65))
    cv2.ellipse(cleared, (400, 300), (300, 200), 20, 0, 360, (175, 175, 175), -1)
    cv2.ellipse(cleared, (276, 255), (120, 80), 20, 0, 360, (30, 80, 210), -1)
    result = plate_eaten(served, cleared)
    assert result["method"] == "plate"
    assert abs(result["eaten_area_pct"] - 50) <= 8, result
    items = items_eaten(served, cleared, 1)
    assert items and items[0]["method"] == "plate"
    clustered = sorted(items_on_plate(served, 2), key=lambda item: item["x"])
    expected_area = np.pi * 5.0 ** 2
    assert all(item["method"] == "plate" for item in clustered)
    assert all(abs(item["area_cm2"] / expected_area - 1) < 0.15 for item in clustered), clustered


def test_plate_outline_rejects_empty_image():
    try:
        plate_eaten(np.full((600, 800, 3), 65, np.uint8), np.full((600, 800, 3), 65, np.uint8))
    except ValueError as e:
        assert str(e) == "no plate found"
        return
    raise AssertionError("expected ValueError")


def test_rectangular_screen_does_not_set_plate_scale():
    image = np.full((600, 800, 3), 45, np.uint8)
    cv2.rectangle(image, (220, 100), (580, 520), (230, 230, 230), -1)
    cv2.ellipse(image, (400, 310), (120, 32), 15, 0, 360, DAL, -1)
    try:
        plate_view(image)
    except ValueError as error:
        assert str(error) == "no plate found"
        return
    raise AssertionError("a fitted ellipse around a screen cannot set the scale")


def test_wrong_marker_spacing_does_not_set_mat_scale():
    image = np.full((600, 800), 255, np.uint8)
    image[100:200, 420:520] = cv2.aruco.generateImageMarker(ARUCO, 0, 100)
    image[100:200, 260:360] = cv2.aruco.generateImageMarker(ARUCO, 1, 100)
    try:
        top_down(image)
    except ValueError as error:
        assert str(error) == "marker layout does not match the mat"
        return
    raise AssertionError("unexpected marker spacing cannot set the scale")


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)}/{len(tests)} passed")
