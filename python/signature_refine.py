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

# The signature is embedded into a fixed 140x70 pt PDF rect. Draw the final
# digital-pen strokes at high resolution so the PDF renderer has smooth edges
# instead of visible pixel blocks, without storing any intermediate files.
OUTPUT_SCALE = 4

# Variable-width digital-pen redraw: skeletonize the cleaned ink, then restore
# each stroke's local thickness (from the original ink) so thick/thin weight
# and fine details survive while edges stay smooth.
DIGITAL_PEN_MASK_THRESHOLD = 0.11
DIGITAL_PEN_STROKE_WIDTH_PCT = 1.42
DIGITAL_PEN_RATIO_MIN = 1.08
DIGITAL_PEN_RATIO_MAX = 2.50
DIGITAL_PEN_MIN_AREA = 8
DIGITAL_PEN_MIN_AREA_RATIO = 0.02
DIGITAL_PEN_INK = 242.0
DIGITAL_PEN_ANTIALIAS = 1.6
DIGITAL_PEN_BLUR_SIGMA = 0.9
DIGITAL_PEN_COVERAGE_BLUR_SIGMA = 2.0
DIGITAL_PEN_RADIUS_BLUR_SIGMA = 2.5
HIGHRES_MIN_GATE_BLUR = 1.0
HIGHRES_GATE_BLUR_FACTOR = 0.35

# Faint strokes are recovered only when they are connected to the strong
# adaptive-threshold ink (hysteresis), so isolated paper speckle stays out.
HYSTERESIS_DARKNESS_FLOOR = 8.0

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


def _resize_bool(mask: np.ndarray, scale: int) -> np.ndarray:
    resized = cv2.resize(
        mask.astype(np.uint8) * 255,
        None,
        fx=scale,
        fy=scale,
        interpolation=cv2.INTER_CUBIC,
    )
    return resized >= 128


def _hysteresis_connected_gate(
    darkness: np.ndarray, strategy_mask: np.ndarray
) -> np.ndarray:
    """Connected faint ink + strong ink, without dilating the gate."""
    weak = (darkness > HYSTERESIS_DARKNESS_FLOOR).astype(np.uint8)
    if weak.any() and (strategy_mask > 0).any():
        _, labels = cv2.connectedComponents(weak, connectivity=8)
        keep = set(np.unique(labels[strategy_mask > 0]).tolist()) - {0}
        gate = np.isin(labels, list(keep))
    else:
        gate = np.zeros(darkness.shape, dtype=bool)
    return gate | (strategy_mask > 0)


