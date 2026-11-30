"""The partial completeness preview (synthetic table made up here)."""

import json
from pathlib import Path

import pandas as pd
import pytest

from golge import cli


def test_the_interim_figure_is_written_with_its_caption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "data_dir", lambda: tmp_path)
    table = pd.DataFrame(
        {
            "mode": ["periodic", "periodic", "duo"],
            "period_bin": ["(19.999, 50.0]", "(50.0, 100.0]", "(200.0, 500.0]"],
            "k_bin": ["(0.019, 0.05]", "(0.05, 0.1]", "(0.1, 0.2]"],
            "fraction": [0.2, 0.9, 0.5],
            "n": [10, 20, 4],
        }
    )
    summary = {"jobs_done": 34, "jobs_total": 100, "written_utc": "20261201T000000Z"}
    name = cli.interim_figure(table, summary, "caption")
    assert (tmp_path / "previews" / name).stat().st_size > 0
    captions = json.loads((tmp_path / "previews" / "captions.json").read_text(encoding="utf-8"))
    assert captions[name] == "caption (34 / 100)"
    assert "partial" in cli.PARTIAL
