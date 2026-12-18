"""Refuse files that must never be committed: data, caches, kits, archives and secrets.

Usage: python scripts/check_repository_files.py [<path>...]
       python scripts/check_repository_files.py --all     (every tracked file)

Run by the commit hook on the files of each commit (``.pre-commit-config.yaml``)
and by the unit tests on every tracked file. A file is refused when

- ``.gitignore`` would ignore it (it was added with ``git add -f``): data
  products, caches, kits and environments are ignored there;
- its name ends in a data or archive suffix (``REFUSED_SUFFIXES``), unless it
  is a recorded test fixture listed in ``tests/fixtures/MANIFEST.toml``;
- it is larger than ``configs/runtime.toml [repository] max_file_bytes``.

CONVENTIONS.md: "Never commit data products, FITS files or caches." Exit 1
with one line per refused file, 0 otherwise.
"""

import subprocess
import sys
import tomllib
from pathlib import Path

from golge.config import load_config

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = "tests/fixtures/"
REFUSED_SUFFIXES = (
    ".fits",
    ".fits.gz",
    ".fz",
    ".h5",
    ".hdf5",
    ".npy",
    ".npz",
    ".parquet",
    ".duckdb",
    ".feather",
    ".pkl",
    ".pickle",
    ".tar",
    ".tar.gz",
    ".tgz",
    ".zip",
    ".7z",
    ".env",
    ".pem",
    ".key",
)


def _fixtures() -> set[str]:
    manifest = tomllib.loads((ROOT / FIXTURES / "MANIFEST.toml").read_text(encoding="utf-8"))
    return {FIXTURES + str(entry["file"]) for entry in manifest.values() if "file" in entry}


def ignored(paths: list[str]) -> set[str]:
    """Return the paths that ``.gitignore`` would ignore, tracked or not."""
    if not paths:
        return set()
    answer = subprocess.run(
        ["git", "check-ignore", "--no-index", "--stdin"],  # noqa: S607 - git from PATH, as the hook
        input="\n".join(paths),
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    # 0: some ignored, 1: none; anything else is an error of git itself.
    if answer.returncode not in (0, 1):
        msg = f"git check-ignore failed: {answer.stderr.strip()}"
        raise RuntimeError(msg)
    return {line.strip() for line in answer.stdout.splitlines() if line.strip()}


def refused(paths: list[str], max_bytes: int) -> list[str]:
    """Return one line per path that must not be committed, with the reason."""
    fixtures = _fixtures()
    out = []
    hidden = ignored(paths)
    for path in paths:
        name = path.replace("\\", "/")
        if name in hidden:
            out.append(f"{name}: ignored by .gitignore (data, cache, kit or environment)")
        elif name.lower().endswith(REFUSED_SUFFIXES) and name not in fixtures:
            out.append(f"{name}: a data, archive or key file")
        elif (ROOT / name).is_file() and (ROOT / name).stat().st_size > max_bytes:
            size = (ROOT / name).stat().st_size
            out.append(f"{name}: {size} bytes, more than {max_bytes}")
    return out


def main() -> None:
    """Check the given paths, or every tracked file with ``--all``."""
    if sys.argv[1:] == ["--all"]:
        paths = subprocess.run(
            ["git", "ls-files"],  # noqa: S607 - git from PATH, as the hook
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=True,
        ).stdout.splitlines()
    else:
        paths = sys.argv[1:]
    lines = refused(paths, int(load_config("runtime")["repository"]["max_file_bytes"]))
    for line in lines:
        print(line, file=sys.stderr)
    sys.exit(1 if lines else 0)


if __name__ == "__main__":
    main()
