"""Validation gate (ADR 0001; Phase 3 plan P3.3): statistics, record, attempts, enforcement.

Statistics on matched gate objects, every threshold from
``configs/validation.toml [gate]``:

1. detection: the recovered fraction of expected-detectable objects, with its
   Clopper-Pearson interval, against ``min_detection_fraction``;
2. coverage: for each parameter, z = (ours - literature) / sqrt(sigma_ours^2
   + sigma_lit^2); the fractions with |z| < 1 and |z| < 2 must be consistent
   with 0.683 and 0.954 in a two-sided binomial test at the per-test level;
3. bias: |mean z| below the per-test limit in standard errors (1 / sqrt(n));
   the per-test level and limit come from ``family_alpha`` (``test_levels``):
   the coverage and bias tests of all parameters form one family, which a
   perfectly calibrated fitter passes with probability 1 - family_alpha;
4. duo containment: the fraction of duo test cases whose literature period is
   in our surviving alias set, against ``min_duo_containment``; with fewer
   than ``duo_min_cases`` cases it is a limitation and leaves the verdict.

The gate record holds the search configuration hash, the git tree hashes of
``src/`` and ``configs/``, the fold hash and the results. Export refuses
unless a passing record matches the current code, configuration and fold.
An attempt is logged before its results are read; a changed parameter moves
to the next fold.

The tree hashes are git's, so a record made in a checkout also matches an
install unpacked from ``git archive`` of the same commit (the TIKE kit),
which has no ``.git`` of its own.
"""

import json
import subprocess
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import binomtest, norm

from golge.validation.injection import clopper_pearson

ARCHIVE_COMMIT = "ARCHIVE_COMMIT"  # names an archive install's commit (scripts/make_kit.sh)


class GateError(RuntimeError):
    """Export refused: no passing gate record matches the current state."""


def z_scores(ours: pd.Series, ours_err: pd.Series, lit: pd.Series, lit_err: pd.Series) -> pd.Series:
    """Return z = (ours - lit) / sqrt(ours_err^2 + lit_err^2); NaN where undefined."""
    scale = (ours_err.astype(float) ** 2 + lit_err.astype(float) ** 2).pow(0.5)
    z: pd.Series = (ours.astype(float) - lit.astype(float)) / scale.where(scale > 0)
    return z


