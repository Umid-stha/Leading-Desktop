"""Python sidecar entry point for the Leading Desktop app.

Usage:
    signer "{\"command\": \"cv\"|\"mol\", \"payload\": {...}}"

The response is a single JSON object on stdout. All diagnostic output is sent
to stderr so the frontend can parse stdout reliably.
"""

from __future__ import annotations

import contextlib
import json
import sys
import traceback
from typing import Any

from cv_core import generate_cv
from mol_core import sign_pdf

REQUIRED_KEYS = {
    "cv": ("output",),
    "mol": ("input_pdf", "passport", "thumb", "output"),
}


def _handle(request: dict[str, Any]) -> dict[str, Any]:
    command = request.get("command")
    payload = request.get("payload") or {}

    if command in REQUIRED_KEYS:
        missing = [key for key in REQUIRED_KEYS[command] if not payload.get(key)]
        if missing:
            raise ValueError(f"Missing required payload key(s): {', '.join(missing)}")

    if command == "cv":
        return generate_cv(payload, payload["output"])
    if command == "mol":
        return sign_pdf(
            input_pdf=payload["input_pdf"],
            passport=payload["passport"],
            thumb=payload["thumb"],
            passport_type=payload.get("passport_type", "N"),
            output=payload["output"],
            name_text=payload.get("name_text", "Signature"),
        )
    raise ValueError(f"Unknown command: {command}")


def main() -> int:
    try:
        if len(sys.argv) != 2:
            raise ValueError("Expected one JSON request argument")

        request = json.loads(sys.argv[1])
        with contextlib.redirect_stdout(sys.stderr):
            data = _handle(request)

        print(json.dumps({"ok": True, "data": data}, ensure_ascii=False))
        return 0
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        print(
            json.dumps(
                {"ok": False, "error": str(exc), "type": type(exc).__name__},
                ensure_ascii=False,
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