def _highres_alpha_field(gray: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Normalized ink coverage at high resolution with a smooth ink gate."""
    scale = OUTPUT_SCALE
    gray_hi = cv2.resize(
        gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC
    )

    bg_native = cv2.GaussianBlur(gray, (0, 0), sigmaX=ALPHA_BLUR_SIGMA)
    darkness_native = np.clip(
        bg_native.astype(np.float32) - gray.astype(np.float32), 0, 255
    )
    gate_native = _hysteresis_connected_gate(darkness_native, mask)
    gate_hi = cv2.resize(
        gate_native.astype(np.float32) * 255.0,
        (gray_hi.shape[1], gray_hi.shape[0]),
        interpolation=cv2.INTER_CUBIC,
    )
    gate_hi = np.clip(gate_hi / 255.0, 0.0, 1.0)

    bg_hi = cv2.GaussianBlur(gray_hi, (0, 0), sigmaX=ALPHA_BLUR_SIGMA * scale)
    darkness_hi = np.clip(
        bg_hi.astype(np.float32) - gray_hi.astype(np.float32), 0, 255
    )
    mask_hi = _resize_bool(mask > 0, scale)
    ink_values = darkness_hi[mask_hi]
    if ink_values.size == 0:
        return np.zeros_like(gray_hi, dtype=np.float32)

    low = float(np.percentile(ink_values, ALPHA_LOW_PERCENTILE))
    high = float(np.percentile(ink_values, ALPHA_HIGH_PERCENTILE))
    if high - low < MIN_ALPHA_RANGE:
        low, high = 0.0, 255.0

    coverage = np.clip((darkness_hi - low) / (high - low), 0.0, 1.0)
    gate_hi = cv2.GaussianBlur(
        gate_hi,
        (0, 0),
        sigmaX=max(HIGHRES_MIN_GATE_BLUR, scale * HIGHRES_GATE_BLUR_FACTOR),
    )
    return coverage * gate_hi


def _tight_crop_scaled(
    alpha: np.ndarray, bounds: tuple[int, int, int, int], scale: int
) -> np.ndarray:
    x1, y1, x2, y2 = bounds
    pad_x = max(CROP_PAD_MIN_PX, round((x2 - x1) * CROP_PAD_WIDTH_FRACTION)) * scale
    pad_y = max(CROP_PAD_MIN_PX, round((y2 - y1) * CROP_PAD_HEIGHT_FRACTION)) * scale
    x1 = max(0, x1 * scale - pad_x)
    y1 = max(0, y1 * scale - pad_y)
    x2 = min(alpha.shape[1], x2 * scale + pad_x)
    y2 = min(alpha.shape[0], y2 * scale + pad_y)
    return alpha[y1:y2, x1:x2]


def _zhang_suen_thin(binary: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning; returns a 1-pixel-wide skeleton."""
    work = np.pad(binary.astype(np.uint8), 1)
    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            p2 = work[:-2, 1:-1]
            p3 = work[:-2, 2:]
            p4 = work[1:-1, 2:]
            p5 = work[2:, 2:]
            p6 = work[2:, 1:-1]
            p7 = work[2:, :-2]
            p8 = work[1:-1, :-2]
            p9 = work[:-2, :-2]
            center = work[1:-1, 1:-1].astype(bool)
            neighbors = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            seq = (p2, p3, p4, p5, p6, p7, p8, p9, p2)
            transitions = sum(
                ((seq[i] == 0) & (seq[i + 1] == 1)).astype(np.uint8)
                for i in range(8)
            )
            if step == 0:
                removable = (
                    center
                    & (neighbors >= 2)
                    & (neighbors <= 6)
                    & (transitions == 1)
                    & ~((p2 > 0) & (p4 > 0) & (p6 > 0))
                    & ~((p4 > 0) & (p6 > 0) & (p8 > 0))
                )
            else:
                removable = (
                    center
                    & (neighbors >= 2)
                    & (neighbors <= 6)
                    & (transitions == 1)
                    & ~((p2 > 0) & (p4 > 0) & (p8 > 0))
                    & ~((p2 > 0) & (p6 > 0) & (p8 > 0))
                )
            if removable.any():
                work[1:-1, 1:-1][removable] = 0
                changed = True
    return work[1:-1, 1:-1].astype(bool)


def _nearest_skeleton_radius(
    binary: np.ndarray, skeleton: np.ndarray
) -> tuple[np.ndarray, np.ndarray, float]:
    """Map every pixel to the smoothed original half-width at its nearest skeleton."""
    half_width = cv2.distanceTransform(
        binary.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE
    ).astype(np.float32)
    weight = skeleton.astype(np.float32)
    smoothed_num = cv2.GaussianBlur(
        half_width * weight, (0, 0), DIGITAL_PEN_RADIUS_BLUR_SIGMA
    )
    smoothed_den = cv2.GaussianBlur(
        weight, (0, 0), DIGITAL_PEN_RADIUS_BLUR_SIGMA
    )
    skeleton_radius = np.where(
        skeleton, smoothed_num / np.maximum(smoothed_den, 1e-4), 0.0
    ).astype(np.float32)

    reference = (
        float(np.median(skeleton_radius[skeleton])) if skeleton.any() else 1.0
    )
    distance, labels = cv2.distanceTransformWithLabels(
        (~skeleton).astype(np.uint8),
        cv2.DIST_L2,
        5,
        labelType=cv2.DIST_LABEL_PIXEL,
    )
    lut = np.concatenate(([reference], skeleton_radius[skeleton]))
    nearest = lut[np.clip(labels, 0, len(lut) - 1)]
    return nearest.astype(np.float32), distance.astype(np.float32), reference


def _digital_pen_alpha(
    gray: np.ndarray,
    mask: np.ndarray,
    bounds: tuple[int, int, int, int],
) -> np.ndarray:
    """Clean variable-width skeleton redraw at high resolution."""
    scale = OUTPUT_SCALE
    coverage = _highres_alpha_field(gray, mask)
    smoothed = cv2.GaussianBlur(
        coverage.astype(np.float32), (0, 0), DIGITAL_PEN_COVERAGE_BLUR_SIGMA
    )
    binary = smoothed > DIGITAL_PEN_MASK_THRESHOLD

    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        binary.astype(np.uint8), connectivity=8
    )
    clean = np.zeros_like(binary)
    largest_area = max(
        (int(stats[label, cv2.CC_STAT_AREA]) for label in range(1, count)),
        default=0,
    )
    keep_area = max(
        DIGITAL_PEN_MIN_AREA,
        round(DIGITAL_PEN_MIN_AREA_RATIO * largest_area),
    )
    for label in range(1, count):
        if stats[label, cv2.CC_STAT_AREA] >= keep_area:
            clean[labels == label] = True

    if not clean.any():
        empty = np.zeros(
            (gray.shape[0] * scale, gray.shape[1] * scale), dtype=np.uint8
        )
        return _tight_crop_scaled(empty, bounds, scale)

    skeleton = _zhang_suen_thin(clean)
    if not skeleton.any():
        empty = np.zeros(
            (gray.shape[0] * scale, gray.shape[1] * scale), dtype=np.uint8
        )
        return _tight_crop_scaled(empty, bounds, scale)

    nearest_radius, distance, reference = _nearest_skeleton_radius(
        clean, skeleton
    )
    x1, _, x2, _ = bounds
    output_width_hi = (x2 - x1) * scale
    base_radius = 0.5 * DIGITAL_PEN_STROKE_WIDTH_PCT / 100.0 * output_width_hi
    ratio = np.clip(
        nearest_radius / max(reference, 1e-3),
        DIGITAL_PEN_RATIO_MIN,
        DIGITAL_PEN_RATIO_MAX,
    )
    radius_field = base_radius * ratio

    coverage_out = np.clip(
        (radius_field + DIGITAL_PEN_ANTIALIAS / 2.0 - distance)
        / DIGITAL_PEN_ANTIALIAS,
        0.0,
        1.0,
    )
    coverage_out = coverage_out * coverage_out * (3.0 - 2.0 * coverage_out)
    alpha = cv2.GaussianBlur(
        (coverage_out * DIGITAL_PEN_INK).astype(np.float32),
        (0, 0),
        sigmaX=DIGITAL_PEN_BLUR_SIGMA,
    )
    alpha = np.clip(alpha, 0, 255).astype(np.uint8)
    return _tight_crop_scaled(alpha, bounds, scale)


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

    alpha = _digital_pen_alpha(gray, mask, _group_bounds(selected))
    _debug_image(debug_dir, "debug_5_alpha.png", alpha)

    rgba = np.zeros((alpha.shape[0], alpha.shape[1], 4), dtype=np.uint8)
    rgba[:, :, 3] = alpha
    _debug_image(debug_dir, "debug_6_final.png", rgba)
    return rgba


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
