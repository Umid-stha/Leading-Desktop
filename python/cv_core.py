"""Local equivalent of Django's ``cv_gen.views.generate_pdf``.

The Europa CV is drawn directly with PyMuPDF. This avoids WeasyPrint's native
GTK/Pango dependencies while producing a consistent A4 document on Windows.
"""

from __future__ import annotations

import io
import json
import re
from datetime import date, datetime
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
MARGIN_X = 48.0
TOP_MARGIN = 44.0
BOTTOM_MARGIN = 46.0
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN_X

SIDEBAR_WIDTH = 166.0
BODY_GAP = 28.0
MAIN_X = MARGIN_X + SIDEBAR_WIDTH + BODY_GAP
MAIN_WIDTH = PAGE_WIDTH - MARGIN_X - MAIN_X

# Europa palette: original light blue accent, deep navy structure.
NAVY = (0.10, 0.17, 0.28)
ACCENT = (25 / 255, 147 / 255, 208 / 255)  # original light blue
INK = (0.16, 0.20, 0.25)
MUTED = (0.42, 0.47, 0.52)
HAIR = (0.84, 0.87, 0.90)
TINT = (0.96, 0.97, 0.98)
WHITE = (1.0, 1.0, 1.0)

FONT_DISPLAY = "tibo"
FONT_BOLD = "hebo"
FONT_REGULAR = "helv"

COMPANY_NAME = "Leading Manpower Recruitment Pvt. Ltd"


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


def _format_date(value: Any, *, month_year: bool = False) -> str:
    """Format ISO dates from the form without changing free-text values."""
    text = _text(value)
    if not text:
        return ""

    parsed: date | None = None
    for pattern in ("%Y-%m-%d", "%Y-%m"):
        try:
            parsed = datetime.strptime(text, pattern).date()
            break
        except ValueError:
            continue

    if parsed is None:
        return text
    return parsed.strftime("%b %Y" if month_year else "%d %b %Y")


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
            if not current or fitz.get_text_length(
                candidate, fontname=font, fontsize=size
            ) <= max_width:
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
                if (
                    chunk
                    and fitz.get_text_length(chunk + char, fontname=font, fontsize=size)
                    > max_width
                ):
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
    *,
    right_align: bool = False,
) -> float:
    """Draw pre-wrapped lines starting at y and return the next y position."""
    for line in lines:
        draw_x = x
        if right_align:
            draw_x -= fitz.get_text_length(line, fontname=font, fontsize=size)
        page.insert_text(
            (draw_x, y + size),
            line,
            fontname=font,
            fontsize=size,
            color=color,
        )
        y += leading
    return y


def _portrait_image_bytes(path: str | Path, width: int, height: int) -> bytes:
    """Return a cropped portrait with a thin neutral keyline."""
    with Image.open(path) as source:
        image = ImageOps.fit(
            source.convert("RGB"),
            (width, height),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.3),
        )

    canvas = Image.new("RGB", (width + 8, height + 8), "white")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, width + 7, height + 7), outline=(215, 220, 225), width=2)
    canvas.paste(image, (4, 4))

    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


class CVWriter:
    """Flow helper for one column, with optional page expansion."""

    def __init__(
        self,
        document: fitz.Document,
        *,
        page: fitz.Page | None = None,
        x: float = MARGIN_X,
        width: float = CONTENT_WIDTH,
        y: float = TOP_MARGIN,
        expand: bool = False,
    ) -> None:
        self.document = document
        self.page = page or document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
        self.x = x
        self.width = width
        self.y = y
        self.expand = expand

    def ensure(self, height: float) -> None:
        if self.y + height > PAGE_HEIGHT - BOTTOM_MARGIN:
            self.page = self.document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
            self.y = TOP_MARGIN
            if self.expand:
                self.x = MARGIN_X
                self.width = CONTENT_WIDTH


