"""Cross-product alias pruning (operator decision 2026-11-16); all light curves synthetic, made up here.

The host-85-like case: two TESS-SPOC events of depth 10,000 ppm and a later
QLP (Sector 94+) epoch where the same transit measures about 57 % of that.
"""

import numpy as np

from golge.config import load_config
from golge.search.aliases import enumerate_aliases

SEARCH = load_config("search")
CFG = {**SEARCH["aliases"], "cross_product_depth_frac": SEARCH["duo"]["cross_product_depth_frac"]}
RNG = np.random.default_rng(20261116)
STELLAR = {
    "radius_rsun": 1.0,
    "radius_min_rsun": 0.9,
    "radius_max_rsun": 1.1,
    "mass_msun": 1.0,
    "mass_min_msun": 0.9,
    "mass_max_msun": 1.1,
}
DURATION = 0.3


def _events(key: str = "TESS-SPOC") -> tuple[dict[str, object], dict[str, object]]:
    base = {
        "duration_days": DURATION,
        "duration_err_days": 0.03,
        "depth": 0.010,
        "depth_err": 2e-4,
        "t0_err_days": 0.04,
        "scale_key": key,
    }
    return {**base, "t0_btjd": 100.0}, {**base, "t0_btjd": 600.0}


def _coverage(depth_at_epoch: float, key: str = "QLP S94+") -> dict[str, object]:
    """Data only around t = 300 (alias n = 5, P = 100 d), labelled ``key``, 200-s cadence."""
    t = np.arange(290.0, 310.0, 200 / 86400)
    flux = 1 + RNG.normal(0, 2e-3, t.size)
    flux[np.abs(t - 300.0) < DURATION / 2] -= depth_at_epoch
    return {
        "time": t,
        "flux": flux,
        "cadence_days": np.full(t.size, 200 / 86400),
        "scale_key": np.full(t.size, key, dtype=object),
    }


def _pruned(
    coverage: dict[str, object], cfg: dict[str, object] | None = None, key: str = "TESS-SPOC"
) -> bool:
    by_n = {a.n: a for a in enumerate_aliases(_events(key), coverage, [], STELLAR, cfg or CFG)}
    return by_n[5].pruned


def test_host85_like_true_alias_survives_the_cross_product_rule() -> None:
    coverage = _coverage(0.0057)
    without = {k: v for k, v in coverage.items() if k != "scale_key"}
    assert _pruned(without)  # the old rule: compared with the TESS-SPOC depth, no allowance
    assert not _pruned(coverage)


def test_the_cross_product_rule_keeps_pruning_an_empty_epoch() -> None:
    assert _pruned(_coverage(0.0))


def test_the_cross_product_term_alone_applies_at_scale_one() -> None:
    flat = {
        **CFG,
        "product_depth_scale": {"TESS-SPOC": 1.0, "QLP": 1.0, "QLP S94+": 1.0, "TGLC": 1.0},
    }
    coverage = _coverage(0.0057, key="QLP")
    assert not _pruned(coverage, flat)  # 0.1 x depth joins sigma: 5.7k + 3 x ~1.05k > 7.5k
    no_term = {**flat, "cross_product_depth_frac": 0.0}
    assert _pruned(coverage, no_term)


def test_the_events_own_product_is_preferred_where_it_covers_the_epoch() -> None:
    # Events in QLP; the stitched curve has TESS-SPOC at the epoch with no dip,
    # the events' own QLP curve there shows the transit.
    stitched = _coverage(0.0, key="TESS-SPOC")
    own = _coverage(0.010, key="QLP")
    assert _pruned(stitched, key="QLP")
    with_own = {**stitched, "own": {k: own[k] for k in ("time", "flux", "cadence_days")}}
    assert not _pruned(with_own, key="QLP")
    # And an own curve without the transit prunes, scale and term unused.
    flat_own = _coverage(0.0, key="QLP")
    with_flat = {**stitched, "own": {k: flat_own[k] for k in ("time", "flux", "cadence_days")}}
    assert _pruned(with_flat, key="QLP")


def test_the_fast_window_label_matches_the_mask_and_unique_rule() -> None:
    """The bincount over a sorted slice picks the label np.unique over a mask did (ties too)."""
    rng = np.random.default_rng(3)
    t = np.sort(rng.uniform(0, 100, 5000))
    labels = rng.choice(np.array(["QLP", "QLP S94+", "TESS-SPOC", "TGLC"], dtype=object), t.size)
    names, codes = np.unique(labels.astype(str), return_inverse=True)
    for centre, half in zip(rng.uniform(-5, 105, 300), rng.uniform(0.01, 3, 300), strict=True):
        window = (t >= centre - half) & (t <= centre + half)
        lo = int(np.searchsorted(t, centre - half, side="left"))
        hi = int(np.searchsorted(t, centre + half, side="right"))
        assert window.sum() == hi - lo
        if hi <= lo:
            continue
        values, counts = np.unique(labels[window].astype(str), return_counts=True)
        old = str(values[int(np.argmax(counts))])
        new = str(names[int(np.argmax(np.bincount(codes[lo:hi], minlength=len(names))))])
        assert old == new
