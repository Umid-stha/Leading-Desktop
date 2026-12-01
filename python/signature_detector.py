"""Local signature detection for passport scans.

The detector returns a bounding box in absolute original-image pixels using the
same (y1, y2, x1, x2) ordering as the existing refinement step:

    signature_crop = img[y1:y2, x1:x2]

The model is loaded lazily once and reused across calls.
"""

from __future__ import annotations

from dataclasses import dataclass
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

# Full-page detection picked the passport photo on both test images, so use a
# narrow signature-area crop before running the model.
USE_ROI = True

# Normalized (x1, y1, x2, y2) regions for each passport type.
# Only used when USE_ROI is True.
PASSPORT_ROIS: dict[str, tuple[float, float, float, float] | None] = {
    # Holder's signature sits near the lower-middle of the data page.
    "O": (0.25, 0.80, 0.60, 0.94),
    # Holder's signature sits at the lower-left of the data page.
    "N": (0.00, 0.80, 0.50, 0.95),
}

# Some scans place the signature outside the narrow ROI for the selected type.
# If the primary ROI is weak, retry the other narrow ROI instead of the full
# page, which tends to pick the passport photo.
USE_FALLBACK_ROI = True
FALLBACK_CONFIDENCE = 0.60

# YOLOS boxes can be tight around the darkest strokes. Add a small margin so
# faint signature edges survive the later refinement step. Weak detections get
# a larger margin because their boxes tend to be the most conservative.
BOX_PADDING_X_RATIO = 0.10
BOX_PADDING_Y_RATIO = 0.15
MIN_BOX_PADDING_PX = 4
LOW_CONFIDENCE_PADDING_MULTIPLIER = 1.5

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


def _normalize_passport_type(passport_type: str) -> str:
    normalized = (passport_type or "").strip().upper()
    if normalized not in {"O", "N"}:
        raise ValueError("passport_type must be 'O' or 'N'")
    return normalized


def _resolve_roi(
    passport_type: str,
    image_width: int,
    image_height: int,
) -> tuple[int, int, int, int] | None:
    if not USE_ROI:
        return None

    roi = PASSPORT_ROIS.get(passport_type)
    if roi is None:
        return None

    x1, y1, x2, y2 = roi
    return (
        max(0, min(image_width, int(round(x1 * image_width)))),
        max(0, min(image_height, int(round(y1 * image_height)))),
        max(0, min(image_width, int(round(x2 * image_width)))),
        max(0, min(image_height, int(round(y2 * image_height)))),
    )


def _box_area(box: dict[str, float]) -> float:
    return max(0.0, box["xmax"] - box["xmin"]) * max(
        0.0, box["ymax"] - box["ymin"]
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
        if confidence < max(FALLBACK_CONFIDENCE, threshold)
        else 1.0
    )
    pad_x = max(
        MIN_BOX_PADDING_PX,
        int(round(box_width * BOX_PADDING_X_RATIO * multiplier)),
    )
    pad_y = max(
        MIN_BOX_PADDING_PX,
        int(round(box_height * BOX_PADDING_Y_RATIO * multiplier)),
    )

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
        passport_type: "O" for old passport, "N" for new passport.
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
    primary_roi = _resolve_roi(passport_type, width, height)
    primary, primary_reason = _detect_in_roi(image, primary_roi, threshold)

    fallback_floor = max(FALLBACK_CONFIDENCE, threshold)
    if primary is not None and primary.confidence >= fallback_floor:
        return primary

    if USE_FALLBACK_ROI:
        alternate_type = "N" if passport_type == "O" else "O"
        alternate_roi = _resolve_roi(alternate_type, width, height)
        if alternate_roi != primary_roi:
            alternate, _ = _detect_in_roi(image, alternate_roi, threshold)
            if (
                alternate is not None
                and alternate.confidence >= fallback_floor
                and (primary is None or alternate.confidence > primary.confidence)
            ):
                return alternate

    if primary is not None:
        return primary

    return SignatureDetection(
        found=False,
        confidence=0.0,
        reason=primary_reason or "no_box_above_threshold",
    )
