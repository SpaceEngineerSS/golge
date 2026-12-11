"""The exploratory campaign: target draw and header lookups through the indexed path.

Rules and numbers are in ``configs/exploratory.toml``. Nothing here is a
validated result: every table of the campaign carries the campaign label.
"""

import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.select import SectorDates, baseline_days
from golge.config import load_config

HEADER_COLUMNS = ["tic_id", "sector", "camera", "ccd", "obsid", "tmag"]
CAMPAIGN_ENV = "GOLGE_CAMPAIGN"
PREVIEW_TAG_ENV = "GOLGE_PREVIEW_TAG"


def campaign_config(name: str | None = None) -> dict[str, Any]:
    """Return the configuration of one exploratory campaign.

    ``name``, else the environment variable ``GOLGE_CAMPAIGN``, else
    ``[campaign] default``. The result holds ``campaign`` (``name`` and
    ``label``), ``field`` (the campaign's ``[fields.<name>]`` table) and the
    shared ``targets``, ``bases``, ``review``, ``flags`` and ``triage`` tables.

    Raises
    ------
    KeyError
        If the campaign has no field table.
    """
    cfg = load_config("exploratory")
    chosen = name or os.environ.get(CAMPAIGN_ENV) or str(cfg["campaign"]["default"])
    if chosen not in cfg["fields"]:
        msg = f"no [fields.{chosen}] in configs/exploratory.toml"
        raise KeyError(msg)
    return {
        "campaign": {"name": chosen, "label": str(cfg["campaign"]["label"])},
        "field": dict(cfg["fields"][chosen]),
        "targets": dict(cfg["targets"]),
        "bases": dict(cfg["bases"]),
        "review": dict(cfg["review"]),
        "flags": {k: dict(v) for k, v in cfg["flags"].items()},
        "triage": {k: dict(v) for k, v in cfg["triage"].items()},
    }


def regular_sectors(sectors: Sequence[int], non_regular: Sequence[int]) -> list[int]:
    """Return the sectors of a field without the non-regular entries of the sector table.

    non_regular is configs/selection.toml [baseline] non_regular_sectors
    (1751: the 3I/ATLAS observations of 2026 Jan 15-22, a week of data that is
    not a survey sector; excluded from baselines since Phase 1b). The field
    query (TESScut) and the bulk-script pages list such entries like sectors,
    so the indexed path drops them here.
    """
    skip = {int(s) for s in non_regular}
    return sorted(int(s) for s in sectors if int(s) not in skip)


def novelty_columns(
    tce_sectors: Sequence[int],
    tess_spoc_sectors: Sequence[int],
    hawthorn_sectors: Sequence[int],
    *,
    in_hawthorn: bool,
) -> dict[str, bool]:
    """Return the first-look novelty tags of one TCE (ADR 0001, axes 3 and 4).

    ``event_outside_hawthorn_sectors``: one of the TCE's sectors is not among
    the sectors Hawthorn et al. (2024) used (axis 3 at the level of the
    event: a baseline they could not have). ``star_has_tess_spoc``: the star
    has a TESS-SPOC light curve at all, the product of their sample.
    ``star_in_hawthorn_sample``: it has one in a sector they used, or is one
    of their candidates, so their search could have covered it.
    """
    used = {int(s) for s in hawthorn_sectors}
    spoc = {int(s) for s in tess_spoc_sectors}
    return {
        "event_outside_hawthorn_sectors": any(int(s) not in used for s in tce_sectors),
        "star_has_tess_spoc": bool(spoc),
        "star_in_hawthorn_sample": bool(in_hawthorn or (spoc & used)),
    }


def ring_points(
    ra_deg: float, dec_deg: float, radius_deg: float, n: int
) -> list[tuple[float, float]]:
    """Return the field centre and ``n`` points on the circle of ``radius_deg`` around it."""
    from astropy import units as u  # noqa: PLC0415
    from astropy.coordinates import SkyCoord  # noqa: PLC0415

    centre = SkyCoord(ra_deg, dec_deg, unit="deg")
    points = [(float(ra_deg), float(dec_deg))]
    for angle in np.arange(n) * (360.0 / n):
        spot = centre.directional_offset_by(angle * u.deg, radius_deg * u.deg)
        points.append((float(spot.ra.deg), float(spot.dec.deg)))
    return points


