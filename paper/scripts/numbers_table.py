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
    t.add(
        "candCoveredDays",
        f1["covered_days"],
        at(src, "F1.covered_days"),
        fmt(f1["covered_days"], 1),
    )
    t.add("candFutureSectors", len(f1["future_sectors"]), at(src, "F1.future_sectors"))
    followup_periods(t, f, src)
    followup_prf(t, f, src)
    followup_arrays(t, f, src)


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
    t.add("limitNeff", limit.n_eff, src, fmt(limit.n_eff, 0))
    t.add("limitTransit", limit.mean_transit, src, pct(limit.mean_transit, 2))
    t.add("limitCovered", limit.mean_covered, src, pct(limit.mean_covered, 0))
    t.add("limitEfficiency", limit.mean_efficiency, src, pct(limit.mean_efficiency, 0))
    t.add("limitUpperZero", limit.upper_zero, src, fmt(limit.upper_zero, 2))
    t.add("limitUpperOne", limit.upper_one, src, fmt(limit.upper_one, 2))
    t.add("limitRateZero", limit.rate_zero, src, pct(limit.rate_zero, 1))
    t.add("limitRateOne", limit.rate_one, src, pct(limit.rate_one, 1))
    t.add("limitPmin", limit.period_min, src, fmt(limit.period_min, 0))
    t.add("limitPmax", limit.period_max, src, fmt(limit.period_max, 0))
    t.add("limitConfidence", limit.confidence, src, pct(limit.confidence, 0))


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
SURVIVORS_HEADER = (
    "% Generated by paper/scripts/numbers_table.py from the triage.json files and"
    " paper/readings.csv; do not edit."
)


def survivors_table(t: Table) -> None:
    """Write the table of every TCE the triage left, with its vetting verdict or reading.

    A vetted star's reading is its verdict; every other survivor's reading is
    taken from ``paper/readings.csv``, which names the report each comes from.
    A survivor without a reading stops the table.
    """
    verdicts = {
        tic: read_json(paperlib.vetting_file(tic, "vetting.json"))["verdict"]
        for tic in paperlib.VETTED_TICS
    }
    readings_src = Source("repo", "paper/readings.csv")
    with readings_src.path.open(encoding="utf-8", newline="") as fh:
        readings = {
            (int(r["campaign"]), int(r["tic_id"]), r["t0_btjd"]): r["reading"]
            for r in csv.DictReader(fh)
        }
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
            elif key in readings:
                reading = readings[key]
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


def masked_defect(t: Table) -> None:
    """Add the masked-pass defect: the events it touched, its one survivor and the fix's commit.

    docs/reports/p3-masked-pass-sign.md: a masked pass that found no dip was kept
    as the measurement, so the promoted row carries a depth <= 0.
    """
    label = "previews/campaign-N[@newest]/promoted_tces.csv#kind,depth"
    counts = {"single": [0, 0], "duo": [0, 0]}
    for n in SEARCHED_CAMPAIGNS:
        src = paperlib.preview_file(n, "promoted_tces.csv")
        if src is None:
            continue
        table = pd.read_csv(src.path, usecols=["kind", "depth"])
        for kind, (total, low) in list(counts.items()):
            rows = table[table["kind"] == kind]
            counts[kind] = [total + len(rows), low + int((rows["depth"] <= 0).sum())]
    t.add("defectSinglesTotal", counts["single"][0], label)
    t.add("defectSingles", counts["single"][1], f"{label} (single, depth<=0)")
    t.add("defectDuosTotal", counts["duo"][0], label)
    t.add("defectDuos", counts["duo"][1], f"{label} (duo, depth<=0)")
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
    preregistrations(t)
    release(t)
    survivor_stars(t)
    vetting_tests(t)
    other_dip(t)
    configuration(t)
    survey_extras(t)
    survivors_table(t)
    triage_rules(t)
    masked_defect(t)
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
