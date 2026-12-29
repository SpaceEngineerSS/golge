# ruff: noqa: E501, RUF001 - table rows and the Turkish text are kept on one line each
"""Stage-2 triage of a campaign's promoted TCEs (docs/preregistration-2.md, A1 to A3).

Usage: python scripts/p4_campaign_triage.py [campaign]

Reads what the stage-1 triage reads (``promoted_tces.csv`` of the first look,
the campaign's light curves and search tables) and applies the stage-1 rules
of ``scripts/p3_campaign_triage.py`` unchanged, except where pre-registration 2
replaces them, as its Part B adopted them:

- **A1, edge rule v2** (the rule, not its fallback): a gap over
  ``[prereg2.edge] short_gap_days`` also ends a stretch of data;
- **A2, repeating rule v2** (the fallback): the stage-1 rule still removes a
  star that repeats; a star whose repeats are consistent is written into a
  list for reading and is not passed to the vetting;
- **A3, known objects**: a TCE on a known object passes through every rule
  like any other, and is listed apart.

Writes into ``<data>/previews/<campaign>/triage2/``, and nowhere else:

- ``triage2_tces.csv``: every promoted TCE with every stage-1 column, the
  columns of A1 to A3, both verdicts and their reasons;
- ``survivors/``: the survivors that match no known object, with the figures
  of stage 1; ``known_survivors/``: those that match one, never vetted as new;
- ``known_tces.csv``: every TCE on a known object with its catalogue entries
  (a row for each entry) and every rule column;
- ``repeating_candidates.csv``: the consistent stars of A2, for reading;
- ``differences.csv``: every TCE whose verdict or reasons differ from stage 1,
  and why;
- ``triage2.json`` and ``triage2.md``: the counts, and a summary in Turkish.

A stage-1 triage beside it (``triage/triage_tces.csv``) must agree with the
stage-1 rules as computed here, or nothing is written: the differences would
otherwise not be those of A1 to A3. Exploratory, validation incomplete; no
detection is called a planet.
"""

import json
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import SkyCoord

sys.path.insert(0, str(Path(__file__).resolve().parent))

import p3_campaign1_first_look as first_look
import p3_campaign_triage as stage1
import p4_prereg2_costs as part_b
from golge.campaign import prereg2
from golge.campaign.explore import active_reasons, campaign_config, preview_dir, triage_reasons
from golge.campaign.store import campaign_dir
from golge.catalog.known import known_dir
from golge.config import load_config, search_config_hash
from golge.data.atomic import write_text

OUT = "triage2"
# What the reader of any stage-2 result must know (docs/preregistrations.md, note of 2026-12-29).
READ_BEFORE = (
    "The stage-2 scripts were written after the author had read the stage-1 survivors of "
    "campaigns 21 to 27 and their figures (2026-12-29). The rules and values are those of "
    "pre-registration 2, fixed on 2026-12-20."
)
ADOPTED = {
    "A1 edge": "the rule",
    "A2 repeating": "the fallback: a list for reading, not passed to the vetting",
    "A3 known objects": "as written",
}
SURVIVES, KNOWN_SURVIVES, REMOVED = "survives", "survives, known object", "removed"
NOT_JUDGED = "known object, not judged"
# The name, period (days) and radius (Earth radii) columns of the known-object tables.
ENTRY_COLUMNS: dict[str, tuple[str, str | None, str | None]] = {
    "exofop_toi": ("TOI", "Period (days)", "Planet Radius (R_Earth)"),
    "exofop_ctoi": ("CTOI", "Period (days)", "Planet Radius (R_Earth)"),
    "nea_toi": ("toi", "pl_orbper", "pl_rade"),
    "nea_pscomppars": ("pl_name", "pl_orbper", "pl_rade"),
    "tess_ebs": ("tess_id", "period", None),
    "hawthorn2024": ("hawthorn_id", "period_marg_days", "radius_rearth"),
}
MATCH_COLUMNS = [
    "known_table",
    "known_name",
    "known_by",
    "known_separation_arcsec",
    "known_period_days",
    "known_radius_rearth",
]


