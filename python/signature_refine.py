"""Passport signature refinement used by the desktop MOL signer.

The detector in :mod:`signature_detector` only finds a crop. This module clears
printed labels and specks, keeps the dominant handwriting cluster, and returns
a tight transparent PNG as bytes so no intermediate files are written into the
app directory.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TypedDict

import cv2
import numpy as np

from signature_detector import SignatureDetection, WEAK_CONFIDENCE_FLOOR, detect_signature

THRESHOLD_BLOCK_SIZE = 31
THRESHOLD_C = 7

MIN_COMPONENT_AREA_FLOOR = 12
MIN_COMPONENT_AREA_RATIO = 0.00025
TINY_COMPONENT_AREA = 24
TINY_COMPONENT_SIZE = 10

TOP_BAND_FRACTION = 0.05
BOTTOM_BAND_FRACTION = 0.04
EDGE_BAND_MAX_HEIGHT = 18
BOTTOM_EDGE_BAND_MAX_HEIGHT = 14

GROUP_OVERLAP_RATIO = 0.2
GROUP_OVERLAP_FLOOR_PX = 2
GROUP_Y_PROXIMITY_PX = 8
GROUP_GAP_MIN_PX = 18
GROUP_GAP_WIDTH_FRACTION = 0.10

LARGE_COMPONENT_AREA_FRACTION = 0.25
SMALL_OUTLIER_GAP_MIN_PX = 10
SMALL_OUTLIER_GAP_WIDTH_FRACTION = 0.05

ALPHA_BLUR_SIGMA = 4.0
ALPHA_LOW_PERCENTILE = 3
ALPHA_HIGH_PERCENTILE = 99
MIN_ALPHA_RANGE = 8
ALPHA_GAMMA = 0.6

# The signature is embedded into a fixed 140x70 pt PDF rect. Native crops can be
# as small as ~73x41 px, so the PDF renderer upscales them into visible blocks.
# Pre-upscaling with Lanczos gives the renderer enough pixels for smooth edges
# (file size grows, but stays tiny next to the rest of the PDF).
OUTPUT_UPSCALE_FACTOR = 3

# Faint strokes are recovered only when they are connected to the strong
# adaptive-threshold ink (hysteresis), so isolated paper speckle stays out.
HYSTERESIS_DARKNESS_FLOOR = 8.0
HYSTERESIS_DILATE_PX = 1

CROP_PAD_MIN_PX = 3
CROP_PAD_WIDTH_FRACTION = 0.04
CROP_PAD_HEIGHT_FRACTION = 0.08

WEAK_CROP_PAD_MIN_PX = 8
WEAK_CROP_PAD_WIDTH_FRACTION = 0.05


class SignatureNotFoundError(RuntimeError):
    """Raised when no signature is detected above the confidence threshold."""


class Component(TypedDict):
    label: int
    x: int
    y: int
    w: int
    h: int
    area: int


class RefineInfo(TypedDict):
    crop_shape: tuple[int, int]
    component_count: int
    kept_component_count: int
    kept_area: int
    ink_bbox: tuple[int, int, int, int]
    output_shape: tuple[int, int]


def _connected_components(mask: np.ndarray) -> tuple[list[Component], np.ndarray]:
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    components: list[Component] = []
    for label in range(1, count):
        x, y, w, h, area = (int(value) for value in stats[label])
        components.append(
            {
                "label": label,
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "area": area,
            }
        )
    return components, labels


def _keepable_components(
    components: list[Component], shape: tuple[int, int]
) -> list[Component]:
    """Drop noise and the printed text bands at the crop edges."""
    height, width = shape
    min_area = max(
        MIN_COMPONENT_AREA_FLOOR,
        round(MIN_COMPONENT_AREA_RATIO * height * width),
    )
    top_zone = max(4, round(TOP_BAND_FRACTION * height))
    bottom_zone = max(3, round(BOTTOM_BAND_FRACTION * height))

    kept: list[Component] = []
    for component in components:
        if component["area"] < min_area:
            continue
        if (
            component["area"] < TINY_COMPONENT_AREA
            and component["w"] <= TINY_COMPONENT_SIZE
            and component["h"] <= TINY_COMPONENT_SIZE
        ):
            continue
        if component["y"] <= top_zone and component["h"] <= EDGE_BAND_MAX_HEIGHT:
            continue
        if (
            component["y"] + component["h"] >= height - bottom_zone
            and component["h"] <= BOTTOM_EDGE_BAND_MAX_HEIGHT
        ):
            continue
        if component["w"] <= 3 and component["h"] <= 8:
            continue
        kept.append(component)
    return kept


def _component_groups(
    components: list[Component], width: int
) -> list[list[Component]]:
    """Group nearby strokes that are likely part of one handwriting cluster."""
    parents = list(range(len(components)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    max_gap = max(GROUP_GAP_MIN_PX, round(GROUP_GAP_WIDTH_FRACTION * width))
    for i, first in enumerate(components):
        first_top = first["y"]
        first_bottom = first["y"] + first["h"]
        for j in range(i + 1, len(components)):
            second = components[j]
            second_top = second["y"]
            second_bottom = second["y"] + second["h"]

            overlap = max(
                0, min(first_bottom, second_bottom) - max(first_top, second_top)
            )
            min_height = min(first["h"], second["h"])
            overlaps_enough = overlap >= max(
                GROUP_OVERLAP_FLOOR_PX, GROUP_OVERLAP_RATIO * min_height
            )
            if (
                not overlaps_enough
                and abs(first_top - second_top) > GROUP_Y_PROXIMITY_PX
            ):
                continue

            gap = max(
                0,
                second["x"] - (first["x"] + first["w"]),
                first["x"] - (second["x"] + second["w"]),
            )
            if gap > max_gap:
                continue
            union(i, j)

    groups: dict[int, list[Component]] = {}
    for index, component in enumerate(components):
        groups.setdefault(find(index), []).append(component)
    return list(groups.values())


def _group_bounds(group: list[Component]) -> tuple[int, int, int, int]:
    x1 = min(component["x"] for component in group)
    y1 = min(component["y"] for component in group)
    x2 = max(component["x"] + component["w"] for component in group)
    y2 = max(component["y"] + component["h"] for component in group)
    return x1, y1, x2, y2


def _best_group(groups: list[list[Component]]) -> list[Component]:
    def score(group: list[Component]) -> float:
        x1, y1, x2, y2 = _group_bounds(group)
        aspect = (x2 - x1) / max(1, y2 - y1)
        area = sum(component["area"] for component in group)
        return area * min(3.0, max(0.8, aspect))

    return max(groups, key=score)


def _horizontal_gap(left: Component, right: Component) -> int:
    return max(
        0,
        right["x"] - (left["x"] + left["w"]),
        left["x"] - (right["x"] + right["w"]),
    )


def _prune_small_outliers(group: list[Component], width: int) -> list[Component]:
    """Keep substantial strokes; drop only specks detached from them."""
    largest_area = max(component["area"] for component in group)
    large = [
        component
        for component in group
        if component["area"] >= LARGE_COMPONENT_AREA_FRACTION * largest_area
    ]
    if not large:
        return group

    small_gap_limit = max(
        SMALL_OUTLIER_GAP_MIN_PX,
        round(SMALL_OUTLIER_GAP_WIDTH_FRACTION * width),
    )
    kept: list[Component] = []
    for component in group:
        if component in large:
            kept.append(component)
            continue
        nearest_gap = min(_horizontal_gap(component, anchor) for anchor in large)
        if nearest_gap <= small_gap_limit:
            kept.append(component)
    return kept


def _binary_mask(
    labels: np.ndarray, components: list[Component], shape: tuple[int, int]
) -> np.ndarray:
    mask = np.zeros(shape, dtype=np.uint8)
    for component in components:
        mask[labels == component["label"]] = 255
    return mask


def _dilate_mask(mask: np.ndarray, px: int) -> np.ndarray:
    if px <= 0:
        return mask
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    return cv2.dilate(mask, kernel)


def _hysteresis_gate(
    darkness: np.ndarray, mask: np.ndarray
) -> np.ndarray:
    """Keep faint ink only where it connects to the strong strokes.

    This drops isolated paper speckle: specks never touch the adaptive-threshold
    ink, so they are not part of any kept connected component.
    """
    weak = (darkness > HYSTERESIS_DARKNESS_FLOOR).astype(np.uint8)
    if weak.any() and (mask > 0).any():
        _, labels = cv2.connectedComponents(weak, connectivity=8)
        keep = set(np.unique(labels[mask > 0]).tolist()) - {0}
        gate = np.isin(labels, list(keep))
    else:
        gate = np.zeros(darkness.shape, dtype=bool)
    gate = gate | (mask > 0)
    return _dilate_mask(gate.astype(np.uint8) * 255, HYSTERESIS_DILATE_PX)


def _soft_alpha(gray: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Build a crisp, contrasty alpha from local ink darkness.

    Faint strokes are recovered with hysteresis so detail is not lost, while a
    feathered gate keeps paper speckle out (no reintroduced noise).
    """
    background = cv2.GaussianBlur(gray, (0, 0), sigmaX=ALPHA_BLUR_SIGMA)
    darkness = np.clip(
        background.astype(np.float32) - gray.astype(np.float32), 0, 255
    )
    ink_values = darkness[mask > 0]
    if ink_values.size == 0:
        return np.zeros_like(mask)

    low = float(np.percentile(ink_values, ALPHA_LOW_PERCENTILE))
    high = float(np.percentile(ink_values, ALPHA_HIGH_PERCENTILE))
    if high - low < MIN_ALPHA_RANGE:
        low, high = 0.0, 255.0

    alpha = np.clip((darkness - low) * 255.0 / (high - low), 0, 255)
    alpha = np.power(alpha / 255.0, ALPHA_GAMMA) * 255.0

    gate = _hysteresis_gate(darkness, mask).astype(np.float32) / 255.0
    gate = cv2.GaussianBlur(gate, (3, 3), 0)
    alpha = np.clip(alpha * gate, 0, 255).astype(np.uint8)
    return alpha


