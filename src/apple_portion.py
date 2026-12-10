"""Estimate a whole apple's mass from a side photo with a 50 mm marker."""

import cv2
import numpy as np

from marker_portion import MARKER_CM, marker_corners

MARKER_ID = 2
# Mean apple density in https://doi.org/10.1080/10942912.2013.831444.
APPLE_DENSITY = 0.808


def grams_from_marker(image):
    """Return an estimate, or None when the dedicated marker setup is absent."""
    marker = marker_corners(image, MARKER_ID)
    if marker is None:
        return None

    side = cv2.arcLength(marker, True) / 4
    cm_per_px = MARKER_CM / side
    marker_x, marker_y = marker.mean(axis=0)

    # A plain neutral background also keeps most shadows out of the color mask.
    chroma = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)[:, :, 1:].astype(np.float32)
    border = np.concatenate((chroma[0], chroma[-1], chroma[:, 0], chroma[:, -1]))
    background = np.median(border, axis=0)
    mask = (np.linalg.norm(chroma - background, axis=2) >= 18).astype(np.uint8)
    padding = round(side * .15)
    low = np.maximum(0, np.floor(marker.min(axis=0)).astype(int) - padding)
    high = np.ceil(marker.max(axis=0)).astype(int) + padding + 1
    mask[low[1]:high[1], low[0]:high[0]] = 0
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    candidates = []
    height, width = mask.shape
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        dx, dy = abs(x + w / 2 - marker_x), abs(y + h / 2 - marker_y)
        fill = cv2.contourArea(contour) / (w * h)
        if (x > 0 and y > 0 and x + w < width and y + h < height
                and 3.5 <= w * cm_per_px <= 12 and 3.0 <= h * cm_per_px <= 12
                and .60 <= h / w <= 1.35 and .62 <= fill <= .88
                and w / 2 + side / 2 <= dx <= 3 * side and dy <= side):
            candidates.append(contour)
    if len(candidates) != 1:
        raise ValueError("Show one whole apple beside the marker against a plain background.")

    silhouette = np.zeros_like(mask)
    cv2.drawContours(silhouette, candidates, -1, 1, cv2.FILLED)
    # Treat each horizontal slice as a circle. This follows the visible taper
    # instead of treating the whole apple as one sphere.
    diameters_cm = silhouette.sum(axis=1) * cm_per_px
    volume_cm3 = np.pi / 4 * np.square(diameters_cm).sum() * cm_per_px
    return float(volume_cm3 * APPLE_DENSITY)
