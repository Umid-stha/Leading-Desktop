"""Local equivalent of Django's ``cv_gen.views.sign_pdf``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf as fitz

from signature_refine import OUTPUT_UPSCALE_FACTOR, extract_signature


class SignatureTextNotFound(RuntimeError):
    pass


class InvalidPdf(RuntimeError):
    pass


def _save_pdf(doc: "fitz.Document", output_path: Path) -> None:
    """Save a PDF safely, replacing an existing file without crashing on Windows.

    PyMuPDF cannot always save over an open file on Windows, and a direct rename
    fails when the destination exists. Save to a sibling temp file, back up the
    destination, move the temp in, then remove the backup.
    """
    import os

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_name(f".{output_path.name}.tmp")
    backup = output_path.with_name(f".{output_path.name}.bak")
    for path in (tmp, backup):
        try:
            if path.exists():
                path.unlink()
        except Exception:
            pass

    doc.save(str(tmp), deflate=True)

    replaced = False
    try:
        if output_path.exists():
            try:
                os.replace(str(output_path), str(backup))
                replaced = True
            except Exception:
                # Backup failed (e.g. destination locked): fall back to unlink.
                os.unlink(str(output_path))
        os.replace(str(tmp), str(output_path))
    except Exception:
        # Best effort: restore the original.
        if replaced and backup.exists() and not output_path.exists():
            try:
                os.replace(str(backup), str(output_path))
            except Exception:
                pass
        raise
    finally:
        for path in (tmp, backup):
            try:
                if path.exists():
                    path.unlink()
            except Exception:
                pass


SIGNATURE_BOX_W = 140.0
SIGNATURE_BOX_H = 70.0
THUMB_BOX = 60.0
THUMB_GAP = 5.0
CELL_PAD = 2.0
MIN_CELL_WIDTH = 40.0


def _vertical_rules(page: "fitz.Page", y0: float, y1: float) -> list[fitz.Rect]:
    """Thin vertical lines drawn on the page that cross the given band."""
    rules: list[fitz.Rect] = []
    for drawing in page.get_drawings():
        rect = drawing["rect"]
        if rect.width <= 3 and rect.height >= 24 and rect.y0 < y1 and rect.y1 > y0:
            rules.append(rect)
    return rules


def _signature_cell(page: "fitz.Page", name_rect: fitz.Rect) -> fitz.Rect | None:
    """Find the printed cell that holds the signature, if the form draws one.

    The form rules the signature area into cells. Placing the image from the
    label's position alone lets wide signatures cross the printed divider, so
    the cell is measured directly from the drawn rules.
    """
    band_top = name_rect.y0 - 10
    band_bottom = name_rect.y1 + 110
    rules = [
        r
        for r in _vertical_rules(page, band_top, band_bottom)
        # the signature cell lies below the label
        if r.y0 >= name_rect.y0 - 1 and r.y1 > name_rect.y1 + 20
    ]
    left_rules = [r for r in rules if r.x1 <= name_rect.x0 + 0.5]
    right_rules = [r for r in rules if r.x0 >= name_rect.x1 - 0.5]
    if not left_rules or not right_rules:
        return None

    left = max(left_rules, key=lambda r: r.x1)
    right = min(right_rules, key=lambda r: r.x0)
    cell = fitz.Rect(
        left.x1,
        max(left.y0, right.y0),
        right.x0,
        min(left.y1, right.y1),
    )
    if cell.width < MIN_CELL_WIDTH or cell.height < 24:
        return None
    return cell


def _fit_row(inner: fitz.Rect, slots: list[tuple[float, float]]) -> list[fitz.Rect]:
    """Scale a row of boxes uniformly to fit inside ``inner`` and center it."""
    gaps = THUMB_GAP * (len(slots) - 1)
    total_w = sum(w for w, _ in slots) + gaps
    total_h = max(h for _, h in slots)
    scale = min(1.0, inner.width / total_w, inner.height / total_h)

    row_w = total_w * scale
    row_h = total_h * scale
    x = inner.x0 + (inner.width - row_w) / 2
    top = inner.y0 + (inner.height - row_h) / 2

    rects: list[fitz.Rect] = []
    for w, h in slots:
        w *= scale
        h *= scale
        y = top + (row_h - h) / 2
        rects.append(fitz.Rect(x, y, x + w, y + h))
        x += w + THUMB_GAP * scale
    return rects


def _signature_layout(
    page: "fitz.Page", name_rect: fitz.Rect
) -> tuple[fitz.Rect, fitz.Rect]:
    """Place the signature and thumb inside the printed cell (never outside)."""
    cell = _signature_cell(page, name_rect)
    if cell is not None:
        inner = fitz.Rect(
            cell.x0 + CELL_PAD,
            cell.y0 + CELL_PAD,
            cell.x1 - CELL_PAD,
            cell.y1 - CELL_PAD,
        )
        signature_rect, thumb_rect = _fit_row(
            inner, [(SIGNATURE_BOX_W, SIGNATURE_BOX_H), (THUMB_BOX, THUMB_BOX)]
        )
        return signature_rect, thumb_rect

    signature_rect = fitz.Rect(
        name_rect.x0 - 65,
        name_rect.y1 + 25,
        name_rect.x0 - 65 + SIGNATURE_BOX_W,
        name_rect.y1 + 25 + SIGNATURE_BOX_H,
    )
    thumb_rect = fitz.Rect(
        signature_rect.x1 + THUMB_GAP,
        signature_rect.y0,
        signature_rect.x1 + THUMB_GAP + THUMB_BOX,
        signature_rect.y0 + THUMB_BOX,
    )
    return signature_rect, thumb_rect


def _signature_placement(slot: fitz.Rect, width: int, height: int) -> fitz.Rect:
    """Scale from the native crop, keeping the thumb and slot center fixed."""
    w, h = width / OUTPUT_UPSCALE_FACTOR, height / OUTPUT_UPSCALE_FACTOR
    fit = min(SIGNATURE_BOX_W / w, SIGNATURE_BOX_H / h)
    # Small scans hit the 1.2 pt per source pixel enlargement cap.
    scale = 1.2 * .80 if fit > 1.2 else fit * .90
    scale = min(scale, slot.width / w, slot.height / h)
    x, y = (slot.x0 + slot.x1) / 2, (slot.y0 + slot.y1) / 2
    dx, dy = w * scale / 2, h * scale / 2
    return fitz.Rect(x - dx, y - dy, x + dx, y + dy)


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

    signature_rect, thumb_rect = _signature_layout(page, name_rect)
    image = fitz.Pixmap(signature_png)
    signature_rect = _signature_placement(signature_rect, image.width, image.height)

    page.insert_image(signature_rect, stream=signature_png)
    page.insert_image(thumb_rect, filename=str(thumb_path))

    # insert_image stores raw pixels; deflate keeps the upscaled signature small.
    _save_pdf(doc, output_path)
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