def _scan_contrast(gray: np.ndarray) -> np.ndarray:
    # Use a wider background estimate than the fine-detail extraction pass.
    gray = gray.astype(np.float32)
    return cv2.GaussianBlur(gray, (0, 0), 9) - gray


def _detached_noise(
    gray: np.ndarray, mask: np.ndarray, bounds: tuple[int, int, int, int], alpha: np.ndarray
) -> np.ndarray:
    """Reject only small, faint islands far from reliable native ink."""
    # Native component selection uses the scanner's 8-bit blur rounding.
    background = cv2.GaussianBlur(gray, (0, 0), 9)
    darkness = np.maximum(background.astype(np.float32) - gray, 0)
    low, high = np.percentile(darkness[mask > 0], [10, 90])
    if high - low < MIN_ALPHA_RANGE:
        low, high = 0., 255.
    native = np.clip((darkness - float(low)) * 255 / float(high - low), 0, 255).astype(np.uint8)
    native[mask == 0] = 0
    native = cv2.GaussianBlur(native, (3, 3), 0)
    native[mask == 0] = 0
    native = _tight_crop(native, bounds)
    if native.max() < 95:
        return np.zeros_like(alpha, dtype=bool)
    distance = cv2.distanceTransform((native < 95).astype(np.uint8), cv2.DIST_L2, 5)
    distance = cv2.resize(distance, alpha.shape[::-1])
    count, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > 0).astype(np.uint8))
    reject = np.zeros(count, dtype=bool)
    for i in range(1, count):
        x, y, w, h, area = stats[i]
        if area > alpha.size * .045:
            continue
        region = np.s_[y:y+h, x:x+w]
        pixels = labels[region] == i
        reject[i] = alpha[region][pixels].max() < 128 and distance[region][pixels].min() >= 4
    return reject[labels]


