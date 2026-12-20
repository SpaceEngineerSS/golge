r"""Build the paper's numbers table from the files the pipeline wrote.

Writes three files under paper/:

- ``numbers.csv``: one row per value: its name, the value, the text the paper
  prints, and the source (``root:path#key``, see paperlib).
- ``numbers.tex``: one LaTeX macro per value (``\gName``); the manuscript
  prints numbers only through these macros and the generated tables.
- ``tab_campaigns.tex``: the rows of the per-campaign table.

Run: ``uv run python paper/scripts/numbers_table.py`` (the Makefile does).
"""

import csv
import json
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

import paperlib
import rate_limit
from golge.campaign.explore import RSUN_IN_RJUP
from golge.config import load_config
from golge.followup import arrays, periods
from paperlib import Source

SEARCHED = "ready"


@dataclass
class Table:
    """The values collected so far, in the order they were added."""

    rows: list[tuple[str, str, str, str]] = field(default_factory=list)
    names: set[str] = field(default_factory=set)

    def value(self, name: str) -> str:
        """Return the value recorded under ``name``."""
        for row in self.rows:
            if row[0] == name:
                return row[1]
        msg = f"no number named {name}"
        raise KeyError(msg)

    def add(self, name: str, value: object, source: Source | str, text: str | None = None) -> str:
        """Record ``value`` under ``name`` (letters only) and return its printed text."""
        if not re.fullmatch(r"[A-Za-z]+", name):
            msg = f"macro name must be letters only: {name}"
            raise ValueError(msg)
        if name in self.names:
            msg = f"duplicate number: {name}"
            raise ValueError(msg)
        self.names.add(name)
        printed = text if text is not None else fmt(value)
        self.rows.append((name, str(value), printed, str(source)))
        return printed