def _draw_header(writer: CVWriter, data: dict[str, Any], image_path: str | Path | None) -> None:
    page = writer.page
    name = _text(data.get("name"))
    profession = _text(data.get("profession"))

    photo_width = 78.0
    photo_height = 94.0
    text_width = CONTENT_WIDTH - (photo_width + 24 if image_path else 0)

    name_size = 32.0
    while (
        name_size > 22
        and fitz.get_text_length(name, fontname=FONT_DISPLAY, fontsize=name_size)
        > text_width
    ):
        name_size -= 1

    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 8),
        "Curriculum Vitae",
        fontname=FONT_BOLD,
        fontsize=9,
        color=ACCENT,
    )
    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 45),
        name,
        fontname=FONT_DISPLAY,
        fontsize=name_size,
        color=NAVY,
    )
    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 68),
        profession,
        fontname=FONT_BOLD,
        fontsize=12.5,
        color=ACCENT,
    )

    meta = "   ".join(
        part
        for part in (_text(data.get("nationality")), _text(data.get("gender")))
        if part
    )
    if meta:
        page.insert_text(
            (MARGIN_X, TOP_MARGIN + 87),
            meta,
            fontname=FONT_REGULAR,
            fontsize=9.5,
            color=MUTED,
        )

    if image_path:
        photo_x = PAGE_WIDTH - MARGIN_X - photo_width
        page.draw_rect(
            fitz.Rect(
                photo_x + 6,
                TOP_MARGIN + 12,
                photo_x + photo_width + 6,
                TOP_MARGIN + photo_height + 12,
            ),
            color=None,
            fill=TINT,
            width=0,
        )
        photo_rect = fitz.Rect(
            photo_x,
            TOP_MARGIN + 6,
            photo_x + photo_width,
            TOP_MARGIN + photo_height,
        )
        page.insert_image(
            photo_rect,
            stream=_portrait_image_bytes(image_path, 234, 282),
            keep_proportion=False,
        )

    page.draw_line(
        (MARGIN_X, TOP_MARGIN + 116),
        (PAGE_WIDTH - MARGIN_X, TOP_MARGIN + 116),
        color=HAIR,
        width=0.8,
    )
    writer.y = TOP_MARGIN + 130.0


def _section_title(
    writer: CVWriter,
    title: str,
    *,
    reserve: float = 0.0,
    small: bool = False,
) -> None:
    title_size = 13.0 if small else 14.5
    rule_width = 26.0 if small else 34.0
    writer.ensure(32.0 + reserve)
    page = writer.page
    page.insert_text(
        (writer.x, writer.y + 12),
        title,
        fontname=FONT_DISPLAY,
        fontsize=title_size,
        color=NAVY,
    )
    page.draw_line(
        (writer.x, writer.y + 20),
        (writer.x + rule_width, writer.y + 20),
        color=ACCENT,
        width=2,
    )
    page.draw_line(
        (writer.x + rule_width + 6, writer.y + 20),
        (writer.x + writer.width, writer.y + 20),
        color=HAIR,
        width=0.6,
    )
    writer.y += 34.0 if small else 36.0


def _personal_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    items = [
        ("Date of birth", _format_date(data.get("dob"))),
        ("Birth place", data.get("birthPlace")),
        ("Nationality", data.get("nationality")),
        ("Gender", data.get("gender")),
        ("Marital status", data.get("maritalStatus")),
        ("Religion", data.get("religion")),
        ("Father", data.get("fatherName")),
        ("Mother", data.get("motherName")),
        ("Languages", data.get("languages")),
    ]
    return [(label, _text(value)) for label, value in items if _text(value)]


def _personal_row_height(value: str, width: float) -> float:
    lines = _wrap_text(value, FONT_REGULAR, 10.5, width - 2)
    return 16.0 + max(1, len(lines)) * 13.5 + 5.0


def _draw_personal_details(writer: CVWriter, data: dict[str, Any]) -> None:
    rows = _personal_rows(data)
    if not rows:
        return

    _section_title(writer, "Personal details", small=True)
    page = writer.page
    for label, value in rows:
        page.insert_text(
            (writer.x, writer.y + 7),
            label,
            fontname=FONT_BOLD,
            fontsize=8.0,
            color=ACCENT,
        )
        lines = _wrap_text(value, FONT_REGULAR, 10.5, writer.width - 2)
        _draw_lines(page, writer.x, writer.y + 17, lines, FONT_REGULAR, 10.5, INK, 13.5)
        writer.y += _personal_row_height(value, writer.width)