def _balance(gray: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """Boost scan-supported tones and smooth less across sharp edges."""
    strength = cv2.resize(_scan_contrast(gray), alpha.shape[::-1], interpolation=cv2.INTER_CUBIC)
    paper, core = strength[alpha == 0], strength[alpha >= 128]
    noise = max(2., float(np.percentile(paper, 95))) if paper.size else 2.
    peak = max(noise + 8, float(np.percentile(core, 70))) if core.size else noise + 8
    gain = .75 * np.clip((strength - noise) / (peak - noise), 0, 1) - .13
    opacity = alpha.astype(np.float32) / 255
    frac = np.where(opacity < .5, opacity * 2, opacity * 2 - 1)
    guided = np.rint(255 * (opacity + .5 * gain * frac * (1 - frac))).astype(np.uint8)

    a = guided.astype(np.float32)
    blurred = cv2.GaussianBlur(a, (0, 0), 1.25)
    tone = a + np.clip(blurred - a, -22, 22)
    bounded = np.where(a >= 128, np.maximum(tone, 128), np.minimum(tone, 127))
    smooth = np.where(a == 0, 0, np.maximum(1, np.rint(bounded)))
    dx, dy = cv2.spatialGradient(guided)
    weight = .8 / (1 + (np.hypot(dx, dy) / 400) ** 2)
    return np.rint(a + weight * (smooth - a)).astype(np.uint8)


def _deepen(alpha: np.ndarray) -> np.ndarray:
    """Target 20% more total opacity without crossing the half-ink contour."""
    # Calibrate the curve on the 256-bin histogram once per crop.
    histogram = np.bincount(alpha.ravel(), minlength=256)
    opacity = np.arange(256, dtype=np.float32) / 255
    gain = np.where(opacity >= .5, .46, .48 * opacity)
    tone = 255 * (opacity + gain * opacity * (1 - opacity))
    ceiling = np.where(opacity < .5, 127., 255.)
    start = np.rint(np.minimum(ceiling, tone))
    slope = start * (1 - start / 255)
    target = 1.2 * alpha.sum()
    low, high = 0., 8.
    for _ in range(24):
        mid = (low + high) / 2
        result = np.rint(np.minimum(ceiling, start + mid * slope))
        if result @ histogram < target:
            low = mid
        else:
            high = mid
    return result.astype(np.uint8)[alpha]


def _tight_crop(alpha: np.ndarray, bounds: tuple[int, int, int, int]) -> np.ndarray:
    x1, y1, x2, y2 = bounds
    pad_x = max(CROP_PAD_MIN_PX, round((x2 - x1) * CROP_PAD_WIDTH_FRACTION))
    pad_y = max(CROP_PAD_MIN_PX, round((y2 - y1) * CROP_PAD_HEIGHT_FRACTION))
    x1 = max(0, x1 - pad_x)
    y1 = max(0, y1 - pad_y)
    x2 = min(alpha.shape[1], x2 + pad_x)
    y2 = min(alpha.shape[0], y2 + pad_y)
    return alpha[y1:y2, x1:x2]


def _debug_image(debug_dir: Path | None, name: str, image: np.ndarray) -> None:
    if debug_dir is None:
        return
    debug_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(debug_dir / name), image)


