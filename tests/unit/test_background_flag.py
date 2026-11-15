"""Background-coincidence flag on TCEs (vetting only). Every light curve here is synthetic."""

import numpy as np
import pytest

from golge.config import load_config
from golge.search.stitch import StarLightCurve
from golge.search.tce import TCE_SCHEMA_VERSION, table
from golge.vetting.background import event_windows, excursion_cadences, flag_rows

CADENCE_D = 200 / 86400
START = 3000.0


def _lc(background: np.ndarray | None) -> StarLightCurve:
    time = START + np.arange(int(12 / CADENCE_D)) * CADENCE_D
    n = time.size
    return StarLightCurve(
        tic_id=1,
        time=time,
        flux=np.ones(n),
        flux_err=np.full(n, 1e-3),
        quality=np.zeros(n, dtype=np.int64),
        flux_err_method=np.full(n, "product", dtype=object),
        sector=np.full(n, 94),
        product=np.full(n, "QLP", dtype=object),
        cadence_s=np.full(n, 200.0),
        photometry={"QLP": "test"},
        synthetic=True,
        orbit_id=None,
        background=background,
    )


def _ramp(time: np.ndarray) -> np.ndarray:
    quiet = np.random.default_rng(3).normal(0, 30, time.size)
    return 16_000 + quiet + 1e5 * np.exp(-((time - time[0]) / 0.3))


def _excursion(lc: StarLightCurve) -> np.ndarray | None:
    return excursion_cadences(
        lc, load_config("detrend")["masks"], load_config("search")["background_flag"]
    )


def _row(kind: str, **fields: float) -> dict[str, object]:
    return {"tce_id": kind, "kind": kind, "synthetic": True, "duration_days": 0.2, **fields}


def test_an_event_on_a_background_ramp_is_flagged_and_one_away_is_not() -> None:
    lc = _lc(None)
    lc = _lc(_ramp(lc.time))
    excursion = _excursion(lc)
    assert excursion is not None
    assert excursion[lc.time < START + 0.3].all()
    rows = flag_rows(
        [_row("single", t0_btjd=START + 0.2), _row("single", t0_btjd=START + 6.0)], lc, excursion
    )
    assert rows[0]["background_flag"] is True
    assert rows[0]["background_events"] == 1
    assert rows[1]["background_flag"] is False
    assert rows[1]["background_events"] == 0


def test_duo_and_periodic_count_their_flagged_events() -> None:
    lc = _lc(None)
    lc = _lc(_ramp(lc.time))
    excursion = _excursion(lc)
    duo = _row("duo", t0_btjd=START + 0.2, t0_2_btjd=START + 7.0)
    periodic = _row("periodic", t0_btjd=START + 4.2, period_days=2.0)
    flagged = flag_rows([duo, periodic], lc, excursion)
    assert flagged[0]["background_flag"] is True
    assert flagged[0]["background_events"] == 1
    # Epochs at 0.2, 2.2, ... 10.2 days: only the first lies on the ramp.
    assert len(event_windows(periodic, (START, START + 12.0))) == 6
    assert flagged[1]["background_events"] == 1


def test_no_background_column_leaves_the_flag_empty() -> None:
    lc = _lc(None)
    assert _excursion(lc) is None
    rows = flag_rows([_row("single", t0_btjd=START + 1.0)], lc, None)
    assert rows[0]["background_flag"] is None
    assert rows[0]["background_events"] is None
    lc_nan = _lc(np.full(lc.time.size, np.nan))
    assert _excursion(lc_nan) is None


def test_the_flag_changes_no_other_field_and_fits_the_tce_table() -> None:
    lc = _lc(None)
    lc = _lc(_ramp(lc.time))
    row = _row("single", t0_btjd=START + 0.2, snr=25.0, depth=0.01)
    flagged = flag_rows([row], lc, _excursion(lc))[0]
    assert {k: v for k, v in flagged.items() if not k.startswith("background_")} == row
    tces = table([flagged]).to_pylist()[0]
    assert tces["tce_schema_version"] == TCE_SCHEMA_VERSION == 6
    assert tces["background_flag"] is True
    assert tces["background_events"] == 1


def test_the_flag_uses_the_loosest_mask_candidate_and_its_margin() -> None:
    flag = load_config("search")["background_flag"]
    masks = load_config("detrend")["masks"]
    assert flag["k"] == pytest.approx(min(masks["background_k_candidates"]))
    assert flag["margin_hours"] == pytest.approx(masks["background_margin_hours"])