def _draw_skills(
    writer: CVWriter,
    skills: list[Any],
    *,
    columns: int = 3,
    small: bool = False,
) -> None:
    skills = [_text(skill) for skill in skills if _text(skill)]
    if not skills:
        return

    gap = 14.0 if small else 20.0
    item_width = (writer.width - gap * (columns - 1)) / columns
    rows = [skills[index : index + columns] for index in range(0, len(skills), columns)]

    row_heights: list[float] = []
    for row in rows:
        row_height = 16.0
        for skill in row:
            lines = _wrap_text(skill, FONT_REGULAR, 10.5, item_width - 12.0)
            row_height = max(row_height, 3.0 + len(lines) * 13.5 + 4.0)
        row_heights.append(row_height)

    grid_height = sum(row_heights) + (4.0 if small else 6.0) * (len(rows) - 1)
    _section_title(writer, "Skills", reserve=grid_height + 6, small=small)
    page = writer.page
    top = writer.y

    cursor_y = top
    for row, row_height in zip(rows, row_heights):
        for column, skill in enumerate(row):
            x = writer.x + column * (item_width + gap)
            page.draw_rect(
                fitz.Rect(x, cursor_y + 5, x + 3, cursor_y + 8),
                color=None,
                fill=ACCENT,
                width=0,
            )
            lines = _wrap_text(skill, FONT_REGULAR, 10.5, item_width - 12.0)
            _draw_lines(
                page, x + 11, cursor_y, lines, FONT_REGULAR, 10.5, INK, 13.5
            )
        cursor_y += row_height + (4.0 if small else 6.0)

    writer.y = top + grid_height + (14.0 if small else 20.0)


def _draw_education(writer: CVWriter, data: dict[str, Any]) -> None:
    education = _text(data.get("education"))
    if not education:
        return

    institute = _text(data.get("education_institute")) or "N/A"
    country = _text(data.get("education_country")) or "N/A"
    inner_width = writer.width - 14.0
    title_lines = _wrap_text(education, FONT_DISPLAY, 12.5, inner_width)
    institute_lines = _wrap_text(institute, FONT_BOLD, 10.5, inner_width)
    country_lines = _wrap_text(country, FONT_REGULAR, 10, inner_width)
    height = 16.0
    height += len(title_lines) * 16.0
    height += len(institute_lines) * 14.0
    height += len(country_lines) * 13.0

    _section_title(writer, "Education", reserve=height + 8)
    page = writer.page
    top = writer.y
    page.draw_rect(
        fitz.Rect(writer.x, top + 4, writer.x + 4, top + 18),
        color=None,
        fill=ACCENT,
        width=0,
    )

    cursor_y = top
    cursor_y = _draw_lines(
        page,
        writer.x + 14,
        cursor_y,
        title_lines,
        FONT_DISPLAY,
        12.5,
        NAVY,
        16.0,
    )
    cursor_y = _draw_lines(
        page,
        writer.x + 14,
        cursor_y,
        institute_lines,
        FONT_BOLD,
        10.5,
        ACCENT,
        14.0,
    )
    _draw_lines(
        page,
        writer.x + 14,
        cursor_y,
        country_lines,
        FONT_REGULAR,
        10,
        MUTED,
        13.0,
    )

    writer.y = top + height + 18.0