def _refine_crop(crop: np.ndarray, debug_dir: Path | None) -> np.ndarray:
    """Turn one detector crop into a tight, transparent BGRA signature."""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _debug_image(debug_dir, "debug_2_gray.png", gray)

    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    threshold = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        blockSize=THRESHOLD_BLOCK_SIZE,
        C=THRESHOLD_C,
    )
    _debug_image(debug_dir, "debug_3_threshold.png", threshold)

    components, labels = _connected_components(threshold)
    candidates = _keepable_components(components, threshold.shape)
    if not candidates:
        raise ValueError("No usable signature strokes were found in the crop.")

    groups = _component_groups(candidates, threshold.shape[1])
    selected = _prune_small_outliers(_best_group(groups), threshold.shape[1])
    mask = _binary_mask(labels, selected, threshold.shape)
    _debug_image(debug_dir, "debug_4_selected.png", mask)

    bounds = _group_bounds(selected)
    alpha = _tight_crop(_soft_alpha(gray, mask), bounds)
    alpha = _upscale_for_embedding(alpha)
    reject = _detached_noise(gray, mask, bounds, alpha)
    # Keep tone calibration independent of which islands are discarded.
    alpha = _deepen(_balance(_tight_crop(gray, bounds), alpha))
    alpha[reject] = 0
    _debug_image(debug_dir, "debug_5_alpha.png", alpha)

    rgba = np.zeros((alpha.shape[0], alpha.shape[1], 4), dtype=np.uint8)
    rgba[:, :, 3] = alpha
    _debug_image(debug_dir, "debug_6_final.png", rgba)
    return rgba


def _upscale_for_embedding(alpha: np.ndarray) -> np.ndarray:
    """Pre-upscale so the PDF renderer does not show blocky edges."""
    if OUTPUT_UPSCALE_FACTOR <= 1:
        return alpha
    return cv2.resize(
        alpha,
        None,
        fx=OUTPUT_UPSCALE_FACTOR,
        fy=OUTPUT_UPSCALE_FACTOR,
        interpolation=cv2.INTER_LANCZOS4,
    )


def extract_signature(
    image_path: str | Path,
    passport_type: str,
) -> tuple[bytes, SignatureDetection]:
    """Detect and refine a signature, returning transparent PNG bytes."""
    debug_dir_value = os.environ.get("LEADING_DEBUG_DIR")
    debug_dir = Path(debug_dir_value) if debug_dir_value else None

    image_path = str(image_path)
    img = cv2.imread(image_path)
    if img is None:
        raise ValueError(f"Could not load passport image: {image_path}")

    detection = detect_signature(image_path, passport_type)
    if not detection.found or detection.box is None:
        raise SignatureNotFoundError(
            "No signature was detected above the confidence threshold. "
            "Check the passport image and try a clearer scan."
        )

    y1, y2, x1, x2 = detection.box
    context_pad = 0
    if detection.confidence < WEAK_CONFIDENCE_FLOOR:
        context_pad = max(
            WEAK_CROP_PAD_MIN_PX,
            round((x2 - x1) * WEAK_CROP_PAD_WIDTH_FRACTION),
        )
    crop = img[y1:y2, max(0, x1 - context_pad) : min(img.shape[1], x2 + context_pad)]
    _debug_image(debug_dir, "debug_1_signature_crop.png", crop)

    rgba = _refine_crop(crop, debug_dir)
    ok, encoded = cv2.imencode(".png", rgba)
    if not ok:
        raise RuntimeError("Could not encode the refined signature as PNG")
    return encoded.tobytes(), detection
