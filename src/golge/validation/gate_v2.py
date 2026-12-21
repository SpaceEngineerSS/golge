"""The validation gate's version 2 rules (docs/reports/p4-gate-v2-proposal.md, sections 2 to 6).

Pure functions on one object's covered epochs:

- the calibrated expected SNR, from two named terms measured on fold 1
  (``[expected_snr.calibration]``: noise factor beta, duration fraction
  f_T, and a depth factor fixed at 1.0);
- the detectability routes: single-detectable (a covered epoch whose own
  expected SNR clears its product's single-event threshold; QLP singles are
  not promoted), duo-detectable (exactly two covered epochs in two seasons
  whose SNRs in quadrature clear the duo threshold of the products that
  cover them), and "periodic only" (reported, not scored);
- which fits the coverage and bias tests score (single and duo fits).

Labelled exploratory, validation incomplete.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

SINGLE, DUO, PERIODIC_ONLY = "single", "duo", "periodic only"
NOT_COVERED, BELOW = "not covered", "below threshold"
SCORED_FIT_KINDS = frozenset({"single", "duo"})
# Amendment of 2026-12-21: a period from the periodic fitter is not validated
# until its period-prior fault (b1) is fixed under its own pre-registration.
PERIOD_NOT_VALIDATED = "not validated (periodic fitter fault b1 open; gate v2 amendment 2026-12-21)"


def calibration(expected_cfg: Mapping[str, Any]) -> float:
    """Return the expected-SNR factor: depth factor x sqrt(f_T) / beta.

    ``[expected_snr.calibration]`` holds the named terms; without it the
    stage-1 ``snr_calibration`` (1.0, none) applies.
    """
    terms = expected_cfg.get("calibration")
    if terms is None:
        return float(expected_cfg["snr_calibration"])
    return (
        float(terms["depth_factor"])
        * math.sqrt(float(terms["duration_fraction"]))
        / float(terms["noise_factor"])
    )


@dataclass(frozen=True, slots=True)
class EpochSNR:
    """One covered epoch: its time, sector, product, season, uncalibrated SNR, uncotrended."""

    time: float
    sector: int
    product: str
    season: int
    snr: float
    uncotrended: bool


def single_threshold(product: str, search_cfg: Mapping[str, Any]) -> float | None:
    """Return the product's single-event threshold, or None when its singles are not promoted."""
    single = search_cfg["single"]
    if product in {str(p) for p in single["unpromoted_products"]}:
        return None
    return float(single["snr_threshold"][product])


def duo_threshold(
    product: str,
    uncotrended: bool,  # noqa: FBT001 - one flag per epoch
    search_cfg: Mapping[str, Any],
    expected_cfg: Mapping[str, Any],
) -> float:
    """Return the product's duo threshold (uncotrended where the sector was left uncotrended)."""
    left = search_cfg.get("uncotrended", {}).get("duo_snr_threshold", {})
    if (
        uncotrended
        and bool(expected_cfg.get("use_uncotrended_threshold", False))
        and product in left
    ):
        return float(left[product])
    return float(search_cfg["duo"]["snr_threshold"][product])


def routes(
    epochs: Sequence[EpochSNR],
    factor: float,
    search_cfg: Mapping[str, Any],
    expected_cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return an object's detectability route and its detectable epochs at a calibration factor.

    ``route`` is "single" when any epoch is single-detectable (that wins over
    a duo), else "duo", else "periodic only" (two or more covered epochs but
    no single or duo route: three or more, or two in one season), else
    "below threshold" or "not covered". ``detectable_epochs`` are the
    single-detectable epochs and, for a duo route, both epochs.
    """
    single = []
    for e in epochs:
        threshold = single_threshold(e.product, search_cfg)
        if threshold is not None and math.isfinite(e.snr) and factor * e.snr >= threshold:
            single.append(e.time)
    duo_ok, combined, duo_needed = False, float("nan"), float("nan")
    two_seasons = len(epochs) == 2 and len({e.season for e in epochs}) == 2  # noqa: PLR2004
    if two_seasons and all(math.isfinite(e.snr) for e in epochs):
        combined = factor * math.hypot(epochs[0].snr, epochs[1].snr)
        duo_needed = max(
            duo_threshold(e.product, e.uncotrended, search_cfg, expected_cfg) for e in epochs
        )
        duo_ok = combined >= duo_needed
    if single:
        route, detectable = SINGLE, single
    elif duo_ok:
        route, detectable = DUO, [e.time for e in epochs]
    elif not epochs:
        route, detectable = NOT_COVERED, []
    elif len(epochs) >= 2 and not two_seasons:  # noqa: PLR2004 - more than one epoch
        route, detectable = PERIODIC_ONLY, []
    else:
        route, detectable = BELOW, []
    return {
        "route": route,
        "detectable": route in {SINGLE, DUO},
        "detectable_epochs": detectable,
        "duo_route": duo_ok,
        "duo_snr": combined,
        "duo_threshold": duo_needed,
    }


def covered_bin(n_covered: int) -> str:
    """Return the covered-epoch bin detection is also reported in (1, 2, 3 or more)."""
    if n_covered >= 3:  # noqa: PLR2004 - the last bin
        return "3+"
    return str(n_covered)


def scored_fit(kind: str) -> bool:
    """Return whether a fit of this TCE kind enters the coverage and bias tests (section 6)."""
    return kind in SCORED_FIT_KINDS
