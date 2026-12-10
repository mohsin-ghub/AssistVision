"""Which item on the plate was left.

Per-item eaten share from two photos: the centre frame of the served burst and
of the cleared burst. Both are warped to a top-down view of the marker mat, so
pose and distance changes between the two presses drop out. Food is whatever
differs from the bare plate rim in colour or texture; the served food pixels
are split into the K menu items by colour plus position, and the cleared food
pixels are assigned to the nearest served item.
"""
from __future__ import annotations

import cv2
import numpy as np

from marker_portion import ARUCO, food_footprints
# Corner positions (m) of the two markers on the printed mat, plate centre at 0.
MAT_MARKERS = {0: [(0.145, 0.025), (0.195, 0.025), (0.195, -0.025), (0.145, -0.025)],
               1: [(-0.195, 0.025), (-0.145, 0.025), (-0.145, -0.025), (-0.195, -0.025)]}
HALF = 0.15          # top-down view covers +-15 cm around the plate centre
PX_PER_M = 1000      # 1 px = 1 mm
RIM = (0.110, 0.125)  # bare-rim ring used as the plate colour reference (m)
DELTA_E = 12.0       # Lab distance that counts as "not plate"
TEXTURE = 6.0        # extra local grey-level std that counts as "not plate"
POS_W = 0.5          # weight of position (mm) against colour (Lab units)
GATE = 60.0          # cleared pixels further than this from every item are ignored
SMOOTH = 9           # label vote window (px): fixes mixed-colour pixels on item edges
SHRINK_EXP = 1.5     # a mound that shrinks evenly keeps V proportional to A^1.5


def top_down(img: np.ndarray) -> np.ndarray:
    det = cv2.aruco.ArucoDetector(ARUCO, cv2.aruco.DetectorParameters())
    corners, ids, _ = det.detectMarkers(img)
    detected = {int(i): c.reshape(4, 2) for c, i in zip(corners, [] if ids is None else ids.ravel())}
    if not MAT_MARKERS.keys() <= detected.keys():
        raise ValueError("both mat markers must be in the photo")
    src = np.concatenate([detected[i] for i in MAT_MARKERS])
    dst = np.float32([((x + HALF) * PX_PER_M, (HALF - y) * PX_PER_M)
                      for marker in MAT_MARKERS.values() for x, y in marker])
    to_image, _ = cv2.findHomography(dst, src)
    if to_image is None:
        raise ValueError("could not fit the marker mat")
    predicted = cv2.perspectiveTransform(dst[None], to_image)[0]
    errors = np.linalg.norm(predicted - src, axis=1).reshape(-1, 4)
    marker_sides = np.array([cv2.arcLength(detected[i], True) / 4 for i in MAT_MARKERS])
    if np.any(errors.max(axis=1) > 0.10 * marker_sides):
        raise ValueError("marker layout does not match the mat")
    n = int(2 * HALF * PX_PER_M)
    return cv2.warpPerspective(img, to_image, (n, n), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)


