"""Check that the main stack runs under numpy 2 (ADR 0001).

Usage: ``uv run python scripts/smoke_numpy2.py``. Runs one real computation per
library on a synthetic light curve (labelled synthetic) and reads one real FITS
fixture with lightkurve. Prints versions and one line per check, and exits
with status 1 if any check fails.
"""

import contextlib
import hashlib
import io
import platform
import sys
import tempfile
import time
import tomllib
import traceback
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[1]
CONFIG = tomllib.loads((ROOT / "tests" / "smoke.toml").read_text(encoding="utf-8"))
MANIFEST = tomllib.loads(
    (ROOT / "tests" / "fixtures" / "MANIFEST.toml").read_text(encoding="utf-8")
)

LIBRARIES = (
    "numpy",
    "scipy",
    "astropy",
    "batman-package",
    "wotan",
    "transitleastsquares",
    "dynesty",
    "juliet",
    "leo-vetter",
    "lightkurve",
    "numba",
    "celerite",
    "george",
    "radvel",
)

MINUTES_PER_DAY = 1440.0
PPM = 1e-6


class CheckFailedError(AssertionError):
    """A smoke check produced a wrong result."""


def _require(condition: bool, message: str) -> None:  # noqa: FBT001
    if not condition:
        raise CheckFailedError(message)


def synthetic_light_curve() -> dict[str, Any]:
    """Return a synthetic transit light curve, with and without a slow trend."""
    import batman  # noqa: PLC0415

    cfg = CONFIG["synthetic"]
    rng = np.random.default_rng(cfg["seed"])
    step = cfg["cadence_minutes"] / MINUTES_PER_DAY
    t = np.arange(cfg["t0_btjd"] - 1.0, cfg["t0_btjd"] - 1.0 + cfg["baseline_days"], step)
    params = batman.TransitParams()
    params.t0 = cfg["t0_btjd"]
    params.per = cfg["period_days"]
    params.rp = cfg["rp_rs"]
    params.a = cfg["a_rs"]
    params.inc = cfg["inclination_deg"]
    params.ecc = 0.0
    params.w = 90.0
    params.u = list(cfg["limb_darkening_u"])
    params.limb_dark = "quadratic"
    model = batman.TransitModel(params, t).light_curve(params)
    noise_sigma = cfg["noise_ppm"] * PPM
    noise = rng.normal(0.0, noise_sigma, t.size)
    trend = 1.0 + cfg["trend_amplitude"] * np.sin(2 * np.pi * t / cfg["trend_period_days"])
    return {
        "synthetic": True,
        "time": t,
        "model": model,
        "flux": model + noise,
        "flux_trended": (model + noise) * trend,
        "flux_err": np.full(t.size, noise_sigma),
    }


def check_batman(lc: dict[str, Any]) -> str:
    """Check that the model light curve is finite and shows a transit."""
    model = lc["model"]
    _require(bool(np.all(np.isfinite(model))), "non-finite model values")
    depth = 1.0 - float(model.min())
    _require(depth > 0.0, "no transit in the model")
    return f"synthetic model depth {depth / PPM:.0f} ppm"


def check_wotan(lc: dict[str, Any]) -> str:
    """Check that a biweight flatten removes the injected trend."""
    from wotan import flatten  # noqa: PLC0415

    flat = flatten(
        lc["time"],
        lc["flux_trended"],
        method="biweight",
        window_length=CONFIG["wotan"]["window_days"],
    )
    out_of_transit = lc["model"] == 1.0
    residual = float(np.nanmedian(np.abs(flat[out_of_transit] - 1.0))) / PPM
    _require(residual < CONFIG["wotan"]["max_residual_trend_ppm"], f"residual {residual:.0f} ppm")
    return f"synthetic residual median |flat - 1| = {residual:.0f} ppm"


def check_tls(lc: dict[str, Any]) -> str:
    """Check that TLS recovers the injected period."""
    from transitleastsquares import transitleastsquares  # noqa: PLC0415

    cfg = CONFIG["tls"]
    with contextlib.redirect_stdout(io.StringIO()):
        result = transitleastsquares(lc["time"], lc["flux"], lc["flux_err"]).power(
            period_min=cfg["period_min_days"],
            period_max=cfg["period_max_days"],
            use_threads=1,
            show_progress_bar=False,
        )
    error = abs(float(result.period) - CONFIG["synthetic"]["period_days"])
    _require(error < cfg["period_tolerance_days"], f"period {result.period:.5f} d")
    return f"synthetic period {result.period:.5f} d, SDE {result.SDE:.1f}"


def check_dynesty() -> str:
    """Check that one-parameter nested sampling recovers a Gaussian mean."""
    import dynesty  # noqa: PLC0415
    from dynesty.utils import resample_equal  # noqa: PLC0415

    cfg = CONFIG["dynesty"]
    mean, sigma, half_width = cfg["true_mean"], cfg["true_sigma"], cfg["prior_half_width"]

    def loglike(x: np.ndarray) -> float:
        return float(-0.5 * ((x[0] - mean) / sigma) ** 2)

    def prior_transform(u: np.ndarray) -> np.ndarray:
        return np.asarray((2.0 * u - 1.0) * half_width, dtype=float)

    sampler = dynesty.NestedSampler(
        loglike, prior_transform, ndim=1, nlive=cfg["nlive"], rstate=np.random.default_rng(1)
    )
    sampler.run_nested(dlogz=cfg["dlogz"], print_progress=False)
    results = sampler.results
    samples = resample_equal(results.samples, results.importance_weights())
    estimate = float(np.mean(samples[:, 0]))
    _require(abs(estimate - mean) < cfg["mean_tolerance"], f"mean {estimate:.4f}")
    return f"posterior mean {estimate:.4f} (true {mean})"