def detection(recovered: Sequence[bool], cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return the detection statistic over expected-detectable objects."""
    k, n = int(sum(bool(r) for r in recovered)), len(recovered)
    lo, hi = clopper_pearson(k, n)
    fraction = k / n if n else float("nan")
    return {
        "n": n,
        "recovered": k,
        "fraction": fraction,
        "interval": [lo, hi],
        "passed": bool(n and fraction >= float(cfg["min_detection_fraction"])),
    }


# Tests per parameter: the two coverage levels and the bias.
TESTS_PER_PARAMETER = 3


def test_levels(cfg: Mapping[str, Any]) -> tuple[float, float]:
    """Return the per-test significance level and the bias limit in standard errors.

    The coverage and bias tests of every parameter are one family of
    ``TESTS_PER_PARAMETER`` x len(parameters) tests. With each at 0.05 a
    perfectly calibrated fitter passed them all only about 62-71 % of the
    time (simulation, scripts/p3_gate_tolerance.py). The Sidak level
    1 - (1 - family_alpha)^(1/m) makes that at least 1 - ``family_alpha``
    for independent tests, and more for dependent ones; the bias limit is
    the two-sided normal quantile at the same level (operator decision,
    2026-12-01).
    """
    m = TESTS_PER_PARAMETER * len(cfg["parameters"])
    alpha = 1.0 - (1.0 - float(cfg["family_alpha"])) ** (1.0 / m)
    return alpha, float(norm.ppf(1.0 - alpha / 2.0))


def coverage(z: pd.Series, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return the |z| < 1 and |z| < 2 fractions and their binomial tests, and the bias."""
    values = z.dropna().to_numpy(dtype=float)
    n = values.size
    alpha, bias_limit = test_levels(cfg)
    out: dict[str, Any] = {"n": n, "alpha_per_test": alpha, "bias_limit_sigma": bias_limit}
    out["levels"] = []
    passed = n > 0
    for level, target in zip((1.0, 2.0), cfg["coverage_targets"], strict=True):
        k = int(np.sum(np.abs(values) < level))
        p = float(binomtest(k, n, float(target)).pvalue) if n else float("nan")
        ok = bool(n and p >= alpha)
        passed = passed and ok
        out["levels"].append(
            {
                "abs_z_below": level,
                "target": float(target),
                "fraction": k / n if n else None,
                "p_value": p,
                "passed": ok,
            }
        )
    mean = float(np.mean(values)) if n else float("nan")
    bias_sigma = abs(mean) * np.sqrt(n) if n else float("nan")
    bias_ok = bool(n and bias_sigma < bias_limit)
    out.update({"mean_z": mean, "bias_sigma": bias_sigma, "bias_passed": bias_ok})
    out["passed"] = bool(passed and bias_ok)
    return out


def duo_containment(contained: Sequence[bool], cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return the fraction of duo test cases whose true period survived our pruning.

    ``status`` is "limitation" when fewer than ``duo_min_cases`` cases count:
    the test is then reported, not passed or failed, and leaves the verdict
    (``evaluate``); ``passed`` is the bare comparison with the minimum.
    """
    k, n = int(sum(bool(c) for c in contained)), len(contained)
    lo, hi = clopper_pearson(k, n)
    fraction = k / n if n else float("nan")
    passed = bool(n and fraction >= float(cfg["min_duo_containment"]))
    minimum = int(cfg["duo_min_cases"])
    status = "limitation" if n < minimum else ("passed" if passed else "failed")
    return {
        "n": n,
        "contained": k,
        "fraction": fraction,
        "interval": [lo, hi],
        "min_cases": minimum,
        "status": status,
        "passed": passed,
    }


def evaluate(
    recovered: Sequence[bool],
    z_by_parameter: Mapping[str, pd.Series],
    contained: Sequence[bool],
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return every gate statistic and whether the gate passes."""
    result: dict[str, Any] = {
        "detection": detection(recovered, cfg),
        "coverage": {p: coverage(z, cfg) for p, z in z_by_parameter.items()},
        "duo_containment": duo_containment(contained, cfg),
    }
    result["passed"] = bool(
        result["detection"]["passed"]
        and all(c["passed"] for c in result["coverage"].values())
        and result["duo_containment"]["status"] != "failed"
    )
    return result


def convergence(fits: Sequence[tuple[str, str]], cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Count fits that did not converge, overall and per group; flag an inconclusive gate.

    ``fits``: (group, status) per fit job, status as written by the fit job
    ("fitted", "not converged", ...). Not-converged fits are left out of the
    coverage and bias tests; when more than ``max_not_converged_fraction`` of
    the fit jobs did not converge, the verdict is "inconclusive" (operator
    rule of 2026-11-23).
    """
    by_group: dict[str, dict[str, int]] = {}
    for group, status in fits:
        counts = by_group.setdefault(str(group), {"fit_jobs": 0, "not_converged": 0})
        counts["fit_jobs"] += 1
        counts["not_converged"] += int(status == "not converged")
    n = len(fits)
    missing = sum(c["not_converged"] for c in by_group.values())
    fraction = missing / n if n else 0.0
    limit = float(cfg["max_not_converged_fraction"])
    return {
        "fit_jobs": n,
        "not_converged": missing,
        "fraction": fraction,
        "max_fraction": limit,
        "inconclusive": fraction > limit,
        "by_group": by_group,
    }


def verdict(result: Mapping[str, Any]) -> str:
    """Return "inconclusive", "passed" or "failed" for an evaluated gate."""
    if result.get("convergence", {}).get("inconclusive"):
        return "inconclusive"
    return "passed" if result["passed"] else "failed"


def tree_hash(repo: Path, path: str, git_dir: Path | None = None) -> str:
    """Return the git tree hash of ``path`` in ``repo``'s working tree (edits on disk count).

    ``git add`` into a temporary index, then ``git write-tree``, so the hash
    covers the files as they are on disk, not only the last commit.
    ``git_dir``: the repository's .git when ``repo`` is a frozen copy of its
    files (a detached chain runs from one; it has no .git of its own). An
    install unpacked from an archive, with ``ARCHIVE_COMMIT`` and no .git,
    is hashed through an empty temporary git directory: git computes tree
    hashes from the files alone, so they equal a checkout's when the files
    are the same.
    """
    import os  # noqa: PLC0415
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    git = shutil.which("git")
    if git is None:
        msg = "git not found: the gate record needs the code's tree hash"
        raise GateError(msg)

    with tempfile.TemporaryDirectory() as tmp:
        # Inherited GIT_* variables (a pre-commit hook exports GIT_DIR and
        # GIT_INDEX_FILE) would point git at another repository; drop them all.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_INDEX_FILE"] = str(Path(tmp) / "index")
        try:
            if git_dir is None and _archive_install(repo):
                git_dir = Path(tmp) / "archive.git"
                subprocess.run(  # noqa: S603 - fixed git arguments
                    [git, "init", "-q", "--bare", str(git_dir)],
                    env=env,
                    check=True,
                    capture_output=True,
                )
            where = [] if git_dir is None else ["--git-dir", str(git_dir), "--work-tree", str(repo)]
            subprocess.run(  # noqa: S603 - fixed git arguments
                [git, *where, "add", "--all", "--", path],
                cwd=repo,
                env=env,
                check=True,
                capture_output=True,
            )
            out = subprocess.run(  # noqa: S603 - fixed git arguments
                [git, *where, "write-tree", f"--prefix={path}/"],
                cwd=repo,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as error:
            # Code unpacked from an archive has no .git: the state the gate
            # record must match cannot be established, which is a refusal
            # (2026-12-09: on such a copy the export stopped with a git
            # traceback and exit 1 instead of its refusal, exit 3).
            detail = error.stderr if isinstance(error.stderr, str) else error.stderr.decode()
            msg = (
                f"the tree hash of {path}/ cannot be computed in {repo} "
                f"(not a git checkout, no {ARCHIVE_COMMIT} file, and no git directory "
                f"was given): {detail.strip()[:200]}"
            )
            raise GateError(msg) from error
    return out.stdout.strip()


def _archive_install(repo: Path) -> bool:
    """Return whether ``repo`` is code unpacked from an archive: no .git, an ARCHIVE_COMMIT file."""
    return not (repo / ".git").exists() and (repo / ARCHIVE_COMMIT).is_file()


def state(
    repo: Path, config_hash: str, fold_sha256: str, git_dir: Path | None = None
) -> dict[str, str]:
    """Return the state a gate record must match: config, code and fold hashes."""
    return {
        "config_hash": config_hash,
        "src_tree": tree_hash(repo, "src", git_dir),
        "configs_tree": tree_hash(repo, "configs", git_dir),
        "fold_sha256": fold_sha256,
    }


def log_attempt(path: Path, fold: int, current: Mapping[str, str]) -> int:
    """Append an attempt before its results are read; return its number.

    An attempt on a fold that was already used under a different state is
    refused: a changed parameter must move to the next fold.
    """
    attempts = (
        [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        if path.is_file()
        else []
    )
    for earlier in attempts:
        if int(earlier["fold"]) == fold and earlier["state"] != dict(current):
            msg = f"fold {fold} was already used under another state; use the next fold"
            raise GateError(msg)
    number = len(attempts) + 1
    entry = {
        "attempt": number,
        "fold": fold,
        "state": dict(current),
        "logged_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return number


def write_record(
    path: Path, current: Mapping[str, str], fold: int, attempt: int, result: Mapping[str, Any]
) -> None:
    """Write ``gate_record.json`` for one attempt."""
    record = {
        "state": dict(current),
        "fold": fold,
        "attempt": attempt,
        "passed": bool(result["passed"]),
        "results": result,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(record, indent=2, default=float), encoding="utf-8")


def require_gate(path: Path, current: Mapping[str, str]) -> None:
    """Raise unless a passing gate record matches the current state exactly.

    Raises
    ------
    GateError
        No record, a failed gate, or a record for another configuration,
        code tree or fold.
    """
    if not path.is_file():
        msg = f"no gate record at {path}: run the validation gate first"
        raise GateError(msg)
    record = json.loads(path.read_text(encoding="utf-8"))
    if not record.get("passed"):
        msg = "the validation gate did not pass; no candidate may be exported"
        raise GateError(msg)
    changed = sorted(k for k, v in current.items() if record["state"].get(k) != v)
    if changed:
        msg = f"the gate record does not match the current {', '.join(changed)}"
        raise GateError(msg)