def _draw_experiences(writer: CVWriter, experiences: list[dict[str, Any]]) -> None:
    if not experiences:
        return

    _section_title(writer, "Experience")
    page = writer.page
    inner_width = writer.width

    for experience in experiences:
        company_lines = _wrap_text(
            experience.get("company"), FONT_DISPLAY, 12.5, inner_width
        )
        date_text = " - ".join(
            part
            for part in (
                _format_date(experience.get("from"), month_year=True),
                _format_date(experience.get("to"), month_year=True),
            )
            if part
        )
        date_lines = _wrap_text(date_text, FONT_REGULAR, 9.5, inner_width)
        role_lines = _wrap_text(experience.get("role"), FONT_BOLD, 10.5, inner_width)

        responsibility_lines: list[list[str]] = []
        for responsibility in experience.get("responsibilities") or []:
            lines = _wrap_text(responsibility, FONT_REGULAR, 10.3, inner_width - 14.0)
            if lines:
                responsibility_lines.append(lines)

        company_width = max(
            (
                fitz.get_text_length(line, fontname=FONT_DISPLAY, fontsize=12.5)
                for line in company_lines
            ),
            default=0.0,
        )
        date_width = max(
            (
                fitz.get_text_length(line, fontname=FONT_REGULAR, fontsize=9.5)
                for line in date_lines
            ),
            default=0.0,
        )
        date_inline = bool(date_lines) and company_width + date_width + 20 <= inner_width

        height = 10.0
        height += len(company_lines) * 16.0
        if not date_inline:
            height += len(date_lines) * 13.0
        height += len(role_lines) * 14.0
        for lines in responsibility_lines:
            height += len(lines) * 13.5 + 2.0
        height += 8.0

        writer.ensure(height + 4.0)
        page = writer.page
        top = writer.y
        cursor_y = top

        if date_inline:
            cursor_y = _draw_lines(
                page,
                writer.x,
                cursor_y,
                company_lines,
                FONT_DISPLAY,
                12.5,
                NAVY,
                16.0,
            )
            page.insert_text(
                (writer.x + writer.width - date_width, top + 12),
                date_lines[0],
                fontname=FONT_REGULAR,
                fontsize=9.5,
                color=MUTED,
            )
        else:
            cursor_y = _draw_lines(
                page,
                writer.x,
                cursor_y,
                company_lines,
                FONT_DISPLAY,
                12.5,
                NAVY,
                16.0,
            )
            cursor_y = _draw_lines(
                page,
                writer.x,
                cursor_y,
                date_lines,
                FONT_REGULAR,
                9.5,
                MUTED,
                13.0,
            )

        cursor_y = _draw_lines(
            page,
            writer.x,
            cursor_y,
            role_lines,
            FONT_BOLD,
            10.5,
            ACCENT,
            14.0,
        )
        cursor_y += 2.0

        for lines in responsibility_lines:
            for line in lines:
                page.draw_rect(
                    fitz.Rect(
                        writer.x + 1,
                        cursor_y + 5,
                        writer.x + 4,
                        cursor_y + 8,
                    ),
                    color=None,
                    fill=ACCENT,
                    width=0,
                )
                page.insert_text(
                    (writer.x + 14, cursor_y + 10.3),
                    line,
                    fontname=FONT_REGULAR,
                    fontsize=10.3,
                    color=INK,
                )
                cursor_y += 13.5
            cursor_y += 2.0

        writer.y = top + height


def _detail_rows(entries: list[tuple[str, Any]]) -> list[tuple[str, str]]:
    return [
        (label, _text(value)) for label, value in entries if _text(value)
    ]


def _detail_column_height(rows: list[tuple[str, str]], width: float) -> float:
    height = 0.0
    for _, value in rows:
        lines = _wrap_text(value, FONT_REGULAR, 10.3, width - 4)
        height += 10.0 + len(lines) * 13.5 + 7.0
    return height


def _draw_detail_column(
    page: fitz.Page,
    x: float,
    y: float,
    width: float,
    rows: list[tuple[str, str]],
) -> None:
    cursor_y = y
    for label, value in rows:
        page.insert_text(
            (x, cursor_y + 8),
            label,
            fontname=FONT_BOLD,
            fontsize=8.0,
            color=ACCENT,
        )
        lines = _wrap_text(value, FONT_REGULAR, 10.3, width - 4)
        next_y = _draw_lines(
            page, x, cursor_y + 18, lines, FONT_REGULAR, 10.3, INK, 13.5
        )
        row_height = next_y - cursor_y + 4.0
        page.draw_line(
            (x, cursor_y + row_height - 6),
            (x + width, cursor_y + row_height - 6),
            color=HAIR,
            width=0.5,
        )
        cursor_y += row_height


def _draw_details(writer: CVWriter, data: dict[str, Any]) -> None:
    physical_rows = _detail_rows(
        [
            ("Height", data.get("height")),
            ("Weight", data.get("weight")),
            ("Blood group", data.get("bloodGroup")),
            ("Medical history", data.get("medicalHistory")),
        ]
    )
    document_rows = _detail_rows(
        [
            ("Passport number", data.get("passportNumber")),
            ("Issue place", data.get("issueAddress")),
            ("Issue date", _format_date(data.get("issueDate"))),
            ("Expiry date", _format_date(data.get("expiryDate"))),
        ]
    )
    if not physical_rows and not document_rows:
        return

    columns = [rows for rows in (physical_rows, document_rows) if rows]
    column_count = min(2, len(columns))
    gap = 20.0
    column_width = (writer.width - gap * (column_count - 1)) / column_count
    column_height = max(
        _detail_column_height(rows, column_width) for rows in columns
    )

    _section_title(writer, "Additional information", reserve=column_height + 8)
    page = writer.page
    top = writer.y

    for index, rows in enumerate(columns):
        _draw_detail_column(
            page,
            writer.x + index * (column_width + gap),
            top,
            column_width,
            rows,
        )

    writer.y = top + column_height + 16.0