def plate_view(img: np.ndarray) -> np.ndarray:
    """Warp the largest plate ellipse to a 300 px circular top-down view."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    h, w = img.shape[:2]
    candidates = []
    for contour in contours:
        if len(contour) < 5:
            continue
        (cx, cy), (axis_w, axis_h), angle = cv2.fitEllipse(contour)
        major, minor = max(axis_w, axis_h), min(axis_w, axis_h)
        area = np.pi * axis_w * axis_h / 4
        theta = np.deg2rad(angle)
        rx, ry = axis_w / 2, axis_h / 2
        extent_x = np.sqrt((rx * np.cos(theta)) ** 2 + (ry * np.sin(theta)) ** 2)
        extent_y = np.sqrt((rx * np.sin(theta)) ** 2 + (ry * np.cos(theta)) ** 2)
        if (area < 0.08 * w * h or minor / major < 0.35 or
                cx - extent_x < 0 or cy - extent_y < 0 or cx + extent_x >= w or cy + extent_y >= h):
            continue
        # A rectangle or a partial edge can fit a large ellipse without tracing a plate rim.
        x, y = (contour.reshape(-1, 2) - [cx, cy]).T
        radius = np.hypot((x * np.cos(theta) + y * np.sin(theta)) / rx,
                          (-x * np.sin(theta) + y * np.cos(theta)) / ry)
        if np.mean(np.abs(radius - 1) <= 0.10) < 0.85 or cv2.contourArea(contour) < 0.85 * area:
            continue
        candidates.append((area, (cx, cy, axis_w, axis_h, angle)))
    if not candidates:
        raise ValueError("no plate found")
    _, (cx, cy, axis_w, axis_h, angle) = max(candidates, key=lambda x: x[0])
    theta = np.deg2rad(angle)
    cos_a, sin_a = np.cos(theta), np.sin(theta)
    sx, sy = 125 / (axis_w / 2), 125 / (axis_h / 2)
    transform = np.array([
        [sx * cos_a, sx * sin_a, 150 - sx * (cos_a * cx + sin_a * cy)],
        [-sy * sin_a, sy * cos_a, 150 + sy * (sin_a * cx - cos_a * cy)],
    ], dtype=np.float32)
    return cv2.warpAffine(img, transform, (300, 300))


def view(img: np.ndarray) -> tuple[np.ndarray, str]:
    try:
        return top_down(img), "mat"
    except ValueError:
        return plate_view(img), "plate"


def _radius(n: int) -> np.ndarray:
    yy, xx = np.mgrid[:n, :n]
    return np.hypot(xx - n / 2, yy - n / 2) / PX_PER_M


def food_mask(td: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    n = td.shape[0]
    r = _radius(n)
    lab = cv2.cvtColor(td, cv2.COLOR_BGR2LAB).astype(np.float32)
    ring = (r > RIM[0]) & (r < RIM[1])
    d = np.linalg.norm(lab - np.median(lab[ring], axis=0), axis=2)
    g = cv2.cvtColor(td, cv2.COLOR_BGR2GRAY).astype(np.float32)
    std = np.sqrt(np.maximum(cv2.blur(g * g, (7, 7)) - cv2.blur(g, (7, 7)) ** 2, 0))
    m = ((d > DELTA_E) | (std > np.median(std[ring]) + TEXTURE)) & (r < RIM[0])
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    m = cv2.erode(m, np.ones((7, 7), np.uint8))  # undo the 3 px spread of the 7x7 texture window
    return m.astype(bool), lab


def _features(lab: np.ndarray, m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ys, xs = np.nonzero(m)
    return np.column_stack([lab[ys, xs], POS_W * xs, POS_W * ys]).astype(np.float32), np.column_stack([xs, ys])


def _vote(labels: np.ndarray, m: np.ndarray, k: int) -> np.ndarray:
    """Majority label in a SMOOTH x SMOOTH window, so an item's edge joins that item."""
    img = np.full(m.shape, -1, int)
    img[m] = labels
    votes = np.stack([cv2.blur((img == i).astype(np.float32), (SMOOTH, SMOOTH)) for i in range(k)])
    out = votes.argmax(0)[m]
    return np.where(labels < 0, -1, out)


def items_on_plate(img: np.ndarray, k: int) -> list[dict]:
    """Cluster served food pixels and return their centres and areas."""
    plate_view, method = view(img)
    mask, lab = food_mask(plate_view)
    features, points = _features(lab, mask)
    if len(features) < 50 * k:
        raise ValueError("too little food found")
    if k == 1:
        labels = np.zeros(len(features), np.int32)
    else:
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.5)
        cv2.setRNGSeed(0)
        _, labels, _ = cv2.kmeans(features, k, None, criteria, 5, cv2.KMEANS_PP_CENTERS)
        labels = labels.ravel()
    labels = _vote(labels, mask, k)
    n = mask.shape[0]
    out = []
    for i in range(k):
        cluster = points[labels == i]
        if not len(cluster):
            continue
        cx, cy = cluster.mean(0)
        out.append({"x": (cx - n / 2) / PX_PER_M, "y": (n / 2 - cy) / PX_PER_M,
                    "area_cm2": len(cluster) / 100.0, "method": method})
    return out


