"""Family-wise pass rate and power of the gate's coverage and bias tests (simulation).

Usage: python scripts/p3_gate_tolerance.py [--trials N]

Rationale of ``configs/validation.toml [gate] family_alpha`` (operator
decision 2026-12-01; ADR 0001). The gate, and the pilot fitter validation
with it, require every coverage and bias test of every parameter to pass:
12 tests for the four parameters. Run each at 0.05, a perfectly calibrated
fitter fails at least one of them often. This draws synthetic z-scores and
puts them through ``golge.validation.gate.coverage``, the function the gate
and the validation use, with

- the tests as they were: each at 0.05, bias limit 2.0;
- the corrected tests: ``[gate]`` as configured (``family_alpha``),

for a perfect fitter, z ~ N(0, 1), and for errors underestimated by 30 %,
z ~ N(0, 1 / 0.7), with the parameters independent of each other. Sizes: the
pilot validation's (87 fits, 18 of them periodic, so 87, 87, 87 and 18
values) and 20, 40 and 80 fitted gate objects with all four parameters.

Prints and writes ``<pilot>/gate_tolerance.json``: the fraction of trials in
which every test passes. Nothing here uses any search or fit result.

The binomial test is scipy's, as in the gate; its p-values are remembered by
(count, size, target) here, since the same ones recur in every trial.
"""

import argparse
import functools
import json
from typing import Any, NamedTuple

import numpy as np
import pandas as pd
from scipy.stats import binomtest, norm

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.validation import gate

SEED = 20261201
# Errors underestimated by 30 %: the reported error is 0.7 of the true one.
UNDERESTIMATED = 1.0 / 0.7
SIZES = {
    "pilot validation (87, 87, 87, 18)": (87, 87, 87, 18),
    "gate, 20 fitted objects": (20, 20, 20, 20),
    "gate, 40 fitted objects": (40, 40, 40, 40),
    "gate, 80 fitted objects": (80, 80, 80, 80),
}


class _Result(NamedTuple):
    pvalue: float


@functools.cache
def _binomtest(k: int, n: int, p: float) -> _Result:
    return _Result(float(binomtest(k, n, p).pvalue))


def _old_coverage(z: np.ndarray, targets: tuple[float, float]) -> bool:
    """Return whether one parameter passes the tests as they were (0.05 each, bias 2.0)."""
    n = z.size
    for level, target in zip((1.0, 2.0), targets, strict=True):
        if _binomtest(int(np.sum(np.abs(z) < level)), n, target).pvalue < 0.05:  # noqa: PLR2004
            return False
    return bool(abs(z.mean()) * np.sqrt(n) < 2.0)  # noqa: PLR2004


def pass_rates(
    sizes: tuple[int, ...], scale: float, trials: int, cfg: dict[str, Any]
) -> dict[str, float]:
    """Return the fraction of trials in which every parameter passes, old and corrected."""
    rng = np.random.default_rng(SEED)
    targets = (float(cfg["coverage_targets"][0]), float(cfg["coverage_targets"][1]))
    old = new = 0
    for _ in range(trials):
        draws = [rng.normal(0.0, scale, n) for n in sizes]
        old += all(_old_coverage(z, targets) for z in draws)
        new += all(gate.coverage(pd.Series(z), cfg)["passed"] for z in draws)
    return {"each test at 0.05": old / trials, "corrected (family_alpha)": new / trials}


def main() -> None:
    """Simulate, print and write the pass rates."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=20000)
    args = parser.parse_args()
    cfg = dict(load_config("validation")["gate"])
    # The same test, remembered.
    gate.binomtest = _binomtest  # type: ignore[attr-defined]
    alpha, bias = gate.test_levels(cfg)
    out: dict[str, Any] = {
        "synthetic": True,
        "trials": args.trials,
        "family_alpha": float(cfg["family_alpha"]),
        "tests_in_family": gate.TESTS_PER_PARAMETER * len(cfg["parameters"]),
        "alpha_per_test": alpha,
        "bias_limit_sigma": bias,
        "bias_limit_check": float(norm.ppf(1.0 - alpha / 2.0)),
        "perfect fitter, z ~ N(0, 1): fraction passing every test": {},
        "errors underestimated by 30 %: fraction passing every test": {},
    }
    for name, sizes in SIZES.items():
        out["perfect fitter, z ~ N(0, 1): fraction passing every test"][name] = pass_rates(
            sizes, 1.0, args.trials, cfg
        )
        out["errors underestimated by 30 %: fraction passing every test"][name] = pass_rates(
            sizes, UNDERESTIMATED, args.trials, cfg
        )
    pilot = campaign_dir(load_config("selection")["sample"]["name"])
    (pilot / "gate_tolerance.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
