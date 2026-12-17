"""The second look: promoted TCEs the triage removed that the second product also sees.

A report beside the triage, never a part of it: nothing here changes a
survivor, a triage rule or the search. The selection, its levels and what
would make the list not worth reading were fixed beforehand
(``docs/reports/p3-second-look.md``, ``configs/exploratory.toml
[second_look]``). Every quantity is a column of a campaign's triage table
(``scripts/p3_campaign_triage.py``); nothing is measured again.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd

from golge.campaign.explore import TRIAGE_REASONS, active_reasons
from golge.config import load_config

EXCESS = "triage_same_time_excess"
# The rules of which at least one must be set, with the text of their group.
GROUP_RULES = (("triage_edge", "edge"), ("triage_same_time", "same time"), (EXCESS, "same time"))
GROUPS = ("edge", "same time", "edge and same time")
RULE_COLUMNS = (
    *(column for column, _ in TRIAGE_REASONS),
    "triage_overshoot",
    "triage_adjacent_brightening",
    EXCESS,
    "known_object",
)
REQUIRED = (
    "tic_id",
    "tce_id",
    "kind",
    "t0_btjd",
    "t0_2_btjd",
    "duration_days",
    "depth",
    "snr",
    "set_aside",
    "known_object",
    "cross_product_state",
    "cross_product_sigma",
    "cross_product_sign",
    "flux_background_flag",
    "companion_radius_rjup",
    "edge_days",
    "triage_edge",
    "triage_bad_flux",
    "triage_repeating",
    "triage_stellar_depth",
    "triage_same_time",
    "same_time_stars",
    "same_time_expected",
    "same_time_sigma",
    "triage_overshoot",
    "triage_adjacent_brightening",
    "background_excursion_sigma",
    "orbit_days_from_start",
    "event_basis_state",
)


def second_look_config() -> dict[str, Any]:
    """Return ``configs/exploratory.toml [second_look]``."""
    return dict(load_config("exploratory")["second_look"])


def truth(value: object) -> bool:
    """Return a table cell read as a truth value (missing: False)."""
    return str(value) not in {"False", "nan", "None", "<NA>", ""} and bool(value)


def flag(column: pd.Series) -> pd.Series:
    """Return a rule column as booleans (read from CSV it holds text where a value is missing)."""
    return column.map(truth).astype(bool)


def same_time_excess(table: pd.DataFrame, triage: Mapping[str, Any]) -> pd.Series:
    """Return the same-time excess rule from its columns, with the levels in force.

    A table written before the rule took its present form
    (``[triage.same_time_excess] min_expected``) holds another column of that
    name; the three measured columns are the same.
    """
    stars = pd.to_numeric(table["same_time_stars"], errors="coerce")
    expected = pd.to_numeric(table["same_time_expected"], errors="coerce")
    excess = pd.to_numeric(table["same_time_sigma"], errors="coerce")
    rule = triage["same_time_excess"]
    return pd.Series(
        (stars >= int(triage["same_time"]["min_other_stars"]))
        & (expected > float(rule["min_expected"]))
        & (excess >= float(rule["min_sigma"])),
        index=table.index,
    )


def with_rules_in_force(table: pd.DataFrame, triage: Mapping[str, Any]) -> pd.DataFrame:
    """Return ``table`` with every rule column as booleans and the excess rule as in force."""
    out = table.copy()
    out[EXCESS] = same_time_excess(out, triage)
    for column in RULE_COLUMNS:
        out[column] = flag(out[column])
    return out


def survives(table: pd.DataFrame, triage: Mapping[str, Any]) -> pd.Series:
    """Return whether each TCE survives the triage rules now in force, from its rule columns."""
    ready = with_rules_in_force(table, triage)
    any_rule = ready[[c for c, _ in active_reasons(triage)]].any(axis=1)
    return ~any_rule & ~ready["known_object"]


def conditions(
    table: pd.DataFrame, triage: Mapping[str, Any], cfg: Mapping[str, Any]
) -> pd.DataFrame:
    """Return one column of booleans per condition of the selection, in its written order."""
    ready = with_rules_in_force(table, triage)
    size = pd.to_numeric(ready["companion_radius_rjup"], errors="coerce")
    dimming = pd.to_numeric(ready["cross_product_sigma"], errors="coerce")
    return pd.DataFrame(
        {
            "a single event or a duo": ready["kind"].astype(str).isin(["single", "duo"]),
            "no known object, star not set aside": ~ready["known_object"] & ~ready["set_aside"],
            "the second product confirms the event": (
                ready["cross_product_state"].astype(str) == "covered"
            )
            & (dimming >= float(cfg["min_second_product_sigma"])),
            "the depth allows a companion within the radius": ~(
                size > float(triage["depth"]["max_radius_rjup"])
            ),
            "no adopted artefact rule": ~ready["triage_overshoot"]
            & ~ready["triage_adjacent_brightening"],
            "the star's events do not repeat": ~ready["triage_repeating"],
            "no other rule in force": ~ready["triage_bad_flux"]
            & ~ready["cross_product_sign"]
            & ~ready["flux_background_flag"],
            "the edge rule or a same-time rule is set": ready[[c for c, _ in GROUP_RULES]].any(
                axis=1
            ),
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


def select(table: pd.DataFrame, triage: Mapping[str, Any], cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return ``table`` with the second-look columns.

    ``second_look`` (every condition of the selection holds),
    ``second_look_group`` (which of the edge and same-time rules are set),
    ``edge_margin_days`` (the distance to the edge minus half the duration,
    which the edge rule compares with its level) and the same-time excess
    rule as now in force.
    """
    ready = with_rules_in_force(table, triage)
    ready["second_look"] = conditions(table, triage, cfg).all(axis=1)
    edge = ready["triage_edge"]
    same = ready["triage_same_time"] | ready[EXCESS]
    ready["second_look_group"] = ""
    ready.loc[edge & ~same, "second_look_group"] = GROUPS[0]
    ready.loc[~edge & same, "second_look_group"] = GROUPS[1]
    ready.loc[edge & same, "second_look_group"] = GROUPS[2]
    ready["edge_margin_days"] = pd.to_numeric(ready["edge_days"], errors="coerce") - 0.5 * (
        pd.to_numeric(ready["duration_days"], errors="coerce")
    )
    return ready


