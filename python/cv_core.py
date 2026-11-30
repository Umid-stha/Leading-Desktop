"""Local equivalent of Django's ``cv_gen.views.generate_pdf``.

The CV is drawn directly with PyMuPDF. This keeps the sidecar free of
WeasyPrint's native GTK/Pango dependencies while preserving the structure of
the original HTML template.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parent
LOGO_PATH = ROOT / "assets" / "logoLMP.jpg"

REQUIRED_FIELDS = [
    "name",
    "profession",
    "dob",
    "fatherName",
    "motherName",
    "nationality",
    "gender",
    "languages",
]

PAGE_WIDTH, PAGE_HEIGHT = fitz.paper_size("a4")
MARGIN = 42.5  # 15 mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN

BLUE = (25 / 255, 147 / 255, 208 / 255)
BLUE_DARK = (21 / 255, 107 / 255, 163 / 255)
TEXT = (44 / 255, 62 / 255, 80 / 255)
TEXT_LIGHT = (85 / 255, 85 / 255, 85 / 255)
MUTED = (127 / 255, 140 / 255, 141 / 255)
LIGHT = (248 / 255, 249 / 255, 250 / 255)
BORDER = (232 / 255, 238 / 255, 243 / 255)
WHITE = (1.0, 1.0, 1.0)
HEADER_TEXT = (232 / 255, 244 / 255, 248 / 255)
GREEN = (39 / 255, 174 / 255, 96 / 255)

FONT_REGULAR = "helv"
FONT_BOLD = "hebo"


def _parse_json_value(value: Any, default: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return value if value is not None else default


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "on"}
    return bool(value)


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _wrap_text(text: Any, font: str, size: float, max_width: float) -> list[str]:
    """Wrap text to a pixel width using the built-in PDF font metrics."""
    value = _text(text)
    if not value:
        return []

    result: list[str] = []
    for paragraph in value.splitlines():
        words = paragraph.split()
        if not words:
            result.append("")
            continue

        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if not current or fitz.get_text_length(candidate, fontname=font, fontsize=size) <= max_width:
                current = candidate
                continue

            result.append(current)
            current = word

        if current:
            if fitz.get_text_length(current, fontname=font, fontsize=size) <= max_width:
                result.append(current)
                continue

            chunk = ""
            for char in current:
                if chunk and fitz.get_text_length(chunk + char, fontname=font, fontsize=size) > max_width:
                    result.append(chunk)
                    chunk = char
                else:
                    chunk += char
            if chunk:
                result.append(chunk)

    return result


def _draw_lines(
    page: fitz.Page,
    x: float,
    y: float,
    lines: list[str],
    font: str,
    size: float,
    color: tuple[float, float, float],
    leading: float,
) -> float:
    """Draw pre-wrapped lines starting at y and return the next y position."""
    for line in lines:
        page.insert_text(
            (x, y + size),
            line,
            fontname=font,
            fontsize=size,
            color=color,
        )
        y += leading
    return y


def _circular_image_bytes(path: str | Path) -> bytes:
    """Return a square PNG with a circular alpha mask."""
    size = 240
    with Image.open(path) as source:
        image = ImageOps.fit(
            source.convert("RGBA"),
            (size, size),
            method=Image.Resampling.LANCZOS,
        )

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    image.putalpha(mask)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class CVWriter:
    """Minimal flow helper that adds a new A4 page when space runs out."""

    def __init__(self, document: fitz.Document) -> None:
        self.document = document
        self.page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
        self.y = MARGIN

    def ensure(self, height: float) -> None:
        if self.y + height > PAGE_HEIGHT - MARGIN:
            self.page = self.document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
            self.y = MARGIN


def _draw_header(writer: CVWriter, data: dict[str, Any], image_path: str | Path | None) -> None:
    page = writer.page
    name = _text(data.get("name")).upper()
    profession = _text(data.get("profession"))
    objective = (
        f"To obtain a position as {profession} utilizing my knowledge and "
        "experience to provide excellent service and contribute to "
        "organizational success."
    )

    photo_size = 90.0
    text_x = MARGIN + photo_size + 18 if image_path else MARGIN
    text_width = PAGE_WIDTH - text_x - MARGIN
    objective_lines = _wrap_text(objective, FONT_REGULAR, 9.5, text_width)

    name_size = 26.0
    while name_size > 16 and fitz.get_text_length(name, fontname=FONT_BOLD, fontsize=name_size) > text_width:
        name_size -= 1

    header_height = max(108.0, 72.0 + len(objective_lines) * 13.0 + 16.0)
    page.draw_rect(
        fitz.Rect(0, 0, PAGE_WIDTH, header_height),
        color=None,
        fill=BLUE,
        width=0,
    )

    if image_path:
        photo_rect = fitz.Rect(MARGIN, 16, MARGIN + photo_size, 16 + photo_size)
        page.insert_image(photo_rect, stream=_circular_image_bytes(image_path), keep_proportion=True)
        page.draw_circle(
            ((photo_rect.x0 + photo_rect.x1) / 2, (photo_rect.y0 + photo_rect.y1) / 2),
            photo_size / 2,
            color=WHITE,
            width=2,
        )

    page.insert_text((text_x, 32), name, fontname=FONT_BOLD, fontsize=name_size, color=WHITE)
    page.insert_text((text_x, 57), profession, fontname=FONT_BOLD, fontsize=14, color=HEADER_TEXT)
    _draw_lines(page, text_x, 74, objective_lines, FONT_REGULAR, 9.5, WHITE, 13.0)

    writer.y = header_height + 20.0


def _draw_info_grid(writer: CVWriter, data: dict[str, Any]) -> None:
    items = [
        ("Date of Birth", data.get("dob")),
        ("Gender", data.get("gender")),
        ("Nationality", data.get("nationality")),
        ("Birth Place", data.get("birthPlace")),
        ("Marital Status", data.get("maritalStatus")),
        ("Religion", data.get("religion")),
        ("Father's Name", data.get("fatherName")),
        ("Mother's Name", data.get("motherName")),
        ("Languages", data.get("languages")),
    ]
    items = [(label, value) for label, value in items if _text(value)]

    if not items:
        return

    columns = 3
    gap = 14.0
    column_width = (CONTENT_WIDTH - gap * (columns - 1)) / columns
    rows = [items[index : index + columns] for index in range(0, len(items), columns)]

    row_heights: list[float] = []
    for row in rows:
        row_height = 16.0
        for _, value in row:
            lines = _wrap_text(value, FONT_REGULAR, 9.5, column_width - 4)
            row_height = max(row_height, 14.0 + len(lines) * 12.0)
        row_heights.append(row_height)

    grid_height = 18.0 + sum(row_heights) + 8.0
    writer.ensure(grid_height + 12.0)
    page = writer.page
    top = writer.y

    page.draw_rect(
        fitz.Rect(MARGIN - 8, top, PAGE_WIDTH - MARGIN + 8, top + grid_height),
        color=None,
        fill=LIGHT,
        width=0,
    )
    page.draw_rect(
        fitz.Rect(MARGIN - 8, top, MARGIN - 4, top + grid_height),
        color=None,
        fill=BLUE,
        width=0,
    )

    cursor_y = top + 10.0
    for row, row_height in zip(rows, row_heights):
        for column, (label, value) in enumerate(row):
            x = MARGIN + column * (column_width + gap)
            page.insert_text((x, cursor_y + 8), label.upper(), fontname=FONT_BOLD, fontsize=8, color=BLUE)
            lines = _wrap_text(value, FONT_REGULAR, 9.5, column_width - 4)
            _draw_lines(page, x, cursor_y + 15, lines, FONT_REGULAR, 9.5, TEXT, 12.0)
        cursor_y += row_height

    writer.y = top + grid_height + 18.0


def _section_title(writer: CVWriter, title: str) -> None:
    writer.ensure(32.0)
    page = writer.page
    page.insert_text(
        (MARGIN, writer.y + 13),
        title.upper(),
        fontname=FONT_BOLD,
        fontsize=13,
        color=BLUE,
    )
    page.draw_line(
        (MARGIN, writer.y + 21),
        (PAGE_WIDTH - MARGIN, writer.y + 21),
        color=BLUE,
        width=2,
    )
    writer.y += 30.0


def _draw_card(page: fitz.Page, rect: fitz.Rect) -> None:
    page.draw_rect(rect, color=None, fill=LIGHT, width=0)
    page.draw_rect(
        fitz.Rect(rect.x0, rect.y0, rect.x0 + 4, rect.y1),
        color=None,
        fill=BLUE,
        width=0,
    )


def _draw_education(writer: CVWriter, data: dict[str, Any]) -> None:
    education = _text(data.get("education"))
    if not education:
        return

    institute = _text(data.get("education_institute")) or "N/A"
    country = _text(data.get("education_country")) or "N/A"
    inner_width = CONTENT_WIDTH - 30.0
    title_lines = _wrap_text(education, FONT_BOLD, 11, inner_width)
    institute_lines = _wrap_text(institute, FONT_BOLD, 10, inner_width)
    country_lines = _wrap_text(country, FONT_REGULAR, 9.5, inner_width)
    height = 22.0 + len(title_lines) * 14.0 + len(institute_lines) * 13.0 + len(country_lines) * 12.0

    writer.ensure(height + 48.0)
    _section_title(writer, "Education")
    page = writer.page
    top = writer.y
    _draw_card(page, fitz.Rect(MARGIN, top, PAGE_WIDTH - MARGIN, top + height))

    cursor_y = top + 10.0
    cursor_y = _draw_lines(page, MARGIN + 14, cursor_y, title_lines, FONT_BOLD, 11, TEXT, 14.0)
    cursor_y = _draw_lines(page, MARGIN + 14, cursor_y, institute_lines, FONT_BOLD, 10, BLUE, 13.0)
    _draw_lines(page, MARGIN + 14, cursor_y, country_lines, FONT_REGULAR, 9.5, MUTED, 12.0)

    writer.y = top + height + 20.0


def _draw_experiences(writer: CVWriter, experiences: list[dict[str, Any]]) -> None:
    if not experiences:
        return

    _section_title(writer, "Professional Experience")
    page = writer.page
    inner_x = MARGIN + 16.0
    inner_width = CONTENT_WIDTH - 30.0

    for experience in experiences:
        company_lines = _wrap_text(experience.get("company"), FONT_BOLD, 11, inner_width)
        date_text = " - ".join(
            part for part in (_text(experience.get("from")), _text(experience.get("to"))) if part
        )
        date_lines = _wrap_text(date_text, FONT_REGULAR, 9, inner_width)
        role_lines = _wrap_text(experience.get("role"), FONT_BOLD, 9.5, inner_width)

        responsibility_lines: list[list[str]] = []
        for responsibility in experience.get("responsibilities") or []:
            lines = _wrap_text(responsibility, FONT_REGULAR, 9.5, inner_width - 14.0)
            if lines:
                responsibility_lines.append(lines)

        height = 8.0
        height += len(company_lines) * 14.0
        height += len(date_lines) * 12.0
        height += len(role_lines) * 12.0
        for lines in responsibility_lines:
            height += len(lines) * 13.0 + 3.0
        height += 10.0

        writer.ensure(height + 8.0)
        page = writer.page
        top = writer.y
        page.draw_line(
            (MARGIN + 2, top + 2),
            (MARGIN + 2, top + height - 2),
            color=BORDER,
            width=3,
        )

        cursor_y = top + 4.0
        cursor_y = _draw_lines(page, inner_x, cursor_y, company_lines, FONT_BOLD, 11, TEXT, 14.0)
        cursor_y = _draw_lines(page, inner_x, cursor_y, date_lines, FONT_REGULAR, 9, MUTED, 12.0)
        cursor_y = _draw_lines(page, inner_x, cursor_y, role_lines, FONT_BOLD, 9.5, BLUE, 12.0)

        for lines in responsibility_lines:
            for line in lines:
                page.draw_circle((inner_x + 3, cursor_y + 6), 2.2, color=None, fill=GREEN)
                page.insert_text(
                    (inner_x + 12, cursor_y + 9.5),
                    line,
                    fontname=FONT_REGULAR,
                    fontsize=9.5,
                    color=TEXT_LIGHT,
                )
                cursor_y += 13.0
            cursor_y += 3.0

        writer.y = top + height


def _draw_skills(writer: CVWriter, skills: list[Any]) -> None:
    skills = [_text(skill) for skill in skills if _text(skill)]
    if not skills:
        return

    _section_title(writer, "Key Skills")
    page = writer.page

    columns = 3
    gap = 10.0
    item_width = (CONTENT_WIDTH - gap * (columns - 1)) / columns
    rows = [skills[index : index + columns] for index in range(0, len(skills), columns)]

    row_heights: list[float] = []
    for row in rows:
        row_height = 18.0
        for skill in row:
            lines = _wrap_text(skill, FONT_REGULAR, 9.5, item_width - 20.0)
            row_height = max(row_height, 8.0 + len(lines) * 12.0 + 8.0)
        row_heights.append(row_height)

    grid_height = 10.0 + sum(row_heights) + gap * (len(rows) - 1) + 10.0
    writer.ensure(grid_height + 12.0)
    page = writer.page
    top = writer.y

    page.draw_rect(
        fitz.Rect(MARGIN, top, PAGE_WIDTH - MARGIN, top + grid_height),
        color=None,
        fill=LIGHT,
        width=0,
    )

    cursor_y = top + 10.0
    for row, row_height in zip(rows, row_heights):
        for column, skill in enumerate(row):
            x = MARGIN + column * (item_width + gap)
            rect = fitz.Rect(x, cursor_y, x + item_width, cursor_y + row_height)
            page.draw_rect(rect, color=None, fill=WHITE, width=0)
            page.draw_rect(
                fitz.Rect(x, cursor_y, x + 3, cursor_y + row_height),
                color=None,
                fill=BLUE,
                width=0,
            )
            lines = _wrap_text(skill, FONT_REGULAR, 9.5, item_width - 20.0)
            _draw_lines(page, x + 10, cursor_y + 8, lines, FONT_REGULAR, 9.5, TEXT, 12.0)
        cursor_y += row_height + gap

    writer.y = top + grid_height + 20.0


def _info_card_height(
    title: str,
    entries: list[tuple[str, Any]],
    width: float,
) -> float:
    inner_width = width - 90.0
    height = 26.0
    for label, value in entries:
        value_text = _text(value) or "N/A"
        lines = _wrap_text(f"{label}: {value_text}", FONT_REGULAR, 9.5, inner_width)
        height += max(1, len(lines)) * 12.0 + 3.0
    return height


def _draw_info_card(
    page: fitz.Page,
    x: float,
    y: float,
    width: float,
    title: str,
    entries: list[tuple[str, Any]],
) -> float:
    height = _info_card_height(title, entries, width)
    _draw_card(page, fitz.Rect(x, y, x + width, y + height))
    page.insert_text((x + 12, y + 18), title, fontname=FONT_BOLD, fontsize=10, color=BLUE)

    cursor_y = y + 26.0
    for label, value in entries:
        value_text = _text(value) or "N/A"
        page.insert_text((x + 12, cursor_y + 9.5), f"{label}:", fontname=FONT_BOLD, fontsize=9.5, color=TEXT)
        lines = _wrap_text(value_text, FONT_REGULAR, 9.5, width - 90.0)
        _draw_lines(page, x + 78, cursor_y, lines, FONT_REGULAR, 9.5, TEXT_LIGHT, 12.0)
        cursor_y += max(1, len(lines)) * 12.0 + 3.0

    return height


def _draw_details(writer: CVWriter, data: dict[str, Any]) -> None:
    physical_entries = [
        ("Height", data.get("height")),
        ("Weight", data.get("weight")),
        ("Blood Group", data.get("bloodGroup")),
        ("Medical History", data.get("medicalHistory")),
    ]
    document_entries = [
        ("Number", data.get("passportNumber")),
        ("Issue Place", data.get("issueAddress")),
        ("Issue Date", data.get("issueDate")),
        ("Expiry Date", data.get("expiryDate")),
    ]

    has_physical = any(_text(value) for _, value in physical_entries)
    has_documents = any(_text(value) for _, value in document_entries)
    if not has_physical and not has_documents:
        return

    column_width = (CONTENT_WIDTH - 20.0) / 2
    heights = []
    if has_physical:
        heights.append(_info_card_height("Physical Information", physical_entries, column_width))
    if has_documents:
        heights.append(_info_card_height("Travel Documents", document_entries, column_width))
    card_height = max(heights)

    writer.ensure(card_height + 50.0)
    page = writer.page
    top = writer.y

    if has_physical:
        page.insert_text(
            (MARGIN, top + 13),
            "PHYSICAL INFORMATION",
            fontname=FONT_BOLD,
            fontsize=13,
            color=BLUE,
        )
    if has_documents:
        page.insert_text(
            (MARGIN + column_width + 20, top + 13),
            "TRAVEL DOCUMENTS",
            fontname=FONT_BOLD,
            fontsize=13,
            color=BLUE,
        )

    card_top = top + 30.0
    if has_physical:
        _draw_info_card(page, MARGIN, card_top, column_width, "Physical Information", physical_entries)
    if has_documents:
        _draw_info_card(
            page,
            MARGIN + column_width + 20,
            card_top,
            column_width,
            "Travel Documents",
            document_entries,
        )

    writer.y = card_top + card_height + 20.0


def _draw_logo(writer: CVWriter, add_logo: bool) -> None:
    if not add_logo or not LOGO_PATH.is_file():
        return

    writer.ensure(82.0)
    page = writer.page
    top = writer.y
    page.draw_line(
        (MARGIN, top),
        (PAGE_WIDTH - MARGIN, top),
        color=BORDER,
        width=2,
    )
    page.insert_image(
        fitz.Rect(MARGIN, top + 12, MARGIN + 50, top + 62),
        filename=str(LOGO_PATH),
        keep_proportion=True,
    )
    page.insert_text(
        (MARGIN + 65, top + 32),
        "Leading Manpower Recruitment Pvt. Ltd",
        fontname=FONT_BOLD,
        fontsize=10,
        color=BLUE,
    )
    writer.y = top + 78.0


def generate_cv(data: dict[str, Any], output: str | Path) -> dict[str, str]:
    """Draw the CV locally and write a PDF."""
    missing = [field for field in REQUIRED_FIELDS if not data.get(field)]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")

    experiences = _parse_json_value(data.get("experiences"), [])
    if not isinstance(experiences, list):
        raise ValueError("experiences must be a list")

    for experience in experiences:
        if not isinstance(experience, dict):
            raise ValueError("each experience must be an object")

        responsibilities = experience.get("responsibilities", "")
        if isinstance(responsibilities, str):
            experience["responsibilities"] = responsibilities.split(". ")
        elif not isinstance(responsibilities, list):
            experience["responsibilities"] = []

    skills = _parse_json_value(data.get("skills"), [])
    if not isinstance(skills, list):
        raise ValueError("skills must be a list")

    add_logo = _parse_bool(data.get("addLogo"))
    image_path: str | Path | None = None
    if data.get("image"):
        image_path = Path(_text(data.get("image")))
        if not image_path.is_file():
            raise FileNotFoundError(f"Image not found: {image_path}")

    document = fitz.open()
    try:
        writer = CVWriter(document)
        _draw_header(writer, data, image_path)
        _draw_info_grid(writer, data)
        _draw_education(writer, data)
        _draw_experiences(writer, experiences)
        _draw_skills(writer, skills)
        _draw_details(writer, data)
        _draw_logo(writer, add_logo)

        document.set_metadata(
            {
                "title": f"CV - {_text(data.get('profession'))}",
                "author": _text(data.get("name")),
                "producer": "Leading Desktop",
            }
        )

        output_path = Path(output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        document.save(output_path)
    finally:
        document.close()

    return {"output": str(Path(output))}
