"""Candidate long-period eclipsing binaries among the TCEs the stellar-depth rule removed.

A side report, never a part of the triage: nothing here changes a survivor,
a triage rule or the search. The selection and its levels were fixed
beforehand (``docs/reports/p3-eb-candidates.md``, Part A;
``configs/exploratory.toml [eb_candidates]``). Every quantity is a column of
a campaign's triage table (``scripts/p3_campaign_triage.py``); nothing is
measured again. An event of the list is a candidate until someone checks it.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.explore import distinct_events
from golge.campaign.second_look import flag, with_rules_in_force
from golge.config import load_config

REQUIRED = (
    "tic_id",
    "kind",
    "t0_btjd",
    "t0_2_btjd",
    "duration_days",
    "depth",
    "period_days",
    "set_aside",
    "cross_product_state",
    "cross_product_sigma",
    "cross_product_sign",
    "flux_background_flag",
    "companion_radius_rjup",
    "triage_stellar_depth",
    "triage_edge",
    "triage_repeating",
    "triage_bad_flux",
    "triage_same_time",
    "same_time_stars",
    "same_time_expected",
    "same_time_sigma",
    "triage_overshoot",
    "triage_adjacent_brightening",
    "known_object",
)
# Validation classes of a known binary by its catalogue period.
SHORT, LONG, NO_PERIOD = "at most 20 d", "more than 20 d", "no period"
NO_TCE, ASIDE, ONLY_PERIODIC = (
    "no promoted TCE on the star",
    "the star is set aside",
    "only periodic TCEs",
)


def eb_config() -> dict[str, Any]:
    """Return ``configs/exploratory.toml [eb_candidates]``."""
    return dict(load_config("exploratory")["eb_candidates"])


def star_counts(table: pd.DataFrame, min_period_days: float) -> pd.DataFrame:
    """Return per star its distinct event times and whether it has a short periodic TCE.

    The distinct times are the triage's ``distinct_events_on_star`` where the
    table holds it, otherwise recomputed from the table's TCEs with the
    triage's function (the same inputs, so the same count).
    """
    rows = []
    for tic, group in table.groupby("tic_id", sort=False):
        if "distinct_events_on_star" in group and group["distinct_events_on_star"].notna().all():
            events = int(group["distinct_events_on_star"].iloc[0])
        else:
            times = pd.concat(
                [
                    pd.to_numeric(group["t0_btjd"], errors="coerce"),
                    pd.to_numeric(group["t0_2_btjd"], errors="coerce"),
                ]
            )
            events = distinct_events(
                times.dropna().tolist(), float(pd.to_numeric(group["duration_days"]).max())
            )
        periods = pd.to_numeric(group["period_days"], errors="coerce")
        periodic = group["kind"].astype(str) == "periodic"
        rows.append(
            {
                "tic_id": tic,
                "distinct_events_on_star": events,
                "short_periodic_on_star": bool((periodic & (periods <= min_period_days)).any()),
                "periodic_periods_on_star": " ".join(
                    f"{p:.3f}" for p in periods[periodic].dropna().sort_values()
                ),
            }
        )
    columns = [
        "tic_id",
        "distinct_events_on_star",
        "short_periodic_on_star",
        "periodic_periods_on_star",
    ]
    return pd.DataFrame(rows, columns=columns).set_index("tic_id")


def conditions(
    table: pd.DataFrame, triage: Mapping[str, Any], cfg: Mapping[str, Any]
) -> pd.DataFrame:
    """Return one column of booleans per condition of the selection (A2), in its written order."""
    ready = with_rules_in_force(table, triage)
    for column in (
        "set_aside",
        "triage_stellar_depth",
        "cross_product_sign",
        "flux_background_flag",
    ):
        ready[column] = flag(ready[column])
    stars = star_counts(table, float(cfg["min_period_days"])).reindex(ready["tic_id"])
    dimming = pd.to_numeric(ready["cross_product_sigma"], errors="coerce")
    within = (stars["distinct_events_on_star"].to_numpy() <= int(cfg["max_distinct_events"])) & (
        ~stars["short_periodic_on_star"].astype(bool).to_numpy()
    )
    return pd.DataFrame(
        {
            "a single event or a duo": ready["kind"].astype(str).isin(["single", "duo"]),
            "the stellar-depth rule is set": ready["triage_stellar_depth"],
            "the star is not set aside": ~ready["set_aside"],
            "the second product confirms the event": (
                ready["cross_product_state"].astype(str) == "covered"
            )
            & (dimming >= float(cfg["min_second_product_sigma"])),
            "no adopted artefact rule": ~ready["triage_overshoot"]
            & ~ready["triage_adjacent_brightening"],
            "no other artefact rule": ~ready["triage_bad_flux"]
            & ~ready["cross_product_sign"]
            & ~ready["flux_background_flag"],
            "repeating within a long-period binary": pd.Series(within, index=ready.index),
            "neither the edge rule nor a same-time rule": ~ready["triage_edge"]
            & ~ready["triage_same_time"]
            & ~ready["triage_same_time_excess"],
        },
        index=table.index,
    )


def funnel(passed: pd.DataFrame) -> list[dict[str, Any]]:
    """Return, per condition in order, how many TCEs pass it and how many are left after it."""
    left = pd.Series(data=True, index=passed.index)
    out = []
    for name in passed.columns:
        left &= passed[name]
        out.append({"condition": name, "pass": int(passed[name].sum()), "left": int(left.sum())})
    return out


def first_failed(passed: pd.DataFrame) -> pd.Series:
    """Return per TCE the first condition it fails in the written order ('' when none)."""
    names = list(passed.columns)
    out = [
        next((names[i] for i, ok in enumerate(row) if not ok), "")
        for row in passed.itertuples(index=False)
    ]
    return pd.Series(out, index=passed.index)


def passed_in_order(passed: pd.DataFrame) -> pd.Series:
    """Return per TCE how many conditions it passes before the first it fails."""
    return passed.cumprod(axis=1).sum(axis=1).astype(int)


def is_eclipsing(vsx_type: object, eclipsing: Iterable[str]) -> bool:
    """Return whether a VSX type is an eclipsing type of the list.

    A type counts when one of its components (split on "+" and "|", the
    uncertainty mark ":" removed) is in the list whole or by its part before
    "/" (a subtype such as "EA/DM").
    """
    wanted = {str(t).upper() for t in eclipsing}
    text = str(vsx_type).strip().upper()
    if not text or text in {"NAN", "NONE"}:
        return False
    for part in text.replace("|", "+").split("+"):
        name = part.replace(":", "").strip()
        if name in wanted or name.split("/", 1)[0] in wanted:
            return True
    return False


def period_class(period_days: object, min_period_days: float) -> str:
    """Return the validation class of a catalogue period."""
    value = pd.to_numeric(pd.Series([period_days]), errors="coerce").iloc[0]
    if not np.isfinite(value) or value <= 0:
        return NO_PERIOD
    return SHORT if value <= min_period_days else LONG


def miss_reason(star_rows: pd.DataFrame, passed: pd.DataFrame) -> str:
    """Return why a known binary's star has no TCE on the list ('' when it has one).

    ``star_rows`` are the star's rows of the triage table and ``passed`` the
    conditions of those rows. Order (A5): no promoted TCE; set aside; only
    periodic TCEs; then the first condition failed by the star's TCE that
    passes the most conditions in order.
    """
    if star_rows.empty:
        return NO_TCE
    if passed.all(axis=1).any():
        return ""
    if flag(star_rows["set_aside"]).any():
        return ASIDE
    if (star_rows["kind"].astype(str) == "periodic").all():
        return ONLY_PERIODIC
    best = passed_in_order(passed).idxmax()
    return str(first_failed(passed.loc[[best]]).iloc[0])


def known_columns(
    matches: Sequence[Sequence[str]], near: Sequence[Mapping[str, Any]]
) -> pd.DataFrame:
    """Return the known-object columns of the listed events, one row per event.

    ``matches`` holds the known tables each event's star matches and ``near``
    its nearest VSX star (``vsx_name`` empty when none). The text columns stay
    text when the list is empty: campaign 20 listed no event and stopped on
    an empty column read as numbers (2026-12-19).
    """
    joined = pd.Series(["; ".join(m) for m in matches], dtype="string")
    vsx_name = pd.Series([str(n["vsx_name"]) for n in near], dtype="string")
    eclipsing = pd.Series([bool(n["vsx_eclipsing"]) for n in near], dtype=bool)
    known = (joined != "") | (vsx_name != "")
    in_ebs = joined.str.contains("tess_ebs", regex=False).fillna(value=False).astype(bool)
    kind = np.where(
        eclipsing | in_ebs,
        "known eclipsing binary",
        np.where(known, "known object or variable", "not known"),
    )
    return pd.DataFrame(
        {
            "known_matches": joined.astype(object),
            "vsx_name": vsx_name.astype(object),
            "vsx_type": pd.Series([str(n["vsx_type"]) for n in near], dtype=object),
            "vsx_period_days": pd.Series([n["vsx_period_days"] for n in near], dtype=float),
            "vsx_eclipsing": eclipsing,
            "known": known.astype(bool),
            "known_kind": pd.Series(kind, dtype=object),
        }
    )


def ecliptic_columns(ra_deg: pd.Series, dec_deg: pd.Series, band_deg: float) -> pd.DataFrame:
    """Return each star's ecliptic latitude and whether it lies inside the ecliptic band.

    Campaigns 17 to 20 lie in the band and listed 41 events against 1 or 2 in
    earlier campaigns: moving objects crossing the aperture make single
    stellar-depth dips. A column, not a condition of the selection.
    """
    from astropy import units as u  # noqa: PLC0415
    from astropy.coordinates import SkyCoord  # noqa: PLC0415

    ra = pd.to_numeric(ra_deg, errors="coerce").to_numpy(dtype=float)
    dec = pd.to_numeric(dec_deg, errors="coerce").to_numpy(dtype=float)
    lat = np.full(len(ra), np.nan)
    good = np.isfinite(ra) & np.isfinite(dec)
    if good.any():
        sky = SkyCoord(ra[good] * u.deg, dec[good] * u.deg)
        lat[good] = sky.barycentrictrueecliptic.lat.deg
    return pd.DataFrame({"ecl_lat_deg": lat, "in_ecliptic_band": np.abs(lat) < band_deg})