Place = tuple[Any, int, tuple[int, int, int], float]


def neighbours(places: Sequence[Place], within_days: float) -> dict[Any, list[int]]:
    """Return, per TCE, the other stars with a listed event near it in the same CCD-sector.

    ``places`` holds one (TCE label, star, (sector, camera, CCD), event time)
    per event of every TCE of the list; near is within ``within_days``. The
    TCEs of one star are not each other's neighbours.
    """
    out: dict[Any, set[int]] = {label: set() for label, _, _, _ in places}
    for label, star, key, when in places:
        for _, other, other_key, other_when in places:
            if other != star and other_key == key and abs(other_when - when) <= within_days:
                out[label].add(int(other))
    return {label: sorted(found) for label, found in out.items()}


def ordered(selected: pd.DataFrame) -> pd.DataFrame:
    """Return the list in its written order.

    No neighbour before a neighbour; then "edge", "same time", "edge and
    same time"; then the second product's dimming, the largest first.
    """
    rank = {name: i for i, name in enumerate(GROUPS)}
    keyed = selected.assign(
        _neighbour=selected["second_look_neighbours"] > 0,
        _group=selected["second_look_group"].map(rank),
        _dimming=-pd.to_numeric(selected["cross_product_sigma"], errors="coerce"),
    )
    keyed = keyed.sort_values(
        ["_neighbour", "_group", "_dimming", "tic_id", "tce_id"], kind="mergesort"
    )
    return keyed.drop(columns=["_neighbour", "_group", "_dimming"]).reset_index(drop=True)
