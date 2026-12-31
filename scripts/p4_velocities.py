"""What the Gaia DR4 epoch velocities say about a companion's mass (docs/reports/p4-velocities.md).

Usage: python scripts/p4_velocities.py fetch|test|stars [<workers>]

The stars are not named in the repository: they stand in
``<data>/previews/velocities/stars.json``, a list of objects with ``tic_id``,
``source`` (Gaia DR4), ``mass``, ``mass_error`` (solar), ``t0_btjd``,
``period`` (days, or null when unknown) and ``quiet`` (true for the stars
whose epochs give V4 its noise).

- ``fetch``: every star's epochs, ``epochs/<TIC>.csv`` (asked once).
- ``test``: V4, ``test.json``.
- ``stars``: V1 to V3 on every star, ``result.json``; refuses until V4 is passed.
"""

import contextlib
import io
import json
import math
import sys
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from golge.campaign.explore import preview_dir
from golge.data.atomic import write_text

if TYPE_CHECKING:
    from pathlib import Path

LABEL = "exploratory, validation incomplete; written after a first look at the velocities"
GAIA_TO_BTJD = 2455197.5 - 2457000.0
MIN_EPOCHS, FAR_KMS, FAR_MADS = 8, 30.0, 5.0
MAX_MASS, STAR_MASS, PLANET_MASS = 400.0, 80.0, 13.0
ECC_BETA = (0.867, 3.03)
JITTERS = np.geomspace(0.05, 20.0, 16)
MIN_EVIDENCE = math.log(1000.0)
DRAWS, CHUNK = 60_000, 4_000
PERIODS = np.geomspace(10.0, 1000.0, 40)
SEED, EACH, TEST_PERIODS, MAX_WRONG = 20270105, 150, (10.0, 60.0), 3
G_SI, MSUN, MJUP = 6.6743e-11, 1.98841e30, 1.89813e27
A_STAR, NOT_A_STAR, PLANET, OPEN = "a star", "not a star", "mass of a planet", "open"


@dataclass(frozen=True, slots=True)
class Epochs:
    """Velocities of one star (km/s) at their times (BTJD), and how many epochs were left out."""

    time: np.ndarray
    rv: np.ndarray
    error: np.ndarray
    left_out: int


def cleaned(time: np.ndarray, rv: np.ndarray, error: np.ndarray) -> Epochs:
    """Leave out the epochs far from the median (V1)."""
    good = np.isfinite(rv) & np.isfinite(error) & (error > 0)
    time, rv, error = time[good], rv[good], error[good]
    apart = np.abs(rv - np.median(rv))
    near = apart <= max(FAR_KMS, FAR_MADS * 1.4826 * float(np.median(apart)))
    return Epochs(time[near], rv[near], error[near], int((~near).sum()))


def semi_amplitude(mass: np.ndarray, star: np.ndarray, period: float, e: np.ndarray) -> np.ndarray:
    """Return K (km/s) of a star (solar masses) with a companion (Jupiter masses) seen edge-on."""
    m2, total = mass * MJUP, star * MSUN + mass * MJUP
    k = (2 * math.pi * G_SI / (period * 86400.0)) ** (1 / 3) * m2 / total ** (2 / 3)
    out: np.ndarray = k / np.sqrt(1 - e**2) / 1e3
    return out