def fmt(value: object, digits: int = 0) -> str:
    """Return ``value`` as LaTeX text: thousands separated by a thin comma."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return f"{value:,}".replace(",", "{,}")
    if isinstance(value, float):
        return f"{value:,.{digits}f}".replace(",", "{,}")
    return str(value)


def plain(value: float, digits: int) -> str:
    """Return ``value`` with ``digits`` decimals and no separator (times, identifiers)."""
    return f"{value:.{digits}f}"


def pct(share: float, digits: int = 1) -> str:
    """Return a share as a percentage with ``digits`` decimals (no % sign)."""
    return f"{100 * share:.{digits}f}"


def read_json(src: Source) -> Any:  # noqa: ANN401 - JSON of any shape
    """Return the parsed JSON file ``src``."""
    return json.loads(src.path.read_text(encoding="utf-8"))


def at(src: Source, key: str) -> str:
    """Return the source label of one key inside a file."""
    return f"{src}#{key}"


WORDS = {
    1: "One",
    2: "Two",
    3: "Three",
    4: "Four",
    5: "Five",
    6: "Six",
    7: "Seven",
    8: "Eight",
    9: "Nine",
    10: "Ten",
    11: "Eleven",
    12: "Twelve",
    13: "Thirteen",
    14: "Fourteen",
    15: "Fifteen",
    16: "Sixteen",
    17: "Seventeen",
    18: "Eighteen",
    19: "Nineteen",
    20: "Twenty",
}


def campaigns(t: Table) -> list[dict[str, Any]]:
    """Add the counts of every campaign and return its rows for the table."""
    rows = []
    total_searched = 0
    searched_campaigns = []
    for n in range(1, 21):
        sel_src = paperlib.campaign_file(n, "selection.parquet")
        if not sel_src.exists():
            continue
        sel = pd.read_parquet(sel_src.path, columns=["tic_id", "selected", "tmag"])
        selected = sel[sel["selected"]]
        status_src = paperlib.campaign_file(n, "search_status.parquet")
        searched = 0
        if status_src.exists():
            status = pd.read_parquet(status_src.path, columns=["tic_id", "state"])
            searched = int((status["state"] == SEARCHED).sum())
        triage_src = paperlib.preview_file(n, "triage/triage.json")
        row: dict[str, Any] = {
            "campaign": n,
            "selected": len(selected),
            "searched": searched,
            "tmag_min": float(selected["tmag"].min()),
            "tmag_max": float(selected["tmag"].max()),
        }
        field_src = paperlib.campaign_file(n, "field_sectors.json")
        centre = read_json(field_src)["points"][0]
        row["ra"], row["dec"] = float(centre[0]), float(centre[1])
        if triage_src is not None and searched:
            tri = read_json(triage_src)
            row.update(
                promoted=int(tri["promoted"]),
                for_review=int(tri["for_review"]),
                survivors=int(tri["survivors"]),
                triage=str(triage_src),
            )
            total_searched += searched
            searched_campaigns.append(n)
        rows.append(row)
        tag = WORDS[n]
        t.add(f"campaign{tag}Selected", len(selected), at(sel_src, "selected"))
        t.add(f"campaign{tag}Searched", searched, at(status_src, "state==ready"))
        if "promoted" in row:
            t.add(f"campaign{tag}Promoted", row["promoted"], at(triage_src, "promoted"))  # type: ignore[arg-type]
            t.add(f"campaign{tag}ForReview", row["for_review"], at(triage_src, "for_review"))  # type: ignore[arg-type]
            t.add(f"campaign{tag}Survivors", row["survivors"], at(triage_src, "survivors"))  # type: ignore[arg-type]
    sources = "data|tike:campaigns/campaign-N/search_status.parquet#state==ready"
    t.add("starsSearched", total_searched, sources)
    t.add("campaignsSearched", len(searched_campaigns), sources)
    t.add(
        "campaignsSearchedWord",
        len(searched_campaigns),
        sources,
        WORDS[len(searched_campaigns)].lower(),
    )
    tmag = paperlib.Source("repo", "configs/exploratory.toml")
    targets = tomllib.loads(tmag.path.read_text(encoding="utf-8"))["targets"]
    t.add(
        "tmagMin",
        float(targets["tmag_min"]),
        at(tmag, "targets.tmag_min"),
        fmt(targets["tmag_min"], 1),
    )
    t.add(
        "tmagMax",
        float(targets["tmag_max"]),
        at(tmag, "targets.tmag_max"),
        fmt(targets["tmag_max"], 1),
    )
    t.add("starsPerCampaign", int(targets["stars"]), at(tmag, "targets.stars"))
    return rows


def dropped_star(t: Table) -> None:
    """Add the star of campaign 15 that was not searched, and why."""
    n = 15
    sel = pd.read_parquet(
        paperlib.campaign_file(n, "selection.parquet").path, columns=["tic_id", "selected"]
    )
    status = pd.read_parquet(paperlib.campaign_file(n, "search_status.parquet").path)
    missing = sorted(
        set(sel.loc[sel["selected"], "tic_id"])
        - set(status.loc[status["state"] == SEARCHED, "tic_id"])
    )
    log_src = paperlib.campaign_file(n, "fetch_log.parquet")
    log = pd.read_parquet(log_src.path)
    t.add("droppedStars", len(missing), at(log_src, "tic_id"))
    tic = int(missing[0])
    failure = str(log.loc[log["tic_id"] == tic, "failures"].iloc[0])
    size = re.search(r"(\d+) bytes, its headers declare (\d+)", failure)
    if size is None:
        msg = f"no size in the failure of TIC {tic}: {failure}"
        raise ValueError(msg)
    t.add("droppedTic", tic, at(log_src, f"tic_id=={tic}"), str(tic))
    t.add("droppedBytes", int(size.group(1)), at(log_src, f"failures[tic_id=={tic}]"))
    t.add("droppedBytesDeclared", int(size.group(2)), at(log_src, f"failures[tic_id=={tic}]"))
    sector = re.search(r"_s(\d{4})-", failure)
    if sector is not None:
        t.add("droppedSector", int(sector.group(1)), at(log_src, f"failures[tic_id=={tic}]"))


def triage_totals(t: Table, rows: list[dict[str, Any]]) -> None:
    """Add the triage counts summed over the searched campaigns."""
    label = "previews/campaign-N[@newest]/triage/triage.json"
    promoted = sum(r.get("promoted", 0) for r in rows)
    review = sum(r.get("for_review", 0) for r in rows)
    survivors = sum(r.get("survivors", 0) for r in rows)
    t.add("promotedTotal", promoted, f"{label}#promoted")
    t.add("forReviewTotal", review, f"{label}#for_review")
    t.add("survivorsTotal", survivors, f"{label}#survivors")
    late = [r for r in rows if r["campaign"] >= 17 and "survivors" in r]  # noqa: PLR2004 - campaigns 17-20
    t.add("survivorsLate", sum(r["survivors"] for r in late), f"{label}#survivors (17-20)")


def recovery(t: Table) -> None:
    """Add the injection-recovery measurement of the triage."""
    src = Source("data", "triage_recovery/recovery.json")
    rec = read_json(src)
    t.add("recEvents", int(rec["survive"]["n"]), at(src, "survive.n"))
    t.add("recSurvive", int(rec["survive"]["k"]), at(src, "survive.k"))
    t.add(
        "recShare", rec["survive"]["share"], at(src, "survive.share"), pct(rec["survive"]["share"])
    )
    t.add("recShareLow", rec["survive"]["low"], at(src, "survive.low"), pct(rec["survive"]["low"]))
    t.add(
        "recShareHigh", rec["survive"]["high"], at(src, "survive.high"), pct(rec["survive"]["high"])
    )
    planet = rec["survive_among_planet_sized"]
    t.add("recPlanetN", int(planet["n"]), at(src, "survive_among_planet_sized.n"))
    t.add(
        "recPlanetShare",
        planet["share"],
        at(src, "survive_among_planet_sized.share"),
        pct(planet["share"]),
    )
    t.add(
        "recPlanetLow", planet["low"], at(src, "survive_among_planet_sized.low"), pct(planet["low"])
    )
    t.add(
        "recPlanetHigh",
        planet["high"],
        at(src, "survive_among_planet_sized.high"),
        pct(planet["high"]),
    )
    t.add(
        "recKnownLeftOut",
        int(rec["on_stars_matching_a_known_object_left_out"]),
        at(src, "known left out"),
    )
    names = {
        "edge": "Edge",
        "stellar depth": "Depth",
        "same time on other stars": "SameTime",
        "repeating events": "Repeating",
        "many TCEs": "Many",
        "second product shows no dimming": "SecondProduct",
    }
    for rule, tag in names.items():
        entry = rec["rules_in_force"].get(rule)
        if entry is None:
            continue
        for kind, key in (("set", "Set"), ("the only rule set", "Only")):
            share = entry[kind]["share"]
            t.add(
                f"rec{tag}{key}", share, at(src, f"rules_in_force.{rule}.{kind}.share"), pct(share)
            )
    cfg = rec["acceptance"]
    t.add(
        "recMaxRemoved",
        cfg["max_removed_fraction"],
        at(src, "acceptance.max_removed_fraction"),
        pct(cfg["max_removed_fraction"], 0),
    )
    t.add(
        "recMaxUpper",
        cfg["max_removed_upper"],
        at(src, "acceptance.max_removed_upper"),
        pct(cfg["max_removed_upper"], 0),
    )
    t.add(
        "recStarsPerCampaign",
        int(cfg["stars_per_campaign"]),
        at(src, "acceptance.stars_per_campaign"),
    )


def gate(t: Table) -> None:
    """Add the counts and test results of the validation gate on fold 1."""
    src = Source("data", "campaigns/gate/gate_fold1_report.json")
    g = read_json(src)
    t.add("gateObjects", int(g["counts"]["objects"]), at(src, "counts.objects"))
    t.add("gateDetectable", int(g["detection"]["n"]), at(src, "detection.n"))
    t.add("gateRecovered", int(g["detection"]["recovered"]), at(src, "detection.recovered"))
    t.add(
        "gateDetFraction",
        g["detection"]["fraction"],
        at(src, "detection.fraction"),
        fmt(g["detection"]["fraction"], 2),
    )
    lo, hi = g["detection"]["interval"]
    t.add("gateDetLow", lo, at(src, "detection.interval[0]"), fmt(lo, 2))
    t.add("gateDetHigh", hi, at(src, "detection.interval[1]"), fmt(hi, 2))
    duo = g["duo_containment"]
    t.add("gateDuoN", int(duo["n"]), at(src, "duo_containment.n"))
    t.add("gateDuoContained", int(duo["contained"]), at(src, "duo_containment.contained"))
    t.add(
        "gateDuoUpper",
        duo["interval"][1],
        at(src, "duo_containment.interval[1]"),
        fmt(duo["interval"][1], 2),
    )
    t.add("gateFitJobs", int(g["counts"]["fit_jobs"]), at(src, "counts.fit_jobs"))
    fails = [p for p, c in g["coverage"].items() if not c.get("passed", True)]
    t.add("gateCoverageFailed", len(fails), at(src, "coverage.*.passed"))
    pm_src = Source("repo", "paper/gate_postmortem.toml")
    pm = tomllib.loads(pm_src.path.read_text(encoding="utf-8"))
    cases, missed = pm["duo_cases"], pm["missed"]
    if sum(
        cases[k] for k in ("covered_none", "covered_one", "covered_three", "covered_two")
    ) != int(duo["n"]):
        msg = "gate_postmortem.toml: the duo cases do not add up to the report's"
        raise ValueError(msg)
    n_missed = int(g["detection"]["n"]) - int(g["detection"]["recovered"])
    if sum(int(v) for v in missed.values()) != n_missed:
        msg = "gate_postmortem.toml: the missed objects do not add up to the report's"
        raise ValueError(msg)
    t.add("gateMissed", n_missed, at(src, "detection.n-recovered"))
    for name, key in (
        ("gateDuoNone", "covered_none"),
        ("gateDuoOneOrThree", None),
        ("gateDuoTwo", "covered_two"),
        ("gateDuoTwoDetectable", "covered_two_detectable"),
        ("gateDuoRecoverablePromoted", "recoverable_promoted_true_period"),
    ):
        value = cases["covered_one"] + cases["covered_three"] if key is None else cases[key]
        t.add(name, int(value), at(pm_src, f"duo_cases.{key or 'covered_one+covered_three'}"))
    for name, key in (
        ("gateMissedSpoc", "below_single_threshold_spoc"),
        ("gateMissedQlp", "qlp_not_promoted"),
        ("gateMissedUnexplained", "unexplained"),
    ):
        t.add(name, int(missed[key]), at(pm_src, f"missed.{key}"))
    for name, key in (
        ("gateSnrRatio", "found_over_expected"),
        ("gateDepthRatio", "depth_found_over_archive"),
        ("gateNoiseRatio", "noise_over_assumed"),
        ("gateDurationRatio", "duration_over_t14"),
    ):
        value = float(pm["snr"][key])
        t.add(name, value, at(pm_src, f"snr.{key}"), fmt(value, 2))
    inj_src = Source("repo", "paper/injection_depth.json")
    inj = read_json(inj_src)
    t.add("injDepthSingles", int(inj["recovered_singles"]), at(inj_src, "recovered_singles"))
    for name, key in (
        ("injDepthRatio", "depth_ratio"),
        ("injSearchDepthRatio", "search_depth_ratio"),
        ("injDurationRatio", "duration_ratio"),
    ):
        value = float(inj[key]["median"])
        t.add(name, value, at(inj_src, f"{key}.median"), fmt(value, 2))


def vetting(t: Table) -> None:
    """Add the vetting results of the three stars."""
    tags = {171516986: "A", 176968859: "B", 28245562: "C"}
    n_vet = len(paperlib.VETTED_TICS)
    vet_src = f"tike:previews/{paperlib.VETTING_RUN}/<tic>/"
    t.add("vettedCount", n_vet, vet_src, WORDS[n_vet].lower())
    t.add("vettedCountCap", n_vet, vet_src, WORDS[n_vet])
    for tic, tag in tags.items():
        src = paperlib.vetting_file(tic, "vetting.json")
        v = read_json(src)
        tce = v["tce"]
        t.add(f"vet{tag}Tic", tic, at(src, "tic_id"), str(tic))
        t.add(f"vet{tag}Depth", tce["depth"], at(src, "tce.depth"), fmt(1000 * tce["depth"], 1))
        t.add(f"vet{tag}Snr", tce["snr"], at(src, "tce.snr"), fmt(tce["snr"], 1))
        t.add(f"vet{tag}Tmag", tce["tmag"], at(src, "tce.tmag"), fmt(tce["tmag"], 2))
        t.add(f"vet{tag}Campaign", v["campaign"], at(src, "campaign"), v["campaign"].split("-")[1])
        t.add(f"vet{tag}Neighbours", int(v["neighbours"]), at(src, "neighbours"))


def followup(t: Table) -> None:
    """Add the follow-up of TIC 28245562."""
    src = paperlib.followup_file("followup.json")
    f = read_json(src)
    ev = f["event"]
    t.add("candTic", int(f["tic_id"]), at(src, "tic_id"), str(f["tic_id"]))
    t.add("candTzero", ev["t0_btjd"][1], at(src, "event.t0_btjd[1]"), plain(ev["t0_btjd"][1], 3))
    t.add(
        "candTzeroErr",
        (ev["t0_btjd"][2] - ev["t0_btjd"][0]) / 2,
        at(src, "event.t0_btjd"),
        fmt((ev["t0_btjd"][2] - ev["t0_btjd"][0]) / 2, 3),
    )
    t.add("candDepth", ev["depth"][0], at(src, "event.depth[0]"), fmt(1000 * ev["depth"][0], 2))
    t.add("candDepthErr", ev["depth"][1], at(src, "event.depth[1]"), fmt(1000 * ev["depth"][1], 2))
    t.add("candSector", int(ev["sector"]), at(src, "event.sector"))
    t.add(
        "candTfourteen",
        ev["t14_days"][1],
        at(src, "event.t14_days[1]"),
        fmt(24 * ev["t14_days"][1], 2),
    )
    t14 = f["fit"]["percentiles"]["t14_days"]
    t.add("candTfourteenLow", t14[0], at(src, "fit.percentiles.t14_days[0]"), fmt(24 * t14[0], 2))
    t.add("candTfourteenHigh", t14[2], at(src, "fit.percentiles.t14_days[2]"), fmt(24 * t14[2], 2))
    t.add(
        "candTfourteenWindow",
        ev["t14_window_days"],
        at(src, "event.t14_window_days"),
        fmt(24 * ev["t14_window_days"], 2),
    )
    p = f["fit"]["percentiles"]
    for key, tag, scale, digits in (
        ("b", "B", 1.0, 2),
        ("k", "K", 1.0, 3),
        ("radius_rjup", "Radius", 1.0, 2),
    ):
        mid, lo, hi = p[key][1], p[key][0], p[key][2]
        t.add(f"cand{tag}", mid, at(src, f"fit.percentiles.{key}[1]"), fmt(scale * mid, digits))
        t.add(f"cand{tag}Low", lo, at(src, f"fit.percentiles.{key}[0]"), fmt(scale * lo, digits))
        t.add(f"cand{tag}High", hi, at(src, f"fit.percentiles.{key}[2]"), fmt(scale * hi, digits))
    t.add(
        "candGrazing",
        f["fit"]["grazing_probability"],
        at(src, "fit.grazing_probability"),
        pct(f["fit"]["grazing_probability"], 0),
    )
    t.add(
        "candRadiusFloor",
        f["fit"]["radius_rjup_p2_5"],
        at(src, "fit.radius_rjup_p2_5"),
        fmt(f["fit"]["radius_rjup_p2_5"], 2),
    )
    star = f["fit"]["star"]
    t.add(
        "candRstar",
        star["radius_rsun"],
        at(src, "fit.star.radius_rsun"),
        fmt(star["radius_rsun"], 2),
    )
    t.add(
        "candRhoStar", star["rho_solar"], at(src, "fit.star.rho_solar"), fmt(star["rho_solar"], 2)
    )
    t.add(
        "candNeighbourSep",
        f["neighbour_separation_arcsec"],
        at(src, "neighbour_separation_arcsec"),
        fmt(f["neighbour_separation_arcsec"], 1),
    )
    t.add(
        "candNeighbourDG",
        f["neighbour_delta_g"],
        at(src, "neighbour_delta_g"),
        fmt(f["neighbour_delta_g"], 1),
    )
    f1 = f["F1"]
    t.add("candSectors", int(f1["sectors_with_data"]), at(src, "F1.sectors_with_data"))
    days, files = covered_union(f)
    t.add("candCoveredDays", days, files, fmt(days, 1))
    t.add("candFutureSectors", len(f1["future_sectors"]), at(src, "F1.future_sectors"))
    followup_periods(t, f, src)
    followup_prf(t, f, src)
    followup_arrays(t, f, src)


DAYS_TOLERANCE = 1e-6


def covered_union(f: dict[str, Any]) -> tuple[float, str]:
    """Return the days the candidate's light curves cover, each day counted once.

    The follow-up run's F1.covered_days summed the covered days of every light
    curve, so a day covered by TESS-SPOC and by QLP of one sector counted
    twice (fixed in scripts/p3_followup.py for later runs). The scan is
    repeated here on the run's saved points, with its own t14 and depth; each
    light curve's covered days must equal those of its coverage.csv.
    """
    from golge.config import load_config  # noqa: PLC0415
    from golge.followup import coverage  # noqa: PLC0415
    from golge.vetting.aliases import Series  # noqa: PLC0415

    cfg = load_config("exploratory")["followup"]
    points_src = paperlib.followup_file(f"lightcurves/tic{paperlib.CANDIDATE_TIC}_points.parquet")
    table_src = paperlib.followup_file("coverage.csv")
    points = pd.read_parquet(points_src.path)
    table = pd.read_csv(table_src.path)
    t14, depth = float(f["tce"]["duration_days"]), float(f["event"]["depth"][0])
    step = float(cfg["scan_step_t14"]) * t14
    spans: list[tuple[float, float]] = []
    for (sector, product), lc in points.groupby(["sector", "source_product"]):
        found = coverage.scan(Series.of(lc), t14, float(cfg["scan_step_t14"]))
        part = coverage.intervals(found.centre[coverage.covered(found, depth, cfg)], 0.5 * step)
        row = table[(table["sector"] == int(str(sector))) & (table["product"] == str(product))]
        days = sum(b - a for a, b in part)
        if len(row) != 1 or abs(float(row["covered_days"].iloc[0]) - days) > DAYS_TOLERANCE:
            msg = f"the scan of S{sector} {product} does not give the covered days of coverage.csv"
            raise SystemExit(msg)
        spans += part
    return coverage.union_days(spans), f"{points_src}; {table_src}#covered_days (union)"


def followup_periods(t: Table, f: dict[str, Any], src: Source) -> None:
    """Add the period posterior, its bands and the archives of the follow-up."""
    f2 = f["F2"]
    t.add(
        "candExclTess",
        f2["mass_excluded_by_tess"],
        at(src, "F2.mass_excluded_by_tess"),
        pct(f2["mass_excluded_by_tess"]),
    )
    t.add(
        "candExclAll",
        f["F3_mass_excluded_total"],
        at(src, "F3_mass_excluded_total"),
        pct(f["F3_mass_excluded_total"]),
    )
    t.add("candRangesAllowed", int(f2["ranges_allowed"]), at(src, "F2.ranges_allowed"))
    t.add("candGridPeriods", int(f2["grid_periods"]), at(src, "F2.grid_periods"))
    t.add("candSamples", int(f2["posterior_samples"]), at(src, "F2.posterior_samples"))
    t.add(
        "candSpanYears",
        f2["span_days"] / 365.25,
        at(src, "F2.span_days"),
        fmt(f2["span_days"] / 365.25, 1),
    )
    bands = {(30.0, 100.0): "Mid", (100.0, 300.0): "Long", (10.0, 30.0): "Short"}
    for b in f2["allowed_mass_by_band"]:
        band = bands.get((b["period_min_days"], b["period_max_days"]))
        if band:
            t.add(
                f"candBand{band}",
                b["mass_allowed"],
                at(src, f"F2.allowed_mass_by_band[{b['period_min_days']}-{b['period_max_days']}]"),
                pct(b["mass_allowed"]),
            )
            label = f"F2.allowed_mass_by_band[{b['period_min_days']}-{b['period_max_days']}]"
            t.add(
                f"candBand{band}Min",
                b["period_min_days"],
                at(src, label),
                fmt(b["period_min_days"], 0),
            )
            t.add(
                f"candBand{band}Max",
                b["period_max_days"],
                at(src, label),
                fmt(b["period_max_days"], 0),
            )
    archives = {"SuperWASP": "Wasp", "ASAS-SN": "Asassn", "Gaia DR4": "GaiaFour", "ZTF": "Ztf"}
    for name, tag in archives.items():
        a = f["F3"][name]
        t.add(f"cand{tag}Points", int(a["points"]), at(src, f"F3.{name}.points"))
        if "detection_limit_3sigma_ppt" in a:
            t.add(
                f"cand{tag}Limit",
                a["detection_limit_3sigma_ppt"],
                at(src, f"F3.{name}.detection_limit_3sigma_ppt"),
                fmt(a["detection_limit_3sigma_ppt"], 1),
            )
            t.add(
                f"cand{tag}Excl",
                a["share_tess_allowed_mass_excluded"],
                at(src, f"F3.{name}.share_tess_allowed_mass_excluded"),
                pct(a["share_tess_allowed_mass_excluded"]),
            )
        served = (
            int(a["points"])
            + sum(int(v) for v in a.get("cuts", {}).values() if isinstance(v, int))
            - int(a.get("cuts", {}).get("kept", 0))
        )
        t.add(f"cand{tag}Served", served, at(src, f"F3.{name}.points+cuts"))


def followup_prf(t: Table, f: dict[str, Any], src: Source) -> None:
    """Add the PRF fit, the catalogue rows and the other events of the follow-up."""
    f4 = f["F4"]
    t.add(
        "candShareTarget",
        f4["share_target"],
        at(src, "F4.share_target"),
        fmt(f4["share_target"], 2),
    )
    t.add("candShareSigma", f4["sigma"], at(src, "F4.sigma"), fmt(f4["sigma"], 2))
    t.add(
        "candShareNeighbour",
        f4["share_neighbour"],
        at(src, "F4.share_neighbour"),
        fmt(f4["share_neighbour"], 2),
    )
    t.add("candPrfStars", int(f4["stars_fitted"]), at(src, "F4.stars_fitted"))
    t.add(
        "candPrfChiOut",
        f4["chi2_reduced_out"],
        at(src, "F4.chi2_reduced_out"),
        fmt(f4["chi2_reduced_out"], 0),
    )
    t.add(
        "candPrfChiIn",
        f4["chi2_reduced_in"],
        at(src, "F4.chi2_reduced_in"),
        fmt(f4["chi2_reduced_in"], 0),
    )
    t.add("candCatalogueRows", int(f["F5_entries"]), at(src, "F5_entries"))
    events = paperlib.followup_file("events.csv")
    ev_tab = pd.read_csv(events.path)
    t.add("candOtherEvents", len(ev_tab), str(events))
    if len(ev_tab):
        first = ev_tab.iloc[0]
        tcol = next(c for c in ev_tab.columns if "btjd" in c.lower() or c.lower().startswith("t0"))
        t.add(
            "candOtherTzero",
            float(first[tcol]),
            f"{events}#{tcol}[0]",
            plain(float(first[tcol]), 2),
        )


def followup_arrays(t: Table, f: dict[str, Any], src: Source) -> None:
    """Add the values read from the arrays the follow-up saved beside followup.json."""
    t.add("candRunCode", f["code"], at(src, "code"), str(f["code"]).split("@", 1)[1])
    samples_src = paperlib.followup_file(arrays.SAMPLES)
    grid_src = paperlib.followup_file(arrays.GRID)
    period = pd.read_parquet(samples_src.path)["period"].to_numpy(dtype=float)
    if len(period) != int(f["F2"]["posterior_samples"]):
        msg = (
            f"{samples_src} holds {len(period)} samples, F2 reports {f['F2']['posterior_samples']}"
        )
        raise ValueError(msg)
    low, mid, high = (float(v) for v in np.percentile(period, [15.865, 50.0, 84.135]))
    for name, value in (("Median", mid), ("Low", low), ("High", high)):
        t.add(f"candPeriod{name}", value, f"{samples_src}#period", fmt(value, 0))
    grid = pd.read_parquet(grid_src.path)
    nearest = periods.nearest_index(grid["period_days"].to_numpy(dtype=float), period)
    archives = {"SuperWASP": "Wasp", "ASAS-SN": "Asassn", "Gaia DR4": "GaiaFour"}
    for name, tag in archives.items():
        excluded = grid[f"excluded_{arrays.column(name)}"].to_numpy(dtype=bool)
        tested = grid[f"tested_{arrays.column(name)}"].to_numpy(dtype=bool)
        label = f"{grid_src}#excluded_{arrays.column(name)}; {samples_src}#period"
        share = float(np.mean(excluded[nearest]))
        t.add(f"cand{tag}MassAll", share, label, pct(share))
        of_tested = float(excluded[tested].sum() / max(int(tested.sum()), 1))
        t.add(
            f"cand{tag}TestedExcluded",
            of_tested,
            f"{grid_src}#excluded_{arrays.column(name)}/tested_{arrays.column(name)}",
            pct(of_tested, 0),
        )
    f4 = f["F4"]
    t.add(
        "candShareSigmaBoot",
        f4["sigma_bootstrap"],
        at(src, "F4.sigma_bootstrap"),
        fmt(f4["sigma_bootstrap"], 2),
    )
    t.add(
        "candShareSigmaShift",
        f4["sigma_shift"],
        at(src, "F4.sigma_shift"),
        fmt(f4["sigma_shift"], 2),
    )
    boot_src = paperlib.followup_file(arrays.BOOTSTRAP)
    t.add("candBootstrapDraws", len(pd.read_parquet(boot_src.path)), str(boot_src))
    prf_src = paperlib.followup_file(arrays.PRF)
    images, _ = arrays.read_prf(prf_src.path.parent)
    mask = images["mask"].astype(bool)
    resid_diff = (images["residual_out"] - images["residual_in"])[mask]
    out_share = float(np.max(np.abs(images["residual_out"][mask])) / np.max(images["out"][mask]))
    diff_share = float(np.max(np.abs(resid_diff)) / np.max(images["difference"][mask]))
    t.add("candPrfResidOut", out_share, f"{prf_src}#RESIDUAL_OUT/OUT in MASK", pct(out_share))
    t.add(
        "candPrfResidDiff",
        diff_share,
        f"{prf_src}#RESIDUAL_IN-OUT/DIFFERENCE in MASK",
        pct(diff_share, 0),
    )
    # The difference's noise per pixel is at least twice the out-of-event variance of the
    # mean (WEIGHT is its inverse), since fewer cadences are in the event: this mean square
    # is an upper bound on the difference residual's reduced chi-square.
    chi_diff = float(np.mean(resid_diff**2 * images["weight"][mask] / 2.0))
    t.add(
        "candPrfChiDiff",
        chi_diff,
        f"{prf_src}#RESIDUAL_OUT-RESIDUAL_IN, WEIGHT in MASK",
        fmt(chi_diff, 1),
    )


def rate(t: Table) -> None:
    """Add the upper limit on the rate of long-period giant planets."""
    limit, sources = rate_limit.compute()
    src = "; ".join(
        dict.fromkeys(s.split("campaign-")[0] if "campaigns/campaign-" in s else s for s in sources)
    )
    src += "; campaigns/campaign-N/{search_status,selection,tic_params}.parquet"
    t.add("limitStars", limit.stars, src)
    t.add("limitStarsWithout", limit.stars_without_parameters, src)
    t.add("limitNeff", limit.n_eff, src, fmt(limit.n_eff, 1))
    t.add("limitTransit", limit.mean_transit, src, pct(limit.mean_transit, 2))
    t.add("limitCovered", limit.mean_covered, src, pct(limit.mean_covered, 0))
    t.add("limitEfficiency", limit.mean_efficiency, src, pct(limit.mean_efficiency, 0))
    t.add("limitUpperZero", limit.upper_zero, src, fmt(limit.upper_zero, 2))
    t.add("limitUpperOne", limit.upper_one, src, fmt(limit.upper_one, 2))
    t.add("limitRateZero", limit.rate_zero, src, pct(limit.rate_zero, 1))
    t.add("limitRateOne", limit.rate_one, src, pct(limit.rate_one, 1))
    t.add("limitUpperTwo", limit.upper_two, src, fmt(limit.upper_two, 2))
    t.add("limitRateTwo", limit.rate_two, src, pct(limit.rate_two, 1))
    # Three detections: the two stars above and TIC 171516986, the third star
    # the paper's own account does not rule out (Section 6).
    upper_three = rate_limit.poisson_upper(3, limit.confidence)
    t.add("limitUpperThree", upper_three, src + " (3 detections)", fmt(upper_three, 2))
    t.add(
        "limitRateThree",
        upper_three / limit.n_eff,
        src + " (3 detections)",
        pct(upper_three / limit.n_eff, 1),
    )
    t.add("limitPmin", limit.period_min, src, fmt(limit.period_min, 0))
    t.add("limitPmax", limit.period_max, src, fmt(limit.period_max, 0))
    t.add("limitConfidence", limit.confidence, src, pct(limit.confidence, 0))
    t.add("limitPlanetShare", limit.mean_planet_share, src, pct(limit.mean_planet_share, 0))
    t.add("limitThreeOrMore", limit.mean_three_or_more, src, pct(limit.mean_three_or_more, 0))
    t.add("limitTriageShare", limit.triage_share, src, pct(limit.triage_share, 1))
    t.add("limitSinglesRegenerated", limit.singles_regenerated, src)
    old = limit.legacy
    t.add("limitNeffOld", old.n_eff, src + " (first method)", fmt(old.n_eff, 0))
    t.add("limitRateZeroOld", old.rate_zero, src + " (first method)", pct(old.rate_zero, 1))
    t.add("limitRateOneOld", old.rate_one, src + " (first method)", pct(old.rate_one, 1))
    t.add("limitCoveredOld", old.mean_covered, src + " (first method)", pct(old.mean_covered, 0))
    t.add(
        "limitEfficiencyOld",
        old.mean_efficiency,
        src + " (first method)",
        pct(old.mean_efficiency, 0),
    )
    config = tomllib.loads(rate_limit.LIMIT.path.read_text(encoding="utf-8"))
    rule = frozenset(int(n) for n in config["rule_campaigns"])
    held, _ = rate_limit.compute(rule)
    label = f"{src} (without campaigns {sorted(rule)}, {rate_limit.LIMIT}#rule_campaigns)"
    t.add("limitHeldStars", held.stars, label)
    t.add("limitHeldNeff", held.n_eff, label, fmt(held.n_eff, 1))
    t.add("limitHeldRateZero", held.rate_zero, label, pct(held.rate_zero, 1))
    t.add("limitHeldRateTwo", held.rate_two, label, pct(held.rate_two, 1))
    t.add(
        "limitHeldRateThree",
        rate_limit.poisson_upper(3, held.confidence) / held.n_eff,
        label + " (3 detections)",
        pct(rate_limit.poisson_upper(3, held.confidence) / held.n_eff, 1),
    )
    t.add("limitHeldCampaigns", len(rule), label)


def injection_artefact(t: Table) -> None:
    """Add the injected single events recovered only through a duo TCE of two injected events.

    The injection campaign put up to ten single events on a star in one
    search. Two of them could be found together as one duo TCE, and the
    campaign's completeness counted the single as recovered; a real lone
    transit cannot be found that way. Only injections with a covered epoch
    count, as in Figure 3.
    """
    src = rate_limit.INJECTION
    inj = pd.read_parquet(src.path)
    singles = inj[(inj["mode"] == "single") & (inj["n_covered"] > 0)]
    old = singles["recovered"].astype(bool)
    new = singles["recovered_as"].astype(str).str.contains("single")
    label = f"{src}#mode=single, n_covered>0"
    t.add("injSinglesCovered", len(singles), label)
    t.add("injSinglesRecoveredOld", int(old.sum()), label + "; recovered")
    t.add("injSinglesRecoveredNew", int(new.sum()), label + "; recovered_as contains single")
    t.add("injSinglesOnlyDuo", int((old & ~new).sum()), label + "; recovered, no single TCE")
    t.add("injSinglesShareOld", float(old.mean()), label, pct(float(old.mean()), 1))
    t.add("injSinglesShareNew", float(new.mean()), label, pct(float(new.mean()), 1))


ECC_EXAMPLE = 0.3
ODD_RADIUS_TIC = 63015614


def candidate_extra(t: Table) -> None:
    """Add the Gaia DR3 astrometry and radial velocities of TIC 28245562 and the PRF chi-squares.

    From ``paper/cand_extra.json`` (paper/scripts/cand_extra.py), with the
    star's TIC parameters from its campaign's tic_params.parquet.
    """
    src = Source("repo", "paper/cand_extra.json")
    x = read_json(src)
    target = x["gaia_dr3"]["sources"][
        str(read_json(paperlib.followup_file("followup.json"))["gaia_dr3_target"])
    ]
    g = "gaia_dr3.sources.<target>."
    for name, key, digits in (
        ("candRuwe", "ruwe", 2),
        ("candAen", "astrometric_excess_noise", 3),
        ("candAenSig", "astrometric_excess_noise_sig", 1),
        ("candIpdMulti", "ipd_frac_multi_peak", 0),
        ("candNonSingle", "non_single_star", 0),
        ("candRvTransits", "rv_nb_transits", 0),
        ("candRvGof", "rv_renormalised_gof", 1),
        ("candRvAmp", "rv_amplitude_robust", 1),
        ("candRvError", "radial_velocity_error", 1),
        ("candGaiaTeff", "teff_gspphot", 0),
        ("candGaiaLogg", "logg_gspphot", 2),
    ):
        t.add(name, float(target[key]), at(src, g + key), fmt(float(target[key]), digits))
    p_value = float(target["rv_chisq_pvalue"])
    mantissa, exponent = f"{p_value:.0e}".split("e")
    t.add(
        "candRvPvalue",
        p_value,
        at(src, g + "rv_chisq_pvalue"),
        f"{mantissa}\\times10^{{{int(exponent)}}}",
    )
    distance = 1000.0 / float(target["parallax"])
    t.add("candDistance", distance, at(src, g + "parallax"), fmt(distance, 0))
    nss = sum(len(v) for v in x["gaia_dr3"]["nss_entries"].values())
    t.add("candNssEntries", nss, at(src, "gaia_dr3.nss_entries"))
    if not x["rv_variable_katz2023"]:
        msg = "cand_extra.json: the radial velocity is not variable by the Katz et al. criterion"
        raise SystemExit(msg)
    comp = x["companion"]
    t.add("candKmin", comp["k_min_kms"], at(src, "companion.k_min_kms"), fmt(comp["k_min_kms"], 0))
    words = {"30": "Thirty", "100": "Hundred", "300": "ThreeHundred", "1000": "Thousand"}
    for period, mass in comp["mass_msun_at_period_days"].items():
        t.add(
            f"candCompMass{words[period]}",
            mass,
            at(src, f"companion.mass_msun_at_period_days.{period}"),
            fmt(mass, 2),
        )
    prf_ = x["prf"]
    for name, key, digits in (
        ("candChiTarget", "chi2_target_only", 0),
        ("candChiNeighbour", "chi2_neighbour_only", 0),
        ("candDeltaChi", "delta_chi2_neighbour_minus_target", 0),
        ("candChiPixels", "pixels", 0),
        ("candNegativeStars", "stars_with_negative_flux", 0),
    ):
        t.add(name, prf_[key], at(src, f"prf.{key}"), fmt(float(prf_[key]), digits))
    # The target-only fit has two parameters (the target's flux and a background).
    # Scaling the weights so that its reduced chi-square is 1 divides the
    # difference of the two fits by that reduced chi-square.
    dof = int(prf_["pixels"]) - 2
    reduced = float(prf_["chi2_target_only"]) / dof
    t.add("candChiTargetDof", dof, at(src, "prf.pixels") + " - 2")
    t.add("candChiTargetReduced", reduced, at(src, "prf.chi2_target_only / dof"), fmt(reduced, 2))
    t.add(
        "candDeltaChiScaled",
        float(prf_["delta_chi2_neighbour_minus_target"]) / reduced,
        at(src, "prf.delta_chi2_neighbour_minus_target / reduced chi2 of the target-only fit"),
        fmt(float(prf_["delta_chi2_neighbour_minus_target"]) / reduced, 0),
    )
    # An eccentric orbit changes the duration by (1 + e sin w) / sqrt(1 - e^2)
    # (Kipping 2010) and the period implied by a duration and a density by the
    # cube of that factor; the range for e = ECC_EXAMPLE over all w.
    low = ((1 - ECC_EXAMPLE) / np.sqrt(1 - ECC_EXAMPLE**2)) ** 3
    high = ((1 + ECC_EXAMPLE) / np.sqrt(1 - ECC_EXAMPLE**2)) ** 3
    t.add(
        "candEccExample",
        ECC_EXAMPLE,
        "paper/scripts/numbers_table.py#ECC_EXAMPLE",
        fmt(ECC_EXAMPLE, 1),
    )
    t.add("candEccPeriodLow", low, "Kipping (2010): ((1 - e) / sqrt(1 - e^2))^3", fmt(low, 1))
    t.add("candEccPeriodHigh", high, "Kipping (2010): ((1 + e) / sqrt(1 - e^2))^3", fmt(high, 1))
    fu = paperlib.followup_file("followup.json")
    star = read_json(fu)["fit"]["star"]
    for name, key, digits in (
        ("candLdUOne", "u1", 2),
        ("candLdUTwo", "u2", 2),
        ("candLdSigma", "ld_sigma", 2),
        ("candRhoStarErr", "rho_error_solar", 2),
    ):
        t.add(name, float(star[key]), at(fu, f"fit.star.{key}"), fmt(float(star[key]), digits))
    tic = paperlib.campaign_file(18, "tic_params.parquet")
    params = pd.read_parquet(tic.path)
    row = params[params["ID"].astype("int64") == paperlib.CANDIDATE_TIC].iloc[0]
    t.add(
        "candNegativeStarsWord",
        int(prf_["stars_with_negative_flux"]),
        at(src, "prf.stars_with_negative_flux"),
        WORDS[int(prf_["stars_with_negative_flux"])],
    )
    # The semi-amplitude a Jupiter-mass companion would cause on the fit's median period.
    period = float(read_json(fu)["fit"]["percentiles"]["period"][1]) * 86400.0
    m_star, m_jup = float(row["mass"]) * 1.98847e30, 1.89813e27
    k_jup = (2 * np.pi * 6.674e-11 / period) ** (1 / 3) * m_jup / (m_star + m_jup) ** (2 / 3) / 1e3
    t.add("candKJupiter", k_jup, f"{fu}#fit.percentiles.period[1]; {tic}#mass", fmt(k_jup, 2))
    for name, key, digits in (
        ("candTeff", "Teff", 0),
        ("candLogg", "logg", 2),
        ("candMass", "mass", 2),
    ):
        t.add(name, float(row[key]), f"{tic}#{key}", fmt(float(row[key]), digits))


def eb_late_background(t: Table) -> None:
    """Add the background and both products' depths in the event windows of the late EB stars.

    For each star of the side report of campaigns 17 to 20 that no catalogue
    knows, its strongest event: the median background of the TESS-SPOC
    cadences within half a duration of the mid-time against that of the
    cadences one to three durations away (in units of the latter's standard
    deviation), and the depth in TESS-SPOC and in QLP the same way.
    """
    changes, depths, differences, files = [], [], [], []
    for n in range(17, 21):
        eb = paperlib.preview_file(n, "eb_candidates/eb_candidates.csv")
        if eb is None:
            continue
        files.append(str(eb))
        table = pd.read_csv(eb.path)
        table = table[~table["known"].astype(bool)]
        for tic in sorted(int(x) for x in table["tic_id"].unique()):
            group = table[table["tic_id"] == tic]
            event = group.sort_values("snr", ascending=False).iloc[0]
            points = pd.read_parquet(
                paperlib.campaign_file(n, f"lightcurves/tic{tic}_points.parquet").path
            )
            t0, d = float(event["t0_btjd"]), float(event["duration_days"])
            near = np.abs(points["time_btjd"].to_numpy(dtype=float) - t0)
            sector = int(points["sector"].to_numpy()[int(np.argmin(near))])
            depth = {}
            for product in ("TESS-SPOC", "QLP"):
                q = points[
                    (points["sector"] == sector)
                    & (points["source_product"] == product)
                    & (points["quality"] == 0)
                ]
                gap = (q["time_btjd"] - t0).abs()
                inside, outside = gap < 0.5 * d, (gap > d) & (gap < 3 * d)
                depth[product] = q["flux_norm"][outside].median() - q["flux_norm"][inside].median()
                if product == "TESS-SPOC":
                    spread = q["background"][outside].std()
                    changes.append(
                        abs(q["background"][inside].median() - q["background"][outside].median())
                        / spread
                    )
            depths.append(depth["TESS-SPOC"])
            differences.append(abs(depth["TESS-SPOC"] - depth["QLP"]))
    label = "; ".join(files) + "; campaigns/campaign-N/lightcurves/tic<ID>_points.parquet"
    t.add("ebLateBgMax", max(changes), label, fmt(max(changes), 1))
    t.add("ebLateDepthMin", min(depths), label, fmt(1000 * min(depths), 0))
    t.add("ebLateDepthMax", max(depths), label, fmt(1000 * max(depths), 0))
    t.add("ebLateDepthDiffMax", max(differences), label, fmt(1000 * max(differences), 0))


def campaign_pairs(t: Table) -> None:
    """Add why campaign 4 has far more promoted TCEs than campaign 14: duos of a few stars."""
    for n, tag in ((4, "Four"), (14, "Fourteen")):
        src = paperlib.preview_file(n, "promoted_tces.csv")
        if src is None:
            msg = f"campaign {n}: no promoted_tces.csv"
            raise SystemExit(msg)
        tces = pd.read_csv(src.path, usecols=["tic_id", "kind"])
        per_star = tces["tic_id"].value_counts()
        t.add(f"campaign{tag}Duos", int((tces["kind"] == "duo").sum()), f"{src}#kind")
        t.add(f"campaign{tag}TceStars", len(per_star), f"{src}#tic_id")
        t.add(f"campaign{tag}TopFour", int(per_star.head(4).sum()), f"{src}#tic_id")


def preregistrations(t: Table) -> None:
    """Write the table of pre-registrations, with each commit's date from git."""
    src = Source("repo", "docs/preregistrations.md")
    rows = []
    for line in src.path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 4 or not cells[1].startswith("`"):  # noqa: PLR2004 - rule, commit, date, document
            continue
        commits = re.findall(r"`([0-9a-f]{7})`", cells[1])
        dates = sorted({_commit_date(c) for c in commits})
        rows.append((cells[0], commits, dates))
    t.add("preregCount", len(rows), str(src))
    head = "% Generated by paper/scripts/numbers_table.py from docs/preregistrations.md and git."
    body = [head]
    for rule, commits, dates in rows:
        text = rule.replace("&", r"\&").replace("%", r"\%")
        body.append(f"{text} & \\texttt{{{', '.join(commits)}}} & {', '.join(dates)} \\\\")
    (paperlib.PAPER / "tab_prereg.tex").write_text(
        "\n".join(body) + "\n", encoding="utf-8", newline="\n"
    )


