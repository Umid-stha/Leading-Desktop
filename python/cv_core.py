"""Local equivalent of Django's ``cv_gen.views.generate_pdf``."""

from __future__ import annotations

import base64
import json
import mimetypes
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML

ROOT = Path(__file__).resolve().parent
TEMPLATES_DIR = ROOT / "templates"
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


def _data_uri(path: str | Path | None) -> str | None:
    if not path:
        return None
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Image not found: {file_path}")
    mime_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    encoded = base64.b64encode(file_path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def generate_cv(data: dict[str, Any], output: str | Path) -> dict[str, str]:
    """Render the existing CV template locally and write a PDF."""
    missing = [field for field in REQUIRED_FIELDS if not data.get(field)]
    if missing:
        raise ValueError(f"Missing required fields: {', '.join(missing)}")

    experiences = _parse_json_value(data.get("experiences"), [])
    if not isinstance(experiences, list):
        raise ValueError("experiences must be a list")

    for experience in experiences:
        responsibilities = experience.get("responsibilities", "")
        if isinstance(responsibilities, str):
            experience["responsibilities"] = responsibilities.split(". ")
        elif not isinstance(responsibilities, list):
            experience["responsibilities"] = []

    skills = _parse_json_value(data.get("skills"), [])
    if not isinstance(skills, list):
        raise ValueError("skills must be a list")

    add_logo = _parse_bool(data.get("addLogo"))
    image_url = _data_uri(data.get("image"))

    context = {
        "name": data.get("name"),
        "profession": data.get("profession"),
        "dob": data.get("dob"),
        "fatherName": data.get("fatherName"),
        "motherName": data.get("motherName"),
        "birthPlace": data.get("birthPlace", ""),
        "nationality": data.get("nationality"),
        "gender": data.get("gender"),
        "maritalStatus": data.get("maritalStatus", ""),
        "religion": data.get("religion", ""),
        "languages": data.get("languages"),
        "education": data.get("education", ""),
        "education_institute": data.get("education_institute", "N/A"),
        "education_country": data.get("education_country", "N/A"),
        "experiences": experiences,
        "skills": skills,
        "height": data.get("height", ""),
        "weight": data.get("weight", ""),
        "bloodGroup": data.get("bloodGroup", ""),
        "medicalHistory": data.get("medicalHistory", ""),
        "passportNumber": data.get("passportNumber", ""),
        "issueAddress": data.get("issueAddress", ""),
        "issueDate": data.get("issueDate", ""),
        "expiryDate": data.get("expiryDate", ""),
        "addLogo": add_logo,
        "image_url": image_url,
        "logo_uri": _data_uri(LOGO_PATH) if add_logo else None,
    }

    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(["html", "xml"]),
    )
    html_string = env.get_template("cv_template.html").render(**context)

    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=html_string, base_url=str(ROOT)).write_pdf(output_path)

    return {"output": str(output_path)}