def edge_columns(root: Path, table: pd.DataFrame, stage1_edge: Mapping[str, Any]) -> pd.DataFrame:
    """Return the A1 columns of every TCE of ``table`` (``prereg2.event_edge_v2``), by its index."""
    rule = load_config("exploratory")["prereg2"]["edge"]
    rows, index = [], []
    for tic, group in table.groupby("tic_id", sort=False):
        points, chosen = stage1.load_star(root, int(str(tic)))
        for label, tce in group.iterrows():
            rows.append(
                prereg2.event_edge_v2(
                    points,
                    chosen,
                    stage1.epochs_of(tce),
                    float(tce["duration_days"]),
                    stage1_edge,
                    rule,
                )
            )
            index.append(label)
    return pd.DataFrame(rows, index=index)


def repeating_star(
    root: Path, tic: int, group: pd.DataFrame, rule: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Return the A2 row of a star (Part B's own classification), or None when A2 does not apply.

    A2 applies to a star with ``min_events`` distinct events and no periodic TCE.
    """
    events = prereg2.star_events(group)
    if len(events) < int(rule["min_events"]) or (group["kind"] == "periodic").any():
        return None
    points, chosen = stage1.load_star(root, tic)
    found = part_b.classify(group, points, chosen, rule)

    def joined(values: Sequence[float], spec: str) -> str:
        return "; ".join(format(v, spec) for v in values)

    return {
        "tic_id": tic,
        "consistent": bool(found["consistent"]),
        "fails": str(found["reason"]),
        "period_days": float(found["period"]),
        "distinct_events": len(events),
        "event_btjd": joined([e.t0 for e in events], ".4f"),
        "event_depth_ppt": joined([1e3 * e.depth for e in events], ".3f"),
        "event_duration_hours": joined([24 * e.duration for e in events], ".2f"),
        "promoted_tces": len(group),
        "set_aside": bool(group["set_aside"].astype(bool).any()),
        "known_matches": str(group["known_matches"].iloc[0]),
    }


def repeating_table(root: Path, table: pd.DataFrame) -> pd.DataFrame:
    """Return the A2 row of every star it applies to, consistent or not."""
    rule = load_config("exploratory")["prereg2"]["repeating"]
    rows = [
        repeating_star(root, int(str(tic)), group, rule)
        for tic, group in table.groupby("tic_id", sort=True)
    ]
    return pd.DataFrame([r for r in rows if r is not None])


def number(value: Any) -> float:  # noqa: ANN401 - a catalogue cell
    """Return a catalogue cell as a float, NaN when it holds no number."""
    return float(pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0])


def known_entries(stars: pd.DataFrame) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Return every catalogue entry of the known objects among ``stars``, and the tables read.

    ``stars`` holds ``tic_id``, ``ra_deg`` and ``dec_deg``. Matched as the
    first look matches (its ``KNOWN`` tables): by TIC, and where a table has
    coordinates in degrees and the TIC is not in it, within ``MATCH_ARCSEC``.
    """
    rows: list[dict[str, Any]] = []
    used: list[dict[str, Any]] = []
    for name, tic_column, coordinates in first_look.KNOWN:
        path = known_dir() / f"{name}.parquet"
        if not path.is_file():
            msg = f"{path} does not exist; run `golge sync-known`"
            raise SystemExit(msg)
        label, period, radius = ENTRY_COLUMNS[name]
        wanted = [c for c in (label, period, radius, tic_column, *(coordinates or ())) if c]
        entries = pd.read_parquet(path, columns=list(dict.fromkeys(wanted)))
        record = json.loads(path.with_suffix(".provenance.json").read_text(encoding="utf-8"))
        used.append(
            {"table": name, "rows": len(entries), "retrieved_utc": record.get("retrieved_utc")}
        )
        tics = entries[tic_column].map(first_look.tic_number)
        ra = dec = np.full(len(entries), np.nan)
        if coordinates is not None:
            ra, dec = (
                pd.to_numeric(entries[c], errors="coerce").to_numpy(dtype=float)
                for c in coordinates
            )
        placed = np.isfinite(ra) & np.isfinite(dec)
        for star in stars.to_dict("records"):
            separation = np.full(len(entries), np.nan)
            if placed.any():
                here = SkyCoord(float(star["ra_deg"]) * u.deg, float(star["dec_deg"]) * u.deg)
                there = SkyCoord(ra[placed] * u.deg, dec[placed] * u.deg)
                separation[placed] = here.separation(there).arcsec
            by_tic = (tics == int(star["tic_id"])).to_numpy(dtype=bool)
            hit = by_tic if by_tic.any() else separation <= first_look.MATCH_ARCSEC
            rows.extend(
                {
                    "tic_id": int(star["tic_id"]),
                    "known_table": name,
                    "known_name": str(entries[label].iloc[i]),
                    "known_by": "TIC" if by_tic.any() else "position",
                    "known_separation_arcsec": float(separation[i]),
                    "known_period_days": number(entries[period].iloc[i]) if period else np.nan,
                    "known_radius_rearth": number(entries[radius].iloc[i]) if radius else np.nan,
                }
                for i in np.flatnonzero(hit)
            )
    return pd.DataFrame(rows, columns=["tic_id", *MATCH_COLUMNS]), used


def verdicts(table: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.DataFrame:
    """Return ``table`` (stage-1 columns and A1 columns) with the stage-2 verdict beside stage 1's.

    A1 replaces the edge column and its distance; the stage-1 ones are kept
    under ``stage1_``. A3: a known object is judged by the rules too.
    ``survives`` is a survivor that matches no known object, as in stage 1.
    """
    out = table.copy()
    if not (out["edge_stage1"].astype(bool) == out["triage_edge"].astype(bool)).all():
        msg = "the stage-1 edge column recomputed with A1 differs from the stage-1 triage's"
        raise SystemExit(msg)
    for column in ("edge_days", "triage_edge", "triage_reasons", "survives"):
        out[f"stage1_{column}"] = out[column]
    out["edge_days"] = out[["edge_orbit_days", "edge_short_days"]].min(axis=1)
    out["triage_edge"] = out["edge_v2"].astype(bool)
    in_force = active_reasons(cfg)
    out["triage_reasons"] = [
        "; ".join(triage_reasons({str(k): v for k, v in row.items()}, in_force))
        for row in out.to_dict("records")
    ]
    known = out["known_object"].astype(bool)
    passed = out["triage_reasons"] == ""
    out["survives"] = passed & ~known
    out["survives_known"] = passed & known
    out["stage1_verdict"] = np.select(
        [known, out["stage1_survives"].astype(bool)], [NOT_JUDGED, SURVIVES], REMOVED
    )
    out["stage2_verdict"] = np.select([passed & known, passed], [KNOWN_SURVIVES, SURVIVES], REMOVED)
    return out


def differences(table: pd.DataFrame) -> pd.DataFrame:
    """Return the TCEs whose verdict or reasons differ from stage 1, with the rule that did it."""
    verdict = table["stage1_verdict"] != table["stage2_verdict"]
    reasons = table["stage1_triage_reasons"] != table["triage_reasons"]
    out = table[verdict | reasons].copy()
    out["verdict_differs"] = verdict[verdict | reasons]
    out["why"] = [
        "; ".join(
            text
            for applies, text in (
                (
                    bool(row["triage_edge"]) and not bool(row["stage1_triage_edge"]),
                    f"A1: {float(row['edge_short_days']):.3f} d from a short gap",
                ),
                (bool(row["known_object"]), "A3: a known object is judged by the rules"),
            )
            if applies
        )
        for row in out.to_dict("records")
    ]
    return out[
        [
            "tic_id",
            "tce_id",
            "kind",
            "snr",
            "t0_btjd",
            "t0_2_btjd",
            "known_matches",
            "stage1_verdict",
            "stage1_triage_reasons",
            "stage2_verdict",
            "triage_reasons",
            "verdict_differs",
            "why",
        ]
    ]


def check_stored(table: pd.DataFrame, path: Path) -> str:
    """Return how the stored stage-1 triage was compared; stop when it disagrees with ``table``."""
    if not path.is_file():
        return "no stage-1 triage beside it: stage 1 is as computed here"
    stored = pd.read_csv(path, usecols=["tce_id", "triage_reasons", "survives"], low_memory=False)
    ours = table[["tce_id", "triage_reasons", "survives"]].reset_index(drop=True)
    same = len(stored) == len(ours) and bool(
        (stored["tce_id"].astype(str) == ours["tce_id"].astype(str)).all()
    )
    if same:
        differ = (stored["triage_reasons"].fillna("") != ours["triage_reasons"]) | (
            stored["survives"].astype(bool) != ours["survives"].astype(bool)
        )
        if not differ.any():
            return f"{path.name}: the same {len(ours)} TCEs, reasons and survivors"
        what = f"{int(differ.sum())} of {len(ours)} TCEs have other reasons or another verdict"
    else:
        what = f"{len(stored)} TCEs there, {len(ours)} here, or in another order"
    msg = f"{path} is not what the stage-1 rules give now: {what}; nothing written"
    raise SystemExit(msg)


def tally(table: pd.DataFrame, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return the counts of the stage-2 rules over every promoted TCE, known objects included."""
    in_force = active_reasons(cfg)
    remaining, steps = table, []
    for column, text in in_force:
        before = len(remaining)
        remaining = remaining[~remaining[column].astype(bool)]
        steps.append({"rule": text, "removed": before - len(remaining), "left": len(remaining)})
    return {
        "rule_set_on_all_promoted": {t: int(table[c].astype(bool).sum()) for c, t in in_force},
        "cumulative_in_order": steps,
        "edge_set_by": table.loc[table["triage_edge"], "edge_kind"].value_counts().to_dict(),
    }


def page(name: str, counts: Mapping[str, Any], shown: Mapping[str, list[dict[str, Any]]]) -> str:
    """Return the Turkish summary."""
    lines = [
        f"# {name}: 2. aşama triyajı ({counts['written_utc']})",
        "",
        f"**Etiket: {counts['label']}.** Kurallar: `docs/preregistration-2.md`, A1 (kural), A2 (yedek kural: yalnızca okuma listesi), A3; ötekiler 1. aşamanın kuralları, değişmeden. Hayatta kalan bir TCE doğrulanmış bir tespit değildir; hiçbir olaya gezegen denmez.",
        "",
        "**Okuyana not:** 2. aşama betikleri, 21-27 numaralı kampanyaların 1. aşama hayatta kalanları ve şekilleri 2026-12-29'da okunduktan sonra yazıldı. Kurallar ve değerler 2026-12-20'de sabitlenmiş olanlardır.",
        "",
        f"- Kod {counts['code']}; 1. aşama ile karşılaştırma: {counts['stage1_check']}.",
        f"- Yükseltilmiş TCE: {counts['promoted']} ({counts['promoted_by_kind']}); bilinen nesne üzerinde: {counts['on_known_objects']}.",
        f"- **Hayatta kalan (yeni): {counts['survivors']} TCE, {counts['survivor_stars']} yıldızda.** 1. aşamada {counts['stage1_survivors']} TCE.",
        f"- Hayatta kalan bilinen nesne: {counts['known_survivors']} TCE, {counts['known_survivor_stars']} yıldızda (yeni aday olarak incelenmez).",
        f"- Tekrarlayan, tutarlı yıldız (okuma listesi, `repeating_candidates.csv`): {counts['repeating']['consistent']}; tutarsızların nedeni: {counts['repeating']['not_consistent_by_reason']}.",
        f"- 1. aşamadan farklı TCE (`differences.csv`): {counts['differences']['tces']}; kararı değişen: {counts['differences']['verdict_differs']}.",
        "",
        "| Kural (sırayla uygulandığında) | bu adımda düşen | kalan | tüm yükseltilmişlerde açık |",
        "|---|---|---|---|",
        *[
            f"| {s['rule']} | {s['removed']} | {s['left']} | {counts['rule_set_on_all_promoted'][s['rule']]} |"
            for s in counts["cumulative_in_order"]
        ],
        "",
        f"Kenar kuralını açan kenar: {counts['edge_set_by']}. Tablolardaki kenara uzaklık, kısa boşlukları da sayan A1 uzaklığıdır.",
    ]
    for key, title in (
        ("survivors", "Hayatta kalanlar"),
        ("known_survivors", "Hayatta kalan bilinen nesneler"),
    ):
        lines += [
            "",
            f"## {title} (şekilli ilk {len(shown[key])})",
            "",
            *(stage1.table_lines(shown[key]) if shown[key] else ["Yok."]),
        ]
    return "\n".join(lines) + "\n"


def judged(root: Path, promoted: pd.DataFrame, cfg: dict[str, Any], stored: Path) -> Any:  # noqa: ANN401 - table and text
    """Return the stage-2 table of the promoted TCEs, and how stage 1 was checked."""
    table = stage1.triage(root, promoted, cfg)
    checked = check_stored(table, stored)
    table = table.join(edge_columns(root, table, cfg["edge"]))
    return verdicts(table, cfg), checked


def main() -> None:
    """Write the stage-2 triage of one campaign."""
    cfg = campaign_config(sys.argv[1] if len(sys.argv) > 1 else None)
    name = str(cfg["campaign"]["name"])
    root = campaign_dir(name)
    label = (root / "LABEL.txt").read_text(encoding="utf-8").strip()
    preview = preview_dir(name)
    promoted = pd.read_csv(preview / "promoted_tces.csv", low_memory=False)
    promoted["known_matches"] = promoted["known_matches"].fillna("")
    table, checked = judged(root, promoted, cfg["triage"], preview / "triage" / "triage_tces.csv")
    table["label"] = label
    repeating = repeating_table(root, table)
    consistent = repeating[repeating["consistent"]] if len(repeating) else repeating

    known = table[table["known_object"].astype(bool)]
    places = pd.read_parquet(root / "selection.parquet", columns=["tic_id", "ra_deg", "dec_deg"])
    entries, tables = known_entries(places[places["tic_id"].isin(known["tic_id"])])
    listed = known.merge(entries, on="tic_id", how="left")
    lead = ["tic_id", "tce_id", "stage2_verdict", "triage_reasons", *MATCH_COLUMNS]
    listed = listed[[*lead, *[c for c in listed.columns if c not in lead]]]

    out = preview / OUT
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "triage2_tces.csv", index=False)
    listed.to_csv(
        out / str(load_config("exploratory")["prereg2"]["known"]["list_file"]), index=False
    )
    consistent.to_csv(out / "repeating_candidates.csv", index=False)
    changed = differences(table)
    changed.to_csv(out / "differences.csv", index=False)
    order = {"duo": 0, "periodic": 1, "single": 2}
    ranked = (
        table.assign(_rank=table["kind"].map(order).fillna(3))
        .sort_values(["_rank", "snr"], ascending=[True, False])
        .drop(columns="_rank")
    )
    limit = 2 * int(cfg["review"]["top_figures"])
    survivors, known_survivors = ranked[ranked["survives"]], ranked[ranked["survives_known"]]
    shown = {
        "survivors": stage1.write_set(root, survivors, out / "survivors", label, limit),
        "known_survivors": stage1.write_set(
            root, known_survivors, out / "known_survivors", label, limit
        ),
    }
    unmatched = sorted(set(known["tic_id"].astype(int)) - set(entries["tic_id"].astype(int)))
    counts: dict[str, Any] = {
        "label": label,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "campaign": name,
        "rules": "docs/preregistration-2.md, A1 to A3; the other rules as in stage 1",
        "adopted": ADOPTED,
        "note": READ_BEFORE,
        "code": os.environ.get("GOLGE_CODE_COMMIT", "not recorded"),
        "config_hash": search_config_hash(),
        "stage1_check": checked,
        "promoted": len(table),
        "promoted_by_kind": table["kind"].value_counts().to_dict(),
        "on_known_objects": len(known),
        **tally(table, cfg["triage"]),
        "survivors": len(survivors),
        "survivor_stars": int(survivors["tic_id"].nunique()),
        "known_survivors": len(known_survivors),
        "known_survivor_stars": int(known_survivors["tic_id"].nunique()),
        "stage1_survivors": int(table["stage1_survives"].astype(bool).sum()),
        "repeating": {
            "stars_it_applies_to": len(repeating),
            "consistent": len(consistent),
            "not_consistent_by_reason": repeating.loc[~repeating["consistent"], "fails"]
            .value_counts()
            .to_dict()
            if len(repeating)
            else {},
        },
        "differences": {
            "tces": len(changed),
            "verdict_differs": int(changed["verdict_differs"].sum()),
            "by_verdict": (changed["stage1_verdict"] + " -> " + changed["stage2_verdict"])
            .value_counts()
            .to_dict(),
        },
        "known_tables": tables,
        "known_stars_without_an_entry_now": unmatched,
        "shown": shown,
    }
    write_text(out / "triage2.md", page(name, counts, shown))
    write_text(out / "triage2.json", json.dumps(counts, indent=2, default=str))
    print(
        f"stage-2 triage written to {out}: {len(table)} promoted, {len(survivors)} survive on "
        f"{counts['survivor_stars']} stars, {len(known_survivors)} on known objects, "
        f"{len(consistent)} repeating stars to read, {len(changed)} TCEs differ from stage 1"
    )


if __name__ == "__main__":
    main()
