"""Sealed gate outputs (operator decision 2026-11-23); all data synthetic, made up here."""

from pathlib import Path

import pandas as pd
import pytest

from golge.campaign.runner import run_jobs
from golge.validation import gate, sealed


def _job(tic: int, log_dir: Path) -> dict[str, object]:
    return {
        "tic_id": tic,
        "step": "gate-fit",
        "variant": f"fit-{tic:04d}",
        "config_hash": "h",
        "log_dir": str(log_dir),
    }


def _ok(job: dict[str, object]) -> dict[str, object]:
    return {"tic_id": job["tic_id"]}


def test_a_sealed_attempt_is_unreadable_until_complete(tmp_path: Path) -> None:
    seal = sealed.sealed_dir(tmp_path, 1, 2)
    table = pd.DataFrame({"tic_id": [1, 2], "recovered": [True, False]})
    jobs = [{"tic_id": 1, "tce": {"t0_btjd": 1.0}}]
    sealed.write_inputs(seal, table, jobs)
    with pytest.raises(sealed.SealedError):
        sealed.open_sealed(seal)
    sealed.mark_complete(seal, [{"status": "done"}], 1)
    read, read_jobs = sealed.open_sealed(seal)
    assert read.equals(table)
    assert read_jobs == jobs
    assert seal == tmp_path / "sealed" / "fold1_attempt2"


def test_progress_counts_job_statuses_from_the_manifest_only(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.duckdb"
    assert sealed.progress(manifest) == {}
    run_jobs(_ok, [_job(t, tmp_path / "logs") for t in (1, 2, 3)], manifest, 1)
    assert sealed.progress(manifest) == {"done": 3, "jobs_in_latest_run": 3}


def test_convergence_counts_by_group_and_flags_inconclusive() -> None:

    cfg = {"max_not_converged_fraction": 0.2}
    fits = [("no QLP", "fitted")] * 4 + [("QLP mixed", "not converged")]
    out = gate.convergence(fits, cfg)
    assert out["not_converged"] == 1
    assert out["by_group"]["QLP mixed"] == {"fit_jobs": 1, "not_converged": 1}
    assert not out["inconclusive"]  # 1 of 5 is not more than 20 %
    assert gate.verdict({"passed": True, "convergence": out}) == "passed"
    worse = gate.convergence([*fits, ("no QLP", "not converged")], cfg)
    assert worse["inconclusive"]
    assert gate.verdict({"passed": True, "convergence": worse}) == "inconclusive"
