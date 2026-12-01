"""Two-tier promotion of TCEs and the empirical t0_err inflation (operator decisions, 2026-11-15)."""

import pytest

from golge.config import load_config
from golge.search import t0_inflation
from golge.search.pipeline import promoted, promotion

SEARCH = load_config("search")


def _single(product: str, snr: float) -> dict[str, object]:
    return {"tce_id": "x", "kind": "single", "synthetic": True, "products": [product], "snr": snr}


def test_qlp_singles_are_recorded_with_their_measured_rate_and_not_promoted() -> None:
    row = promotion(_single("QLP", 22.0), SEARCH["single"])
    assert row["promotion"] == "single, QLP, FAR target not met"
    assert row["far_rate_per_star"] == pytest.approx(0.368)  # the SNR 20 point
    assert promotion(_single("QLP", 41.0), SEARCH["single"])["far_rate_per_star"] == pytest.approx(
        0.1678
    )
    other = promotion(_single("TESS-SPOC", 12.0), SEARCH["single"])
    assert other["promotion"] == "single, promoted"
    assert "far_rate_per_star" not in other


def test_duo_events_pass_their_own_products_duo_threshold() -> None:
    duo = {str(k): float(v) for k, v in SEARCH["duo"]["snr_threshold"].items()}

    def row(*events: tuple[str, float]) -> dict[str, object]:
        return {
            "event_measurements": [{"pass": "search", "product": p, "snr": s} for p, s in events]
        }

    assert promoted(row(("QLP", 17.0), ("QLP", 17.5)), duo)
    assert not promoted(row(("QLP", 17.0), ("QLP", 15.0)), duo)
    assert promoted(row(("QLP", 17.0), ("TGLC", 11.5)), duo)
    assert not promoted(row(("TGLC", 11.0), ("TGLC", 12.0)), duo)


def test_inflation_follows_bins_nearest_cadence_and_is_never_below_one() -> None:
    cfg = SEARCH["t0_calibration"]
    table = {
        (r["product"], float(r["cadence_s"]), r["duration_bin"]): float(r["factor"])
        for r in cfg["inflation"]
    }
    assert t0_inflation.factor(cfg, "TGLC", 1800.0, 20 / 24) == table[("TGLC", 1800.0, "16-40 h")]
    assert t0_inflation.factor(cfg, "TGLC", 1750.0, 20 / 24) == table[("TGLC", 1800.0, "16-40 h")]
    # No TGLC 200 s calibration: the nearest calibrated cadence (600 s).
    assert t0_inflation.factor(cfg, "TGLC", 200.0, 3 / 24) == table[("TGLC", 600.0, "2-4 h")]
    # Durations beyond the bins take the last bin; unknown products take 1.
    assert t0_inflation.factor(cfg, "QLP", 200.0, 80 / 24) == table[("QLP", 200.0, "16-40 h")]
    assert t0_inflation.factor(cfg, "QLP", 200.0, 1 / 24) == table[("QLP", 200.0, "2-4 h")]
    assert t0_inflation.factor(cfg, "OTHER", 200.0, 0.2) == 1.0
    assert all(f >= 1.0 for f in table.values())


UNCOTRENDED = SEARCH["uncotrended"]


def test_uncotrended_sectors_take_the_uncotrended_thresholds() -> None:
    """Operator decision 2026-11-16: QLP sectors left uncotrended use the off-arm values."""
    duo = {str(k): float(v) for k, v in SEARCH["duo"]["snr_threshold"].items()}
    duo.update({f"{k} uncotrended": float(v) for k, v in UNCOTRENDED["duo_snr_threshold"].items()})
    cotrend = {"products": ["QLP"], "sectors": [30]}

    def row(*events: tuple[str, int, float]) -> dict[str, object]:
        return {
            "event_measurements": [
                {"pass": "search", "product": p, "sector": s, "snr": snr} for p, s, snr in events
            ]
        }

    assert promoted(row(("QLP", 30, 17.0), ("QLP", 30, 17.0)), duo, cotrend)
    # Sector 31 stayed uncotrended: its event needs 57.3.
    assert not promoted(row(("QLP", 30, 17.0), ("QLP", 31, 40.0)), duo, cotrend)
    assert promoted(row(("QLP", 30, 17.0), ("QLP", 31, 58.0)), duo, cotrend)
    # Products that are not cotrended keep their own thresholds.
    assert promoted(row(("QLP", 30, 17.0), ("TGLC", 31, 11.5)), duo, cotrend)
    # Cotrending off for the whole job: no sector counts as left uncotrended.
    off = {"products": [], "sectors": []}
    assert promoted(row(("QLP", 31, 17.0), ("QLP", 32, 17.0)), duo, off)
    single = {**_single("QLP", 22.0), "sectors": [31]}
    labelled = promotion(single, SEARCH["single"], UNCOTRENDED, cotrend)
    assert labelled["promotion"] == "single, QLP uncotrended, FAR target not met"
    assert labelled["far_rate_per_star"] == pytest.approx(1.6675)
    kept = promotion({**single, "sectors": [30]}, SEARCH["single"], UNCOTRENDED, cotrend)
    assert kept["promotion"] == "single, QLP, FAR target not met"