def evaluate(  # noqa: PLR0913 - the field table and what each test reads
    tic: pd.DataFrame,
    *,
    tic_filter: Mapping[str, Any],
    short: Mapping[int, Sequence[int]],
    excluded: set[int],
    sectors: Mapping[int, Sequence[int]],
    dates: SectorDates,
    min_days: float,
) -> pd.DataFrame:
    """Return one row per TIC star of the field with the reason it is not eligible, if any.

    ``tic`` holds the TIC rows of the field in the target magnitude range;
    ``short`` each star's short-cadence sectors from the official target
    lists; ``excluded`` the stars held out (validation stars, basis and
    retention stars); ``sectors`` each star's sectors with a QLP or
    TESS-SPOC light curve in the indexes. The tests are applied in this
    order and the first that fails is the reason: the TIC filter of
    ``configs/selection.toml``, FFI-only, held out, a light curve at all, a
    baseline of at least ``min_days`` between light-curve sectors.
    """
    rows = []
    for raw in tic.to_dict("records"):
        tic_id = int(raw["ID"])
        lumclass = None if pd.isna(raw["lumclass"]) else str(raw["lumclass"])
        disposition = "" if pd.isna(raw["disposition"]) else str(raw["disposition"])
        lc = sorted(int(s) for s in sectors.get(tic_id, ()))
        baseline = baseline_days(lc, dates)
        if str(raw["objType"]) != tic_filter["obj_type"] or disposition in set(
            tic_filter["exclude_dispositions"]
        ):
            reason = "not a usable TIC star"
        elif lumclass in set(tic_filter["exclude_lumclass"]):
            reason = "excluded luminosity class"
        elif short.get(tic_id):
            reason = "not FFI-only"
        elif tic_id in excluded:
            reason = "held out (validation, basis or retention star)"
        elif not lc:
            reason = "no QLP or TESS-SPOC light curve"
        elif baseline < min_days:
            reason = "light curves in one season only"
        else:
            reason = ""
        rows.append(
            {
                "tic_id": tic_id,
                "ra_deg": float(raw["ra"]),
                "dec_deg": float(raw["dec"]),
                "tmag": float(raw["Tmag"]),
                "teff_k": None if pd.isna(raw["Teff"]) else float(raw["Teff"]),
                "lumclass": lumclass,
                "short_cadence_sectors": [int(s) for s in short.get(tic_id, ())],
                "ffi_only": not short.get(tic_id),
                "lc_sectors": lc,
                "baseline_days": float(baseline),
                "flag": tic_filter["flag_missing_lumclass"] if lumclass is None else "",
                "reason": reason,
            }
        )
    return pd.DataFrame(rows)


def draw(evaluated: pd.DataFrame, n: int, seed: int) -> pd.Series:
    """Return the ``selected`` column: ``n`` eligible stars drawn at random, or all if fewer.

    The eligible stars are shuffled in TIC order with ``seed``, so the draw
    does not depend on the order of the table.
    """
    eligible = sorted(int(t) for t in evaluated.loc[evaluated["reason"] == "", "tic_id"])
    order = np.random.default_rng(seed).permutation(len(eligible))
    chosen = {eligible[i] for i in order[:n]}
    return evaluated["tic_id"].astype(int).isin(chosen)


def placements(segments: pd.DataFrame) -> list[list[int]]:
    """Return the sorted (sector, camera, CCD) of a star's light curves, from their headers."""
    keys = {
        (int(r["sector"]), int(r["camera"]), int(r["ccd"])) for r in segments.to_dict("records")
    }
    return [list(k) for k in sorted(keys)]


