"""Passport signature crop refinement used by the desktop MOL signer.

The detection step lives in ``signature_detector``. This module keeps the
existing OpenCV refinement algorithm unchanged and returns PNG bytes so no
intermediate files are written into the app directory.
"""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

from signature_detector import SignatureDetection, detect_signature


class SignatureNotFoundError(RuntimeError):
    """Raised when no signature is detected above the confidence threshold."""


def _save_debug(debug_dir: Path | None, name: str, image: np.ndarray) -> None:
    if debug_dir is None:
        return
    debug_dir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(debug_dir / name), image)


def extract_signature(
    image_path: str | Path,
    passport_type: str,
) -> tuple[bytes, SignatureDetection]:
    """Detect and refine a signature, returning transparent PNG bytes."""
    debug_dir_value = os.environ.get("LEADING_DEBUG_DIR")
    debug_dir = Path(debug_dir_value) if debug_dir_value else None

    img = cv2.imread(str(image_path))
    if img is None:
        raise ValueError(f"Could not load passport image: {image_path}")

    detection = detect_signature(str(image_path), passport_type)
    if not detection.found or detection.box is None:
        raise SignatureNotFoundError(
            "No signature was detected above the confidence threshold. "
            "Check the passport image and try a clearer scan."
        )

    y1, y2, x1, x2 = detection.box
    signature_crop = img[y1:y2, x1:x2]
    _save_debug(debug_dir, "debug_1_signature_crop.png", signature_crop)

    # Existing refinement step, unchanged.
    gray = cv2.cvtColor(signature_crop, cv2.COLOR_BGR2GRAY)
    _save_debug(debug_dir, "debug_2_gray.png", gray)

    gray_blur = cv2.GaussianBlur(gray, (3, 3), 0)
    _save_debug(debug_dir, "debug_3_blur.png", gray_blur)

    thresh = cv2.adaptiveThreshold(
        gray_blur,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        blockSize=11,
        C=5,
    )
    _save_debug(debug_dir, "debug_4_threshold.png", thresh)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
        thresh, connectivity=8
    )
    thresh_clean = np.zeros_like(thresh)
    for i in range(1, num_labels):
        area = stats[i, cv2.CC_STAT_AREA]
        if area >= 10:
            thresh_clean[labels == i] = 255
    _save_debug(debug_dir, "debug_5_cleaned.png", thresh_clean)

    rgba = np.zeros((thresh_clean.shape[0], thresh_clean.shape[1], 4), dtype=np.uint8)
    rgba[:, :, 3] = thresh_clean

    ok, encoded = cv2.imencode(".png", rgba)
    if not ok:
        raise RuntimeError("Could not encode the refined signature as PNG")

    return encoded.tobytes(), detection