def motion(time: np.ndarray, t0: float, period: float, e: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Return the velocity over K of orbits (rows) at the times (columns), in transit at ``t0``."""
    e, w = e[:, None], w[:, None]
    f0 = 0.5 * math.pi - w
    ecc0 = 2 * np.arctan2(np.sqrt(1 - e) * np.sin(f0 / 2), np.sqrt(1 + e) * np.cos(f0 / 2))
    mean = ecc0 - e * np.sin(ecc0) + 2 * math.pi * (time[None, :] - t0) / period
    mean = np.mod(mean + math.pi, 2 * math.pi) - math.pi
    ecc = mean + e * np.sign(np.sin(mean)) * 0.85
    for _ in range(30):
        step = (ecc - e * np.sin(ecc) - mean) / (1 - e * np.cos(ecc))
        ecc = ecc - np.clip(step, -1.0, 1.0)
    f = 2 * np.arctan2(np.sqrt(1 + e) * np.sin(ecc / 2), np.sqrt(1 - e) * np.cos(ecc / 2))
    out: np.ndarray = np.cos(w + f) + e * np.cos(w)
    return out


def log_likelihood(rv: np.ndarray, error: np.ndarray, model: np.ndarray) -> np.ndarray:
    """Return ln L of every model (rows), the mean velocity and the extra scatter marginalised."""
    left = rv[None, :] - model
    each = []
    for jitter in JITTERS:
        weight = 1 / (error**2 + jitter**2)
        total = weight.sum()
        mean = left @ weight / total
        chi2 = ((left - mean[:, None]) ** 2) @ weight
        each.append(0.5 * np.log(weight).sum() - 0.5 * math.log(total) - 0.5 * chi2)
    stack = np.array(each)
    top = stack.max(axis=0)
    out: np.ndarray = top + np.log(np.exp(stack - top).mean(axis=0))
    return out


def judge(
    epochs: Epochs, t0: float, period: float, star: tuple[float, float], seed: int
) -> dict[str, Any]:
    """Run V2 and V3 at one period."""
    rng = np.random.default_rng(seed)
    mass = np.sort(rng.uniform(0.0, MAX_MASS, DRAWS))
    e, w = rng.beta(*ECC_BETA, DRAWS), rng.uniform(0.0, 2 * math.pi, DRAWS)
    e = np.minimum(e, 0.95)
    host = np.clip(rng.normal(*star, DRAWS), 0.1 * star[0], None)
    k = semi_amplitude(mass, host, period, e)
    parts = [
        log_likelihood(
            epochs.rv,
            epochs.error,
            k[i : i + CHUNK, None]
            * motion(epochs.time, t0, period, e[i : i + CHUNK], w[i : i + CHUNK]),
        )
        for i in range(0, DRAWS, CHUNK)
    ]
    like = np.concatenate(parts)
    flat = float(log_likelihood(epochs.rv, epochs.error, np.zeros((1, len(epochs.rv))))[0])
    weight = np.exp(like - like.max())
    share = np.cumsum(weight) / weight.sum()
    low, p95, high = (float(np.interp(q, share, mass)) for q in (0.003, 0.95, 0.997))
    evidence = float(like.max() + math.log(weight.mean()) - flat)
    if low > STAR_MASS and evidence > MIN_EVIDENCE:
        says = A_STAR
    elif high < STAR_MASS:
        says = PLANET if p95 < PLANET_MASS else NOT_A_STAR
    else:
        says = OPEN
    return {
        "period": period,
        "says": says,
        "mass_p0_3": low,
        "mass_median": float(np.interp(0.5, share, mass)),
        "mass_p95": p95,
        "mass_p99_7": high,
        "ln_evidence_over_constant": evidence,
        "effective_draws": float(weight.sum() ** 2 / (weight**2).sum()),
    }


def read_epochs(tic: int) -> Epochs:
    """Return the cleaned epochs of a star."""
    table = pd.read_csv(preview_dir("velocities") / "epochs" / f"{tic}.csv")
    return cleaned(
        table["obs_time_rv"].to_numpy(dtype=float) + GAIA_TO_BTJD,
        table["radial_velocity"].to_numpy(dtype=float),
        table["radial_velocity_error"].to_numpy(dtype=float),
    )


def listed() -> list[dict[str, Any]]:
    """Return the stars of the private list."""
    path = preview_dir("velocities") / "stars.json"
    stars: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return stars


def fetch() -> None:
    """Ask Gaia for every star's epochs that are not on disk."""
    with contextlib.redirect_stdout(io.StringIO()):
        from astroquery.gaia import Gaia  # noqa: PLC0415 - only this step asks Gaia
    out = preview_dir("velocities") / "epochs"
    out.mkdir(parents=True, exist_ok=True)
    for star in listed():
        path: Path = out / f"{star['tic_id']}.csv"
        if path.is_file():
            continue
        found = Gaia.load_data(
            ids=[int(star["source"])],
            data_release="Gaia DR4",
            retrieval_type="EPOCH_PARAMETERS_RVS_SINGLE",
            data_structure="DATAMODEL_STANDARD",
            format="votable",
        )
        tables = [item.to_table().to_pandas() for items in found.values() for item in items]
        if not tables:
            print(star["tic_id"], "no epochs served", flush=True)
            continue
        columns = ["transit_id", "obs_time_rv", "radial_velocity", "radial_velocity_error"]
        table = pd.concat(tables, ignore_index=True)[columns]
        write_text(path, table.to_csv(index=False))
        print(star["tic_id"], len(table), "epochs", flush=True)


def made_up(
    quiet: Epochs, star: float, mass: float, rng: np.random.Generator
) -> tuple[Epochs, float, float]:
    """Return a quiet star's epochs with a companion's motion, its transit time and period (V4)."""
    period = float(np.exp(rng.uniform(*np.log(TEST_PERIODS))))
    t0 = float(quiet.time.min() + rng.uniform(0.0, period))
    e, w = np.minimum(rng.beta(*ECC_BETA, 1), 0.95), rng.uniform(0.0, 2 * math.pi, 1)
    k = semi_amplitude(np.array([mass]), np.array([star]), period, e)
    order = rng.permutation(len(quiet.rv))
    noise, error = (quiet.rv - quiet.rv.mean())[order], quiet.error[order]
    rv = noise + k[0] * motion(quiet.time, t0, period, e, w)[0]
    return cleaned(quiet.time, rv, error), t0, period


def summary(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Return the numbers of V4 and whether the check may be used."""
    planets = [r for r in rows if r["true_mass"] <= PLANET_MASS]
    stars = [r for r in rows if r["true_mass"] >= STAR_MASS]
    held = sum(r["mass_p95"] >= r["true_mass"] for r in rows)
    called = sum(r["says"] == A_STAR for r in planets)
    missed = sum(r["says"] in {NOT_A_STAR, PLANET} for r in stars)
    return {
        "label": LABEL,
        "systems": len(rows),
        "limit_above_the_true_mass": held,
        "planets_called_a_star": called,
        "stars_called_not_a_star": missed,
        "planets_say": pd.Series([r["says"] for r in planets]).value_counts().to_dict(),
        "stars_say": pd.Series([r["says"] for r in stars]).value_counts().to_dict(),
        "passed": bool(
            len(planets) == len(stars) == EACH
            and held >= 0.9 * len(rows)
            and max(called, missed) <= MAX_WRONG
        ),
    }


def judged(task: tuple[Epochs, float, float, tuple[float, float], int]) -> dict[str, Any]:
    """Run ``judge`` on one task of a pool."""
    return judge(*task)


def test(workers: int) -> None:
    """Run V4."""
    quiet = [(s, read_epochs(int(s["tic_id"]))) for s in listed() if s["quiet"]]
    quiet = [(s, q) for s, q in quiet if len(q.rv) >= MIN_EPOCHS]
    rng = np.random.default_rng(SEED)
    masses, tasks = [], []
    for n in range(2 * EACH):
        star, own = quiet[int(rng.integers(len(quiet)))]
        planet = n % 2 == 0
        mass = float(rng.uniform(*((0.5, PLANET_MASS) if planet else (STAR_MASS, MAX_MASS))))
        host = float(star["mass"])
        epochs, t0, period = made_up(own, host, mass, rng)
        masses.append(mass)
        tasks.append(
            (epochs, t0, period, (host, float(star["mass_error"] or 0.1 * host)), SEED + n)
        )
    rows: list[Mapping[str, Any]] = []
    with ProcessPoolExecutor(workers) as pool:
        for mass, found in zip(masses, pool.map(judged, tasks), strict=True):
            rows.append({"true_mass": mass, **found})
            if len(rows) % 25 == 0:
                print(len(rows), "of", 2 * EACH, flush=True)
    result = {**summary(rows), "rows": rows}
    write_text(preview_dir("velocities") / "test.json", json.dumps(result, indent=1))
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=1))


def one_star(star: Mapping[str, Any], pool: ProcessPoolExecutor) -> dict[str, Any]:
    """Run V1 to V3 on a star of the list."""
    tic = int(star["tic_id"])
    out: dict[str, Any] = {"tic_id": tic}
    if not (preview_dir("velocities") / "epochs" / f"{tic}.csv").is_file():
        return out | {"says": "nothing: no epochs served"}
    epochs = read_epochs(tic)
    out |= {"epochs": len(epochs.rv), "left_out": epochs.left_out}
    if len(epochs.rv) < MIN_EPOCHS:
        return out | {"says": "nothing: too few epochs"}
    out["scatter"], out["median_error"] = (
        float(epochs.rv.std(ddof=1)),
        float(np.median(epochs.error)),
    )
    host = (float(star["mass"]), float(star["mass_error"] or 0.1 * float(star["mass"])))
    if star["period"]:
        return out | judge(epochs, float(star["t0_btjd"]), float(star["period"]), host, SEED)
    t0 = float(star["t0_btjd"])
    grid = list(pool.map(judged, [(epochs, t0, float(p), host, SEED) for p in PERIODS]))
    upto = 0.0
    for row in grid:
        if row["says"] not in {NOT_A_STAR, PLANET}:
            break
        upto = row["period"]
    return out | {"says": "unknown period", "not_a_star_up_to_days": upto, "grid": grid}


def stars(workers: int) -> None:
    """Run every star of the list."""
    test_file = preview_dir("velocities") / "test.json"
    if not (test_file.is_file() and json.loads(test_file.read_text(encoding="utf-8"))["passed"]):
        msg = "the test of V4 has not been passed"
        raise SystemExit(msg)
    rows = []
    with ProcessPoolExecutor(workers) as pool:
        for star in listed():
            row = one_star(star, pool)
            rows.append(row)
            shown = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in row.items()}
            print({k: v for k, v in shown.items() if k != "grid"}, flush=True)
    result = {"label": LABEL, "stars": rows}
    write_text(preview_dir("velocities") / "result.json", json.dumps(result, indent=1))


def main() -> None:
    """Run one step."""
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4  # noqa: PLR2004 - a step and a number
    match sys.argv[1:2]:
        case ["fetch"]:
            fetch()
        case ["test"]:
            test(workers)
        case ["stars"]:
            stars(workers)
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