def header_lookup(
    rows: pd.DataFrame,
    path: Path,
    fetch: Callable[[str], str],
    read: Callable[[str], tuple[int, int, int, int, float]],
    connections: int,
) -> pd.DataFrame:
    """Return (tic_id, sector, camera, ccd) of indexed QLP files from their headers.

    The indexed counterpart of ``golge.cotrend.sample.header_ccds``: ``rows``
    holds tic_id, sector and obsid, where obsid is the file's URL on its
    bulk-script line. ``fetch(url)`` returns the cached file's path
    (downloading it if needed) and ``read(path)`` its header placement
    (TIC, sector, camera, CCD, Tmag). Results are appended to ``path``, so the
    step resumes. A file that cannot be fetched gets camera = ccd = -1.

    Raises
    ------
    ValueError
        If a header names another TIC or sector than its index row.
    """
    done = pd.read_parquet(path) if path.is_file() else pd.DataFrame(columns=HEADER_COLUMNS)
    seen = set(done["obsid"].astype(str)) if len(done) else set()
    todo = rows[~rows["obsid"].astype(str).isin(seen)].drop_duplicates("obsid")

    def one(url: str) -> tuple[int, int, int, int, float] | None:
        try:
            return read(fetch(url))
        except (OSError, RuntimeError):
            return None

    found = []
    if len(todo):
        urls = [str(u) for u in todo["obsid"]]
        with ThreadPoolExecutor(max_workers=max(1, connections)) as pool:
            headers = list(pool.map(one, urls))
        for want_tic, want_sector, url, header in zip(
            todo["tic_id"].tolist(), todo["sector"].tolist(), urls, headers, strict=True
        ):
            camera = ccd = -1
            tmag = float("nan")
            if header is not None:
                tic, sector, camera, ccd, tmag = header
                if (tic, sector) != (int(want_tic), int(want_sector)):
                    msg = f"{url}: header TIC {tic} sector {sector} != the index row's"
                    raise ValueError(msg)
            found.append(
                {
                    "tic_id": int(want_tic),
                    "sector": int(want_sector),
                    "camera": camera,
                    "ccd": ccd,
                    "obsid": url,
                    "tmag": tmag,
                }
            )
    table = pd.concat([done, pd.DataFrame(found, columns=HEADER_COLUMNS)], ignore_index=True)
    if found:
        partial = path.with_name(path.name + ".partial")
        table.to_parquet(partial, index=False)
        partial.replace(path)
    wanted = set(rows["obsid"].astype(str))
    return pd.DataFrame(
        table[table["obsid"].astype(str).isin(wanted)][["tic_id", "sector", "camera", "ccd"]]
    )


def set_aside(promoted_per_star: Mapping[int, int], max_promoted: int) -> set[int]:
    """Return the stars with more than ``max_promoted`` promoted TCEs (not reviewed one by one)."""
    return {int(t) for t, n in promoted_per_star.items() if int(n) > int(max_promoted)}


MAD_TO_SIGMA = 1.4826
MEDIAN_ERROR_FACTOR = 1.2533  # standard error of a median over that of a mean (normal noise)


