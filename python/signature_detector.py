"""Local signature detection for passport scans.

The detector returns a bounding box in absolute original-image pixels using the
same (y1, y2, x1, x2) ordering as the existing refinement step:

    signature_crop = img[y1:y2, x1:x2]

The model is loaded lazily once and reused across calls.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import threading
from typing import Any

MODEL_NAME = "mdefrance/yolos-tiny-signature-detection"
# Pin to a Hugging Face commit hash when a release needs a frozen model.
# Leave as None to follow the repository's default revision.
MODEL_REVISION: str | None = None
CONFIDENCE_THRESHOLD = 0.5
# If two boxes are within this score margin, prefer the larger box. The model
# sometimes splits one handwritten signature into overlapping strokes.
SCORE_TOLERANCE = 0.05
# Among near-best candidates, prefer a ROI belonging to the selected passport
# type, but only when the score gap is tiny.
TYPE_PREFERENCE_TOLERANCE = 0.02

# Full-page detection picked the passport photo on both test images, so use
# narrow signature-area crops instead. All candidate ROIs are evaluated; the
# selected passport type only breaks near-ties.
USE_ROI = True

# Normalized (x1, y1, x2, y2) regions for each passport type.
PASSPORT_ROIS: dict[str, tuple[float, float, float, float] | None] = {
    # Holder's signature sits near the lower-middle of the data page.
    "O": (0.25, 0.80, 0.60, 0.94),
    # Holder's signature sits at the lower-left of the data page.
    "N": (0.00, 0.80, 0.50, 0.95),
}

# Some old-passport scans place the signature further right than the narrow O
# ROI above. This wider old-passport ROI still excludes the left-side "Ref. no"
# text that the N ROI catches on some old scans.
OLD_WIDE_ROI: tuple[float, float, float, float] = (0.15, 0.75, 0.75, 0.98)

# On some old scans the signature sits at the far right. A flat, wide box there
# is much more likely to be handwriting than the tall box around the face.
OLD_RIGHT_ROI: tuple[float, float, float, float] = (0.65, 0.75, 1.00, 0.98)
RIGHT_SIGNATURE_MIN_CONFIDENCE = 0.55
SIGNATURE_ASPECT_RATIO_MIN = 3.0

# Weak detections get extra box padding because their boxes are conservative.
WEAK_CONFIDENCE_FLOOR = 0.60

# YOLOS boxes can be tight around the darkest strokes. Add a margin so faint
# signature edges survive the later refinement step.
BOX_PADDING_X_RATIO = 0.10
BOX_PADDING_Y_RATIO = 0.15
MIN_BOX_PADDING_PX = 6
LOW_CONFIDENCE_PADDING_MULTIPLIER = 2.0

_DETECTOR: Any | None = None
_DETECTOR_LOCK = threading.Lock()


@dataclass(frozen=True)
class SignatureDetection:
    """Result of a signature detection call."""

    found: bool
    confidence: float
    # Absolute pixel coordinates in the original image: (y1, y2, x1, x2).
    box: tuple[int, int, int, int] | None = None
    label: str | None = None
    reason: str | None = None

    @property
    def xyxy(self) -> tuple[int, int, int, int] | None:
        """Return the box as (x1, y1, x2, y2) for drawing/visualization."""
        if self.box is None:
            return None
        y1, y2, x1, x2 = self.box
        return x1, y1, x2, y2


def _get_detector() -> Any:
    """Load the Hugging Face pipeline once and reuse it."""
    global _DETECTOR

    if _DETECTOR is None:
        with _DETECTOR_LOCK:
            if _DETECTOR is None:
                # Newer transformers releases load optional hub kernels before
                # any model can be used. The desktop sidecar does not bundle the
                # `kernels` package, so keep that path disabled.
                os.environ["USE_HUB_KERNELS"] = "NO"
                import torch
                from transformers import pipeline

                device = 0 if torch.cuda.is_available() else -1
                device_name = "GPU" if device == 0 else "CPU"
                print(
                    f"Loading signature detector '{MODEL_NAME}' "
                    f"on {device_name}..."
                )
                options = {"model": MODEL_NAME, "device": device}
                if MODEL_REVISION:
                    options["revision"] = MODEL_REVISION
                _DETECTOR = pipeline("object-detection", **options)

    return _DETECTOR


def warm_detector() -> None:
    """Load the detector ahead of the first detection request."""
    _get_detector()


def _normalize_passport_type(passport_type: str) -> str:
    normalized = (passport_type or "").strip().upper()
    if normalized not in {"O", "N"}:
        raise ValueError("passport_type must be 'O' or 'N'")
    return normalized


def _resolve_roi_norm(
    roi: tuple[float, float, float, float] | None,
    image_width: int,
    image_height: int,
) -> tuple[int, int, int, int] | None:
    if roi is None:
        return None

    x1, y1, x2, y2 = roi
    return (
        max(0, min(image_width, int(round(x1 * image_width)))),
        max(0, min(image_height, int(round(y1 * image_height)))),
        max(0, min(image_width, int(round(x2 * image_width)))),
        max(0, min(image_height, int(round(y2 * image_height)))),
    )


def _resolve_roi(
    passport_type: str,
    image_width: int,
    image_height: int,
) -> tuple[int, int, int, int] | None:
    if not USE_ROI:
        return None

    return _resolve_roi_norm(
        PASSPORT_ROIS.get(passport_type),
        image_width,
        image_height,
    )


def _box_area(box: dict[str, float]) -> float:
    return max(0.0, box["xmax"] - box["xmin"]) * max(
        0.0, box["ymax"] - box["ymin"]
    )


def _yxyx_area(box: tuple[int, int, int, int] | None) -> float:
    if not box:
        return 0.0
    y1, y2, x1, x2 = box
    return float(max(0, y2 - y1) * max(0, x2 - x1))


def _box_aspect_ratio(box: tuple[int, int, int, int] | None) -> float:
    if not box:
        return 0.0
    y1, y2, x1, x2 = box
    height = max(1, y2 - y1)
    return max(0.0, x2 - x1) / height


def _is_right_signature(
    detection: SignatureDetection,
    threshold: float,
) -> bool:
    """A far-right, flat box is handwriting; a tall one is not."""
    return (
        detection.confidence >= max(threshold, RIGHT_SIGNATURE_MIN_CONFIDENCE)
        and _box_aspect_ratio(detection.box) >= SIGNATURE_ASPECT_RATIO_MIN
    )


def _to_original_box(
    prediction: dict[str, Any],
    offset_x: int,
    offset_y: int,
    image_width: int,
    image_height: int,
) -> tuple[int, int, int, int] | None:
    box = prediction.get("box") or {}
    try:
        x1 = int(round(float(box["xmin"]) + offset_x))
        y1 = int(round(float(box["ymin"]) + offset_y))
        x2 = int(round(float(box["xmax"]) + offset_x))
        y2 = int(round(float(box["ymax"]) + offset_y))
    except (KeyError, TypeError, ValueError):
        return None

    x1 = max(0, min(image_width, x1))
    x2 = max(0, min(image_width, x2))
    y1 = max(0, min(image_height, y1))
    y2 = max(0, min(image_height, y2))

    if x2 <= x1 or y2 <= y1:
        return None

    return y1, y2, x1, x2


def _pad_box(
    box: tuple[int, int, int, int],
    confidence: float,
    threshold: float,
    image_width: int,
    image_height: int,
) -> tuple[int, int, int, int]:
    """Expand a detection box slightly without leaving the image."""
    y1, y2, x1, x2 = box
    box_width = x2 - x1
    box_height = y2 - y1

    multiplier = (
        LOW_CONFIDENCE_PADDING_MULTIPLIER
        if confidence < max(WEAK_CONFIDENCE_FLOOR, threshold)
        else 1.0
    )
    base_pad_x = max(
        MIN_BOX_PADDING_PX,
        int(round(box_width * BOX_PADDING_X_RATIO)),
    )
    base_pad_y = max(
        MIN_BOX_PADDING_PX,
        int(round(box_height * BOX_PADDING_Y_RATIO)),
    )
    pad_x = int(round(base_pad_x * multiplier))
    pad_y = int(round(base_pad_y * multiplier))

    return (
        max(0, y1 - pad_y),
        min(image_height, y2 + pad_y),
        max(0, x1 - pad_x),
        min(image_width, x2 + pad_x),
    )


def _detect_in_roi(
    image: Any,
    roi: tuple[int, int, int, int] | None,
    threshold: float,
) -> tuple[SignatureDetection | None, str | None]:
    """Run the detector on one ROI and return a detection or a failure reason."""
    image_width, image_height = image.size

    if roi is None:
        detection_image = image
        offset_x = 0
        offset_y = 0
    else:
        roi_x1, roi_y1, roi_x2, roi_y2 = roi
        if roi_x2 <= roi_x1 or roi_y2 <= roi_y1:
            return None, "invalid_roi"
        detection_image = image.crop(roi)
        offset_x = roi_x1
        offset_y = roi_y1

    detector = _get_detector()
    try:
        predictions = detector(detection_image, threshold=0.0)
    except Exception as exc:
        raise RuntimeError(f"Signature detection failed: {exc}") from exc

    candidates = [
        prediction
        for prediction in predictions
        if float(prediction.get("score", 0.0)) >= threshold
    ]

    if not candidates:
        return None, "no_box_above_threshold"

    best_score = max(float(prediction.get("score", 0.0)) for prediction in candidates)
    near_best = [
        prediction
        for prediction in candidates
        if float(prediction.get("score", 0.0)) >= best_score - SCORE_TOLERANCE
    ]
    best = max(
        near_best,
        key=lambda prediction: (
            _box_area(prediction.get("box") or {}),
            float(prediction.get("score", 0.0)),
        ),
    )

    box = _to_original_box(
        best,
        offset_x=offset_x,
        offset_y=offset_y,
        image_width=image_width,
        image_height=image_height,
    )

    if box is None:
        return None, "invalid_prediction_box"

    confidence = float(best.get("score", 0.0))
    box = _pad_box(
        box,
        confidence=confidence,
        threshold=threshold,
        image_width=image_width,
        image_height=image_height,
    )

    return (
        SignatureDetection(
            found=True,
            confidence=confidence,
            box=box,
            label=str(best.get("label")) if best.get("label") is not None else None,
        ),
        None,
    )


def detect_signature(
    image_path: str | Path,
    passport_type: str,
    threshold: float = CONFIDENCE_THRESHOLD,
) -> SignatureDetection:
    """Detect the holder's signature in a passport image.

    Args:
        image_path: Path to the passport image.
        passport_type: "O" for old passport, "N" for new passport. Used as a
            near-tie preference; every candidate ROI is still evaluated.
        threshold: Minimum confidence score.

    Returns:
        SignatureDetection. When no box passes the threshold, found is False and
        reason explains why. Input/model failures raise exceptions.
    """
    from PIL import Image

    passport_type = _normalize_passport_type(passport_type)
    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"Passport image not found: {path}")

    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
    except Exception as exc:
        raise ValueError(f"Could not open passport image: {path}") from exc

    width, height = image.size

    if USE_ROI:
        roi_specs = (
            ("O", _resolve_roi("O", width, height)),
            ("O_WIDE", _resolve_roi_norm(OLD_WIDE_ROI, width, height)),
            ("O_RIGHT", _resolve_roi_norm(OLD_RIGHT_ROI, width, height)),
            ("N", _resolve_roi("N", width, height)),
        )
    else:
        roi_specs = (("FULL", None),)

    candidates: list[tuple[str, SignatureDetection]] = []
    failure_reason = "no_box_above_threshold"
    seen_rois: set[tuple[int, int, int, int] | None] = set()

    for spec_name, roi in roi_specs:
        if roi in seen_rois:
            continue
        if roi is not None:
            seen_rois.add(roi)

        detection, reason = _detect_in_roi(image, roi, threshold)
        if detection is not None:
            if spec_name == "O_RIGHT" and not _is_right_signature(
                detection, threshold
            ):
                continue
            candidates.append((spec_name, detection))
        elif failure_reason == "no_box_above_threshold" and reason:
            failure_reason = reason

    if not candidates:
        return SignatureDetection(
            found=False,
            confidence=0.0,
            reason=failure_reason,
        )

    right_signatures = [
        (spec_name, detection)
        for spec_name, detection in candidates
        if spec_name == "O_RIGHT" and _is_right_signature(detection, threshold)
    ]
    if right_signatures:
        _, chosen = max(
            right_signatures,
            key=lambda item: (
                item[1].confidence,
                _yxyx_area(item[1].box),
            ),
        )
        return chosen

    best_confidence = max(detection.confidence for _, detection in candidates)
    near_best = [
        (spec_name, detection)
        for spec_name, detection in candidates
        if detection.confidence >= best_confidence - SCORE_TOLERANCE
    ]

    preferred_specs = {"O", "O_WIDE"} if passport_type == "O" else {"N"}
    preferred = [
        (spec_name, detection)
        for spec_name, detection in near_best
        if spec_name in preferred_specs
        and detection.confidence
        >= best_confidence - TYPE_PREFERENCE_TOLERANCE
    ]

    _, chosen = max(
        preferred or near_best,
        key=lambda item: (
            item[1].confidence,
            _yxyx_area(item[1].box),
        ),
    )
    return chosen
