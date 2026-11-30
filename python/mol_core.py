"""Local equivalent of Django's ``cv_gen.views.sign_pdf``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf as fitz

from signature_refine import extract_signature


class SignatureTextNotFound(RuntimeError):
    pass


class InvalidPdf(RuntimeError):
    pass


def _require_file(path: str | Path, label: str) -> Path:
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"{label} not found: {file_path}")
    return file_path


def sign_pdf(
    input_pdf: str | Path,
    passport: str | Path,
    thumb: str | Path,
    passport_type: str,
    output: str | Path,
    name_text: str = "Signature",
) -> dict[str, Any]:
    """Insert a refined passport signature and thumb stamp into page 2."""
    pdf_path = _require_file(input_pdf, "PDF document")
    passport_path = _require_file(passport, "Passport image")
    thumb_path = _require_file(thumb, "Thumb image")

    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    signature_png, detection = extract_signature(passport_path, passport_type)

    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise InvalidPdf(f"Could not open PDF: {exc}") from exc

    if doc.page_count < 2:
        doc.close()
        raise InvalidPdf("The PDF must contain at least two pages")

    page = doc[1]
    matches = page.search_for(name_text)
    if not matches:
        doc.close()
        raise SignatureTextNotFound(
            f'"{name_text}" text not found on page 2 of the PDF.'
        )

    name_rect = matches[0]

    sig_width, sig_height = 140, 70
    thumb_width, thumb_height = 60, 60

    signature_rect = fitz.Rect(
        name_rect.x0 - 65,
        name_rect.y1 + 25,
        name_rect.x0 - 65 + sig_width,
        name_rect.y1 + 25 + sig_height,
    )
    thumb_rect = fitz.Rect(
        signature_rect.x1 + 5,
        signature_rect.y0,
        signature_rect.x1 + 5 + thumb_width,
        signature_rect.y0 + thumb_height,
    )

    page.insert_image(signature_rect, stream=signature_png)
    page.insert_image(thumb_rect, filename=str(thumb_path))

    doc.save(output_path)
    doc.close()

    return {
        "output": str(output_path),
        "detection": {
            "found": detection.found,
            "confidence": detection.confidence,
            "box": list(detection.box) if detection.box else None,
            "reason": detection.reason,
        },
        "search_text": name_text,
        "page_index": 1,
        "signature_rect": list(signature_rect),
        "thumb_rect": list(thumb_rect),
    }
