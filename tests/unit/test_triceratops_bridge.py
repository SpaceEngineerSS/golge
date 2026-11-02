import sys
from pathlib import Path

import pytest

from golge.config import load_toml
from golge.paths import find_repo_roots
from golge.vetting.triceratops_bridge import BridgeError, call, ping, worker_command

_REPO = find_repo_roots([Path(__file__).parent])[0]
_ENV_DIR = _REPO / "envs" / "triceratops"

_FAKE_WORKER = """
import json, sys, time
request = json.loads(open(sys.argv[1], encoding="utf-8").read())
mode = {mode!r}
if mode == "sleep":
    time.sleep(30)
response = {{
    "schema_version": 2 if mode == "bad_schema" else request["schema_version"],
    "request_id": "other" if mode == "bad_id" else request["request_id"],
    "kind": request["kind"],
    "status": "error" if mode == "error" else "ok",
    "error": "boom" if mode == "error" else None,
    "tables": {{}},
    "triceratops_version": "0.0-fake",
    "numpy_version": "0.0-fake",
    "python_version": "0.0-fake",
}}
if mode != "no_response":
    open(sys.argv[2], "w", encoding="utf-8").write(json.dumps(response))
sys.exit(1 if mode in ("error", "exit_only") else 0)
"""


def _fake(tmp_path: Path, mode: str) -> list[str]:
    script = tmp_path / f"fake_{mode}.py"
    script.write_text(_FAKE_WORKER.format(mode=mode), encoding="utf-8")
    return [sys.executable, "-I", str(script)]


def test_ping_round_trip_with_fake_worker(tmp_path: Path) -> None:
    work = tmp_path / "work"
    result = ping(command=_fake(tmp_path, "ok"), work_dir=work, timeout_s=60)
    assert result.triceratops_version == "0.0-fake"
    assert list(work.iterdir()) == []


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("bad_schema", "schema_version"),
        ("bad_id", "request_id"),
        ("error", "boom"),
        ("no_response", "no readable response"),
        ("exit_only", "exited with an error"),
    ],
)
def test_failures_raise_and_keep_files(tmp_path: Path, mode: str, message: str) -> None:
    work = tmp_path / "work"
    with pytest.raises(BridgeError, match=message):
        call("ping", command=_fake(tmp_path, mode), work_dir=work, timeout_s=60)
    kept = list(work.iterdir())
    assert len(kept) == 1
    assert (kept[0] / "request.json").is_file()


def test_timeout_raises(tmp_path: Path) -> None:
    with pytest.raises(BridgeError, match="timed out"):
        call("ping", command=_fake(tmp_path, "sleep"), work_dir=tmp_path / "work", timeout_s=1)


def test_missing_uv_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("shutil.which", lambda _name: None)
    with pytest.raises(BridgeError, match="uv was not found"):
        worker_command(tmp_path)


@pytest.mark.integration
def test_ping_real_isolated_environment(tmp_path: Path) -> None:
    timeout_s = load_toml(_REPO / "configs" / "runtime.toml")["triceratops_bridge"][
        "ping_timeout_s"
    ]
    result = ping(command=worker_command(_ENV_DIR), work_dir=tmp_path, timeout_s=timeout_s)
    assert result.triceratops_version == "1.1.0"
    assert result.numpy_version.startswith("1.")
    assert result.python_version.startswith("3.12")
