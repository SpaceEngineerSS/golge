"""Product depth scales in the duo consistency test (operator decision 2026-11-16).

Events are synthetic, made up here: one transit of 10,000 ppm on the TESS-SPOC
scale, seen in TGLC (about 1.16 times deeper) or in QLP from Sector 94 (about
0.75 times as deep).
"""

from golge.config import load_config
from golge.search.duo import pair_events
from golge.search.single import SingleEvent

SEARCH = load_config("search")
SEASONS = {13: 0, 27: 1, 40: 2, 97: 3}
FROM_SECTOR = int(load_config("products")["qlp"]["tglc_photometry_from_sector"])


def _event(t0: float, sector: int, product: str, depth: float) -> SingleEvent:
    return SingleEvent(
        t0_btjd=t0,
        duration_days=0.3,
        depth=depth,
        depth_err=2e-4,
        snr=40.0,
        coverage=1.0,
        n_points=50,
        sector=sector,
        product=product,
        sigma_w=1e-3,
        sigma_r=1e-4,
        window_days=2.0,
    )


def _pairs(*events: SingleEvent, from_sector: int | None = FROM_SECTOR) -> int:
    return len(pair_events(list(events), SEASONS, SEARCH["single"], SEARCH["duo"], from_sector))


def test_a_true_tess_spoc_and_tglc_duo_pairs() -> None:
    spoc = _event(1680.0, 13, "TESS-SPOC", 0.0100)
    tglc = _event(2100.0, 40, "TGLC", 0.0119)  # 1.19, the deep end of the measured interval
    assert _pairs(spoc, tglc) == 1


def test_a_true_tess_spoc_and_qlp_s94_duo_pairs() -> None:
    spoc = _event(1680.0, 13, "TESS-SPOC", 0.0100)
    qlp = _event(3950.0, 97, "QLP", 0.0070)  # about 0.70, as host 85
    assert _pairs(spoc, qlp) == 1
    # The same pair without the Sector 94 scale (the old test) fails:
    # 3,000 ppm apart against about 900 ppm with the 0.1 term.
    assert _pairs(spoc, qlp, from_sector=None) == 0


def test_a_depth_mismatched_false_pair_still_fails() -> None:
    spoc = _event(1680.0, 13, "TESS-SPOC", 0.0100)
    assert _pairs(spoc, _event(3950.0, 97, "QLP", 0.0040)) == 0  # 0.40, far below the interval
    assert _pairs(spoc, _event(2100.0, 40, "TGLC", 0.0180)) == 0  # 1.80, far above it
    assert _pairs(spoc, _event(2054.0, 27, "TESS-SPOC", 0.0080)) == 0  # one product, 10 sigma


def test_events_of_one_scale_key_are_compared_as_measured() -> None:
    first = _event(1680.0, 13, "TESS-SPOC", 0.0100)
    assert _pairs(first, _event(2054.0, 27, "TESS-SPOC", 0.0102)) == 1
    # QLP before and from Sector 94 now have different keys: scaled, with the term.
    early = _event(1680.0, 13, "QLP", 0.0100)
    assert _pairs(early, _event(3950.0, 97, "QLP", 0.0072)) == 1
