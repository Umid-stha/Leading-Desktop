"""Python sidecar entry point for the Leading Desktop app.

Usage:
    signer "{\"command\": \"cv\"|\"mol\", \"payload\": {...}}"
    signer --serve

The one-shot form prints a single JSON object on stdout and exits. The
``--serve`` form keeps the process (and the signature model) warm and exchanges
newline-delimited JSON messages over stdin/stdout:

    request:  {"id": 1, "command": "cv"|"mol"|"warmup", "payload": {...}}
    response: @@SIGNER@@{"id": 1, "ok": true, "data": {...}}

All diagnostic output is sent to stderr so the protocol channel stays clean.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import traceback
from typing import Any

RESPONSE_PREFIX = "@@SIGNER@@"

# transformers >= 5.25 enables optional hub "kernels" when loading any model.
# The bundled sidecar does not ship the `kernels` package, so disable that path
# before transformers is imported. Must be set before the lazy imports below.
os.environ["USE_HUB_KERNELS"] = "NO"

REQUIRED_KEYS = {
    "cv": ("output",),
    "mol": ("input_pdf", "passport", "thumb", "output"),
}

_WARMUP_THREAD: threading.Thread | None = None


def _warm_detector() -> None:
    """Load the signature model without blocking the request loop."""
    try:
        from signature_detector import warm_detector

        warm_detector()
        print("Signature detector is warm.", file=sys.stderr)
    except Exception:
        traceback.print_exc(file=sys.stderr)


def _start_warmup() -> None:
    global _WARMUP_THREAD

    if _WARMUP_THREAD is not None and _WARMUP_THREAD.is_alive():
        return

    _WARMUP_THREAD = threading.Thread(
        target=_warm_detector,
        name="signer-warmup",
        daemon=True,
    )
    _WARMUP_THREAD.start()


def _handle(request: dict[str, Any]) -> dict[str, Any]:
    command = request.get("command")
    payload = request.get("payload") or {}

    if command == "warmup":
        _start_warmup()
        return {"warming": True}

    if command in REQUIRED_KEYS:
        missing = [key for key in REQUIRED_KEYS[command] if not payload.get(key)]
        if missing:
            raise ValueError(f"Missing required payload key(s): {', '.join(missing)}")

    if command == "cv":
        # Imported lazily so CV-only sessions do not pay for OpenCV/Torch.
        from cv_core import generate_cv

        return generate_cv(payload, payload["output"])

    if command == "mol":
        from mol_core import sign_pdf

        return sign_pdf(
            input_pdf=payload["input_pdf"],
            passport=payload["passport"],
            thumb=payload["thumb"],
            passport_type=payload.get("passport_type", "N"),
            output=payload["output"],
            name_text=payload.get("name_text", "Signature"),
        )

    raise ValueError(f"Unknown command: {command}")


def _serve() -> int:
    """Process newline-delimited requests until stdin closes."""
    response_stream = sys.stdout
    # Library prints (including from the warmup thread) must not corrupt the
    # protocol; send them to stderr instead.
    sys.stdout = sys.stderr

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue

        request_id: Any = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError("Request must be a JSON object")
            request_id = request.get("id")
            data = _handle(request)
            response: dict[str, Any] = {
                "id": request_id,
                "ok": True,
                "data": data,
            }
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            response = {
                "id": request_id,
                "ok": False,
                "error": str(exc),
                "type": type(exc).__name__,
            }

        print(
            RESPONSE_PREFIX + json.dumps(response, ensure_ascii=False),
            file=response_stream,
            flush=True,
        )

    return 0


def main() -> int:
    if len(sys.argv) == 2 and sys.argv[1] == "--serve":
        return _serve()

    try:
        if len(sys.argv) != 2:
            raise ValueError("Expected one JSON request argument or --serve")

        request = json.loads(sys.argv[1])
        if not isinstance(request, dict):
            raise ValueError("Request must be a JSON object")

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