def _commit_date(commit: str) -> str:
    out = subprocess.run(  # noqa: S603 - fixed git arguments
        ["git", "show", "-s", "--format=%as", commit],  # noqa: S607 - git from PATH
        cwd=paperlib.REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def release(t: Table) -> None:
    """Add the repository URL, the released version and the DOIs the availability section prints."""
    project = Source("repo", "pyproject.toml")
    version = str(tomllib.loads(project.path.read_text(encoding="utf-8"))["project"]["version"])
    t.add("softwareVersion", version, at(project, "project.version"), version)
    src = Source("repo", "paper/release.toml")
    rel = tomllib.loads(src.path.read_text(encoding="utf-8"))
    t.add(
        "repoUrl",
        rel["repository_url"],
        at(src, "repository_url"),
        f"\\url{{{rel['repository_url']}}}",
    )
    for key, name in (
        ("software_doi", "softwareDoi"),
        ("concept_doi", "conceptDoi"),
        ("paper_doi", "paperDoi"),
    ):
        doi = str(rel[key]).strip()
        text = f"\\doi{{{doi}}}" if doi else "(DOI to be assigned on release)"
        t.add(name, doi or "none", at(src, key), text)


def survivor_stars(t: Table) -> None:
    """Add the number of stars the surviving TCEs of campaigns 17 to 20 lie on."""
    stars: set[int] = set()
    files = []
    for n in range(17, 21):
        src = paperlib.preview_file(n, "triage/triage.json")
        if src is None:
            continue
        files.append(str(src))
        stars |= {int(r["tic_id"]) for r in read_json(src)["survivors_shown"]}
    t.add("survivorStarsLate", len(stars), "; ".join(files) + "#survivors_shown.tic_id")


EVENT_WORDS = {0: "One", 1: "Two"}


def vetting_tests(t: Table) -> None:
    """Add the per-test numbers of the vetting of the three stars."""
    tags = {171516986: "A", 176968859: "B", 28245562: "C"}
    for tic, tag in tags.items():
        src = paperlib.vetting_file(tic, "vetting.json")
        v = read_json(src)
        for i, e in enumerate(v.get("T1", [])):
            ev = EVENT_WORDS[i]
            t.add(f"vet{tag}TOne{ev}Sector", int(e["sector"]), at(src, f"T1[{i}].sector"))
            t.add(
                f"vet{tag}TOne{ev}Offset",
                e["offset_arcsec"],
                at(src, f"T1[{i}].offset_arcsec"),
                fmt(e["offset_arcsec"], 1),
            )
            t.add(
                f"vet{tag}TOne{ev}Sigma",
                e["offset_sigma"],
                at(src, f"T1[{i}].offset_sigma"),
                fmt(e["offset_sigma"], 1),
            )
        for i, e in enumerate(v.get("T3", [])):
            ev = EVENT_WORDS[i]
            r = e["percentiles"]["radius_rjup"]
            t.add(
                f"vet{tag}TThree{ev}Radius",
                r[1],
                at(src, f"T3[{i}].percentiles.radius_rjup[1]"),
                fmt(r[1], 2),
            )
            t.add(
                f"vet{tag}TThree{ev}RadiusFloor",
                e["radius_rjup_p2_5"],
                at(src, f"T3[{i}].radius_rjup_p2_5"),
                fmt(e["radius_rjup_p2_5"], 2),
            )
            t.add(
                f"vet{tag}TThree{ev}Grazing",
                e["grazing_probability"],
                at(src, f"T3[{i}].grazing_probability"),
                fmt(e["grazing_probability"], 2),
            )
        if "T4" in v:
            t4 = v["T4"]
            t.add(f"vet{tag}TFourTested", int(t4["periods_tested"]), at(src, "T4.periods_tested"))
            allowed = t4["periods_allowed"]
            t.add(f"vet{tag}TFourAllowed", len(allowed), at(src, "T4.periods_allowed"))
            t.add(
                f"vet{tag}TFourLongest",
                max(allowed),
                at(src, "T4.periods_allowed"),
                fmt(max(allowed), 2),
            )
            t.add(
                f"vet{tag}TFourShortest",
                min(allowed),
                at(src, "T4.periods_allowed"),
                fmt(min(allowed), 2),
            )
            t.add(
                f"vet{tag}TFourSecondary",
                len(t4["periods_with_secondary"]),
                at(src, "T4.periods_with_secondary"),
            )
        if "T5" in v:
            t5 = v["T5"]
            for key, name in (
                ("spoc_mask_depth", "Mask"),
                ("tess_spoc_depth", "Spoc"),
                ("qlp_depth", "Qlp"),
            ):
                t.add(
                    f"vet{tag}TFive{name}",
                    t5[key][0],
                    at(src, f"T5.{key}[0]"),
                    fmt(1000 * t5[key][0], 1),
                )
        t.add(f"vet{tag}Verdict", v["verdict"], at(src, "verdict"), v["verdict"])


def other_dip(t: Table) -> None:
    """Add where the follow-up's second dip lies in its orbit (the operator's reading: a ramp)."""
    src = paperlib.followup_file("followup.json")
    tce = read_json(src)["tce"]
    orbit_start = tce["t0_btjd"] - tce["orbit_days_from_start"]
    events = paperlib.followup_file("events.csv")
    first = pd.read_csv(events.path).iloc[0]
    hours = 24.0 * (float(first["time_btjd"]) - orbit_start)
    label = f"{events}#time_btjd[0] - ({src}#tce.t0_btjd - tce.orbit_days_from_start)"
    t.add("candOtherHoursFromStart", hours, label, fmt(hours, 1))
    t.add(
        "candOtherDepth",
        float(first["depth"]),
        f"{events}#depth[0]",
        fmt(1000 * float(first["depth"]), 2),
    )
    t.add("candOtherSnr", float(first["snr"]), f"{events}#snr[0]", fmt(float(first["snr"]), 1))
    t.add(
        "candEventDaysFromStart",
        tce["orbit_days_from_start"],
        at(src, "tce.orbit_days_from_start"),
        fmt(tce["orbit_days_from_start"], 2),
    )


# Configuration values the text prints: macro name (after "gC"), file, key path, decimals.
CONFIG_VALUES: tuple[tuple[str, str, str, int], ...] = (
    ("BaselineDays", "selection", "baseline.min_days", 2),
    ("MinGalLat", "exploratory", "field_rule.min_abs_gal_lat_deg", 0),
    ("MaxQlpSectors", "exploratory", "field_rule.max_qlp_sectors", 0),
    ("PmaxWindow", "detrend", "window.p_max_days", 0),
    ("VetPmin", "exploratory", "vetting.period_min_days", 0),
    ("AliasMin", "exploratory", "vetting.alias_min_days", 0),
    ("VetPmax", "exploratory", "vetting.period_max_days", 0),
    ("RpRsMax", "detrend", "window.rp_rs_max", 1),
    ("BasisMin", "cotrend", "confirm.basis_min", 0),
    ("BasisCap", "cotrend", "confirm.basis_cap", 0),
    ("SysremK", "cotrend", "confirm.k", 0),
    ("RetentionLoss", "cotrend", "confirm.max_retention_loss", 2),
    ("RetentionHoursMin", "cotrend", "study.retention_hours.0", 0),
    ("RetentionHoursMax", "cotrend", "study.retention_hours.-1", 0),
    ("WindowSpoc", "detrend", "window.k.TESS-SPOC", 0),
    ("WindowQlp", "detrend", "window.k.QLP", 0),
    ("BenchmarkRetainedPct", "detrend", "benchmark.min_retained", -100),
    ("BenchmarkHours", "detrend", "benchmark.max_duration_hours", 0),
    ("OrbitTrimHours", "detrend", "masks.edge_trim_hours.QLP", 0),
    ("DurationMinHours", "search", "single.min_hours", 0),
    ("DurationStep", "search", "single.step_factor", 2),
    ("DurationCentreStep", "search", "single.step_fraction", 2),
    ("PairSigma", "search", "duo.depth_z_max", 0),
    ("PminDuo", "search", "aliases.p_min_days", 0),
    ("FarTarget", "search", "far.target_per_star", 2),
    ("SdeThreshold", "search", "periodic.sde_threshold", 1),
    ("SingleSpoc", "search", "single.snr_threshold.TESS-SPOC", 1),
    ("DuoSpoc", "search", "duo.snr_threshold.TESS-SPOC", 1),
    ("DuoQlp", "search", "duo.snr_threshold.QLP", 1),
    ("DuoQlpUncot", "search", "uncotrended.duo_snr_threshold.QLP", 1),
    ("ManyTces", "exploratory", "review.max_promoted_tces", 0),
    ("MaxDistinct", "exploratory", "triage.repeating.max_distinct_events", 0),
    ("BadFluxPct", "exploratory", "triage.bad_flux.max_fraction", -100),
    ("EdgeDays", "exploratory", "triage.edge.edge_days", 2),
    ("GapDays", "exploratory", "triage.edge.gap_days", 1),
    ("SameTimeStars", "exploratory", "triage.same_time.min_other_stars", 0),
    ("SameTimeDays", "exploratory", "triage.same_time.tolerance_days", 2),
    ("SameTimeRatio", "exploratory", "triage.same_time.min_ratio", 1),
    ("DepthRj", "exploratory", "triage.depth.max_radius_rjup", 0),
    ("BackgroundR", "exploratory", "flags.flux_background_correlation.min_abs_correlation", 1),
    ("SameTimeExcessSigma", "exploratory", "triage.same_time_excess.min_sigma", 0),
    ("SecondLookSigma", "exploratory", "second_look.min_second_product_sigma", 0),
    ("CentroidSigma", "exploratory", "vetting.centroid_sigma", 0),
    ("CentroidArcsec", "exploratory", "vetting.centroid_min_arcsec", 0),
    ("NeighbourArcsec", "exploratory", "vetting.neighbour_arcsec", 0),
    ("VetRadiusRj", "exploratory", "vetting.max_radius_rjup", 0),
    ("InjKMin", "validation", "injection.radius_ratio_min", 2),
    ("EpochCoveragePct", "search", "single.min_coverage", -100),
    ("WindowFloor", "detrend", "window.floor_days", 2),
    ("WindowCap", "detrend", "window.cap_days", 1),
    ("EclipticBand", "exploratory", "field_rule.min_abs_ecl_lat_deg", 0),
    ("InjKMax", "validation", "injection.radius_ratio_max", 1),
    ("GateDetection", "validation", "gate.min_detection_fraction", 2),
    ("GateDuo", "validation", "gate.min_duo_containment", 2),
)


def config_value(data: dict[str, Any], path: str) -> Any:  # noqa: ANN401 - TOML of any shape
    """Return the value at a dotted path (list indices allowed, -1 the last)."""
    value: Any = data
    for part in re.split(r"\.(?![^{]*})", path):
        if isinstance(value, list):
            value = value[int(part)]
        elif part in value:
            value = value[part]
        else:
            msg = f"no {part} in {path}"
            raise KeyError(msg)
    return value


def configuration(t: Table) -> None:
    """Add the configuration values the text prints, each from its file."""
    cache: dict[str, dict[str, Any]] = {}
    for name, file, path, digits in CONFIG_VALUES:
        src = Source("repo", f"configs/{file}.toml")
        if file not in cache:
            cache[file] = tomllib.loads(src.path.read_text(encoding="utf-8"))
        value = config_value(cache[file], path)
        text = pct(float(value), 0) if digits == -100 else fmt(float(value), digits)  # noqa: PLR2004
        t.add(f"c{name}", value, at(src, path), text)
    lim = Source("repo", "paper/limit.toml")
    k_bin = tomllib.loads(lim.path.read_text(encoding="utf-8"))["radius_ratio_bin"]
    lo, hi = (float(x) for x in str(k_bin).strip("(]").split(","))
    t.add("limitKLow", lo, at(lim, "radius_ratio_bin"), fmt(lo, 1))
    t.add("limitKHigh", hi, at(lim, "radius_ratio_bin"), fmt(hi, 1))
    # What the radius-ratio range means for a star of 1.2 solar radii (the
    # paper's example), and the radial-velocity occurrence it is compared with:
    # Cumming et al. (2008) give 10.5 % of Sun-like stars with a planet of
    # 0.3-10 Jupiter masses at 2-2000 d, distributed as P^0.26 dlnP.
    rj_rsun = 1.0 / RSUN_IN_RJUP
    example = 1.2
    jupiter_k = rj_rsun / example
    t.add("limitJupiterK", jupiter_k, "R_Jup / (1.2 R_Sun)", fmt(jupiter_k, 3))
    low_rj = lo * example / rj_rsun
    t.add("limitRangeLowRj", low_rj, "limitKLow x 1.2 R_Sun in R_Jup", fmt(low_rj, 1))
    beta, total, p_lo, p_hi = 0.26, 0.105, 2.0, 2000.0
    lim_cfg = tomllib.loads(lim.path.read_text(encoding="utf-8"))
    a, b = float(lim_cfg["period_min_days"]), float(lim_cfg["period_max_days"])
    share = (b**beta - a**beta) / (p_hi**beta - p_lo**beta)
    t.add(
        "limitRvRate",
        100 * total * share,
        "Cumming2008: 10.5 % x P^0.26 share",
        fmt(100 * total * share, 0),
    )
    cal = Source("repo", "docs/reports/p3-triage-calibration.md")
    found = re.search(r"hand-read: (\d+) promoted TCEs", cal.path.read_text(encoding="utf-8"))
    if found is None:
        msg = f"no count of hand-read TCEs in {cal}"
        raise ValueError(msg)
    t.add("cCalibrationTces", int(found.group(1)), at(cal, "Label paragraph"))
    plan = Source("repo", "docs/reports/p3-second-look.md")
    target = re.search(r"continue to ([\d,]+) stars", plan.path.read_text(encoding="utf-8"))
    if target is None:
        msg = f"no planned sample size in {plan}"
        raise ValueError(msg)
    t.add("planStars", int(target.group(1).replace(",", "")), at(plan, "continue to N stars"))


def survey_extras(t: Table) -> None:
    """Add the rule counts, the eclipsing-binary counts and the date of the newest data."""
    src = paperlib.preview_file(20, "triage/triage.json")
    if src is None:
        msg = "campaign 20 has no triage"
        raise FileNotFoundError(msg)
    tri = read_json(src)
    in_force = len(tri["cumulative_in_order"])
    t.add("rulesInForce", in_force, at(src, "cumulative_in_order"), WORDS[in_force].lower())
    later = tri["rules_written_after_campaigns_4_to_6"]
    not_adopted = sum(1 for r in later.values() if not r["adopted"])
    t.add(
        "rulesNotAdopted",
        not_adopted,
        at(src, "rules_written_after_campaigns_4_to_6"),
        WORDS[not_adopted].lower(),
    )
    early: set[tuple[int, int]] = set()
    late: set[tuple[int, int]] = set()
    files: list[str] = []
    for n in range(1, 21):
        eb = paperlib.preview_file(n, "eb_candidates/eb_candidates.csv")
        if eb is None:
            continue
        files.append(str(eb))
        table = pd.read_csv(eb.path)
        if "known" in table.columns:
            table = table[~table["known"].astype(bool)]
        stars = {(n, int(x)) for x in table["tic_id"]}
        (late if n >= 17 else early).update(stars)  # noqa: PLR2004 - campaigns 17-20
    label = "; ".join(files) + "#tic_id"
    t.add("ebStarsEarly", len(early), label, WORDS[len(early)].lower())
    t.add("ebStarsLate", len(late), label, WORDS[len(late)].lower())
    newest = max(
        read_json(s)["written_utc"]
        for n in range(1, 21)
        if (s := paperlib.preview_file(n, "triage/triage.json")) is not None
    )
    t.add(
        "dataDate",
        newest,
        "previews/campaign-N/triage/triage.json#written_utc (newest)",
        newest[:10],
    )
    sectors = paperlib.followup_file("sectors.csv")
    first = int(pd.read_csv(sectors.path)["sector"].min())
    t.add("candFirstSector", first, f"{sectors}#sector")


SEARCHED_CAMPAIGNS = (1, 2, *paperlib.TIKE_CAMPAIGNS)
GAP_TIC = 284992028
SURVIVORS_HEADER = (
    "% Generated by paper/scripts/numbers_table.py from the triage.json files and"
    " paper/readings.csv; do not edit."
)


def survey_verdict(campaign: int, tic: int, not_run: dict[int, str]) -> str:
    """Return the verdict of a survivor star vetted after the review, with its deciding tests.

    A star whose vetting could not run is listed in ``paper/vetting_not_run.csv``
    with the reason; a star in neither stops the table.
    """
    if tic in not_run:
        return f"not vetted: {not_run[tic]}"
    src = paperlib.survey_vetting_file(campaign, tic, "vetting.json")
    if not src.exists():
        msg = f"TIC {tic}: no vetting.json in {src} and not in paper/vetting_not_run.csv"
        raise ValueError(msg)
    v = paperlib.survey_vetting(campaign, tic)
    tests = ", ".join(str(x) for x in v["deciding_tests"])
    if v["verdict"] == "not a candidate":
        return f"not a candidate ({tests} fail{'s' if len(v['deciding_tests']) == 1 else ''})"
    if v["verdict"] == "TCE, vetting inconclusive":
        return f"vetting inconclusive ({tests} open)"
    return str(v["verdict"])


def survey_vetting_counts(t: Table) -> None:
    """Add how the survivor stars vetted after the review came out, by verdict."""
    not_run_src = Source("repo", "paper/vetting_not_run.csv")
    with not_run_src.path.open(encoding="utf-8", newline="") as fh:
        not_run = {int(r["tic_id"]) for r in csv.DictReader(fh)}
    stars: set[tuple[int, int]] = set()
    for n in SEARCHED_CAMPAIGNS:
        src = paperlib.preview_file(n, "triage/triage.json")
        if src is None:
            continue
        stars |= {(n, int(r["tic_id"])) for r in read_json(src)["survivors_shown"]}
    later = sorted((n, tic) for n, tic in stars if tic not in paperlib.VETTED_TICS)
    counts = {"not a candidate": 0, "TCE, vetting inconclusive": 0, "candidate": 0, "not run": 0}
    for n, tic in later:
        if tic in not_run:
            counts["not run"] += 1
            continue
        counts[str(paperlib.survey_vetting(n, tic)["verdict"])] += 1
    label = (
        f"previews/{paperlib.SURVEY_VETTING_RUN}/<TIC>/vetting.json and t6_rerun.json;"
        f" {not_run_src}"
    )
    t.add("vetLaterStars", len(later), label)
    t.add("vetSurvivorStars", len(stars), label)
    t.add("vetLaterNotCandidate", counts["not a candidate"], label)
    t.add("vetLaterInconclusive", counts["TCE, vetting inconclusive"], label)
    t.add("vetLaterCandidate", counts["candidate"], label)
    t.add("vetLaterNotRun", counts["not run"], label)


INCONCLUSIVE_HEADER = (
    "% Generated by paper/scripts/numbers_table.py from paper/inconclusive_extra.json; do not edit."
)


# Stars of Table tab:inconclusive the text names, by a tag (macro names have no digits).
NOTED_STARS = {
    348765779: "Vsx",
    198152175: "Ztf",
    361980695: "Orbit",
    367518654: "Double",
    207363651: "RuweA",
    386838610: "RuweB",
}


def notes(t: Table, src: Source, data: dict[str, Any]) -> None:
    """Add the TIC, RUWE and excess-noise significance of the stars the text names."""
    stars = {s["tic_id"]: s for s in data["stars"]}
    for tic, tag in NOTED_STARS.items():
        star = stars[tic]
        g = star["gaia_dr3"]
        key = f"{src}#{tic}.gaia_dr3"
        t.add(f"note{tag}Tic", tic, f"{src}#{tic}", str(tic))
        t.add(f"note{tag}Ruwe", float(g["ruwe"]), key, fmt(float(g["ruwe"]), 1))
        t.add(
            f"note{tag}AenSig",
            float(g["astrometric_excess_noise_sig"]),
            key,
            fmt(float(g["astrometric_excess_noise_sig"]), 0),
        )
        t.add(
            f"note{tag}Ipd",
            float(g["ipd_frac_multi_peak"]),
            key,
            fmt(float(g["ipd_frac_multi_peak"]), 0),
        )
    orbit = stars[361980695]["nss_two_body_orbits"][0]
    label = f"{src}#361980695.nss_two_body_orbits[0]"
    t.add("noteOrbitPeriod", orbit["period"], label, fmt(orbit["period"], 0))
    t.add("noteOrbitPeriodErr", orbit["period_error"], label, fmt(orbit["period_error"], 0))
    t.add("noteOrbitType", orbit["nss_solution_type"], label, str(orbit["nss_solution_type"]))
    g = stars[386838610]["gaia_dr3"]
    mant, expo = f"{float(g['rv_chisq_pvalue']):.0e}".split("e")
    t.add(
        "noteRuweBRvPvalue",
        float(g["rv_chisq_pvalue"]),
        f"{src}#386838610.gaia_dr3",
        f"{mant}\\times10^{{{int(expo)}}}",
    )
    t.add(
        "noteRuweBRvGof",
        float(g["rv_renormalised_gof"]),
        f"{src}#386838610.gaia_dr3",
        fmt(float(g["rv_renormalised_gof"]), 1),
    )


def inconclusive_table(t: Table) -> None:
    """Write the checks added after the review for every star the rules keep open or as candidate.

    From ``paper/inconclusive_extra.json`` (paper/scripts/inconclusive_extra.py):
    one row per star, TIC 28245562 first. Not pre-registered tests; no verdict
    depends on them. Adds the Gaia radii of TIC 63015614 and T3's radius with
    them, for the text.
    """
    src = Source("repo", "paper/inconclusive_extra.json")
    data = read_json(src)
    body = [INCONCLUSIVE_HEADER]
    for star in data["stars"]:
        g, rv, cat = star["gaia_dr3"], star["rv"], star["catalogues"]
        nss = sum(len(v) for v in star["nss_entries"].values())
        if rv["variable_katz2023"] is None:
            rv_cell = "no RV"
        else:
            p_value = float(g["rv_chisq_pvalue"])
            mant, expo = f"{p_value:.0e}".split("e")
            p_text = f"${mant}\\times10^{{{int(expo)}}}$" if p_value < 0.001 else fmt(p_value, 2)  # noqa: PLR2004 - print small p in powers of ten
            if p_value == 0:
                p_text = "0"  # the archive's value: below its floating-point floor
            rv_cell = (
                f"{int(g['rv_nb_transits'])}; {p_text}; "
                f"{signed(float(g['rv_renormalised_gof']), 1)}; "
                + ("yes" if rv["variable_katz2023"] else "no")
            )
        listed = [*(f"VSX {x}" for x in cat["vsx"]), *(f"TESS EB {x}" for x in cat["tess_ebs"])]
        tic = star["tic"]
        params = "/".join(
            (
                fmt(float(tic["teff_k"]), 0),
                fmt(float(tic["mass_msun"]), 2),
                fmt(float(tic["radius_rsun"]), 2),
            )
        )
        noise = fmt(float(g["astrometric_excess_noise"]), 3)
        noise_sig = fmt(float(g["astrometric_excess_noise_sig"]), 1)
        flags = f"{fmt(float(g['ipd_frac_multi_peak']), 0)}/{fmt(float(g['non_single_star']), 0)}"
        verdict = {"candidate": "cand.", "TCE, vetting inconclusive": "open"}[star["verdict"]]
        cells = [
            str(star["campaign"]),
            str(star["tic_id"]),
            verdict,
            params,
            fmt(float(star["distance_pc_from_parallax"]), 0),
            fmt(float(g["ruwe"]), 2),
            f"{noise} ({noise_sig})",
            f"{flags}/{nss}",
            rv_cell,
            "; ".join(listed).replace("_", "\\_") or "none",
        ]
        body.append(" & ".join(cells) + r" \\")
    (paperlib.PAPER / "tab_inconclusive.tex").write_text(
        "\n".join(body) + "\n", encoding="utf-8", newline="\n"
    )
    later = data["stars"][1:]
    open_ = sum(s["verdict"] == "TCE, vetting inconclusive" for s in later)
    t.add("inconclusiveStars", open_, f"{src}#stars: verdict inconclusive, without TIC 28245562")
    t.add("inconclusiveRows", len(data["stars"]), f"{src}#stars")
    t.add(
        "inconclusiveRvVariable",
        sum(bool(s["rv"]["variable_katz2023"]) for s in data["stars"]),
        f"{src}#stars.rv.variable_katz2023",
    )
    t.add(
        "catalogueArcsec",
        data["stars"][0]["catalogues_within_arcsec"],
        f"{src}#catalogues_within_arcsec",
        fmt(data["stars"][0]["catalogues_within_arcsec"], 0),
    )
    notes(t, src, data)
    odd = next(s for s in data["stars"] if s["tic_id"] == ODD_RADIUS_TIC)
    radii = odd["gaia_radii"]
    t.add(
        "oddRadiusFlame",
        radii["radius_flame"],
        f"{src}#{ODD_RADIUS_TIC}.gaia_radii.radius_flame",
        fmt(radii["radius_flame"], 2),
    )
    t.add(
        "oddRadiusGspphot",
        radii["radius_gspphot"],
        f"{src}#{ODD_RADIUS_TIC}.gaia_radii.radius_gspphot",
        fmt(radii["radius_gspphot"], 2),
    )
    event = odd["t3_radius_with_gaia_radius"][0]["radii"]
    for key, tag in (("tic", "Tic"), ("radius_flame", "Flame"), ("radius_gspphot", "Gspphot")):
        mid = event[key]["radius_rjup"][1]
        floor = event[key]["radius_rjup_p2_5"]
        label = f"{src}#{ODD_RADIUS_TIC}.t3_radius_with_gaia_radius[0].{key}"
        t.add(f"oddTThree{tag}", mid, label, fmt(mid, 2))
        t.add(f"oddTThree{tag}Floor", floor, label, fmt(floor, 2))
    for key, tag, digits in (
        ("teff_k", "Teff", 0),
        ("mass_msun", "Mass", 2),
        ("radius_rsun", "Radius", 2),
    ):
        t.add(
            f"odd{tag}",
            float(odd["tic"][key]),
            f"{src}#{ODD_RADIUS_TIC}.tic.{key}",
            fmt(float(odd["tic"][key]), digits),
        )


GAP_TIC = 284992028


def gap_extra(t: Table) -> None:  # noqa: PLR0915 - one star's added checks, one macro each
    """Add the checks added after the review on TIC 284992028 (paper/gap_extra.json).

    The star the rules keep as a candidate after T6 was run again; its event
    lies at a data gap. Also its row of paper/inconclusive_extra.json.
    """
    src = Source("repo", "paper/gap_extra.json")
    d = read_json(src)
    spoc, qlp = d["event_products"]
    second = d["second_event"]
    fit, dur = d["t3_fit"], d["durations"]
    t.add("gapTic", d["tic_id"], f"{src}#tic_id", str(d["tic_id"]))
    t.add("gapCampaign", d["campaign"], f"{src}#campaign")
    t.add("gapSector", d["event"]["sector"], f"{src}#event.sector")
    t.add("gapTime", d["event"]["t0_btjd"], f"{src}#event.t0_btjd", fmt(d["event"]["t0_btjd"], 2))
    t.add("gapDepth", d["event"]["depth"], f"{src}#event.depth", fmt(1e3 * d["event"]["depth"], 1))
    hours = 24.0 * d["event"]["duration_days"]
    t.add("gapTceHours", hours, f"{src}#event.duration_days", fmt(hours, 2))
    t.add(
        "gapReading",
        d["reading_before_vetting"],
        f"{src}#reading_before_vetting",
        str(d["reading_before_vetting"]),
    )
    gap = spoc["gaps"][-1]
    t.add("gapGapDays", gap["days"], f"{src}#event_products[0].gaps", fmt(gap["days"], 2))
    minutes = 60.0 * float(spoc["hours_after_gap_end"])
    t.add(
        "gapMinutesAfter", minutes, f"{src}#event_products[0].hours_after_gap_end", fmt(minutes, 0)
    )
    for tag, e in (("Spoc", spoc), ("Qlp", qlp)):
        key = f"{src}#event_products.{e['product']}"
        t.add(f"gapDetrended{tag}", e["depth_detrended"], key, fmt(1e3 * e["depth_detrended"], 1))
        t.add(
            f"gapDetrended{tag}Err",
            e["depth_detrended_error"],
            key,
            fmt(1e3 * e["depth_detrended_error"], 1),
        )
        t.add(f"gapWindow{tag}", e["detrend_window_days"], key, fmt(e["detrend_window_days"], 2))
    s2 = second["products"][0]
    t.add(
        "gapSecondTime", second["t0_btjd"], f"{src}#second_event.t0_btjd", fmt(second["t0_btjd"], 2)
    )
    t.add("gapSecondSector", second["sector"], f"{src}#second_event.sector")
    t.add(
        "gapSecondToEnd",
        second["orbit_days_to_end"],
        f"{src}#second_event.orbit_days_to_end",
        fmt(second["orbit_days_to_end"], 2),
    )
    t.add(
        "gapSecondRaw",
        s2["depth_raw"],
        f"{src}#second_event.products[0]",
        fmt(1e3 * s2["depth_raw"], 1),
    )
    t.add(
        "gapSecondDetrended",
        s2["depth_detrended"],
        f"{src}#second_event.products[0]",
        fmt(1e3 * s2["depth_detrended"], 1),
    )
    t.add(
        "gapSecondDetrendedErr",
        s2["depth_detrended_error"],
        f"{src}#second_event.products[0]",
        fmt(1e3 * s2["depth_detrended_error"], 1),
    )
    t.add(
        "gapFitWindow", fit["window_days"], f"{src}#t3_fit.window_days", fmt(fit["window_days"], 2)
    )
    t.add(
        "gapFitFirst",
        fit["first_fitted_cadence_days_from_t0"],
        f"{src}#t3_fit",
        fmt(fit["first_fitted_cadence_days_from_t0"], 3),
    )
    # Good data start at the first fitted cadence (the two cadences after the gap
    # are flagged); the TCE's own ingress is half its duration before mid-time.
    lead = -1440.0 * float(fit["first_fitted_cadence_days_from_t0"]) - 30.0 * hours
    t.add("gapIngressMinutes", lead, f"{src}#t3_fit; event.duration_days", fmt(lead, 0))
    for i, tag in enumerate(("Low", "", "High")):
        t.add(
            f"gapFitTFourteen{tag}",
            fit["t14_days"][i],
            f"{src}#t3_fit.t14_days",
            fmt(fit["t14_days"][i], 2),
        )
        t.add(
            f"gapFitRadius{tag}",
            fit["radius_rjup"][i],
            f"{src}#t3_fit.radius_rjup",
            fmt(fit["radius_rjup"][i], 2),
        )
    t.add(
        "gapFitFloor",
        fit["radius_rjup_p2_5"],
        f"{src}#t3_fit.radius_rjup_p2_5",
        fmt(fit["radius_rjup_p2_5"], 2),
    )
    t1 = d["t1"]
    t.add("gapTOneOffset", t1["offset_arcsec"], f"{src}#t1", fmt(t1["offset_arcsec"], 1))
    t.add("gapTOneSigma", t1["offset_sigma"], f"{src}#t1", fmt(t1["offset_sigma"], 1))
    t.add("gapTOneIn", t1["n_in"], f"{src}#t1")
    t.add("gapTOneOut", t1["n_out"], f"{src}#t1")
    central = dur["central_t14_days_at_rho_minus2sigma_rho_plus2sigma"]
    mid = central[f"{dur['rho_solar']:.4f}"]
    periods = dur["periods_days"]
    for period, tag in ((1.0, "One"), (100.0, "Hundred"), (3000.0, "Long")):
        value = 24.0 * mid[periods.index(period)]
        t.add(f"gapCentral{tag}", value, f"{src}#durations", fmt(value, 0 if value > 10 else 1))  # noqa: PLR2004 - hours to the nearest hour above ten
    t.add("gapCentralPmax", periods[-1], f"{src}#durations.periods_days", fmt(periods[-1], 0))
    t.add(
        "gapBMin",
        min(dur["b_for_tce_duration"]),
        f"{src}#durations.b_for_tce_duration",
        fmt(min(dur["b_for_tce_duration"]), 2),
    )
    t.add("gapRho", dur["rho_solar"], f"{src}#durations.rho_solar", fmt(dur["rho_solar"], 2))
    t.add(
        "gapRhoErr",
        dur["rho_error_solar"],
        f"{src}#durations.rho_error_solar",
        fmt(dur["rho_error_solar"], 2),
    )
    t.add(
        "gapPeriod",
        d["photometric_period_days"],
        f"{src}#photometric_period_days",
        fmt(d["photometric_period_days"], 2),
    )
    amps = [p["peak_to_peak"] for p in d["photometric_periods"]]
    t.add("gapAmpLow", min(amps), f"{src}#photometric_periods.peak_to_peak", pct(min(amps), 1))
    t.add("gapAmpHigh", max(amps), f"{src}#photometric_periods.peak_to_peak", pct(max(amps), 1))
    t.add("gapKmin", d["rv_k_min_kms"], f"{src}#rv_k_min_kms", fmt(d["rv_k_min_kms"], 0))
    masses = d["companion_mass_msun"]
    t.add(
        "gapMassP",
        masses["at_photometric_period"],
        f"{src}#companion_mass_msun",
        fmt(masses["at_photometric_period"], 2),
    )
    t.add(
        "gapMassTwoP",
        masses["at_twice_photometric_period"],
        f"{src}#companion_mass_msun",
        fmt(masses["at_twice_photometric_period"], 2),
    )
    extra = Source("repo", "paper/inconclusive_extra.json")
    star = next(s for s in read_json(extra)["stars"] if s["tic_id"] == GAP_TIC)
    g = star["gaia_dr3"]
    t.add(
        "gapMassThirty",
        star["rv"]["mass_msun_at_period_days"]["30"],
        f"{extra}#{GAP_TIC}.rv",
        fmt(star["rv"]["mass_msun_at_period_days"]["30"], 1),
    )
    for name, key, digits in (
        ("gapRuwe", "ruwe", 2),
        ("gapAen", "astrometric_excess_noise", 3),
        ("gapAenSig", "astrometric_excess_noise_sig", 1),
        ("gapRvGof", "rv_renormalised_gof", 1),
        ("gapRvAmp", "rv_amplitude_robust", 0),
        ("gapRvTransits", "rv_nb_transits", 0),
        ("gapIpdMulti", "ipd_frac_multi_peak", 0),
        ("gapNonSingle", "non_single_star", 0),
    ):
        t.add(name, float(g[key]), f"{extra}#{GAP_TIC}.gaia_dr3.{key}", fmt(float(g[key]), digits))
    p_value = float(g["rv_chisq_pvalue"])
    t.add(
        "gapRvPvalue",
        p_value,
        f"{extra}#{GAP_TIC}.gaia_dr3.rv_chisq_pvalue",
        "0" if p_value == 0 else f"{p_value:.0e}",
    )
    nss = sum(len(v) for v in star["nss_entries"].values())
    t.add("gapNssEntries", nss, f"{extra}#{GAP_TIC}.nss_entries")
    radii = star["gaia_radii"]
    t.add(
        "gapFlame",
        radii["radius_flame"],
        f"{extra}#{GAP_TIC}.gaia_radii",
        fmt(radii["radius_flame"], 2),
    )
    t.add(
        "gapGspphot",
        radii["radius_gspphot"],
        f"{extra}#{GAP_TIC}.gaia_radii",
        fmt(radii["radius_gspphot"], 2),
    )
    t.add(
        "gapDistance",
        star["distance_pc_from_parallax"],
        f"{extra}#{GAP_TIC}",
        fmt(star["distance_pc_from_parallax"], 0),
    )
    for key, tag, digits in (
        ("teff_k", "Teff", 0),
        ("mass_msun", "Mass", 2),
        ("radius_rsun", "Radius", 2),
    ):
        t.add(
            f"gap{tag}",
            float(star["tic"][key]),
            f"{extra}#{GAP_TIC}.tic.{key}",
            fmt(float(star["tic"][key]), digits),
        )


def limit_all_open(t: Table) -> None:
    """Add the limit if every survivor star the vetting did not rule out were a detection.

    The stars whose verdict is not "not a candidate", the two not vetted
    included. Also the most detections for which the limit stays below one.
    """
    first = sum(
        paperlib.first_vetting(tic)["verdict"] != "not a candidate" for tic in paperlib.VETTED_TICS
    )
    n_open = first + sum(
        int(t.value(name))
        for name in ("vetLaterInconclusive", "vetLaterCandidate", "vetLaterNotRun")
    )
    n_eff = float(t.value("limitNeff"))
    confidence = float(t.value("limitConfidence"))
    src = "limitNeff; vetLater counts; the first run's vetting.json"
    rate = rate_limit.poisson_upper(n_open, confidence) / n_eff
    most = 0
    while rate_limit.poisson_upper(most + 1, confidence) < n_eff:
        most += 1
    t.add("limitOpenStars", n_open, src)
    t.add("limitOpenOthers", n_open - 2, src + " (without the two followed-up stars)")
    t.add("limitRateOpen", rate, src, pct(rate, 0))
    t.add("limitMostDetections", most, src)


def survivors_table(t: Table) -> None:
    """Write the table of every TCE the triage left, with its vetting verdict or reading.

    A vetted star's reading is its verdict; every other survivor's reading is
    taken from ``paper/readings.csv``, which names the report each comes from.
    A survivor without a reading stops the table.
    """
    verdicts = {tic: paperlib.first_vetting(tic)["verdict"] for tic in paperlib.VETTED_TICS}
    readings_src = Source("repo", "paper/readings.csv")
    with readings_src.path.open(encoding="utf-8", newline="") as fh:
        readings = {
            (int(r["campaign"]), int(r["tic_id"]), r["t0_btjd"]): r["reading"]
            for r in csv.DictReader(fh)
        }
    not_run_src = Source("repo", "paper/vetting_not_run.csv")
    with not_run_src.path.open(encoding="utf-8", newline="") as fh:
        not_run = {int(r["tic_id"]): r["reason"] for r in csv.DictReader(fh)}
    body = [SURVIVORS_HEADER]
    used: set[tuple[int, int, str]] = set()
    missing: list[str] = []
    for n in SEARCHED_CAMPAIGNS:
        src = paperlib.preview_file(n, "triage/triage.json")
        if src is None:
            continue
        for r in read_json(src)["survivors_shown"]:
            tic = int(r["tic_id"])
            key = (n, tic, plain(float(r["t0_btjd"]), 2))
            if tic == paperlib.CANDIDATE_TIC:
                t.add(
                    "candTriageDuration",
                    float(r["duration_days"]),
                    f"{src}#survivors_shown[{tic}].duration_days",
                    fmt(24 * float(r["duration_days"]), 1),
                )
            if tic in verdicts:
                reading = str(verdicts[tic])
                if tic == paperlib.CANDIDATE_TIC:
                    reading += "; followed up (Section~\\ref{sec:candidate})"
            elif key in readings:
                reading = f"{survey_verdict(n, tic, not_run)}; read: {readings[key]}"
                used.add(key)
            else:
                missing.append(f"campaign {n}, TIC {tic}, BTJD {key[2]}")
                continue
            # docs/reports/p3-masked-pass-sign.md: a depth <= 0 is the masked-pass defect.
            mark = r"$^\dagger$" if float(r["depth"]) <= 0 else ""
            cells = [
                str(n),
                f"{tic}{mark}",
                str(r["kind"]),
                key[2],
                fmt(1000 * float(r["depth"]), 1).replace("-", "$-$", 1),
                fmt(24 * float(r["duration_days"]), 1),
                fmt(float(r["snr"]), 1),
                reading,
            ]
            body.append(" & ".join(cells) + r" \\")
    unused = sorted(set(readings) - used)
    if missing or unused:
        msg = f"survivors without a reading: {missing}; readings of no survivor: {unused}"
        raise ValueError(msg)
    rows = len(body) - 1
    t.add("survivorRows", rows, "previews/campaign-N[@newest]/triage/triage.json#survivors_shown")
    total = int(t.value("survivorsTotal"))
    if rows != total:
        msg = f"the survivor table has {rows} rows, the campaigns {total} survivors"
        raise ValueError(msg)
    (paperlib.PAPER / "tab_survivors.tex").write_text(
        "\n".join(body) + "\n", encoding="utf-8", newline="\n"
    )


def _git(*args: str) -> str:
    """Return the output of one git command in the repository."""
    return subprocess.run(  # noqa: S603 - fixed git arguments
        ["git", *args],  # noqa: S607 - git from PATH
        cwd=paperlib.REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def campaign_sde(t: Table) -> None:
    """Add the periodic SDE threshold each campaign ran with, from the configuration in git.

    A campaign's runs.jsonl records the date of its first search, not its
    commit; the threshold is read from configs/search.toml at the last commit
    before that date. A campaign run on TIKE ran a kit made at or before that
    date, and the threshold has one value from long before the first campaign.
    """
    values: dict[int, float] = {}
    for n in SEARCHED_CAMPAIGNS:
        runs = paperlib.campaign_file(n, "runs.jsonl")
        starts = [
            str(record["utc"])
            for record in (
                json.loads(line)
                for line in runs.path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            )
            if record.get("command") == "explore-search"
        ]
        if not starts:
            continue
        commit = _git("rev-list", "-1", f"--before={min(starts)}", "HEAD").strip()
        config = tomllib.loads(_git("show", f"{commit}:configs/search.toml"))
        values[n] = float(config["periodic"]["sde_threshold"])
    distinct = sorted(set(values.values()))
    label = (
        "campaigns/campaign-N/runs.jsonl#explore-search utc;"
        " git show <commit before it>:configs/search.toml#periodic.sde_threshold"
    )
    t.add("sdeCampaigns", len(values), label)
    t.add("sdeDistinct", len(distinct), label)
    if len(distinct) != 1:
        msg = f"the campaigns ran with different periodic thresholds: {values}"
        raise ValueError(msg)
    now = float(
        tomllib.loads(Source("repo", "configs/search.toml").path.read_text(encoding="utf-8"))[
            "periodic"
        ]["sde_threshold"]
    )
    if distinct[0] != now:
        msg = f"the campaigns ran with SDE {distinct[0]}, the configuration now holds {now}"
        raise ValueError(msg)


def signed(value: float, digits: int = 0) -> str:
    """Return ``fmt`` with a minus sign set for math mode."""
    return fmt(value, digits).replace("-", "$-$", 1)


def dr4_extra(t: Table) -> None:  # noqa: PLR0915 - one file, three stars
    """Add the Gaia DR4 checks added after the second review (paper/dr4_extra.json)."""
    src = Source("repo", "paper/dr4_extra.json")
    d = read_json(src)
    c = d["candidate"]
    sb1 = c["sb1"]
    for name, key, digits in (
        ("candDrFourP", "period", 1),
        ("candDrFourPErr", "period_error", 1),
        ("candDrFourE", "eccentricity", 2),
        ("candDrFourEErr", "eccentricity_error", 2),
        ("candDrFourOmega", "arg_periastron", 0),
        ("candDrFourOmegaErr", "arg_periastron_error", 0),
        ("candDrFourK", "semi_amplitude_primary", 1),
        ("candDrFourKErr", "semi_amplitude_primary_error", 1),
        ("candDrFourSig", "significance", 1),
    ):
        t.add(name, sb1[key], at(src, f"candidate.sb1.{key}"), fmt(float(sb1[key]), digits))
    t.add(
        "candDrFourMtwo",
        c["masses"]["m2_lower"],
        at(src, "candidate.masses.m2_lower"),
        fmt(float(c["masses"]["m2_lower"]), 2),
    )
    t.add(
        "candDrFourMone",
        c["masses"]["m1"],
        at(src, "candidate.masses.m1"),
        fmt(float(c["masses"]["m1"]), 2),
    )
    star = d["stars"][str(paperlib.CANDIDATE_TIC)]
    rvs, g4 = star["all_source_rvs"][0], star["gaia_source"][0]
    t.add("candDrFourRvN", int(rvs["rv_nb_transits"]), at(src, "stars.28245562.all_source_rvs"))
    t.add(
        "candDrFourRuwe", g4["ruwe"], at(src, "stars.28245562.gaia_source.ruwe"), fmt(g4["ruwe"], 2)
    )
    t.add(
        "candDrFourAen",
        g4["astrometric_excess_noise"],
        at(src, "stars.28245562.gaia_source.astrometric_excess_noise"),
        fmt(g4["astrometric_excess_noise"], 3),
    )
    ep = c["epoch_rv"]
    if not ep["retrieved"]:
        msg = "dr4_extra.json: the epoch radial velocities were not retrieved; the text needs them"
        raise ValueError(msg)
    fit = ep["fit"]
    lab = at(src, "candidate.epoch_rv.fit")
    t.add("candRvFitN", int(ep["epochs"]), at(src, "candidate.epoch_rv.epochs"))
    t.add("candRvFitP", fit["period_days"], lab, fmt(fit["period_days"], 1))
    t.add("candRvFitE", fit["eccentricity"], lab, fmt(fit["eccentricity"], 2))
    t.add("candRvFitK", fit["semi_amplitude_kms"], lab, fmt(fit["semi_amplitude_kms"], 1))
    t.add("candRvFitFm", fit["mass_function_msun"], lab, fmt(fit["mass_function_msun"], 3))
    t.add(
        "candRvFitMtwo", fit["companion_min_mass_msun"], lab, fmt(fit["companion_min_mass_msun"], 2)
    )
    t.add("candRvFitChi", fit["chi2"], lab, fmt(fit["chi2"], 1))
    t.add("candRvFitDof", int(fit["dof"]), lab)
    t.add("candRvFitChiConst", fit["chi2_constant"], lab, fmt(fit["chi2_constant"], 0))
    t.add("candRvFitSecondP", fit["second_period_days"], lab, fmt(fit["second_period_days"], 0))
    t.add("candRvFitSecondDchi", fit["second_delta_chi2"], lab, fmt(fit["second_delta_chi2"], 0))
    con = fit["constrained"]
    # One more constraint (the conjunction at the event): Delta chi2 with one
    # degree of freedom, as a Gaussian significance, before and after scaling
    # by the reduced chi2 of the free fit.
    reduced = float(fit["chi2"]) / int(fit["dof"])
    t.add("candRvFitReduced", reduced, lab, fmt(reduced, 2))
    sigma = float(np.sqrt(con["delta_chi2"]))
    t.add("candRvFitConSigma", sigma, lab + " (sqrt delta chi2)", fmt(sigma, 1))
    scaled = float(np.sqrt(con["delta_chi2"] / reduced))
    t.add("candRvFitConSigmaScaled", scaled, lab + " (sqrt delta chi2 / reduced)", fmt(scaled, 1))
    t.add("candRvFitConP", con["period_days"], lab, fmt(con["period_days"], 1))
    t.add("candRvFitConE", con["eccentricity"], lab, fmt(con["eccentricity"], 2))
    t.add("candRvFitConK", con["semi_amplitude_kms"], lab, fmt(con["semi_amplitude_kms"], 0))
    t.add("candRvFitConDchi", con["delta_chi2"], lab, fmt(con["delta_chi2"], 1))
    lo, mid, hi = c["conjunction"]["event_minus_conjunction_days"]
    lab = at(src, "candidate.conjunction")
    t.add("candConjMid", mid, lab, signed(mid))
    t.add("candConjLow", lo, lab, signed(lo))
    t.add("candConjHigh", hi, lab, signed(hi))
    cycles = c["conjunction"]["cycles_from_reference"]
    t.add("candConjCycles", cycles, lab, fmt(cycles, 0))
    ecl = c["eclipse"]
    lab = at(src, "candidate.eclipse")
    for name, key in (
        ("candEclFactor", "duration_factor"),
        ("candEclCentral", "central_t14_hours"),
    ):
        lo, mid, hi = ecl[key]
        digits = 2 if name == "candEclFactor" else 0
        t.add(name, mid, lab, fmt(mid, digits))
        t.add(name + "Low", lo, lab, fmt(lo, digits))
        t.add(name + "High", hi, lab, fmt(hi, digits))
    import dr4_extra as dr4  # noqa: PLC0415 - imports the follow-up script

    point = dr4.duration_factor(float(sb1["eccentricity"]), float(sb1["arg_periastron"]))
    t.add("candEclFactorPoint", point, at(src, "candidate.sb1 (e, omega)"), fmt(point, 2))
    f_m = dr4.mass_function(
        float(sb1["period"]), float(sb1["semi_amplitude_primary"]), float(sb1["eccentricity"])
    )
    m_min = dr4.minimum_mass(f_m, float(c["masses"]["m1"]))
    t.add("candDrFourFm", f_m, at(src, "candidate.sb1"), fmt(f_m, 3))
    t.add("candDrFourMmin", m_min, at(src, "candidate.sb1; masses.m1"), fmt(m_min, 2))
    lo, mid, hi = dr4.minimum_mass_percentiles(sb1, c["masses"])
    lab_m = at(src, "candidate.sb1, masses (dr4_extra.minimum_mass_percentiles)")
    t.add("candDrFourMminLow", lo, lab_m, fmt(lo, 2))
    t.add("candDrFourMminMid", mid, lab_m, fmt(mid, 2))
    t.add("candDrFourMminHigh", hi, lab_m, fmt(hi, 2))
    t.add(
        "candEclCircular",
        ecl["central_t14_hours_circular"],
        lab,
        fmt(ecl["central_t14_hours_circular"], 0),
    )
    lo, mid, hi = ecl["b_for_fitted_t14"]
    t.add("candEclB", mid, lab, fmt(mid, 2))
    t.add("candEclBLow", lo, lab, fmt(lo, 2))
    t.add("candEclBHigh", hi, lab, fmt(hi, 2))
    rms = c["photocentre"]["along_scan_rms_mas"]
    lab = at(src, "candidate.photocentre.along_scan_rms_mas")
    for name, key in (
        ("candPhotThirty", "30"),
        ("candPhotHundred", "100"),
        ("candPhotThreeHundred", "300"),
        ("candPhotDrFour", "dr4_sb1"),
    ):
        t.add(name, rms[key], lab, fmt(rms[key], 2))
    low, high = float(t.value("candPeriodLow")), float(t.value("candPeriodHigh"))
    t.add(
        "candDrFourInside",
        "yes" if low <= float(sb1["period"]) <= high else "no",
        "candPeriodLow, candPeriodHigh; candidate.sb1.period",
    )
    if not low <= float(sb1["period"]) <= high:
        msg = "the text says the DR4 period lies inside the circular posterior's 68 % interval"
        raise ValueError(msg)

    gap = d["stars"][str(GAP_TIC)]
    orbit = next(o for o in gap["nss_two_body_orbit"] if o["solution_type"] == "SB1")
    lab = at(src, f"stars.{GAP_TIC}.nss_two_body_orbit")
    t.add("gapDrFourP", orbit["period"], lab, fmt(orbit["period"], 3))
    t.add(
        "gapDrFourK", orbit["semi_amplitude_primary"], lab, fmt(orbit["semi_amplitude_primary"], 0)
    )
    t.add("gapDrFourE", orbit["eccentricity"], lab, fmt(orbit["eccentricity"], 2))
    t.add(
        "gapDrFourMtwo",
        gap["nss_masses"][0]["m2_lower"],
        at(src, f"stars.{GAP_TIC}.nss_masses.m2_lower"),
        fmt(gap["nss_masses"][0]["m2_lower"], 2),
    )
    rot = gap["vari_rotation_modulation"][0]
    seg = min(rot["segments_rotation_period"], key=lambda p: abs(p - orbit["period"]))
    lab = at(src, f"stars.{GAP_TIC}.vari_rotation_modulation")
    t.add("gapDrFourRotSegment", seg, lab, fmt(seg, 2))
    t.add("gapDrFourRotBest", rot["best_rotation_period"], lab, fmt(rot["best_rotation_period"], 2))

    duo = d["duo"]
    rv = duo["rv"]
    lab = at(src, "duo.rv")
    t.add("duoDrFourRvN", int(rv["rv_nb_transits"]), lab)
    t.add("duoDrFourRvErr", rv["rv_error_kms"], lab, fmt(rv["rv_error_kms"], 1))
    t.add(
        "duoDrFourRvP", rv["rv_chisq_pvalue_observed"], lab, fmt(rv["rv_chisq_pvalue_observed"], 2)
    )
    lo_m, hi_m = rv["companion_mass_msun"]
    t.add("duoMassLow", lo_m, lab, fmt(lo_m, 2))
    t.add("duoMassHigh", hi_m, lab, fmt(hi_m, 2))
    keys = sorted(rv["semi_amplitude_kms"], key=float)
    short, long_ = keys[0], keys[-1]
    for tag, key in (("Short", short), ("Long", long_)):
        k_lo, k_hi = rv["semi_amplitude_kms"][key]
        t.add(f"duoK{tag}Low", k_lo, lab, fmt(k_lo, 1))
        t.add(f"duoK{tag}High", k_hi, lab, fmt(k_hi, 1))
    worst = max(max(v) for v in rv["expected_pvalue"].values())
    exponent = int(np.floor(np.log10(worst)))
    t.add("duoPvalWorst", worst, lab, f"{worst / 10**exponent:.0f}\\times10^{{{exponent}}}")
    ep = duo["epochs"]
    lab = at(src, "duo.epochs")
    t.add("duoGaiaPoints", int(ep["gaia_dr4_photometry"]["points_good"]), lab)
    hits = sum(ep["gaia_dr4_photometry"]["points_within_half_t14_of_a_predicted_epoch"].values())
    t.add("duoGaiaHits", int(hits), lab)
    t.add("duoSectorLast", int(ep["tess"]["last_regular_sector_listed"]), lab)
    t.add("duoSectorLastYear", ep["tess"]["last_listed_start"][:4], lab)
    t.add("duoSectorsLater", len(ep["tess"]["sectors_after_observed_on_silicon"]), lab)
    t.add("duoPeriods", len(ep["periods_days"]), lab)

    others = {
        int(tic): s
        for tic, s in d["stars"].items()
        if int(tic) not in {paperlib.CANDIDATE_TIC, GAP_TIC}
    }
    orbits = sum(bool(s["nss_two_body_orbit"]) for s in others.values())
    accel = sum(bool(s["nss_acceleration_astro"]) for s in others.values())
    t.add("drFourOtherOrbits", orbits, at(src, "stars.*.nss_two_body_orbit"))
    t.add("drFourOtherAccel", accel, at(src, "stars.*.nss_acceleration_astro"))
    kinds = {"Orbital": "an astrometric orbit", "SB1": "a spectroscopic orbit"}
    named = []
    for tic, star in others.items():
        if not star["nss_two_body_orbit"]:
            continue
        parts = [
            f"{kinds.get(o['solution_type'], o['solution_type'])} of "
            f"{fmt(float(o['period']), 0 if float(o['period']) > 100 else 1)}\\,d"  # noqa: PLR2004
            for o in sorted(star["nss_two_body_orbit"], key=lambda o: -float(o["period"]))
        ]
        named.append(f"TIC~{tic} ({' and '.join(parts)})")
    if len(named) != orbits:
        msg = "every other star with a DR4 orbit must be named"
        raise ValueError(msg)
    t.add(
        "drFourOtherOrbitList",
        "; ".join(named),
        at(src, "stars.*.nss_two_body_orbit"),
        ", ".join(named[:-1]) + " and " + named[-1],
    )
    accel_tics = [f"TIC~{tic}" for tic, star in others.items() if star["nss_acceleration_astro"]]
    t.add(
        "drFourOtherAccelList",
        "; ".join(accel_tics),
        at(src, "stars.*.nss_acceleration_astro"),
        " and ".join(accel_tics),
    )
    t.add("drFourStars", len(d["stars"]), at(src, "stars"))


def occultation(t: Table) -> None:  # noqa: PLR0915 - one file, two readings
    """Add the occultation test of TIC 28245562 (paper/occultation.json, fourth review)."""
    src = Source("repo", "paper/occultation.json")
    d = read_json(src)
    fine = d["rv"]["fine"]
    lab = at(src, "rv.fine")
    t.add("candRvFineChi", fine["free"]["chi2"], lab, fmt(fine["free"]["chi2"], 1))
    for tag, key in (("Pri", "primary"), ("Sec", "secondary")):
        fit = fine[key]
        dchi = fine[f"delta_chi2_{key}"]
        t.add(f"candRvFine{tag}Dchi", dchi, lab, fmt(dchi, 1))
        t.add(f"candRvFine{tag}P", fit["period_days"], lab, fmt(fit["period_days"], 1))
        t.add(f"candRvFine{tag}E", fit["eccentricity"], lab, fmt(fit["eccentricity"], 2))
        k_digits = 0 if fit["semi_amplitude_kms"] > 100 else 1  # noqa: PLR2004
        t.add(
            f"candRvFine{tag}K",
            fit["semi_amplitude_kms"],
            lab,
            fmt(fit["semi_amplitude_kms"], k_digits),
        )
    m_pri = fine["primary"]["companion_min_mass_msun"]
    t.add("candRvFinePriMmin", m_pri, lab, fmt(m_pri, 1))
    t.add("candRvFineEmax", fine["grid"]["e_max"], lab, fmt(fine["grid"]["e_max"], 2))
    coarse = d["rv"]["coarse_grid_of_dr4_extra"]["secondary_at_event"]["delta_chi2"]
    t.add("candRvCoarseSecDchi", coarse, at(src, "rv.coarse_grid_of_dr4_extra"), fmt(coarse, 0))
    lab = at(src, "conjunctions")
    for name, key in (
        ("candOccDelay", "primary_to_secondary_days"),
        ("candOccEv", "event_minus_secondary_days"),
    ):
        lo, mid, hi = d["conjunctions"][key]
        show = signed if name == "candOccEv" else (lambda v: fmt(v, 0))
        t.add(name + "Mid", mid, lab, show(mid))
        t.add(name + "Low", lo, lab, show(lo))
        t.add(name + "High", hi, lab, show(hi))
    delay = d["point"]["primary_to_secondary_days"]
    t.add("candOccDelayPoint", delay, at(src, "point"), fmt(delay, 1))
    comp = d["companion"]
    lab = at(src, "companion")
    t.add("candOccTeff", comp["teff_k"], lab, fmt(int(comp["teff_k"])))
    t.add("candOccTeffMin", comp["teff_range_k"][0], lab, fmt(int(comp["teff_range_k"][0])))
    t.add("candOccTeffMax", comp["teff_range_k"][1], lab, fmt(int(comp["teff_range_k"][1])))
    t.add("candOccRadius", comp["radius_rsun"], lab, fmt(comp["radius_rsun"], 2))
    t.add(
        "candOccRadiusMin", comp["radius_range_rsun"][0], lab, fmt(comp["radius_range_rsun"][0], 2)
    )
    t.add(
        "candOccRadiusMax", comp["radius_range_rsun"][1], lab, fmt(comp["radius_range_rsun"][1], 2)
    )
    t.add("candOccK", comp["radius_ratio"], lab, fmt(comp["radius_ratio"], 2))
    surf = d["tess_band_surface_brightness_ratio"]
    t.add("candOccSurf", surf, at(src, "tess_band_surface_brightness_ratio"), fmt(surf, 3))
    t.add(
        "candOccDepth",
        d["occultation_depth_ppt"],
        at(src, "occultation_depth_ppt"),
        fmt(d["occultation_depth_ppt"], 1),
    )
    grid = d["occultation_depth_grid_ppt"].values()
    t.add("candOccDepthMin", min(grid), at(src, "occultation_depth_grid_ppt"), fmt(min(grid), 1))
    t.add("candOccDepthMax", max(grid), at(src, "occultation_depth_grid_ppt"), fmt(max(grid), 1))
    match = round(d["teff_for_event_depth_k"] / 10) * 10
    t.add(
        "candOccTeffMatch",
        d["teff_for_event_depth_k"],
        at(src, "teff_for_event_depth_k"),
        fmt(int(match)),
    )
    point = d["point"]
    lab = at(src, "point")
    t.add(
        "candOccCircular",
        point["central_t14_hours_circular"],
        lab,
        fmt(point["central_t14_hours_circular"], 1),
    )
    t.add(
        "candOccFactorPoint",
        point["occultation"]["duration_factor"],
        lab,
        fmt(point["occultation"]["duration_factor"], 2),
    )
    geo = d["geometry"]
    lab = at(src, "geometry")
    for name, key, field_, digits in (
        ("candPriCentral", "primary_eclipse", "central_t14_hours", 0),
        ("candOccCentral", "occultation", "central_t14_hours", 1),
        ("candPriB", "primary_eclipse", "b_for_fitted_t14", 2),
    ):
        lo, mid, hi = geo[key][field_]
        t.add(name, mid, lab, fmt(mid, digits))
        t.add(name + "Low", lo, lab, fmt(lo, digits))
        t.add(name + "High", hi, lab, fmt(hi, digits))
    share = geo["occultation"]["share_fitted_t14_possible"]
    t.add("candOccShareLong", share, lab, fmt(100 * share, 0))
    for name, key in (("candProbPri", "primary_eclipse"), ("candProbOcc", "occultation")):
        prob = point[key]["probability"]
        t.add(name, prob, at(src, "point"), fmt(100 * prob, 1))
    ratio = geo["b_primary_over_b_occultation"][1]
    t.add("candBRatio", ratio, lab, fmt(ratio, 1))
    b_limit = (1 + comp["radius_ratio"]) / ratio
    t.add("candBLimit", b_limit, lab + " (1 + k) / ratio", fmt(b_limit, 2))
    occultation_point(t, d)
    cov = d["tess_primary_conjunction"]
    lab = at(src, "tess_primary_conjunction")
    t.add(
        "candPriBefore",
        cov["primary_before_event_btjd"][1],
        lab,
        fmt(cov["primary_before_event_btjd"][1], 1),
    )
    t.add("candPriCovered", cov["share_covered"], lab, fmt(100 * cov["share_covered"], 0))
    t.add(
        "candLowestBin",
        cov["lowest_6h_bin_away_from_event_ppt"],
        lab,
        fmt(cov["lowest_6h_bin_away_from_event_ppt"], 1),
    )


def occultation_point(t: Table, d: dict[str, Any]) -> None:
    """Add the occultation test's values at the published elements, and the fit's shape."""
    import dr4_extra as dr4  # noqa: PLC0415 - imports the follow-up script
    import occultation as occ  # noqa: PLC0415

    sb1 = read_json(Source("repo", "paper/dr4_extra.json"))["candidate"]["sb1"]
    e, omega = float(sb1["eccentricity"]), np.radians(float(sb1["arg_periastron"]))
    esinw = e * float(np.sin(omega))
    ratio = (1 - esinw) / (1 + esinw)
    lab = "paper/dr4_extra.json#candidate.sb1 (e, omega)"
    t.add("candBRatioPoint", ratio, lab, fmt(ratio, 2))
    k = float(d["companion"]["radius_ratio"])
    t.add(
        "candBLimitPoint",
        (1 + k) / ratio,
        lab + "; occultation.json#companion",
        fmt((1 + k) / ratio, 2),
    )
    one = {
        "period": np.array([float(sb1["period"])]),
        "tp": np.array([float(sb1["t_periastron"]) + dr4.REF_BTJD]),
        "e": np.array([e]),
        "omega": np.array([omega]),
    }
    primary, secondary = occ.conjunction_times(one)
    event = float(d["event"]["t0_btjd"])
    for name, times in (("candConjPointPri", primary), ("candConjPointSec", secondary)):
        offset = float(occ.nearest(times, one["period"], event)[0])
        t.add(name, offset, lab + "; the event", fmt(offset, 1))
    flat = (1 - k) / (1 + k)
    t.add(
        "candOccFlat",
        flat,
        "occultation.json#companion.radius_ratio: (1 - k) / (1 + k)",
        fmt(flat, 2),
    )
    model = cand_fit_minimum_ppt()
    t.add(
        "candFitMinDepth",
        model,
        "followup fit at the posterior medians (fig_vetting.transit_model)",
        fmt(model, 1),
    )
    teff = occ.teff_for_depth(
        model,
        float(d["companion"]["radius_rsun"]),
        float(d["primary"]["radius_rsun"]),
        float(d["primary"]["teff_k"]),
    )
    t.add(
        "candOccTeffMatchFit",
        teff,
        "occultation.teff_for_depth at candFitMinDepth",
        fmt(int(round(teff / 10) * 10)),
    )


def cand_fit_minimum_ppt() -> float:
    """Return the depth (ppt) of the follow-up fit's model at its posterior medians (Figure 15)."""
    from fig_vetting import event_points, transit_model  # noqa: PLC0415 - the figure's model

    summary = read_json(paperlib.followup_file("followup.json"))
    points = pd.read_parquet(
        paperlib.followup_file(f"lightcurves/tic{paperlib.CANDIDATE_TIC}_points.parquet").path
    )
    cfg = load_config("exploratory")["vetting"]
    tce, event = summary["tce"], summary["event"]
    t14 = float(tce["duration_days"])
    near = event_points(
        points,
        int(event["sector"]),
        str(event["product"]),
        float(tce["t0_btjd"]),
        float(cfg["fit_window_t14"]) * t14,
    )
    time = near["time_btjd"].to_numpy(dtype=float)
    flux = near["flux_norm"].to_numpy(dtype=float)
    cadence = float(np.median(near["cadence_s"].to_numpy(dtype=float))) / 86400.0
    _, curve, _, _ = transit_model(
        time, flux, {**summary["fit"], "sigma": float(np.std(flux))}, cadence
    )
    return float(1e3 * (1 - np.min(curve)))


def periodic_recovery(t: Table) -> None:
    """Add how injected periodic signals count as recovered (Figure 3's caption)."""
    src = Source("data", "campaigns/injection/injection_recovery.parquet")
    rows = pd.read_parquet(src.path)
    rows = rows[(rows["mode"] == "periodic") & (rows["n_covered"] > 0)]
    kinds = rows["recovered_as"].astype(str)
    by_periodic = kinds.str.contains("periodic")
    label = f"{src}#mode periodic, n_covered > 0"
    t.add("injPeriodicN", len(rows), label)
    share = float(rows["recovered"].mean())
    t.add("injPeriodicShare", share, label, fmt(100 * share, 0))
    via = float(by_periodic.mean())
    t.add("injPeriodicByPeriodic", via, label + "; recovered_as periodic", fmt(100 * via, 0))
    long_ = rows["period_days"] > 200  # noqa: PLR2004 - the text's 200 d
    t.add("injPeriodicByPeriodicLong", int(by_periodic[long_].sum()), label + "; period > 200 d")
    t.add("injPeriodicLongN", int(long_.sum()), label + "; period > 200 d")


KNOWN_IN_RANGE_TIC = 207363637  # a CTOI on a searched star inside the limit's range


def known_in_range(t: Table) -> None:  # noqa: PLR0915 - one star, two sources
    """Add TIC 207363637: a community candidate set aside as a known object (Section 8).

    Its three single TCEs of campaign 7 and the period their separations give
    (not validated; the CTOI lists none), and its CTOI entry as the cached
    ExoFOP table holds it.
    """
    tces_src = paperlib.preview_file(7, "triage/triage_tces.csv")
    if tces_src is None:
        msg = "campaign 7 has no triage table"
        raise ValueError(msg)
    tces = pd.read_csv(tces_src.path, low_memory=False)
    star = tces[tces["tic_id"] == KNOWN_IN_RANGE_TIC]
    singles = star[star["kind"] == "single"].sort_values("t0_btjd")
    if len(singles) != 3 or not star["known_object"].astype(bool).all():  # noqa: PLR2004
        msg = f"TIC {KNOWN_IN_RANGE_TIC}: expected three single TCEs, all on a known object"
        raise ValueError(msg)
    if not star["triage_repeating"].astype(bool).all():
        msg = f"TIC {KNOWN_IN_RANGE_TIC}: the text says the repeating rule sets it"
        raise ValueError(msg)
    label = f"{tces_src}#tic_id {KNOWN_IN_RANGE_TIC}, kind single"
    t.add("knownTic", KNOWN_IN_RANGE_TIC, label, str(KNOWN_IN_RANGE_TIC))
    times = singles["t0_btjd"].to_numpy(dtype=float)
    depths = singles["depth"].to_numpy(dtype=float)
    for i, name in enumerate(("One", "Two", "Three")):
        t.add(f"knownTime{name}", times[i], label, fmt(times[i], 2))
        t.add(f"knownDepth{name}", depths[i], label, fmt(1e3 * depths[i], 1))
    first, second = times[1] - times[0], times[2] - times[1]
    t.add("knownSepOne", first, label, fmt(first, 2))
    t.add("knownSepTwo", second, label, fmt(second, 2))
    # The smallest integers in the ratio of the separations (11 : 10) give the
    # longest period consistent with both; each pairing's period is compared.
    n_one, n_two = 11, 10
    if abs(first / second - n_one / n_two) > 0.01:  # noqa: PLR2004
        msg = "the separations are no longer in the ratio 11 : 10"
        raise ValueError(msg)
    pairings = [first / n_one, second / n_two, (times[2] - times[0]) / (n_one + n_two)]
    period = float(np.mean(pairings))
    spread = float(max(pairings) - min(pairings))
    t.add("knownPeriod", period, label + "; separations / (11, 10, 21)", fmt(period, 3))
    t.add("knownPeriodSpread", spread, label + "; max - min of the three pairings", fmt(spread, 3))
    t.add("knownNOne", n_one, "the ratio of the separations")
    t.add("knownNTwo", n_two, "the ratio of the separations")
    radius = float(singles["radius_rsun"].iloc[0])
    k_ours = float(np.sqrt(np.median(depths)))
    t.add("knownKOurs", k_ours, label + "; sqrt(median depth)", fmt(k_ours, 2))
    t.add("knownStarRadius", radius, label + "; radius_rsun", fmt(radius, 2))
    ctoi_src = Source("tike", "known/exofop_ctoi.parquet")
    ctoi = pd.read_parquet(ctoi_src.path)
    row = ctoi[ctoi["TIC ID"].astype("int64") == KNOWN_IN_RANGE_TIC].iloc[0]
    if pd.notna(row["Period (days)"]):
        msg = "the text says the CTOI entry lists no period"
        raise ValueError(msg)
    prov = read_json(Source("tike", "known/exofop_ctoi.provenance.json"))
    clab = f"{ctoi_src}#TIC ID {KNOWN_IN_RANGE_TIC}"
    t.add("knownCtoi", row["CTOI"], clab, f"{float(row['CTOI']):.2f}")
    rp = float(row["Planet Radius (R_Earth)"])
    k_ctoi = rp / (float(row["Stellar Radius (R_Sun)"]) * 109.076)
    t.add("knownKCtoi", k_ctoi, clab + "; planet radius / stellar radius", fmt(k_ctoi, 3))
    rj = rp / 11.209
    t.add("knownRadiusRj", rj, clab + "; planet radius in R_Jup", fmt(rj, 2))
    t.add(
        "knownCtoiDate",
        prov["retrieved_utc"],
        "tike:known/exofop_ctoi.provenance.json",
        prov["retrieved_utc"][:10],
    )
    known = 0
    for n in range(1, 21):
        src = paperlib.preview_file(n, "triage/triage.json")
        if src is not None:
            known += int(read_json(src)["known_object"])
    t.add("knownSetAside", known, "previews/campaign-N/triage/triage.json#known_object (sum)")


def searched_products(t: Table) -> None:
    """Add the shares of searched star-sectors by product and cotrending state.

    A star-sector is searched in TESS-SPOC where the star has a TESS-SPOC
    light curve, otherwise in QLP; a QLP star-sector is cotrended where the
    search status gives its CCD-sector a basis ("basis"), uncotrended
    otherwise.
    """
    counts = {"spoc": 0, "qlp_basis": 0, "qlp_none": 0}
    for n in SEARCHED_CAMPAIGNS:
        status_src = paperlib.campaign_file(n, "search_status.parquet")
        if not status_src.exists():
            continue
        status = pd.read_parquet(status_src.path, columns=["tic_id", "state", "keys"])
        status = status[status["state"] == "ready"]
        keys = {
            int(star): json.loads(str(text or "{}"))
            for star, text in zip(status["tic_id"], status["keys"], strict=True)
        }
        sel = pd.read_parquet(
            paperlib.campaign_file(n, "selection.parquet").path,
            columns=["tic_id", "selected", "lc_sectors"],
        )
        sel = sel[sel["selected"] & sel["tic_id"].isin(keys)]
        files = pd.read_parquet(
            paperlib.campaign_file(n, "files.parquet").path, columns=["tic_id", "sector", "product"]
        )
        spoc = set(
            zip(
                files.loc[files["product"] == "TESS-SPOC", "tic_id"].astype(int),
                files.loc[files["product"] == "TESS-SPOC", "sector"].astype(int),
                strict=True,
            )
        )
        for star, sectors in zip(sel["tic_id"].astype(int), sel["lc_sectors"], strict=True):
            for sector in (int(x) for x in np.asarray(sectors).tolist()):
                if (star, sector) in spoc:
                    counts["spoc"] += 1
                    continue
                state = [v for k, v in keys[star].items() if k.startswith(f"s{sector:04d}_")]
                counts["qlp_basis" if state and state[0] == "basis" else "qlp_none"] += 1
    total = sum(counts.values())
    label = "campaigns/campaign-N/{search_status,selection,files}.parquet"
    t.add("starSectorsSearched", total, label)
    for name, key in (
        ("starSectorsSpocPct", "spoc"),
        ("starSectorsQlpBasisPct", "qlp_basis"),
        ("starSectorsQlpNonePct", "qlp_none"),
    ):
        t.add(name, counts[key] / total, f"{label} ({key})", pct(counts[key] / total, 0))


def duo_events_without_dip() -> tuple[list[int], int, int]:
    """Return the campaigns whose per-star TCE files are complete, their duos, and those touched.

    A duo is touched when one of its events' masked measurements has a depth
    <= 0. A campaign counts only when its per-star files hold every duo it
    promoted.
    """
    checked, duos, touched = [], 0, 0
    for n in SEARCHED_CAMPAIGNS:
        folder = paperlib.campaign_file(n, "search/observed")
        files = sorted(folder.path.glob("tic*_tces.parquet")) if folder.exists() else []
        if not files:
            continue
        found, hit = 0, 0
        for file in files:
            tces = pd.read_parquet(file, columns=["kind", "event_measurements"])
            for events in tces.loc[tces["kind"] == "duo", "event_measurements"]:
                found += 1
                hit += any(
                    e["pass"] == "masked"  # noqa: S105 - the measurement pass, not a password
                    and e["depth"] is not None
                    and e["depth"] <= 0
                    for e in events
                )
        preview = paperlib.preview_file(n, "promoted_tces.csv")
        if preview is None:
            continue
        promoted = pd.read_csv(preview.path, usecols=["kind"])
        if found != int((promoted["kind"] == "duo").sum()):
            continue  # not every star's file was brought back: the campaign is not counted
        checked.append(n)
        duos += found
        touched += hit
    return checked, duos, touched


def masked_defect(t: Table) -> None:
    """Add the masked-pass defect: the events it touched, its one survivor and the fix's commit.

    docs/reports/p3-masked-pass-sign.md: a masked pass that found no dip was kept
    as the measurement, so the promoted row carries a depth <= 0.
    """
    label = "previews/campaign-N[@newest]/promoted_tces.csv#kind,depth"
    counts = {"single": [0, 0], "duo": [0, 0]}
    periodic = 0
    for n in SEARCHED_CAMPAIGNS:
        src = paperlib.preview_file(n, "promoted_tces.csv")
        if src is None:
            continue
        table = pd.read_csv(src.path, usecols=["kind", "depth"])
        periodic += int((~table["kind"].isin(["single", "duo"])).sum())
        for kind, (total, low) in list(counts.items()):
            rows = table[table["kind"] == kind]
            counts[kind] = [total + len(rows), low + int((rows["depth"] <= 0).sum())]
    t.add("defectSinglesTotal", counts["single"][0], label)
    t.add("defectSingles", counts["single"][1], f"{label} (single, depth<=0)")
    t.add("defectDuosTotal", counts["duo"][0], label)
    t.add("defectDuos", counts["duo"][1], f"{label} (duo, depth<=0)")
    t.add("promotedPeriodic", periodic, f"{label} (neither single nor duo)")
    total = counts["single"][0] + counts["duo"][0] + periodic
    if total != int(t.value("promotedTotal")):
        msg = f"the promoted TCEs by kind ({total}) do not add up to the total"
        raise ValueError(msg)
    # A duo's depth is the mean of its two events' masked depths, so one event
    # without a dip can hide behind the other. The per-event measurements are
    # kept only in the per-star TCE files, which exist for the campaigns run on
    # the workstation.
    per_event = "campaigns/campaign-N/search/observed/tic*_tces.parquet#event_measurements"
    checked, duos, touched = duo_events_without_dip()
    t.add("defectEventCampaigns", " and ".join(str(n) for n in checked), per_event)
    t.add("defectEventDuos", duos, per_event)
    t.add("defectEventTouched", touched, f"{per_event} (a masked event with depth<=0)")
    hits = []
    for n in SEARCHED_CAMPAIGNS:
        src = paperlib.preview_file(n, "triage/triage.json")
        if src is not None:
            hits += [(n, r) for r in read_json(src)["survivors_shown"] if float(r["depth"]) <= 0]
    t.add(
        "defectSurvivors",
        len(hits),
        "previews/campaign-N[@newest]/triage/triage.json#survivors_shown",
    )
    if len(hits) != 1:
        msg = f"the text describes one survivor with a depth <= 0, found {len(hits)}"
        raise ValueError(msg)
    campaign, row = hits[0]
    tic = int(row["tic_id"])
    t.add("defectTic", tic, f"previews/campaign-{campaign}/triage/triage.json", str(tic))
    t.add("defectCampaign", campaign, f"previews/campaign-{campaign}/triage/triage.json")
    det = paperlib.campaign_file(campaign, f"search/observed/tic{tic}_detections.parquet")
    d = pd.read_parquet(det.path).iloc[0]
    for name, key, scale, digits in (
        ("defectSearchDepth", "search_depth", 1000.0, 2),
        ("defectSearchSnr", "search_snr", 1.0, 1),
        ("defectMaskedDepth", "masked_depth", 1000.0, 2),
        ("defectMaskedSnr", "masked_snr", 1.0, 1),
    ):
        value = float(d[key])
        t.add(name, value, at(det, key), fmt(scale * value, digits).replace("-", "$-$", 1))
    shift = float(d["masked_t0_btjd"]) - float(d["search_t0_btjd"])
    t.add("defectShift", shift, at(det, "masked_t0_btjd-search_t0_btjd"), fmt(shift, 2))
    out = subprocess.run(
        [  # noqa: S607 - git from PATH
            "git",
            "log",
            "--format=%h",
            "-S",
            "No box near the event dims",
            "--",
            "src/golge/search/single.py",
        ],
        cwd=paperlib.REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    commits = out.stdout.split()
    if not commits:
        msg = "the masked-pass fix is not in the git history"
        raise ValueError(msg)
    fix = commits[-1]
    t.add(
        "defectFixCommit",
        fix,
        "git log -S'No box near the event dims' -- src/golge/search/single.py",
        "\\texttt{" + fix + "}",
    )


def triage_rules(t: Table) -> None:
    """Add the rules of the campaigns' newest triages, and the campaigns that lack any."""
    label = "previews/campaign-N[@newest]/triage/triage.json#cumulative_in_order"
    ran: dict[int, set[str]] = {}
    for n in SEARCHED_CAMPAIGNS:
        src = paperlib.preview_file(n, "triage/triage.json")
        if src is not None:
            ran[n] = {str(step["rule"]) for step in read_json(src)["cumulative_in_order"]}
    every = set().union(*ran.values())
    lacking = sorted(n for n, rules in ran.items() if rules != every)
    t.add("triageRules", len(every), label)
    t.add("triageCampaignsAllRules", len(ran) - len(lacking), label)
    t.add("triageCampaignsLacking", len(lacking), label)
    if lacking:
        msg = f"campaigns whose newest triage lacks a rule: {lacking}"
        raise ValueError(msg)


def rules_table(t: Table) -> None:
    """Write tab_rules.tex: the triage's rules in their order, with every level from its file."""
    src = Source("repo", "configs/exploratory.toml")
    c = tomllib.loads(src.path.read_text(encoding="utf-8"))
    tr, fl = c["triage"], c["flags"]
    shape, over, spike = tr["flux_shape"], tr["overshoot"], tr["adjacent_brightening"]
    same, excess = tr["same_time"], tr["same_time_excess"]
    rows = [
        (
            "many TCEs",
            f"the star has more than {c['review']['max_promoted_tces']} promoted TCEs",
        ),
        (
            "repeating events",
            (
                f"the star has more than {tr['repeating']['max_distinct_events']} distinct event"
                " times, or a periodic TCE"
            ),
        ),
        (
            "bad flux",
            (
                f"more than {pct(float(tr['bad_flux']['max_fraction']), 0)}\\,\\% of the segment's"
                f" cadences are not a number or at or below {tr['bad_flux']['floor']} of the median"
            ),
        ),
        (
            "edge",
            (
                f"the event lies within {tr['edge']['edge_days']}\\,d plus half its duration of the"
                f" start or end of a sector, or of a gap longer than {tr['edge']['gap_days']}\\,d"
            ),
        ),
        (
            "same time",
            (
                f"at least {same['min_other_stars']} other stars of the CCD-sector have an event"
                f" within {same['tolerance_days']}\\,d, at least {same['min_ratio']} times the"
                " number expected"
            ),
        ),
        (
            "depth",
            (
                "the depth implies a companion larger than"
                f" {tr['depth']['max_radius_rjup']:g}\\,\\rj\\ for the star's catalogued radius"
            ),
        ),
        (
            "second product",
            (
                "the sector's other product covers the event and does not dim by"
                f" {fl['cross_product_sign']['min_sigma']:g}$\\sigma$ (baseline 1 to"
                f" {1 + float(fl['cross_product_sign']['side_durations']):g} durations away)"
            ),
        ),
        (
            "background",
            (
                "the flux follows the background, $|r| \\ge"
                f" {fl['flux_background_correlation']['min_abs_correlation']}$ within"
                f" {fl['flux_background_correlation']['window_durations']} durations of the event"
            ),
        ),
        (
            "overshoot",
            (
                f"the flux within {shape['adjacent_durations']:g} duration after the event lies at"
                f" least {over['min_sigma']:g}$\\sigma$ and {over['min_ratio']} of the depth above"
                f" a line fitted to the cadences out to {shape['far_durations']:g} durations beyond"
            ),
        ),
        (
            "brightening",
            (
                f"one cadence within {shape['adjacent_durations']:g} duration of the event, in"
                f" either product, is at least {spike['min_sigma']:g} times the scatter and"
                f" {spike['min_ratio']:g} times the depth above that line"
            ),
        ),
        (
            "same-time excess",
            (
                f"where more than {excess['min_expected']} events are expected: at least"
                f" {same['min_other_stars']} other stars, an excess of at least"
                f" {excess['min_sigma']:g} Poisson standard deviations"
            ),
        ),
    ]
    if len(rows) != int(t.value("triageRules")):
        msg = f"tab_rules.tex has {len(rows)} rules, the triages ran {t.value('triageRules')}"
        raise ValueError(msg)
    lines = [f"{i} & {name} & {text} \\\\" for i, (name, text) in enumerate(rows, start=1)]
    (paperlib.PAPER / "tab_rules.tex").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )
    t.add("rulesTableRows", len(rows), str(src))


def retriage(t: Table) -> None:
    """Add campaign 2's survivors before and after its triage with the rules in force."""
    old = Source("data", "previews/campaign-2@1c1300b/triage/triage.json")
    new = paperlib.preview_file(2, "triage/triage.json")
    if new is None:
        msg = "campaign 2 has no triage"
        raise FileNotFoundError(msg)
    before, after = read_json(old), read_json(new)
    t.add("retriageBefore", int(before["survivors"]), at(old, "survivors"))
    t.add("retriageAfter", int(after["survivors"]), at(new, "survivors"))
    t.add("retriageRulesBefore", len(before["cumulative_in_order"]), at(old, "cumulative_in_order"))
    t.add(
        "retriageTag",
        str(new).split("@")[1].split("/")[0],
        str(new),
        "\\texttt{" + str(new).split("@")[1].split("/")[0] + "}",
    )


def write(t: Table, rows: list[dict[str, Any]]) -> None:
    """Write numbers.csv, numbers.tex and tab_campaigns.tex."""
    out = paperlib.PAPER
    with (out / "numbers.csv").open("w", encoding="utf-8", newline="\n") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["name", "value", "printed", "source"])
        w.writerows(t.rows)
    lines = [
        "% Generated by paper/scripts/numbers_table.py from the pipeline's files; do not edit.",
        "% Sources: numbers.csv.",
    ]
    lines += [
        f"\\newcommand{{\\g{name[0].upper()}{name[1:]}}}{{{printed}}}"
        for name, _, printed, _ in t.rows
    ]
    (out / "numbers.tex").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    body = ["% Generated by paper/scripts/numbers_table.py; do not edit."]
    for r in rows:
        if "promoted" in r:
            cells = [
                str(r["campaign"]),
                fmt(r["ra"], 1),
                fmt(r["dec"], 1),
                fmt(r["selected"]),
                fmt(r["searched"]),
                fmt(r["promoted"]),
                fmt(r["for_review"]),
                fmt(r["survivors"]),
            ]
        else:
            cells = [
                str(r["campaign"]),
                fmt(r["ra"], 1),
                fmt(r["dec"], 1),
                fmt(r["selected"]),
                fmt(r["searched"]),
                "--",
                "--",
                "--",
            ]
        body.append(" & ".join(cells) + r" \\")
    (out / "tab_campaigns.tex").write_text("\n".join(body) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    """Build every number of the paper."""
    t = Table()
    rows = campaigns(t)
    dropped_star(t)
    triage_totals(t, rows)
    recovery(t)
    gate(t)
    vetting(t)
    followup(t)
    rate(t)
    injection_artefact(t)
    candidate_extra(t)
    eb_late_background(t)
    campaign_pairs(t)
    preregistrations(t)
    release(t)
    survivor_stars(t)
    vetting_tests(t)
    other_dip(t)
    configuration(t)
    survey_extras(t)
    survivors_table(t)
    survey_vetting_counts(t)
    inconclusive_table(t)
    gap_extra(t)
    limit_all_open(t)
    triage_rules(t)
    rules_table(t)
    masked_defect(t)
    searched_products(t)
    dr4_extra(t)
    occultation(t)
    periodic_recovery(t)
    known_in_range(t)
    campaign_sde(t)
    retriage(t)
    write(t, rows)
    bad = [r for r in t.rows if r[2] in ("nan", "inf") or r[1] in ("nan", "inf")]
    if bad:
        msg = f"values that are not numbers: {bad}"
        raise ValueError(msg)
    print(f"{len(t.rows)} numbers written to {paperlib.PAPER / 'numbers.csv'}")


if __name__ == "__main__":
    main()