def _sidebar_height(
    data: dict[str, Any],
    skills: list[Any],
    include_skills: bool,
) -> float:
    height = 32.0
    for _, value in _personal_rows(data):
        height += _personal_row_height(value, SIDEBAR_WIDTH)
    height += 10.0

    if include_skills:
        rows = [_text(skill) for skill in skills if _text(skill)]
        if rows:
            height += 32.0
            for skill in rows:
                lines = _wrap_text(skill, FONT_REGULAR, 10.5, SIDEBAR_WIDTH - 12.0)
                height += max(17.0, 3.0 + len(lines) * 13.5 + 4.0)
            height += 14.0
    return height


def _finalize(writer: CVWriter, add_logo: bool) -> None:
    document = writer.document
    footer_y = PAGE_HEIGHT - 34.0

    for index, page in enumerate(document):
        page.draw_line(
            (MARGIN_X, footer_y - 12),
            (PAGE_WIDTH - MARGIN_X, footer_y - 12),
            color=HAIR,
            width=0.6,
        )

        if add_logo and LOGO_PATH.is_file():
            page.insert_image(
                fitz.Rect(MARGIN_X, footer_y - 8, MARGIN_X + 18, footer_y + 10),
                filename=str(LOGO_PATH),
                keep_proportion=True,
            )
            page.insert_text(
                (MARGIN_X + 24, footer_y + 5),
                COMPANY_NAME,
                fontname=FONT_REGULAR,
                fontsize=8.5,
                color=MUTED,
            )
        else:
            page.insert_text(
                (MARGIN_X, footer_y + 5),
                "Curriculum Vitae",
                fontname=FONT_REGULAR,
                fontsize=8.5,
                color=MUTED,
            )

        page_label = f"{index + 1} / {document.page_count}"
        label_width = fitz.get_text_length(
            page_label, fontname=FONT_REGULAR, fontsize=8.5
        )
        page.insert_text(
            (PAGE_WIDTH - MARGIN_X - label_width, footer_y + 5),
            page_label,
            fontname=FONT_REGULAR,
            fontsize=7.5,
            color=MUTED,
        )


def _normalize_responsibilities(value: Any) -> list[str]:
    if isinstance(value, str):
        parts = re.split(r"(?<=[.!?])\s+", value.strip())
        return [part.strip() for part in parts if part.strip()]
    if isinstance(value, list):
        return [_text(part) for part in value if _text(part)]
    return []


def generate_cv(data: dict[str, Any], output: str | Path) -> dict[str, str]:
    """Draw the Europa CV locally and write a PDF."""
    missing = [field for field in REQUIRED_FIELDS if not data.get(field)]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")

    experiences = _parse_json_value(data.get("experiences"), [])
    if not isinstance(experiences, list):
        raise ValueError("experiences must be a list")
    for experience in experiences:
        if not isinstance(experience, dict):
            raise ValueError("each experience must be an object")
        experience["responsibilities"] = _normalize_responsibilities(
            experience.get("responsibilities")
        )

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
        header_writer = CVWriter(document)
        _draw_header(header_writer, data, image_path)

        body_top = header_writer.y
        sidebar_writer = CVWriter(
            document,
            page=header_writer.page,
            x=MARGIN_X,
            width=SIDEBAR_WIDTH,
            y=body_top,
        )
        main_writer = CVWriter(
            document,
            page=header_writer.page,
            x=MAIN_X,
            width=MAIN_WIDTH,
            y=body_top,
            expand=True,
        )

        available_sidebar = PAGE_HEIGHT - BOTTOM_MARGIN - body_top - 6.0
        include_sidebar_skills = (
            _sidebar_height(data, skills, True) <= available_sidebar
        )

        header_writer.page.draw_line(
            (MARGIN_X + SIDEBAR_WIDTH + BODY_GAP / 2, body_top - 2),
            (MARGIN_X + SIDEBAR_WIDTH + BODY_GAP / 2, PAGE_HEIGHT - 58),
            color=HAIR,
            width=0.6,
        )

        _draw_personal_details(sidebar_writer, data)
        if include_sidebar_skills:
            _draw_skills(sidebar_writer, skills, columns=1, small=True)

        _draw_education(main_writer, data)
        _draw_experiences(main_writer, experiences)
        _draw_details(main_writer, data)
        if not include_sidebar_skills:
            _draw_skills(main_writer, skills, columns=3)

        _finalize(main_writer, add_logo)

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
