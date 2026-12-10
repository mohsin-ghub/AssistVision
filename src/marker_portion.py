"""Measure food footprints in overhead photos using a flat 50 mm reference."""

import cv2
import numpy as np

MARKER_CM = 5.0
OVERHEAD_MARKER_ID = 3
ARUCO = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def marker_corners(image, marker_id):
    detector = cv2.aruco.ArucoDetector(ARUCO, cv2.aruco.DetectorParameters())
    corners, ids, _ = detector.detectMarkers(image)
    if ids is None or ids.ravel().tolist() != [marker_id]:
        return None
    marker = corners[0].reshape(4, 2)
    edges = np.roll(marker, -1, axis=0) - marker
    sides = np.linalg.norm(edges, axis=1)
    if sides.min() < 30:
        raise ValueError("Move closer so the 50 mm marker is clearly visible.")
    directions = edges / sides[:, None]
    angle_error = np.abs((directions * np.roll(directions, -1, axis=0)).sum(axis=1)).max()
    if sides.max() / sides.min() > 1.12 or angle_error > .15:
        raise ValueError("Hold the camera square to the 50 mm marker.")
    return marker


def food_footprints(image):
    """Return calibrated areas and image crops, or None for an ordinary photo."""
    marker = marker_corners(image, OVERHEAD_MARKER_ID)
    if marker is None:
        return None
    square = np.float32([[0, 0], [MARKER_CM, 0], [MARKER_CM, MARKER_CM], [0, MARKER_CM]])
    to_cm = cv2.getPerspectiveTransform(marker, square)
    center = marker.mean(axis=0)
    side_px = cv2.arcLength(marker, True) / 4

    colors = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)
    border = np.concatenate((colors[0], colors[-1], colors[:, 0], colors[:, -1]))
    background = np.median(border, axis=0)
    if np.mean(np.linalg.norm(border - background, axis=1) <= 20) < .90:
        raise ValueError("Use a plain background and keep the food away from the photo edges.")
    mask = (np.linalg.norm(colors - background, axis=2) >= 25).astype(np.uint8)
    padding = round(side_px * .20)
    low = np.maximum(0, np.floor(marker.min(axis=0)).astype(int) - padding)
    high = np.ceil(marker.max(axis=0)).astype(int) + padding + 1
    mask[low[1]:high[1], low[0]:high[0]] = 0
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []

    areas = {}
    for index, contour in enumerate(contours):
        parent = int(hierarchy[0, index, 3])
        area = cv2.contourArea(cv2.perspectiveTransform(contour.astype(np.float32), to_cm))
        region = index if parent < 0 else parent
        areas[region] = areas.get(region, 0) + (area if parent < 0 else -area)

    height, width = mask.shape
    foods = []
    for index, area in areas.items():
        if area < 2:
            continue
        x, y, w, h = cv2.boundingRect(contours[index])
        points = contours[index][:, 0]
        near_marker = ((points[:, 0] >= low[0] - 2) & (points[:, 0] <= high[0] + 1)
                       & (points[:, 1] >= low[1] - 2) & (points[:, 1] <= high[1] + 1))
        if (x == 0 or y == 0 or x + w == width or y + h == height or near_marker.any()
                or np.linalg.norm(points - center, axis=1).max() > 6 * side_px):
            raise ValueError("Keep each portion fully in view, near the marker and clear of its border.")
        foods.append({"area_cm2": area, "image": image[y:y+h, x:x+w]})
    return foods