def cross_product_sign(
    time: np.ndarray,
    flux: np.ndarray,
    t0: float,
    duration_days: float,
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return whether a second product of the event's sector dims at the event.

    A report flag ([flags.cross_product_sign]); the search does not see it.
    ``time`` and ``flux`` are the unflagged cadences of the star's other
    product in the event's sector. The dimming is the median of the cadences
    between one and ``1 + side_durations`` durations from the event minus the
    median of the cadences within half a duration of it, in units of its
    error (the robust scatter of the side cadences over the number of
    cadences in the event).

    Returns ``state`` ("covered" or "not covered": fewer than ``min_points``
    cadences in the event or beside it), ``sigma`` (the dimming in units of
    its error; negative for a brightening) and ``flag`` (covered, and no
    dimming of at least ``min_sigma``).
    """
    offset = np.abs(np.asarray(time, dtype=float) - float(t0))
    values = np.asarray(flux, dtype=float)
    finite = np.isfinite(values)
    inside = finite & (offset <= 0.5 * duration_days)
    beside = (
        finite
        & (offset >= duration_days)
        & (offset <= (1.0 + float(cfg["side_durations"])) * duration_days)
    )
    need = int(cfg["min_points"])
    if inside.sum() < need or beside.sum() < need:
        return {"state": "not covered", "sigma": float("nan"), "flag": False}
    level = float(np.median(values[beside]))
    scatter = MAD_TO_SIGMA * float(np.median(np.abs(values[beside] - level)))
    error = MEDIAN_ERROR_FACTOR * scatter / np.sqrt(inside.sum())
    dimming = level - float(np.median(values[inside]))
    sigma = dimming / error if error > 0 else float(np.sign(dimming)) * float("inf")
    return {
        "state": "covered",
        "sigma": float(sigma),
        "flag": bool(sigma < float(cfg["min_sigma"])),
    }


def flux_background_correlation(  # noqa: PLR0913, PLR0917 - three arrays of one product, the event and the levels
    time: np.ndarray,
    flux: np.ndarray,
    background: np.ndarray,
    t0: float,
    duration_days: float,
    cfg: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the correlation of flux with background around an event, and its flag.

    A report flag ([flags.flux_background_correlation]); the search does not
    see it. ``time``, ``flux`` and ``background`` are the unflagged cadences
    of the event's own product; the Pearson correlation is taken over the
    cadences within ``window_durations`` durations of the event.

    Returns ``state`` ("measured" or "not measured": fewer than
    ``min_points`` cadences, or a constant or missing background),
    ``correlation`` and ``flag`` (measured, and the absolute correlation at
    least ``min_abs_correlation``).
    """
    values = np.asarray(flux, dtype=float)
    level = np.asarray(background, dtype=float)
    near = (
        (
            np.abs(np.asarray(time, dtype=float) - float(t0))
            <= float(cfg["window_durations"]) * duration_days
        )
        & np.isfinite(values)
        & np.isfinite(level)
    )
    missing = {"state": "not measured", "correlation": float("nan"), "flag": False}
    if near.sum() < int(cfg["min_points"]):
        return missing
    if np.ptp(level[near]) == 0 or np.ptp(values[near]) == 0:
        return missing
    r = float(np.corrcoef(values[near], level[near])[0, 1])
    return {
        "state": "measured",
        "correlation": r,
        "flag": bool(abs(r) >= float(cfg["min_abs_correlation"])),
    }


def event_flags(
    points: pd.DataFrame,
    chosen: Mapping[int, str],
    epochs: Sequence[float],
    duration_days: float,
    cfg: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Return the two report flags of a TCE from its star's fetched points.

    ``points`` is the star's points table (every product), ``chosen`` the
    product searched in each sector, ``epochs`` the TCE's event times (one
    for a single event, two for a duo, the first for a periodic TCE). Each
    epoch is looked up in the sector whose searched product has a cadence
    within a duration of it. Over the epochs: ``cross_product_sign`` is set
    when any covered epoch is flagged and ``cross_product_sigma`` is the
    smallest dimming; ``flux_background_flag`` is set when any measured epoch
    is flagged and ``flux_background_correlation`` is the correlation of the
    largest absolute value. ``cross_product_state`` is "covered" or "not
    covered", ``flux_background_state`` "measured" or "not measured".
    """
    clean = points[(points["quality"] == 0) & np.isfinite(points["flux_norm"])]
    signs, correlations = [], []
    for t0 in epochs:
        near = clean[np.abs(clean["time_btjd"] - float(t0)) <= duration_days]
        sectors = [int(s) for s in near["sector"].unique() if chosen.get(int(s)) is not None]
        for sector in sectors:
            part = clean[clean["sector"] == sector]
            own = part[part["source_product"] == chosen[sector]]
            other = part[part["source_product"] != chosen[sector]]
            if len(other):
                signs.append(
                    cross_product_sign(
                        other["time_btjd"].to_numpy(),
                        other["flux_norm"].to_numpy(),
                        float(t0),
                        duration_days,
                        cfg["cross_product_sign"],
                    )
                )
            correlations.append(
                flux_background_correlation(
                    own["time_btjd"].to_numpy(),
                    own["flux_norm"].to_numpy(),
                    own["background"].to_numpy(),
                    float(t0),
                    duration_days,
                    cfg["flux_background_correlation"],
                )
            )
    covered = [r for r in signs if r["state"] == "covered"]
    measured = [r for r in correlations if r["state"] == "measured"]
    strongest = max(measured, key=lambda r: abs(r["correlation"]), default=None)
    return {
        "cross_product_state": "covered" if covered else "not covered",
        "cross_product_sigma": min((r["sigma"] for r in covered), default=float("nan")),
        "cross_product_sign": any(r["flag"] for r in covered),
        "flux_background_state": "measured" if measured else "not measured",
        "flux_background_correlation": strongest["correlation"] if strongest else float("nan"),
        "flux_background_flag": any(r["flag"] for r in measured),
    }


RSUN_IN_RJUP = 9.7318  # 695,700 km / 71,492 km (IAU 2015 nominal solar and equatorial Jovian radii)


def edge_distance(time: np.ndarray, t0: float, gap_days: float) -> float:
    """Return the days from an event to the nearest edge of its segment's data.

    ``time`` holds the unflagged cadences of one product in one sector. An
    edge is the first cadence, the last cadence, or either side of a gap
    longer than ``gap_days``. An event outside the data or inside a gap is at
    distance 0; with no cadence at all the distance is 0.
    """
    ordered = np.sort(np.asarray(time, dtype=float))
    ordered = ordered[np.isfinite(ordered)]
    if ordered.size == 0:
        return 0.0
    jumps = np.flatnonzero(np.diff(ordered) > gap_days)
    starts = np.concatenate([ordered[:1], ordered[jumps + 1]])
    ends = np.concatenate([ordered[jumps], ordered[-1:]])
    inside = (starts <= t0) & (t0 <= ends)
    if not inside.any():
        return 0.0
    return float(min(t0 - starts[inside][0], ends[inside][0] - t0))


def bad_flux_fraction(quality: np.ndarray, flux: np.ndarray, floor: float) -> float:
    """Return the share of a segment's unflagged cadences whose flux is unusable.

    Of the cadences with quality 0, those whose normalised flux is not a
    number or is at or below ``floor``. NaN when no cadence is unflagged.
    """
    values = np.asarray(flux, dtype=float)[np.asarray(quality) == 0]
    if values.size == 0:
        return float("nan")
    return float(np.mean(~(values > floor)))


def event_triage(
    points: pd.DataFrame,
    chosen: Mapping[int, str],
    epochs: Sequence[float],
    duration_days: float,
    cfg: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Return the edge and bad-flux triage columns of a TCE ([triage]; report only).

    Over the TCE's epochs, each in the sector whose searched product has a
    cadence within a day and a duration of it: ``edge_days`` is the smallest
    distance to a sector start, a sector end or a gap, and ``triage_edge`` is
    set when it is below ``[triage.edge] edge_days`` plus half a duration (an
    epoch with no such sector counts as distance 0). ``min_flux`` is the
    smallest unflagged normalised flux of those segments and
    ``bad_flux_fraction`` the largest share of their unflagged cadences whose
    flux is not a number or at or below ``[triage.bad_flux] floor``
    (:func:`bad_flux_fraction`); ``triage_bad_flux`` is set when that share
    reaches ``[triage.bad_flux] max_fraction``.
    """
    unflagged = points[points["quality"] == 0]
    clean = unflagged[np.isfinite(unflagged["flux_norm"])]
    reach = 1.0 + duration_days
    floor = float(cfg["bad_flux"]["floor"])
    distances, minima, shares = [], [], []
    for t0 in epochs:
        near = clean[np.abs(clean["time_btjd"] - float(t0)) <= reach]
        sectors = [
            int(s)
            for s in near["sector"].unique()
            if chosen.get(int(s)) is not None
            and (near.loc[near["sector"] == s, "source_product"] == chosen[int(s)]).any()
        ]
        if not sectors:
            distances.append(0.0)
        for sector in sectors:
            own = clean[(clean["sector"] == sector) & (clean["source_product"] == chosen[sector])]
            distances.append(
                edge_distance(
                    own["time_btjd"].to_numpy(), float(t0), float(cfg["edge"]["gap_days"])
                )
            )
            minima.append(float(own["flux_norm"].min()))
            whole = unflagged[
                (unflagged["sector"] == sector) & (unflagged["source_product"] == chosen[sector])
            ]
            shares.append(
                bad_flux_fraction(whole["quality"].to_numpy(), whole["flux_norm"].to_numpy(), floor)
            )
    edge = min(distances, default=0.0)
    lowest = min(minima, default=float("nan"))
    share = max(shares, default=float("nan"))
    return {
        "edge_days": edge,
        "triage_edge": bool(edge < float(cfg["edge"]["edge_days"]) + 0.5 * duration_days),
        "min_flux": lowest,
        "bad_flux_fraction": share,
        "triage_bad_flux": bool(share >= float(cfg["bad_flux"]["max_fraction"])),
    }


def companion_radius_rjup(depth: float, radius_rsun: float) -> float:
    """Return sqrt(depth) x stellar radius in Jupiter radii (NaN when either is missing).

    A lower limit for a real transit or eclipse: no limb darkening, no
    dilution, a dark companion and a full (not grazing) event are assumed.
    """
    if not (np.isfinite(depth) and np.isfinite(radius_rsun)) or depth <= 0 or radius_rsun <= 0:
        return float("nan")
    return float(np.sqrt(depth) * radius_rsun * RSUN_IN_RJUP)


def distinct_events(epochs: Sequence[float], separation_days: float) -> int:
    """Return the number of event times further than ``separation_days`` from one another."""
    count, last = 0, -np.inf
    for t0 in sorted(float(t) for t in epochs if np.isfinite(t)):
        if t0 - last > separation_days:
            count += 1
        last = t0
    return count


def coincidence(
    star: int,
    t0: float,
    tolerance_days: float,
    events: Sequence[tuple[int, float]],
    span_days: float,
) -> tuple[int, float]:
    """Return how many other stars have an event at the same time, and how many are expected.

    ``events`` holds (star, event time) for the single-event detections of
    the stars of one CCD-sector. The count is the number of stars other than
    ``star`` with a detection within ``tolerance_days`` of ``t0``. The
    expected number is what detections placed uniformly over the
    ``span_days`` of the sector would give: the sum over the other stars of
    min(1, k x 2 x tolerance / span) for a star with k detections.
    """
    per_star: dict[int, int] = {}
    hits: set[int] = set()
    for other, when in events:
        if int(other) == star:
            continue
        per_star[int(other)] = per_star.get(int(other), 0) + 1
        if abs(float(when) - t0) <= tolerance_days:
            hits.add(int(other))
    share = 2.0 * tolerance_days / span_days if span_days > 0 else 1.0
    return len(hits), float(sum(min(1.0, k * share) for k in per_star.values()))


def same_time_triage(
    coincidences: Sequence[tuple[int, float]], cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Return the same-time columns of a TCE from its events' coincidences ([triage.same_time]).

    ``coincidences`` holds one :func:`coincidence` result per event of the
    TCE; the one with the largest count over its expected number is reported.
    ``triage_same_time`` is set when it counts at least ``min_other_stars``
    other stars and at least ``min_ratio`` times the expected number.
    """
    count, expected = max(
        coincidences, key=lambda c: (c[0] / max(c[1], 1e-9), c[0]), default=(0, 0.0)
    )
    # The excess over the expected number in units of its Poisson scatter; a
    # column, and the level of the proposed rule [triage.same_time_excess].
    excess = (count - expected) / np.sqrt(expected) if expected > 0 else float("nan")
    return {
        "same_time_stars": int(count),
        "same_time_expected": float(expected),
        "same_time_sigma": float(excess),
        "triage_same_time": bool(
            count >= int(cfg["min_other_stars"]) and count >= float(cfg["min_ratio"]) * expected
        ),
    }


TRIAGE_REASONS = (
    ("set_aside", "many TCEs"),
    ("triage_repeating", "repeating events"),
    ("triage_bad_flux", "bad flux"),
    ("triage_edge", "edge"),
    ("triage_same_time", "same time on other stars"),
    ("triage_stellar_depth", "stellar depth"),
    ("cross_product_sign", "second product shows no dimming"),
    ("flux_background_flag", "flux follows background"),
)


# The rules written after campaigns 4 to 6 (2026-12-11): (column, text,
# table of [triage]). Each is a column of every triage table; it counts
# towards "survives" only when its table says ``adopted = true``, which a rule
# earns by the measurement of docs/reports/p3-triage-recovery.md.
PROPOSED_REASONS = (
    ("triage_background_excursion", "background excursion at the event", "background_excursion"),
    ("triage_overshoot", "overshoot after the event", "overshoot"),
    ("triage_adjacent_brightening", "brightening beside the event", "adjacent_brightening"),
    ("triage_same_time_excess", "same-time excess", "same_time_excess"),
    ("triage_no_basis", "sector searched without a basis", "no_basis"),
)


def active_reasons(cfg: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    """Return the (column, text) of the rules in force: the first ones and the adopted ones.

    ``cfg`` is the ``[triage]`` table.
    """
    adopted = tuple(
        (column, text)
        for column, text, table in PROPOSED_REASONS
        if bool(cfg.get(table, {}).get("adopted", False))
    )
    return (*TRIAGE_REASONS, *adopted)


def triage_reasons(
    row: Mapping[str, Any], reasons: Sequence[tuple[str, str]] = TRIAGE_REASONS
) -> list[str]:
    """Return the triage rules a TCE's report row fails, in the order of ``reasons``."""
    return [text for column, text in reasons if bool(row.get(column, False))]


def preview_dir(name: str) -> Path:
    """Return the report directory of a campaign: ``<data>/previews/<name>``.

    With the environment variable ``GOLGE_PREVIEW_TAG`` set to a tag, the
    directory is ``<data>/previews/<name>@<tag>``: a second first look and
    triage of a finished campaign (scripts/p3_campaign_retriage.sh) is
    written beside the first and never over it.
    """
    from golge.paths import data_dir  # noqa: PLC0415

    tag = os.environ.get(PREVIEW_TAG_ENV, "").strip()
    return data_dir() / "previews" / (f"{name}@{tag}" if tag else name)
