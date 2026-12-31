"""The two corrections of ADR 0001, addition of 2026-12-31. Synthetic data only."""

from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from golge import cli
from golge.config import load_config
from golge.search import periodic

STAR = {
    "radius_rsun": 1.0,
    "radius_min_rsun": 0.9,
    "radius_max_rsun": 1.1,
    "mass_msun": 1.0,
    "mass_min_msun": 0.9,
    "mass_max_msun": 1.1,
}
BROKEN = cli.UNREADABLE_QLP_FILES[0]
OTHER = "hlsp_qlp_tess_ffi_s0057-0000000352319870_tess_v01_llc.fits"


def _rows(*names: str) -> pd.DataFrame:
    urls = [f"https://example.org/s0057/{n}" for n in names]
    return pd.DataFrame({"tic_id": range(len(names)), "url": urls}, index=range(5, 5 + len(names)))


def test_every_candidate_stays_without_a_listed_file() -> None:
    rows = _rows(OTHER, OTHER.replace("70_", "71_"), BROKEN.replace("s0057", "s0084"))
    pd.testing.assert_frame_equal(cli._readable(rows), rows)  # noqa: SLF001 - the function under test


def test_only_the_listed_file_is_left_out() -> None:
    assert cli._readable(_rows(OTHER, BROKEN))["tic_id"].tolist() == [0]  # noqa: SLF001 - as above


def _season(monkeypatch: pytest.MonkeyPatch, count: float | None) -> periodic.PeriodicResult | None:
    """Search one synthetic season; ``count`` replaces TLS's count of transits."""
    rng = np.random.default_rng(3)
    time = np.arange(0.0, 27.0, 1.0 / 48.0)
    flux = 1.0 + rng.normal(0.0, 3e-4, time.size)
    flux[np.abs((time - 1.7 + 2.5) % 5.0 - 2.5) < 0.06] -= 0.01
    if count is not None:
        real = periodic.transitleastsquares

        def changed(*args: np.ndarray) -> SimpleNamespace:
            def power(**options: Any) -> Any:  # noqa: ANN401 - TLS's own result
                result = real(*args).power(**options)
                result.distinct_transit_count = count
                return result

            return SimpleNamespace(power=power)

        monkeypatch.setattr(periodic, "transitleastsquares", changed)
    cfg = load_config("search")["periodic"]
    return periodic.search_season(time, flux, (57,), STAR, cfg)


def test_a_season_with_transits_keeps_its_result(monkeypatch: pytest.MonkeyPatch) -> None:
    found = _season(monkeypatch, None)
    assert found is not None
    assert found.period_days == pytest.approx(5.0, abs=0.02)


def test_a_season_without_a_fitted_transit_gives_no_result(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _season(monkeypatch, float("nan")) is None