def items_eaten(served: np.ndarray, cleared: np.ndarray, k: int) -> list[dict]:
    """Per-item eaten share from a served and a cleared photo (BGR) of the same plate."""
    served_view, served_method = view(served)
    cleared_view, cleared_method = view(cleared)
    if served_method != cleared_method:
        raise ValueError("served and cleared photos need the same view method")
    ms, labs = food_mask(served_view)
    mc, labc = food_mask(cleared_view)
    fs, ps = _features(labs, ms)
    if len(fs) < 50 * k:
        raise ValueError("too little food found in the served photo")
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.5)
    cv2.setRNGSeed(0)
    _, lab_s, centres = cv2.kmeans(fs, k, None, crit, 5, cv2.KMEANS_PP_CENTERS)
    lab_s = _vote(lab_s.ravel(), ms, k)
    fc, _ = _features(labc, mc)
    if len(fc):
        d = np.linalg.norm(fc[:, None, :] - centres[None], axis=2)
        lab_c = _vote(np.where(d.min(1) < GATE, d.argmin(1), -1), mc, k)
    else:
        lab_c = np.array([], int)
    n = ms.shape[0]
    out = []
    for i in range(k):
        a_s, a_c = int((lab_s == i).sum()), int((lab_c == i).sum())
        frac = min(a_c / a_s, 1.0) if a_s else 1.0
        cx, cy = ps[lab_s == i].mean(0) if a_s else (n / 2, n / 2)
        out.append({"x": (cx - n / 2) / PX_PER_M, "y": (n / 2 - cy) / PX_PER_M,
                    "lab": [float(v) for v in centres[i][:3]],
                    "served_cm2": a_s / 100.0, "left_cm2": a_c / 100.0,
                    "eaten_area_pct": 100.0 * (1 - frac),
                    "eaten_pct": 100.0 * (1 - frac ** SHRINK_EXP), "method": served_method})
    return out


def plate_eaten(served: np.ndarray, cleared: np.ndarray) -> dict:
    """Whole-plate eaten share from a mat-warped or ellipse-fitted view."""
    served_view, served_method = view(served)
    cleared_view, cleared_method = view(cleared)
    if served_method != cleared_method:
        raise ValueError("served and cleared photos need the same view method")
    served_mask, _ = food_mask(served_view)
    cleared_mask, _ = food_mask(cleared_view)
    a_s, a_c = int(served_mask.sum()), int(cleared_mask.sum())
    if a_s < 500:
        raise ValueError("too little food found in the served photo")
    frac = min(a_c / a_s, 1.0)
    return {"method": served_method, "served_cm2": a_s / 100.0, "left_cm2": a_c / 100.0,
            "eaten_area_pct": 100.0 * (1 - frac), "eaten_pct": 100.0 * (1 - frac ** SHRINK_EXP)}


def review_pair(served: np.ndarray, cleared: np.ndarray) -> dict:
    """Conservative whole-plate comparison for review, using the existing mound heuristic."""
    try:
        footprints = food_footprints(served)
        remaining = food_footprints(cleared)
        if footprints is not None or remaining is not None:
            if footprints is None or remaining is None or len(footprints) != 1 or len(remaining) != 1:
                raise ValueError("Use the overhead marker and one visible portion of the same food in both photos.")
            ratio = remaining[0]["area_cm2"] / footprints[0]["area_cm2"]
            if ratio > 1:
                raise ValueError("More food area is visible after eating. Check for extra servings or a changed view.")
            percent = round(100 * ratio, 1)
            return {"status": "estimated", "method": "overhead marker",
                    "area_remaining_pct": percent, "remaining_pct": percent}

        # Both frames need the same coordinate system. Use the rim for both if either mat is missing.
        try:
            before, after = top_down(served), top_down(cleared)
            method = "mat"
        except ValueError:
            before, after = plate_view(served), plate_view(cleared)
            method = "plate"
        masks = [food_mask(image)[0] for image in (before, after)]
        a_s, a_c = (mask.sum() for mask in masks)
        if a_s < 500 or a_c < 100:
            raise ValueError("Very little food is visible. Review the photos and confirm any empty plate.")
        if a_c > a_s:
            raise ValueError("More food area is visible after eating. Check for extra servings or a changed view.")
        # The normalized rim should be largely visible. Large color/texture variation there suggests
        # occlusion, shadows, plate movement on the mat, or poor localization.
        ring = (_radius(before.shape[0]) > RIM[0]) & (_radius(before.shape[0]) < RIM[1])
        for image in (before, after):
            rim = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)[ring].astype(np.float32)
            if np.mean(np.linalg.norm(rim - np.median(rim, axis=0), axis=1) > 24) > .22:
                raise ValueError("The plate rim is obscured or lighting is uneven.")
        ratio = float(a_c / a_s)
        return {"status": "estimated", "method": method, "area_remaining_pct": round(100 * ratio, 1),
                "remaining_pct": round(100 * ratio ** SHRINK_EXP, 1)}
    except (ValueError, cv2.error) as error:
        return {"status": "uncertain", "note": str(error)}