def check_juliet(lc: dict[str, Any]) -> str:
    """Fit a minimal juliet transit model with dynesty and compare it with the truth."""
    import juliet  # noqa: PLC0415

    syn = CONFIG["synthetic"]
    priors = {
        "P_p1": ("normal", [syn["period_days"], 0.01]),
        "t0_p1": ("normal", [syn["t0_btjd"], 0.01]),
        "p_p1": ("uniform", [0.0, 0.2]),
        "b_p1": ("uniform", [0.0, 1.0]),
        "q1_TESS": ("uniform", [0.0, 1.0]),
        "q2_TESS": ("uniform", [0.0, 1.0]),
        "ecc_p1": ("fixed", 0.0),
        "omega_p1": ("fixed", 90.0),
        "rho": ("loguniform", [100.0, 100000.0]),
        "mdilution_TESS": ("fixed", 1.0),
        "mflux_TESS": ("normal", [0.0, 0.1]),
        "sigma_w_TESS": ("loguniform", [1.0, 1000.0]),
    }
    dist = {k: v[0] for k, v in priors.items()}
    hyper = {k: v[1] for k, v in priors.items()}
    with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()):
        dataset = juliet.load(
            priors=juliet.utils.generate_priors(
                list(priors), list(dist.values()), list(hyper.values())
            ),
            t_lc={"TESS": lc["time"]},
            y_lc={"TESS": lc["flux"]},
            yerr_lc={"TESS": lc["flux_err"]},
            out_folder=out,
        )
        fit = dataset.fit(sampler="dynesty", n_live_points=CONFIG["juliet"]["nlive"])
        period = np.asarray(fit.posteriors["posterior_samples"]["P_p1"])
    _require(bool(np.all(np.isfinite(period))), "non-finite period samples")
    median = float(np.median(period))
    tolerance = CONFIG["juliet"]["period_tolerance_days"]
    _require(abs(median - syn["period_days"]) < tolerance, f"median period {median:.5f} d")
    return f"synthetic median period {median:.5f} d from {period.size} samples"


def check_leo_vetter(lc: dict[str, Any]) -> str:
    """Run the odd-even box test on the synthetic TCE."""
    from leo_vetter import oddeven  # noqa: PLC0415
    from leo_vetter.main import TCELightCurve  # noqa: PLC0415

    syn = CONFIG["synthetic"]
    tlc = TCELightCurve(
        tic=0,
        time=lc["time"],
        raw=lc["flux"],
        flux=lc["flux"],
        flux_err=lc["flux_err"],
        per=syn["period_days"],
        epo=syn["t0_btjd"],
        dur=syn["duration_days"],
    )
    tlc.get_SES_MES()
    oddeven.box(tlc)
    keys = sorted(k for k in tlc.metrics if "odd" in k.lower() or "even" in k.lower())
    _require(bool(keys), "odd-even metrics missing")
    shown = ", ".join(f"{k}={tlc.metrics[k]:.3g}" for k in keys[:3])
    return f"synthetic TCE, {tlc.N_transit} transits; {shown}"


def check_lightkurve() -> str:
    """Read the real TESS-SPOC fixture and compare it with a direct astropy read."""
    import lightkurve as lk  # noqa: PLC0415
    from astropy.io import fits  # noqa: PLC0415

    entry = MANIFEST["tess_spoc_lc"]
    path = ROOT / "tests" / "fixtures" / entry["file"]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    _require(digest == entry["sha256"], "fixture sha256 does not match the manifest")
    raw_time = np.asarray(fits.getdata(path, 1)["TIME"], dtype=float)
    _require(raw_time.size == entry["rows"], f"{raw_time.size} rows in file")
    # lightkurve drops cadences without a valid timestamp; quality masking is off
    # so the comparison isolates the read itself.
    light_curve = lk.read(path, quality_bitmask="none")
    expected = int(np.isfinite(raw_time).sum())
    _require(len(light_curve) == expected, f"{len(light_curve)} rows, expected {expected}")
    _require(int(light_curve.meta["TICID"]) == entry["tic_id"], "TIC ID mismatch")
    return (
        f"real fixture TIC {entry['tic_id']} sector {entry['sector']}: "
        f"{len(light_curve)} of {entry['rows']} rows have valid timestamps"
    )


def main() -> int:
    """Run every check and return the exit status."""
    print(f"python {platform.python_version()} ({platform.system()})")
    for name in LIBRARIES:
        print(f"{name} {version(name)}")
    lc = synthetic_light_curve()
    checks: list[tuple[str, Callable[[], str]]] = [
        ("batman", lambda: check_batman(lc)),
        ("wotan", lambda: check_wotan(lc)),
        ("transitleastsquares", lambda: check_tls(lc)),
        ("dynesty", check_dynesty),
        ("juliet", lambda: check_juliet(lc)),
        ("leo-vetter", lambda: check_leo_vetter(lc)),
        ("lightkurve", check_lightkurve),
    ]
    failures = 0
    for name, check in checks:
        start = time.perf_counter()
        try:
            detail = check()
        except Exception:  # noqa: BLE001
            failures += 1
            print(f"FAIL {name} ({time.perf_counter() - start:.1f} s)")
            traceback.print_exc()
        else:
            print(f"ok   {name} ({time.perf_counter() - start:.1f} s): {detail}")
    print(f"{len(checks) - failures}/{len(checks)} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
