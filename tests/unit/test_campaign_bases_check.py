"""The check for an empty TIC answer in a bases attempt, on synthetic decisions built here."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pandas as pd

REPO = Path(__file__).resolve().parents[2]


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "campaign_bases_check", REPO / "scripts" / "p3_campaign_bases_check.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["campaign_bases_check"] = module
    spec.loader.exec_module(module)
    return module


def _decide(work: Path, key: str, n_basis: int, stars: int, reason: str | None) -> None:
    """Write a synthetic decision: a plan of ``stars`` rows and its summary."""
    out = work / "retention"
    out.mkdir(parents=True, exist_ok=True)
    plan = pd.DataFrame({"tic_id": range(stars), "role": ["basis"] * stars})
    plan.to_parquet(out / f"{key}_plan.parquet", index=False)
    summary: dict[str, object] = {"basis": reason is None, "n_basis": n_basis, "n_retention": 0}
    if reason is not None:
        summary["reason"] = reason
    (out / f"{key}_summary.json").write_text(json.dumps(summary), encoding="utf-8")


def test_only_a_decision_from_an_empty_plan_counts_as_an_empty_answer(tmp_path: Path) -> None:
    check = _module()
    _decide(tmp_path, "s0001_c1_1", 0, 0, check.REASON)
    _decide(tmp_path, "s0001_c1_2", 12, 12, check.REASON)
    _decide(tmp_path, "s0001_c1_3", 300, 300, None)
    keys = ["s0001_c1_1", "s0001_c1_2", "s0001_c1_3", "s0001_c1_4"]
    assert check.empty_decisions(tmp_path, keys, 0.0) == ["s0001_c1_1"]
    assert check.decided_since(tmp_path, keys, 0.0) == keys[:3]


def test_a_decision_of_an_earlier_attempt_is_left_alone(tmp_path: Path) -> None:
    check = _module()
    _decide(tmp_path, "s0001_c1_1", 0, 0, check.REASON)
    written = (tmp_path / "retention" / "s0001_c1_1_summary.json").stat().st_mtime
    assert check.empty_decisions(tmp_path, ["s0001_c1_1"], written + 60.0) == []
    assert check.decided_since(tmp_path, ["s0001_c1_1"], written + 60.0) == []
