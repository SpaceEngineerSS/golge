"""No data, cache, kit, archive or secret is tracked, and the commit check refuses them."""

import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIMIT = 2_000_000


def _check() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_repository_files", ROOT / "scripts" / "check_repository_files.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tracked() -> list[str]:
    try:
        return subprocess.run(
            ["git", "ls-files"],  # noqa: S607
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout (an unpacked code archive)")


def test_no_tracked_file_is_refused() -> None:
    assert _check().refused(_tracked(), LIMIT) == []


@pytest.mark.parametrize(
    "path",
    [
        "tike-kit/golge-code.tar.gz",
        "golge-data.tar.gz",
        "data/campaigns/campaign-2/lightcurves/tic1_points.parquet",
        "cache/mast/qlp/hlsp_qlp_tess_ffi_s0013-0000000000000001_tess_v01_llc.fits",
        "scripts/results.parquet",
        "notes/archive.zip",
        ".env",
        "deploy/server.pem",
        "tests/fixtures/unlisted_light_curve.fits",
    ],
)
def test_data_kits_archives_and_secrets_are_refused(path: str) -> None:
    lines = _check().refused([path], LIMIT)
    assert len(lines) == 1
    assert lines[0].startswith(path)


def test_recorded_fixtures_and_code_pass() -> None:
    fixture = "tests/fixtures/hlsp_qlp_tess_ffi_s0013-0000000261136679_tess_v01_llc.fits"
    assert _check().refused([fixture, "src/golge/cli.py", "uv.lock"], LIMIT) == []


def test_a_file_over_the_limit_is_refused() -> None:
    lines = _check().refused(["uv.lock"], 1000)
    assert lines == [f"uv.lock: {(ROOT / 'uv.lock').stat().st_size} bytes, more than 1000"]
