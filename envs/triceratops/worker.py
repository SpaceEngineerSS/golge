"""Worker run inside the isolated TRICERATOPS environment.

Usage: ``python -I worker.py REQUEST_JSON RESPONSE_JSON``. The request and
response formats are defined by ``golge.vetting.triceratops_bridge``; the
schema version here must match it.
"""

import json
import platform
import sys
import traceback
from importlib.metadata import version
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


def _ping() -> dict[str, Any]:
    # Importing the main module proves that the compiled dependencies load.
    import triceratops.triceratops  # noqa: F401, PLC0415

    return {
        "triceratops_version": version("triceratops"),
        "numpy_version": version("numpy"),
        "python_version": platform.python_version(),
    }


def handle(request: dict[str, Any]) -> dict[str, Any]:
    """Return the response for one request."""
    base = {
        "schema_version": SCHEMA_VERSION,
        "request_id": request.get("request_id"),
        "kind": request.get("kind"),
        "tables": {},
    }
    if request.get("schema_version") != SCHEMA_VERSION:
        return {
            **base,
            "status": "error",
            "error": f"unsupported schema_version {request.get('schema_version')!r}",
        }
    if request.get("kind") != "ping":
        return {**base, "status": "error", "error": f"unknown kind {request.get('kind')!r}"}
    return {**base, "status": "ok", **_ping()}


def main(argv: list[str]) -> int:
    """Read the request file, write the response file, return the exit code."""
    request_path, response_path = Path(argv[1]), Path(argv[2])
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        response = handle(request)
    except Exception:  # noqa: BLE001
        response = {
            "schema_version": SCHEMA_VERSION,
            "status": "error",
            "error": traceback.format_exc(),
        }
    response_path.write_text(json.dumps(response, indent=2), encoding="utf-8")
    return 0 if response["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
