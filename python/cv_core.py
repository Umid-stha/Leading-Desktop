"""Local equivalent of Django's ``cv_gen.views.generate_pdf``.

The CV is drawn directly with PyMuPDF. This avoids WeasyPrint's native
GTK/Pango dependencies while producing a consistent A4 document on Windows.

Three layouts are available and selected with the ``template`` field:

* ``europa``   - modern light-blue sidebar layout (the original Europa look)
* ``europass`` - classic two-column Europass layout
* ``minimal``  - clean single-column, recruiter-friendly layout

All layouts use the official Europass brandmark and render the same content,
including the profile, contact details and CEFR language levels.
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
EUROPASS_LOGO_PATH = ROOT / "assets" / "europass-logo.jpg"
EUROPASS_LOGO_RATIO = 187 / 880  # height / width of the bundled JPEG

def _save_pdf(document: "fitz.Document", output_path: Path) -> None:
    """Save a PDF safely, replacing an existing file without crashing on Windows."""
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

    document.save(str(tmp), deflate=True)

    replaced = False
    try:
        if output_path.exists():
            try:
                os.replace(str(output_path), str(backup))
                replaced = True
            except Exception:
                os.unlink(str(output_path))
        os.replace(str(tmp), str(output_path))
    except Exception:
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

# Europass palette (EU flag blue, used for the classic layout).
EU_BLUE = (0.0, 68 / 255, 148 / 255)
EU_SOFT = (0.945, 0.965, 0.985)

FONT_DISPLAY = "tibo"
FONT_BOLD = "hebo"
FONT_REGULAR = "helv"

COMPANY_NAME = "Leading Manpower Recruitment Pvt. Ltd"

TEMPLATES = ("europa", "europass", "minimal")

CEFR_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")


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


def _draw_europass_logo(
    page: fitz.Page,
    x: float,
    y: float,
    width: float,
    *,
    right: bool = False,
) -> None:
    """Place the official Europass brandmark, right-aligned when requested."""
    if not EUROPASS_LOGO_PATH.is_file():
        return
    height = width * EUROPASS_LOGO_RATIO
    left = x - width if right else x
    page.insert_image(
        fitz.Rect(left, y, left + width, y + height),
        filename=str(EUROPASS_LOGO_PATH),
        keep_proportion=False,
    )


def _draw_photo(
    page: fitz.Page,
    x: float,
    y: float,
    width: float,
    height: float,
    image_path: str | Path,
) -> None:
    page.draw_rect(
        fitz.Rect(x + 6, y + 6, x + width + 6, y + height + 6),
        color=None,
        fill=TINT,
        width=0,
    )
    page.insert_image(
        fitz.Rect(x, y, x + width, y + height),
        stream=_portrait_image_bytes(image_path, 234, 282),
        keep_proportion=False,
    )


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


# ---------------------------------------------------------------------------
# Section headers
# ---------------------------------------------------------------------------


def _section_title(
    writer: CVWriter,
    title: str,
    *,
    reserve: float = 0.0,
    small: bool = False,
    accent: tuple[float, float, float] = ACCENT,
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
        color=accent,
        width=2,
    )
    page.draw_line(
        (writer.x + rule_width + 6, writer.y + 20),
        (writer.x + writer.width, writer.y + 20),
        color=HAIR,
        width=0.6,
    )
    writer.y += 30.0 if small else 32.0


def _section_title_plain(
    writer: CVWriter,
    title: str,
    *,
    reserve: float = 0.0,
    accent: tuple[float, float, float] = ACCENT,
    size: float = 10.5,
) -> None:
    """Compact uppercase section heading used by the Europass/minimal layouts."""
    writer.ensure(26.0 + reserve)
    page = writer.page
    page.insert_text(
        (writer.x, writer.y + 9),
        title.upper(),
        fontname=FONT_BOLD,
        fontsize=size,
        color=accent,
    )
    page.draw_line(
        (writer.x, writer.y + 14),
        (writer.x + 24, writer.y + 14),
        color=accent,
        width=2,
    )
    page.draw_line(
        (writer.x + 28, writer.y + 14),
        (writer.x + writer.width, writer.y + 14),
        color=HAIR,
        width=0.6,
    )
    writer.y += 26.0


def _title(
    writer: CVWriter,
    title: str,
    *,
    accent: tuple[float, float, float],
    plain_title: bool,
    reserve: float = 0.0,
    small: bool = False,
) -> None:
    if plain_title:
        _section_title_plain(writer, title, reserve=reserve, accent=accent)
    else:
        _section_title(writer, title, reserve=reserve, small=small, accent=accent)


def _section_height(small: bool) -> float:
    return 30.0 if small else 32.0


# ---------------------------------------------------------------------------
# Content helpers
# ---------------------------------------------------------------------------


def _detail_rows(entries: list[tuple[str, Any]]) -> list[tuple[str, str]]:
    return [(label, _text(value)) for label, value in entries if _text(value)]


def _identity_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    return _detail_rows(
        [
            ("Date of birth", _format_date(data.get("dob"))),
            ("Birth place", data.get("birthPlace")),
            ("Nationality", data.get("nationality")),
            ("Gender", data.get("gender")),
            ("Marital status", data.get("maritalStatus")),
            ("Religion", data.get("religion")),
            ("Father", data.get("fatherName")),
            ("Mother", data.get("motherName")),
        ]
    )


def _identity_rows_europass(data: dict[str, Any]) -> list[tuple[str, str]]:
    """Full personal block for the Europass sidebar (parents included)."""
    return _detail_rows(
        [
            ("Date of birth", _format_date(data.get("dob"))),
            ("Birth place", data.get("birthPlace")),
            ("Passport", data.get("passportNumber")),
            ("Nationality", data.get("nationality")),
            ("Gender", data.get("gender")),
            ("Marital status", data.get("maritalStatus")),
            ("Religion", data.get("religion")),
            ("Father", data.get("fatherName")),
            ("Mother", data.get("motherName")),
        ]
    )


def _identity_rows_europa(data: dict[str, Any]) -> list[tuple[str, str]]:
    """Sidebar identity block: parents live here, extra details are compact."""
    return _detail_rows(
        [
            ("Date of birth", _format_date(data.get("dob"))),
            ("Passport", data.get("passportNumber")),
            ("Nationality", data.get("nationality")),
            ("Gender", data.get("gender")),
            ("Marital status", data.get("maritalStatus")),
            ("Father", data.get("fatherName")),
            ("Mother", data.get("motherName")),
        ]
    )


def _contact_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    return _detail_rows(
        [
            ("Address", data.get("address")),
            ("Phone", data.get("phone")),
            ("WhatsApp", data.get("whatsapp")),
            ("Email", data.get("email")),
            ("LinkedIn", data.get("linkedin")),
        ]
    )


def _other_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    return _detail_rows(
        [
            ("Father's name", data.get("fatherName")),
            ("Mother's name", data.get("motherName")),
            ("Marital status", data.get("maritalStatus")),
            ("Religion", data.get("religion")),
            ("Height", data.get("height")),
            ("Weight", data.get("weight")),
            ("Blood group", data.get("bloodGroup")),
            ("Medical history", data.get("medicalHistory")),
            ("Passport number", data.get("passportNumber")),
            ("Place of issue", data.get("issueAddress")),
            ("Date of issue", _format_date(data.get("issueDate"))),
            ("Date of expiry", _format_date(data.get("expiryDate"))),
        ]
    )


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------


def _draw_profile(
    writer: CVWriter,
    data: dict[str, Any],
    *,
    title: str = "About me",
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
    small: bool = False,
) -> None:
    text = _text(data.get("profile"))
    if not text:
        return

    lines = _wrap_text(text, FONT_REGULAR, 10.5, writer.width)
    _title(
        writer,
        title,
        accent=accent,
        plain_title=plain_title,
        reserve=len(lines) * 13.6 + 6,
        small=small,
    )
    _draw_lines(
        writer.page,
        writer.x,
        writer.y,
        lines,
        FONT_REGULAR,
        10.5,
        INK,
        13.6,
    )
    writer.y += len(lines) * 13.6 + 12.0


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------


def _clean_skills(skills: list[Any]) -> list[str]:
    return [_text(skill) for skill in skills if _text(skill)]


def _draw_skills(
    writer: CVWriter,
    skills: list[Any],
    *,
    columns: int = 3,
    small: bool = False,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
) -> None:
    cleaned = _clean_skills(skills)
    if not cleaned:
        return

    gap = 14.0 if small else 20.0
    item_width = (writer.width - gap * (columns - 1)) / columns
    rows = [
        cleaned[index : index + columns]
        for index in range(0, len(cleaned), columns)
    ]

    row_heights: list[float] = []
    for row in rows:
        row_height = 16.0
        for skill in row:
            lines = _wrap_text(skill, FONT_REGULAR, 10.5, item_width - 12.0)
            line_height = 12.2 if small else 12.8
            pad = 2.0 if small else 3.0
            row_height = max(row_height, pad + len(lines) * line_height + pad)
        row_heights.append(row_height)

    grid_height = sum(row_heights) + (4.0 if small else 6.0) * (len(rows) - 1)
    _title(
        writer,
        "Skills",
        accent=accent,
        plain_title=plain_title,
        reserve=grid_height,
        small=small,
    )
    page = writer.page
    top = writer.y

    cursor_y = top
    for row, row_height in zip(rows, row_heights):
        for column, skill in enumerate(row):
            x = writer.x + column * (item_width + gap)
            page.draw_rect(
                fitz.Rect(x, cursor_y + 5, x + 3, cursor_y + 8),
                color=None,
                fill=accent,
                width=0,
            )
            lines = _wrap_text(skill, FONT_REGULAR, 10.5, item_width - 12.0)
            _draw_lines(
                page,
                x + 11,
                cursor_y,
                lines,
                FONT_REGULAR,
                10.5,
                INK,
                12.2 if small else 13.5,
            )
        cursor_y += row_height + (2.5 if small else 5.0)

    writer.y = top + grid_height + (10.0 if small else 16.0)


# ---------------------------------------------------------------------------
# Education
# ---------------------------------------------------------------------------


def _normalise_educations(data: dict[str, Any]) -> list[dict[str, str]]:
    raw = data.get("educations")
    items: list[dict[str, str]] = []
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            degree = _text(item.get("degree") or item.get("education"))
            institute = _text(item.get("institute") or item.get("education_institute"))
            country = _text(item.get("country") or item.get("education_country"))
            if degree or institute or country:
                items.append({"degree": degree, "institute": institute, "country": country})
    if not items:
        degree = _text(data.get("education"))
        institute = _text(data.get("education_institute"))
        country = _text(data.get("education_country"))
        if degree or institute or country:
            items.append({"degree": degree, "institute": institute, "country": country})
    return items


def _draw_education(
    writer: CVWriter,
    data: dict[str, Any],
    *,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
) -> None:
    educations = _normalise_educations(data)
    if not educations:
        return

    inner_width = writer.width - 14.0
    blocks: list[tuple[list[str], list[str], list[str], float]] = []
    total_height = 0.0
    for index, edu in enumerate(educations):
        degree = edu.get("degree") or "N/A"
        institute = edu.get("institute") or "N/A"
        country = edu.get("country") or "N/A"
        title_lines = _wrap_text(degree, FONT_DISPLAY, 12.5, inner_width)
        institute_lines = _wrap_text(institute, FONT_BOLD, 10.5, inner_width)
        country_lines = _wrap_text(country, FONT_REGULAR, 10, inner_width)
        height = 14.0
        height += len(title_lines) * 15.0
        height += len(institute_lines) * 13.0
        height += len(country_lines) * 12.0
        if index < len(educations) - 1:
            height += 10.0
        blocks.append((title_lines, institute_lines, country_lines, height))
        total_height += height

    _title(
        writer,
        "Education and training",
        accent=accent,
        plain_title=plain_title,
        reserve=min(total_height, 90.0) + 8,
    )
    page = writer.page
    cursor_y = writer.y
    for title_lines, institute_lines, country_lines, height in blocks:
        # ensure each block starts on a page with room; title already placed for first
        if cursor_y != writer.y:
            pass
        needed = height + 8
        if cursor_y + needed > PAGE_HEIGHT - BOTTOM_MARGIN and cursor_y != TOP_MARGIN:
            writer.y = cursor_y
            if hasattr(writer, "new_page"):
                writer.new_page()
            else:
                writer.page = writer.document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
                writer.y = TOP_MARGIN
            page = writer.page
            cursor_y = writer.y
        top = cursor_y
        page.draw_rect(
            fitz.Rect(writer.x, top + 4, writer.x + 4, top + 18),
            color=None,
            fill=accent,
            width=0,
        )
        cursor_y = _draw_lines(page, writer.x + 14, cursor_y, title_lines, FONT_DISPLAY, 12.5, NAVY, 15.0)
        cursor_y = _draw_lines(page, writer.x + 14, cursor_y, institute_lines, FONT_BOLD, 10.5, accent, 13.0)
        cursor_y = _draw_lines(page, writer.x + 14, cursor_y, country_lines, FONT_REGULAR, 10, MUTED, 12.0)
        cursor_y = top + height

    writer.y = cursor_y + 4.0


# ---------------------------------------------------------------------------
# Experience
# ---------------------------------------------------------------------------


def _draw_experiences(
    writer: CVWriter,
    experiences: list[dict[str, Any]],
    *,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
) -> None:
    if not experiences:
        return

    _title(
        writer,
        "Work experience",
        accent=accent,
        plain_title=plain_title,
    )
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
        height += len(company_lines) * 14.5
        if not date_inline:
            height += len(date_lines) * 12.0
        height += len(role_lines) * 12.5
        for lines in responsibility_lines:
            height += len(lines) * 12.8 + 1.2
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
                14.5,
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
                14.5,
            )
            cursor_y = _draw_lines(
                page,
                writer.x,
                cursor_y,
                date_lines,
                FONT_REGULAR,
                9.5,
                MUTED,
                12.0,
            )

        cursor_y = _draw_lines(
            page,
            writer.x,
            cursor_y,
            role_lines,
            FONT_BOLD,
            10.5,
            accent,
            12.5,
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
                    fill=accent,
                    width=0,
                )
                page.insert_text(
                    (writer.x + 14, cursor_y + 10.3),
                    line,
                    fontname=FONT_REGULAR,
                    fontsize=10.3,
                    color=INK,
                )
                cursor_y += 12.8
            cursor_y += 1.2

        writer.y = top + height


# ---------------------------------------------------------------------------
# Language skills
# ---------------------------------------------------------------------------


def _language_levels(data: dict[str, Any]) -> list[dict[str, str]]:
    raw = _parse_json_value(data.get("languageLevels"), [])
    if not isinstance(raw, list):
        return []

    levels: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        language = _text(item.get("language"))
        if not language:
            continue
        levels.append(
            {
                "language": language,
                "listening": _text(item.get("listening")),
                "reading": _text(item.get("reading")),
                "writing": _text(item.get("writing")),
                "spokenProduction": _text(item.get("spokenProduction")),
                "spokenInteraction": _text(item.get("spokenInteraction")),
            }
        )
    return levels


def _language_lines(data: dict[str, Any]) -> list[tuple[str, str]]:
    return _detail_rows(
        [
            ("Mother tongue", data.get("motherTongue")),
            ("Other languages", data.get("languages")),
        ]
    )


def _language_entries_height(entries: list[dict[str, str]], width: float) -> float:
    height = 0.0
    for entry in entries:
        height += 18.0  # language name
        height += 2 * 13.0  # two rows of level pairs
        height += 8.0
    return height


def _draw_language_entries(
    page: fitz.Page,
    x: float,
    y: float,
    width: float,
    entries: list[dict[str, str]],
    accent: tuple[float, float, float],
) -> float:
    labels = (
        ("Listening", "listening"),
        ("Reading", "reading"),
        ("Writing", "writing"),
        ("Spoken production", "spokenProduction"),
        ("Spoken interaction", "spokenInteraction"),
    )
    column_width = (width - 10.0) / 2
    for entry in entries:
        page.insert_text(
            (x, y + 12),
            entry["language"],
            fontname=FONT_BOLD,
            fontsize=10.5,
            color=NAVY,
        )
        y += 18.0
        for index, (label, key) in enumerate(labels):
            column = index % 2
            row = index // 2
            cell_x = x + column * (column_width + 10.0)
            cell_y = y + row * 13.0
            page.insert_text(
                (cell_x, cell_y + 9),
                f"{label}:",
                fontname=FONT_REGULAR,
                fontsize=8.0,
                color=MUTED,
            )
            page.insert_text(
                (cell_x + 76, cell_y + 9),
                entry[key] or "-",
                fontname=FONT_BOLD,
                fontsize=8.5,
                color=accent,
            )
        y += 2 * 13.0 + 8.0
    return y


def _language_table_height(entries: list[dict[str, str]]) -> float:
    return 22.0 + len(entries) * 19.0


def _draw_language_table(
    page: fitz.Page,
    x: float,
    y: float,
    width: float,
    entries: list[dict[str, str]],
    accent: tuple[float, float, float],
) -> float:
    headers = (
        "Language",
        "Listening",
        "Reading",
        "Writing",
        "Spoken prod.",
        "Spoken inter.",
    )
    keys = ("", "listening", "reading", "writing", "spokenProduction", "spokenInteraction")
    fractions = (0.27, 0.145, 0.145, 0.145, 0.1475, 0.1475)
    widths = [width * fraction for fraction in fractions]
    row_height = 19.0
    header_height = 22.0

    page.draw_rect(
        fitz.Rect(x, y, x + width, y + header_height),
        color=None,
        fill=accent,
        width=0,
    )
    cursor_x = x
    for label, cell_width in zip(headers, widths):
        page.insert_text(
            (cursor_x + 5, y + 14),
            label,
            fontname=FONT_BOLD,
            fontsize=7.2,
            color=WHITE,
        )
        cursor_x += cell_width

    y += header_height
    for row_index, entry in enumerate(entries):
        if row_index % 2 == 1:
            page.draw_rect(
                fitz.Rect(x, y, x + width, y + row_height),
                color=None,
                fill=TINT,
                width=0,
            )
        cursor_x = x
        values = (entry["language"],) + tuple(entry[key] or "-" for key in keys[1:])
        for column, (value, cell_width) in enumerate(zip(values, widths)):
            page.insert_text(
                (cursor_x + 5, y + 13),
                value,
                fontname=FONT_BOLD if column in (0,) else FONT_REGULAR,
                fontsize=8.4,
                color=INK if column else NAVY,
            )
            cursor_x += cell_width
        y += row_height

    page.draw_rect(
        fitz.Rect(x, y - row_height * len(entries), x + width, y),
        color=HAIR,
        width=0.5,
    )
    return y


def _draw_languages(
    writer: CVWriter,
    data: dict[str, Any],
    *,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
    force_table: bool = False,
    include_other: bool = True,
) -> None:
    entries = _language_levels(data)
    rows = _language_lines(data)
    if not include_other:
        rows = [row for row in rows if row[0] != "Other languages"]
    if not rows and not entries:
        return

    use_table = force_table and bool(entries) and writer.width >= 300

    reserve = 0.0
    if rows:
        reserve += len(rows) * 22.0
    if use_table:
        reserve += _language_table_height(entries) + 8.0
    elif entries:
        reserve += _language_entries_height(entries, writer.width)

    _title(
        writer,
        "Language skills",
        accent=accent,
        plain_title=plain_title,
        reserve=reserve,
    )

    page = writer.page
    for label, value in rows:
        page.insert_text(
            (writer.x, writer.y + 8),
            f"{label}:",
            fontname=FONT_BOLD,
            fontsize=8.5,
            color=accent,
        )
        page.insert_text(
            (writer.x + 88, writer.y + 8),
            value,
            fontname=FONT_REGULAR,
            fontsize=10,
            color=INK,
        )
        writer.y += 20.0

    if use_table:
        writer.y += 4.0
        writer.y = _draw_language_table(
            page, writer.x, writer.y, writer.width, entries, accent
        )
        writer.y += 4.0
    elif entries:
        writer.y += 2.0
        writer.y = _draw_language_entries(
            page, writer.x, writer.y, writer.width, entries, accent
        )
        writer.y += 10.0
    else:
        writer.y += 4.0


# ---------------------------------------------------------------------------
# Additional information
# ---------------------------------------------------------------------------


def _detail_column_height(rows: list[tuple[str, str]], width: float) -> float:
    height = 0.0
    for _, value in rows:
        lines = _wrap_text(value, FONT_REGULAR, 10.3, width - 4)
        height += 20.0 + len(lines) * 12.6
    return height


def _draw_detail_column(
    page: fitz.Page,
    x: float,
    y: float,
    width: float,
    rows: list[tuple[str, str]],
    accent: tuple[float, float, float] = ACCENT,
) -> None:
    cursor_y = y
    for label, value in rows:
        page.insert_text(
            (x, cursor_y + 8),
            label,
            fontname=FONT_BOLD,
            fontsize=8.0,
            color=accent,
        )
        lines = _wrap_text(value, FONT_REGULAR, 10.3, width - 4)
        next_y = _draw_lines(
            page, x, cursor_y + 16, lines, FONT_REGULAR, 10.3, INK, 12.6
        )
        row_height = next_y - cursor_y + 4.0
        page.draw_line(
            (x, cursor_y + row_height - 6),
            (x + width, cursor_y + row_height - 6),
            color=HAIR,
            width=0.5,
        )
        cursor_y += row_height


def _draw_two_column_rows(
    writer: CVWriter,
    title: str,
    columns: list[list[tuple[str, str]]],
    *,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
) -> None:
    columns = [rows for rows in columns if rows]
    if not columns:
        return

    column_count = min(2, len(columns))
    gap = 20.0
    column_width = (writer.width - gap * (column_count - 1)) / column_count
    column_height = max(
        _detail_column_height(rows, column_width) for rows in columns
    )

    _title(
        writer,
        title,
        accent=accent,
        plain_title=plain_title,
        reserve=column_height + 8,
    )
    page = writer.page
    top = writer.y

    for index, rows in enumerate(columns):
        _draw_detail_column(
            page,
            writer.x + index * (column_width + gap),
            top,
            column_width,
            rows,
            accent=accent,
        )

    writer.y = top + column_height + 16.0


def _draw_details(
    writer: CVWriter,
    data: dict[str, Any],
    *,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
    title: str = "Additional information",
) -> None:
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

    _draw_two_column_rows(
        writer,
        title,
        [physical_rows, document_rows],
        accent=accent,
        plain_title=plain_title,
    )


# ---------------------------------------------------------------------------
# Compact additional information (sidebar inline rows)
# ---------------------------------------------------------------------------

COMPACT_LABEL_WIDTH = 62.0
COMPACT_LEADING = 12.0
COMPACT_ROW_MIN = 12.5
COMPACT_ROW_PAD = 2.5


def _details_compact_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    return _detail_rows(
        [
            ("Birth place", data.get("birthPlace")),
            ("Height", data.get("height")),
            ("Weight", data.get("weight")),
            ("Blood group", data.get("bloodGroup")),
            ("Medical history", data.get("medicalHistory")),
            ("Issue place", data.get("issueAddress")),
            ("Issue date", _format_date(data.get("issueDate"))),
            ("Expiry date", _format_date(data.get("expiryDate"))),
        ]
    )


def _additional_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    """Physical and passport-issue details, excluding personal duplicates."""
    return _detail_rows(
        [
            ("Height", data.get("height")),
            ("Weight", data.get("weight")),
            ("Blood group", data.get("bloodGroup")),
            ("Medical history", data.get("medicalHistory")),
            ("Issue place", data.get("issueAddress")),
            ("Issue date", _format_date(data.get("issueDate"))),
            ("Expiry date", _format_date(data.get("expiryDate"))),
        ]
    )


def _inline_rows_height(
    rows: list[tuple[str, str]],
    width: float,
    label_width: float,
    *,
    size: float = 9.5,
) -> float:
    height = 0.0
    for _, value in rows:
        lines = _wrap_text(
            value, FONT_REGULAR, size, width - label_width - 2
        )
        height += max(COMPACT_ROW_MIN, len(lines) * COMPACT_LEADING) + COMPACT_ROW_PAD
    return height


def _draw_inline_rows(
    writer: CVWriter,
    title: str,
    rows: list[tuple[str, str]],
    *,
    label_width: float = COMPACT_LABEL_WIDTH,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
    small: bool = True,
    size: float = 9.5,
) -> None:
    if not rows:
        return

    reserve = _inline_rows_height(rows, writer.width, label_width, size=size) + 2.0
    _title(
        writer,
        title,
        accent=accent,
        plain_title=plain_title,
        reserve=reserve,
        small=small,
    )
    page = writer.page
    for label, value in rows:
        page.insert_text(
            (writer.x, writer.y + 8.5),
            label,
            fontname=FONT_BOLD,
            fontsize=7.8,
            color=accent,
        )
        lines = _wrap_text(
            value, FONT_REGULAR, size, writer.width - label_width - 2
        )
        _draw_lines(
            page,
            writer.x + label_width,
            writer.y,
            lines,
            FONT_REGULAR,
            size,
            INK,
            COMPACT_LEADING,
        )
        writer.y += (
            max(COMPACT_ROW_MIN, len(lines) * COMPACT_LEADING) + COMPACT_ROW_PAD
        )
    writer.y += 6.0


def _draw_details_compact(
    writer: CVWriter,
    rows: list[tuple[str, str]],
    *,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
) -> None:
    _draw_inline_rows(
        writer,
        "Additional information",
        rows,
        accent=accent,
        plain_title=plain_title,
    )


def _draw_other_information(
    writer: CVWriter,
    data: dict[str, Any],
    *,
    accent: tuple[float, float, float] = ACCENT,
    plain_title: bool = False,
) -> None:
    rows = _other_rows(data)
    if not rows:
        return

    midpoint = (len(rows) + 1) // 2
    _draw_two_column_rows(
        writer,
        "Other information",
        [rows[:midpoint], rows[midpoint:]],
        accent=accent,
        plain_title=plain_title,
    )


# ---------------------------------------------------------------------------
# Footer
# ---------------------------------------------------------------------------


def _finalize(writer: CVWriter, add_logo: bool, name: str = "") -> None:
    document = writer.document
    footer_y = PAGE_HEIGHT - 34.0

    for index, page in enumerate(document):
        if index > 0 and name:
            if EUROPASS_LOGO_PATH.is_file():
                _draw_europass_logo(
                    page, PAGE_WIDTH - MARGIN_X, 14.0, 54.0, right=True
                )
            page.insert_text(
                (MARGIN_X, 26),
                name,
                fontname=FONT_BOLD,
                fontsize=9,
                color=NAVY,
            )
            page.insert_text(
                (MARGIN_X, 36),
                "Curriculum Vitae (continued)",
                fontname=FONT_REGULAR,
                fontsize=7.5,
                color=MUTED,
            )
            page.draw_line(
                (MARGIN_X, 40),
                (PAGE_WIDTH - MARGIN_X, 40),
                color=HAIR,
                width=0.6,
            )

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


# ---------------------------------------------------------------------------
# Headers
# ---------------------------------------------------------------------------


def _contact_line(data: dict[str, Any]) -> str:
    parts = [
        _text(data.get("phone")),
        _text(data.get("email")),
        _text(data.get("address")),
    ]
    return "   ·   ".join(part for part in parts if part)


def _draw_header_europa(
    writer: CVWriter,
    data: dict[str, Any],
    image_path: str | Path | None,
) -> None:
    page = writer.page
    name = _text(data.get("name"))
    profession = _text(data.get("profession"))

    photo_width = 78.0
    photo_height = 94.0
    has_logo = EUROPASS_LOGO_PATH.is_file()
    logo_width = 74.0
    right_reserve = photo_width + 24 if image_path else (logo_width + 18 if has_logo else 0)
    text_width = CONTENT_WIDTH - right_reserve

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
        (MARGIN_X, TOP_MARGIN + 48),
        name,
        fontname=FONT_DISPLAY,
        fontsize=name_size,
        color=NAVY,
    )
    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 71),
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
            (MARGIN_X, TOP_MARGIN + 90),
            meta,
            fontname=FONT_REGULAR,
            fontsize=9.5,
            color=MUTED,
        )

    contact = _contact_line(data)
    contact_lines = _wrap_text(contact, FONT_REGULAR, 9, text_width) if contact else []
    if contact_lines:
        _draw_lines(
            page,
            MARGIN_X,
            TOP_MARGIN + 100,
            contact_lines,
            FONT_REGULAR,
            9,
            MUTED,
            12.0,
        )
    contact_bottom = TOP_MARGIN + 100 + len(contact_lines) * 12.0

    if has_logo:
        _draw_europass_logo(
            page, PAGE_WIDTH - MARGIN_X, TOP_MARGIN - 2, logo_width, right=True
        )
    if image_path:
        photo_x = PAGE_WIDTH - MARGIN_X - photo_width
        _draw_photo(
            page,
            photo_x,
            TOP_MARGIN + 18,
            photo_width,
            photo_height,
            image_path,
        )
        header_bottom = TOP_MARGIN + 18 + photo_height
    else:
        header_bottom = TOP_MARGIN + 102

    header_bottom = max(header_bottom, contact_bottom)
    page.draw_line(
        (MARGIN_X, header_bottom + 14),
        (PAGE_WIDTH - MARGIN_X, header_bottom + 14),
        color=HAIR,
        width=0.8,
    )
    writer.y = header_bottom + 28.0


def _draw_header_europass(
    writer: CVWriter,
    data: dict[str, Any],
    image_path: str | Path | None,
) -> None:
    page = writer.page
    name = _text(data.get("name"))
    profession = _text(data.get("profession"))

    logo_width = 88.0
    has_logo = EUROPASS_LOGO_PATH.is_file()
    text_width = CONTENT_WIDTH - (logo_width + 24 if has_logo else 0)

    name_size = 30.0
    while (
        name_size > 20
        and fitz.get_text_length(name, fontname=FONT_BOLD, fontsize=name_size)
        > text_width
    ):
        name_size -= 1

    if has_logo:
        _draw_europass_logo(
            page, PAGE_WIDTH - MARGIN_X, TOP_MARGIN - 6, logo_width, right=True
        )

    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 2),
        "CURRICULUM VITAE",
        fontname=FONT_BOLD,
        fontsize=8.5,
        color=EU_BLUE,
    )
    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 40),
        name,
        fontname=FONT_BOLD,
        fontsize=name_size,
        color=NAVY,
    )
    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 60),
        profession,
        fontname=FONT_BOLD,
        fontsize=12.5,
        color=EU_BLUE,
    )

    contact = _contact_line(data)
    contact_lines = _wrap_text(contact, FONT_REGULAR, 9, text_width) if contact else []
    if contact_lines:
        _draw_lines(
            page,
            MARGIN_X,
            TOP_MARGIN + 68,
            contact_lines,
            FONT_REGULAR,
            9,
            MUTED,
            12.0,
        )

    rule_y = TOP_MARGIN + 76 + len(contact_lines) * 12.0
    page.draw_line(
        (MARGIN_X, rule_y),
        (PAGE_WIDTH - MARGIN_X, rule_y),
        color=EU_BLUE,
        width=2,
    )
    writer.y = rule_y + 18.0


def _draw_header_minimal(
    writer: CVWriter,
    data: dict[str, Any],
    image_path: str | Path | None,
) -> None:
    page = writer.page
    name = _text(data.get("name"))
    profession = _text(data.get("profession"))

    photo_width = 70.0
    photo_height = 84.0
    has_logo = EUROPASS_LOGO_PATH.is_file()
    logo_width = 70.0
    right_reserve = max(
        photo_width if image_path else 0.0,
        logo_width if has_logo else 0.0,
    ) + 20
    text_width = CONTENT_WIDTH - right_reserve

    name_size = 30.0
    while (
        name_size > 20
        and fitz.get_text_length(name, fontname=FONT_BOLD, fontsize=name_size)
        > text_width
    ):
        name_size -= 1

    if has_logo:
        _draw_europass_logo(
            page, PAGE_WIDTH - MARGIN_X, TOP_MARGIN - 4, logo_width, right=True
        )

    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 24),
        name,
        fontname=FONT_BOLD,
        fontsize=name_size,
        color=NAVY,
    )
    page.insert_text(
        (MARGIN_X, TOP_MARGIN + 44),
        profession,
        fontname=FONT_BOLD,
        fontsize=12,
        color=ACCENT,
    )

    contact = _contact_line(data)
    contact_lines = _wrap_text(contact, FONT_REGULAR, 9, text_width) if contact else []
    cursor_y = TOP_MARGIN + 52
    if contact_lines:
        cursor_y = _draw_lines(
            page,
            MARGIN_X,
            cursor_y,
            contact_lines,
            FONT_REGULAR,
            9,
            MUTED,
            12.0,
        )

    if image_path:
        photo_x = PAGE_WIDTH - MARGIN_X - photo_width
        _draw_photo(
            page,
            photo_x,
            TOP_MARGIN + 2,
            photo_width,
            photo_height,
            image_path,
        )
        header_bottom = max(cursor_y, TOP_MARGIN + 2 + photo_height)
    else:
        header_bottom = cursor_y

    page.draw_line(
        (MARGIN_X, header_bottom + 12),
        (PAGE_WIDTH - MARGIN_X, header_bottom + 12),
        color=ACCENT,
        width=1.6,
    )
    writer.y = header_bottom + 28.0


# ---------------------------------------------------------------------------
# Layouts
# ---------------------------------------------------------------------------


def _language_compact_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    levels = _language_levels(data)
    rows: list[tuple[str, str]] = []
    mother_tongue = _text(data.get("motherTongue"))
    if mother_tongue:
        rows.append(("Mother tongue", mother_tongue))
    for entry in levels:
        tokens = " ".join(
            f"{prefix}-{entry[key] or '-'}"
            for prefix, key in (
                ("L", "listening"),
                ("R", "reading"),
                ("W", "writing"),
                ("S", "spokenProduction"),
                ("I", "spokenInteraction"),
            )
        )
        rows.append((entry["language"], tokens))
    if rows:
        return rows
    return _language_lines(data)


def _europa_sidebar_height(data: dict[str, Any]) -> float:
    height = _section_height(True) + _inline_rows_height(
        _identity_rows_europa(data), SIDEBAR_WIDTH, COMPACT_LABEL_WIDTH
    )
    height += _section_height(True) + _inline_rows_height(
        _language_compact_rows(data), SIDEBAR_WIDTH, COMPACT_LABEL_WIDTH, size=8.0
    )
    height += _section_height(True) + _inline_rows_height(
        _details_compact_rows(data), SIDEBAR_WIDTH, COMPACT_LABEL_WIDTH
    )
    return height


def _render_europa(
    document: fitz.Document,
    data: dict[str, Any],
    image_path: str | Path | None,
    experiences: list[dict[str, Any]],
    skills: list[Any],
    add_logo: bool,
) -> None:
    header_writer = CVWriter(document)
    _draw_header_europa(header_writer, data, image_path)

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
    sidebar_fits = _europa_sidebar_height(data) <= available_sidebar

    header_writer.page.draw_line(
        (MARGIN_X + SIDEBAR_WIDTH + BODY_GAP / 2, body_top - 2),
        (MARGIN_X + SIDEBAR_WIDTH + BODY_GAP / 2, PAGE_HEIGHT - 58),
        color=HAIR,
        width=0.6,
    )

    _draw_inline_rows(
        sidebar_writer,
        "Personal details",
        _identity_rows_europa(data),
    )
    _draw_inline_rows(
        sidebar_writer,
        "Language skills",
        _language_compact_rows(data),
        size=8.0,
    )
    _draw_details_compact(sidebar_writer, _details_compact_rows(data))

    _draw_profile(main_writer, data)
    _draw_education(main_writer, data)
    _draw_experiences(main_writer, experiences)
    _draw_skills(main_writer, skills, columns=3)
    if not sidebar_fits:
        _draw_details(main_writer, data)

    _finalize(main_writer, add_logo, _text(data.get("name")))


EUROPASS_SIDEBAR_WIDTH = 148.0
EUROPASS_GAP = 24.0
EUROPASS_MAIN_X = MARGIN_X + EUROPASS_SIDEBAR_WIDTH + EUROPASS_GAP
EUROPASS_MAIN_WIDTH = PAGE_WIDTH - MARGIN_X - EUROPASS_MAIN_X


def _render_europass(
    document: fitz.Document,
    data: dict[str, Any],
    image_path: str | Path | None,
    experiences: list[dict[str, Any]],
    skills: list[Any],
    add_logo: bool,
) -> None:
    header_writer = CVWriter(document)
    _draw_header_europass(header_writer, data, image_path)

    body_top = header_writer.y
    page = header_writer.page
    sidebar_bottom = PAGE_HEIGHT - 50.0
    page.draw_rect(
        fitz.Rect(
            MARGIN_X - 16,
            body_top - 10,
            MARGIN_X + EUROPASS_SIDEBAR_WIDTH + 10,
            sidebar_bottom,
        ),
        color=None,
        fill=EU_SOFT,
        width=0,
    )
    page.draw_line(
        (MARGIN_X + EUROPASS_SIDEBAR_WIDTH + EUROPASS_GAP / 2, body_top - 6),
        (
            MARGIN_X + EUROPASS_SIDEBAR_WIDTH + EUROPASS_GAP / 2,
            sidebar_bottom,
        ),
        color=HAIR,
        width=0.6,
    )

    sidebar_writer = CVWriter(
        document,
        page=page,
        x=MARGIN_X,
        width=EUROPASS_SIDEBAR_WIDTH,
        y=body_top,
    )
    main_writer = CVWriter(
        document,
        page=page,
        x=EUROPASS_MAIN_X,
        width=EUROPASS_MAIN_WIDTH,
        y=body_top,
        expand=True,
    )

    if image_path:
        _draw_photo(page, MARGIN_X, body_top, 112, 134, image_path)
        sidebar_writer.y = body_top + 150.0

    _draw_inline_rows(
        sidebar_writer,
        "Personal details",
        _identity_rows_europass(data),
        label_width=58.0,
        accent=EU_BLUE,
        plain_title=True,
    )
    europass_contact = [
        row for row in _contact_rows(data) if row[0] != "Email"
    ]
    _draw_inline_rows(
        sidebar_writer,
        "Contact",
        europass_contact,
        label_width=58.0,
        accent=EU_BLUE,
        plain_title=True,
    )

    additional_rows = _additional_rows(data)
    sidebar_content_height = (
        _section_height(True) * 3
        + _inline_rows_height(
            _identity_rows_europass(data), EUROPASS_SIDEBAR_WIDTH, 58.0
        )
        + _inline_rows_height(
            europass_contact, EUROPASS_SIDEBAR_WIDTH, 58.0
        )
        + _inline_rows_height(
            additional_rows, EUROPASS_SIDEBAR_WIDTH, 58.0
        )
        + 18.0
    )
    sidebar_top = body_top + (150.0 if image_path else 0.0)
    sidebar_fits = (
        sidebar_top + sidebar_content_height <= PAGE_HEIGHT - BOTTOM_MARGIN
    )
    if sidebar_fits:
        _draw_inline_rows(
            sidebar_writer,
            "Additional information",
            additional_rows,
            label_width=58.0,
            accent=EU_BLUE,
            plain_title=True,
        )

    _draw_profile(
        main_writer,
        data,
        accent=EU_BLUE,
        plain_title=True,
    )
    _draw_experiences(
        main_writer,
        experiences,
        accent=EU_BLUE,
        plain_title=True,
    )
    _draw_education(
        main_writer,
        data,
        accent=EU_BLUE,
        plain_title=True,
    )
    _draw_languages(
        main_writer,
        data,
        accent=EU_BLUE,
        plain_title=True,
        force_table=True,
        include_other=False,
    )
    _draw_skills(
        main_writer,
        skills,
        columns=2,
        small=True,
        accent=EU_BLUE,
        plain_title=True,
    )
    if not sidebar_fits:
        _draw_other_information(
            main_writer,
            data,
            accent=EU_BLUE,
            plain_title=True,
        )

    _finalize(main_writer, add_logo, _text(data.get("name")))


def _render_minimal(
    document: fitz.Document,
    data: dict[str, Any],
    image_path: str | Path | None,
    experiences: list[dict[str, Any]],
    skills: list[Any],
    add_logo: bool,
) -> None:
    writer = CVWriter(document)
    _draw_header_minimal(writer, data, image_path)

    _draw_profile(writer, data, accent=ACCENT, plain_title=True)
    _draw_experiences(writer, experiences, accent=ACCENT, plain_title=True)
    _draw_education(writer, data, accent=ACCENT, plain_title=True)
    _draw_skills(writer, skills, columns=2, accent=ACCENT, plain_title=True)
    _draw_languages(
        writer,
        data,
        accent=ACCENT,
        plain_title=True,
        force_table=True,
    )
    _draw_two_column_rows(
        writer,
        "Personal details",
        [_identity_rows(data)],
        accent=ACCENT,
        plain_title=True,
    )
    _draw_details(
        writer,
        data,
        accent=ACCENT,
        plain_title=True,
    )

    _finalize(writer, add_logo, _text(data.get("name")))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _normalize_responsibilities(value: Any) -> list[str]:
    if isinstance(value, str):
        parts = re.split(r"(?<=[.!?])\s+", value.strip())
        return [part.strip() for part in parts if part.strip()]
    if isinstance(value, list):
        return [_text(part) for part in value if _text(part)]
    return []


def generate_cv(data: dict[str, Any], output: str | Path) -> dict[str, str]:
    """Draw a CV locally and write a PDF."""
    missing = [field for field in REQUIRED_FIELDS if not data.get(field)]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")

    educations = _normalise_educations(data)
    if not educations or not educations[0].get("degree"):
        raise ValueError("Missing required field: education")

    experiences = _parse_json_value(data.get("experiences"), [])
    if not isinstance(experiences, list):
        raise ValueError("experiences must be a list")
    for experience in experiences:
        if not isinstance(experience, dict):
            raise ValueError("each experience must be an object")
        experience["responsibilities"] = _normalize_responsibilities(
            experience.get("responsibilities")
        )
    experiences = [experience for experience in experiences if any(
        _text(experience.get(key))
        for key in ("company", "role", "from", "to", "responsibilities")
    )]

    skills = _parse_json_value(data.get("skills"), [])
    if not isinstance(skills, list):
        raise ValueError("skills must be a list")

    template = _text(data.get("template")).lower()
    if template not in TEMPLATES:
        template = "europa"

    add_logo = _parse_bool(data.get("addLogo"))
    image_path: str | Path | None = None
    if data.get("image"):
        image_path = Path(_text(data.get("image")))
        if not image_path.is_file():
            raise FileNotFoundError(f"Image not found: {image_path}")

    document = fitz.open()
    try:
        if template == "europass":
            _render_europass(
                document, data, image_path, experiences, skills, add_logo
            )
        elif template == "minimal":
            _render_minimal(
                document, data, image_path, experiences, skills, add_logo
            )
        else:
            _render_europa(
                document, data, image_path, experiences, skills, add_logo
            )

        document.set_metadata(
            {
                "title": f"CV - {_text(data.get('profession'))}",
                "author": _text(data.get("name")),
                "producer": "Leading Desktop",
            }
        )

        output_path = Path(output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _save_pdf(document, output_path)
    finally:
        document.close()

    return {"output": str(Path(output))}
