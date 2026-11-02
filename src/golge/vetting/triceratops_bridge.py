"""Subprocess bridge to the isolated TRICERATOPS environment.

TRICERATOPS needs numpy < 2 on Python 3.12, so it runs in its own uv
environment under ``envs/triceratops`` (ADR 0001). Requests and responses
are JSON files with a ``schema_version``; tabular payloads travel as Parquet
files named in the ``tables`` mapping.
"""

import json
import logging
import shutil
import subprocess
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_LOG = logging.getLogger(__name__)

SCHEMA_VERSION = 1
_STDERR_TAIL_CHARS = 2000


class BridgeError(RuntimeError):
    """A bridge call failed."""


@dataclass(frozen=True, slots=True)
class PingResponse:
    """Versions reported by the isolated environment."""

    triceratops_version: str
    numpy_version: str
    python_version: str


def worker_command(env_dir: Path, uv_executable: str | None = None) -> list[str]:
    """Return the command prefix that runs the worker in the isolated environment.

    Parameters
    ----------
    env_dir
        The ``envs/triceratops`` directory.
    uv_executable
        Path to ``uv``; looked up on ``PATH`` when omitted.

    Returns
    -------
    list of str
        Command to which the request and response paths are appended.

    Raises
    ------
    BridgeError
        If ``uv`` cannot be found.
    """
    uv = uv_executable or shutil.which("uv")
    if uv is None:
        msg = "uv was not found on PATH; it is needed to run envs/triceratops"
        raise BridgeError(msg)
    return [
        uv,
        "run",
        "--project",
        str(env_dir),
        "--frozen",
        "--quiet",
        "python",
        "-I",
        str(env_dir / "worker.py"),
    ]


def call(
    kind: str,
    *,
    command: Sequence[str],
    work_dir: Path,
    timeout_s: float,
) -> dict[str, Any]:
    """Send one request to the worker and return its validated response.

    Parameters
    ----------
    kind
        Request kind understood by the worker.
    command
        Command prefix from :func:`worker_command`.
    work_dir
        Parent directory for the request's temporary files. A subdirectory is
        created per call, removed on success and kept on failure.
    timeout_s
        Wall-clock limit for the subprocess.

    Returns
    -------
    dict
        The response with ``status == "ok"``.

    Raises
    ------
    BridgeError
        On a timeout, a non-zero exit, a missing or malformed response, or a
        schema mismatch. The message names the command and the kept directory.
    """
    request_id = uuid.uuid4().hex
    call_dir = work_dir / f"triceratops-{request_id}"
    call_dir.mkdir(parents=True)
    request_path = call_dir / "request.json"
    response_path = call_dir / "response.json"
    request = {"schema_version": SCHEMA_VERSION, "request_id": request_id, "kind": kind}
    request_path.write_text(json.dumps(request), encoding="utf-8")
    full_command = [*command, str(request_path), str(response_path)]
    _LOG.info("Bridge call %s (%s) in %s", kind, request_id, call_dir)

    try:
        completed = subprocess.run(  # noqa: S603
            full_command,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"bridge call timed out after {timeout_s} s: {full_command}; files kept in {call_dir}"
        raise BridgeError(msg) from exc

    response = _read_response(response_path)
    error = (
        "no readable response file"
        if response is None
        else _response_error(response, request_id, completed.returncode)
    )
    if response is None or error is not None:
        stderr_tail = completed.stderr[-_STDERR_TAIL_CHARS:]
        msg = (
            f"bridge call failed: {error}; command {full_command}; exit code "
            f"{completed.returncode}; files kept in {call_dir}; stderr tail:\n{stderr_tail}"
        )
        raise BridgeError(msg)
    shutil.rmtree(call_dir)
    return response


def _read_response(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _response_error(response: dict[str, Any], request_id: str, exit_code: int) -> str | None:
    if response.get("schema_version") != SCHEMA_VERSION:
        return f"schema_version {response.get('schema_version')!r}, expected {SCHEMA_VERSION}"
    if response.get("status") != "ok":
        return f"worker reported: {response.get('error')}"
    if response.get("request_id") != request_id:
        return f"request_id mismatch: {response.get('request_id')!r}"
    if exit_code != 0:
        return "worker exited with an error"
    return None


def ping(*, command: Sequence[str], work_dir: Path, timeout_s: float) -> PingResponse:
    """Check that the isolated environment imports TRICERATOPS.

    Parameters
    ----------
    command
        Command prefix from :func:`worker_command`.
    work_dir
        Parent directory for temporary request files.
    timeout_s
        Wall-clock limit for the subprocess.

    Returns
    -------
    PingResponse
        Versions reported by the isolated environment.

    Raises
    ------
    BridgeError
        If the call fails or the response lacks a version field.
    """
    response = call("ping", command=command, work_dir=work_dir, timeout_s=timeout_s)
    try:
        return PingResponse(
            triceratops_version=str(response["triceratops_version"]),
            numpy_version=str(response["numpy_version"]),
            python_version=str(response["python_version"]),
        )
    except KeyError as exc:
        msg = f"ping response lacks field {exc}"
        raise BridgeError(msg) from exc
