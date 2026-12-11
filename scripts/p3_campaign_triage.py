# ruff: noqa: E501, RUF001 - table rows and the Turkish text are kept on one line each
"""First triage of an exploratory campaign's promoted TCEs (configs/exploratory.toml [triage]).

Usage: python scripts/p3_campaign_triage.py [campaign]

Reads the first-look table ``<data>/previews/<campaign>/promoted_tces.csv``
(scripts/p3_campaign1_first_look.py, with the two report flags) and the
campaign's fetched light curves, and writes into
``<data>/previews/<campaign>/triage/``:

- ``triage_tces.csv``: every promoted TCE with the triage columns (edge, bad
  flux, the same time on other stars, stellar depth, repeating events, next
  to the set-aside mark and the two report flags), the rules it fails and
  whether it survives;
- ``survivors.csv`` and ``figures/``: the surviving TCEs, by kind and SNR,
  with a figure for the first [review] top_figures x 2 of them;
- ``triage.json`` and ``triage.md``: the counts and a summary in Turkish; the
  reading of each figure is written by hand afterwards.

and into ``<data>/previews/<campaign>/confirmed/`` the TCEs for review that
carry neither report flag and whose event the star's second product confirms
(``confirmed.csv``, ``figures/``, ``confirmed.md``).

Report level only: the search does not see any of this, nothing is removed
and no threshold changes. Every file carries the campaign label; no detection
is called a planet.
"""

import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from golge.campaign.artefacts import event_artefacts
from golge.campaign.explore import (
    PROPOSED_REASONS,
    active_reasons,
    campaign_config,
    coincidence,
    companion_radius_rjup,
    distinct_events,
    event_triage,
    preview_dir,
    same_time_triage,
    triage_reasons,
)
from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.search.stitch import choose_products

SHOWN = [
    "tic_id",
    "tce_id",
    "kind",
    "snr",
    "t0_btjd",
    "t0_2_btjd",
    "depth",
    "duration_days",
    "tmag",
    "teff_k",
    "radius_rsun",
    "lumclass",
    "companion_radius_rjup",
    "edge_days",
    "min_flux",
    "bad_flux_fraction",
    "same_time_stars",
    "same_time_expected",
    "star_in_hawthorn_sample",
    "star_flag",
    "cross_product_state",
    "cross_product_sigma",
    "flux_background_correlation",
    "background_flag",
    "event_outside_hawthorn_sectors",
    "star_has_tess_spoc",
    "background_excursion_sigma",
    "overshoot_ratio",
    "adjacent_spike_ratio",
    "same_time_sigma",
    "event_basis_state",
    "orbit_days_from_start",
    "orbit_days_from_start_2",
]


def epochs_of(tce: Any) -> list[float]:  # noqa: ANN401 - a table row
    """Return the TCE's event times (the first only for a periodic TCE)."""
    out = [float(tce["t0_btjd"])]
    if pd.notna(tce.get("t0_2_btjd")):
        out.append(float(tce["t0_2_btjd"]))
    return out


def load_star(root: Path, tic: int) -> tuple[pd.DataFrame, dict[int, str]]:
    """Return a star's points table and the product searched in each sector."""
    points = pd.read_parquet(root / "lightcurves" / f"tic{tic}_points.parquet")
    segments = pd.read_parquet(root / "lightcurves" / f"tic{tic}_segments.parquet")
    priority = list(load_config("search")["stitch"]["priority"])
    return points, {int(k): str(v) for k, v in choose_products(segments, priority).items()}


Place = tuple[tuple[int, int, int], float, float]


def event_places(points: pd.DataFrame, epochs: list[float], reach: float) -> list[Place]:
    """Return, per event with data around it, its (sector, camera, CCD), that sector's span and its time."""
    out: list[Place] = []
    for t0 in epochs:
        apart = (points["time_btjd"] - t0).abs()
        if not (apart <= reach).any():
            continue
        row = points.loc[apart.idxmin()]
        sector = points.loc[points["sector"] == row["sector"], "time_btjd"]
        key = (int(row["sector"]), int(row["camera"]), int(row["ccd"]))
        out.append((key, float(sector.max() - sector.min()), float(t0)))
    return out


def detections(root: Path) -> dict[tuple[int, int, int], list[tuple[int, float]]]:
    """Return (star, time) of every single-event detection of the campaign, by (sector, camera, CCD)."""
    pool: dict[tuple[int, int, int], list[tuple[int, float]]] = {}
    for path in sorted((root / "search" / "observed").glob("tic*_events.parquet")):
        events = pd.read_parquet(path)
        if events.empty or "t0_btjd" not in events.columns:
            continue
        star = int(path.name[3:].split("_")[0])
        segments = pd.read_parquet(
            root / "lightcurves" / f"tic{star}_segments.parquet",
            columns=["sector", "camera", "ccd"],
        )
        place = {
            int(r["sector"]): (int(r["camera"]), int(r["ccd"])) for r in segments.to_dict("records")
        }
        for sector, when in zip(events["sector"], events["t0_btjd"], strict=True):
            if int(sector) in place:
                pool.setdefault((int(sector), *place[int(sector)]), []).append((star, float(when)))
    return pool


def summary_of(root: Path, tic: int) -> dict[str, Any] | None:
    """Return a star's search summary (its cotrended and uncotrended sectors), or None."""
    path = root / "search" / "observed" / f"tic{tic}_summary.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


Loader = Callable[[Path, int], tuple[pd.DataFrame, dict[int, str]]]
Pool = dict[tuple[int, int, int], list[tuple[int, float]]]


def triage(
    root: Path,
    table: pd.DataFrame,
    cfg: dict[str, Any],
    load: Loader | None = None,
    pool: Pool | None = None,
) -> pd.DataFrame:
    """Return ``table`` with the triage columns.

    ``load`` (default :func:`load_star`) returns a star's points and searched
    products, and ``pool`` (default :func:`detections`) the campaign's
    single-event detections: the measurement of what the triage costs
    (scripts/p3_triage_recovery.py) passes the points with an injected
    transit and the pool it has already read, and runs everything else as
    here.
    """
    stellar = pd.read_parquet(root / "tic_params.parquet").set_index("ID")
    stellar.index = stellar.index.astype(int)
    out = table.copy()
    rows: list[dict[str, Any]] = []
    load = load or load_star
    pool = detections(root) if pool is None else pool
    tolerance = float(cfg["same_time"]["tolerance_days"])
    reasons_in_force = active_reasons(cfg)
    for tic, group in out.groupby("tic_id", sort=False):
        star = int(str(tic))
        points, chosen = load(root, star)
        summary = summary_of(root, star)
        radius = float(stellar["rad"].get(star, np.nan))
        times = [t for _, tce in group.iterrows() for t in epochs_of(tce)]
        events = distinct_events(times, float(group["duration_days"].max()))
        repeating = bool(
            events > int(cfg["repeating"]["max_distinct_events"])
            or (group["kind"] == "periodic").any()
        )
        for label, tce in group.iterrows():
            size = companion_radius_rjup(float(tce["depth"]), radius)
            same_time = same_time_triage(
                [
                    coincidence(star, t0, tolerance, pool.get(key, []), span)
                    for key, span, t0 in event_places(
                        points, epochs_of(tce), 1.0 + float(tce["duration_days"])
                    )
                ],
                cfg["same_time"],
            )
            artefacts = event_artefacts(
                points,
                chosen,
                (epochs_of(tce), float(tce["duration_days"]), float(tce["depth"])),
                cfg,
                summary,
            )
            rows.append(
                {
                    "_label": label,
                    **event_triage(
                        points, chosen, epochs_of(tce), float(tce["duration_days"]), cfg
                    ),
                    "teff_k": float(stellar["Teff"].get(star, np.nan)),
                    "radius_rsun": radius,
                    "lumclass": stellar["lumclass"].get(star, None),
                    "companion_radius_rjup": size,
                    "triage_stellar_depth": bool(size > float(cfg["depth"]["max_radius_rjup"])),
                    "distinct_events_on_star": events,
                    "triage_repeating": repeating,
                    **same_time,
                    "triage_same_time_excess": bool(
                        same_time["same_time_stars"] >= int(cfg["same_time"]["min_other_stars"])
                        and same_time["same_time_expected"]
                        > float(cfg["same_time_excess"]["min_expected"])
                        and same_time["same_time_sigma"]
                        >= float(cfg["same_time_excess"]["min_sigma"])
                    ),
                    **artefacts,
                    "triage_no_basis": bool(artefacts["event_no_basis"]),
                }
            )
    extra = pd.DataFrame(rows).set_index("_label")
    out = out.join(extra)
    reasons = [
        triage_reasons({str(k): v for k, v in row.items()}, reasons_in_force)
        for row in out.to_dict("records")
    ]
    # The rules written but not adopted: what each would remove, as text.
    waiting = tuple((c, t) for c, t, _ in PROPOSED_REASONS if (c, t) not in set(reasons_in_force))
    out["proposed_reasons"] = [
        "; ".join(triage_reasons({str(k): v for k, v in row.items()}, waiting))
        for row in out.to_dict("records")
    ]
    out["triage_reasons"] = ["; ".join(r) for r in reasons]
    out["known_object"] = ~out["passes_novelty"].astype(bool)
    out["survives"] = np.array([not r for r in reasons]) & ~out["known_object"].to_numpy()
    return out


def figure(root: Path, tce: dict[str, Any], label: str, path: Path) -> None:  # noqa: C901 - one figure, three rows
    """Draw every sector, then per event both products zoomed and the background."""
    tic = int(tce["tic_id"])
    points, chosen = load_star(root, tic)
    clean = points[(points["quality"] == 0) & np.isfinite(points["flux_norm"])]
    events = epochs_of(tce)
    duration = float(tce["duration_days"])
    half = max(1.0, 3.0 * duration)
    sectors = sorted(chosen)
    columns = max(len(sectors), len(events))
    fig, axes = plt.subplots(
        3,
        columns,
        figsize=(4.2 * columns, 9.0),
        squeeze=False,
        gridspec_kw={"height_ratios": [1, 1.3, 0.8]},
    )
    for ax, sector in zip(axes[0], sectors, strict=False):
        part = clean[(clean["sector"] == sector) & (clean["source_product"] == chosen[sector])]
        ax.plot(part["time_btjd"], part["flux_norm"], ".", ms=1.5, color="0.25")
        for t0 in events:
            if len(part) and part["time_btjd"].min() <= t0 <= part["time_btjd"].max():
                ax.axvline(t0, color="tab:red", lw=0.8, alpha=0.7)
        ax.set_title(f"Sector {sector} ({chosen[sector]})", fontsize=9)
        ax.set_xlabel("BTJD")
    for ax in axes[0][len(sectors) :]:
        ax.axis("off")
    for column, t0 in enumerate(events):
        ax, lower = axes[1][column], axes[2][column]
        near = clean[np.abs(clean["time_btjd"] - t0) <= half]
        for product, part in near.groupby("source_product"):
            sector = int(part["sector"].iloc[0])
            own = chosen.get(sector) == product
            beside = part[np.abs(part["time_btjd"] - t0) >= duration]
            level = float(beside["flux_norm"].median()) if len(beside) else 1.0
            ax.plot(
                24 * (part["time_btjd"] - t0),
                1e3 * (part["flux_norm"] / level - 1),
                "o" if own else "s",
                ms=3,
                color="0.2" if own else "C0",
                mfc="0.2" if own else "none",
                alpha=0.85,
                label=f"{product}{' (searched)' if own else ' (second product)'}",
            )
            if own:
                base = float(beside["background"].median()) if len(beside) else np.nan
                if np.isfinite(base) and base != 0:
                    lower.plot(
                        24 * (part["time_btjd"] - t0),
                        100 * (part["background"] / base - 1),
                        ".",
                        ms=3,
                        color="C2",
                    )
        ax.axvspan(-12 * duration, 12 * duration, color="tab:red", alpha=0.10)
        ax.axhline(0, color="0.7", lw=0.8)
        ax.set_title(f"event at BTJD {t0:.3f}", fontsize=9)
        ax.set_xlabel("hours from the event")
        if len(near):
            ax.legend(fontsize=7, loc="lower left")
        lower.axhline(0, color="0.7", lw=0.8)
        lower.set_xlabel("hours from the event")
    axes[1][0].set_ylabel("flux / local median - 1 (ppt)")
    axes[2][0].set_ylabel("background of the searched product (%)")
    axes[0][0].set_ylabel("normalised flux")
    for row in (1, 2):
        for ax in axes[row][len(events) :]:
            ax.axis("off")
    fig.suptitle(
        f"TIC {tic}  {tce['tce_id']}  {tce['kind']}  SNR {float(tce['snr']):.1f}  "
        f"depth {1e3 * float(tce['depth']):.2f} ppt  duration {24 * duration:.1f} h  "
        f"Tmag {float(tce['tmag']):.2f}\n[{label}] not a validated detection",
        fontsize=10,
    )
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def number(value: Any, spec: str) -> str:  # noqa: ANN401 - a table cell
    """Return a table cell: the formatted number, or a dash when missing."""
    return format(float(str(value)), spec) if pd.notna(value) else "-"


def write_set(
    root: Path, rows: pd.DataFrame, out: Path, label: str, limit: int
) -> list[dict[str, Any]]:
    """Write a set's table and the figures of its first ``limit`` TCEs; return the shown rows."""
    (out / "figures").mkdir(parents=True, exist_ok=True)
    rows.to_csv(out / f"{out.name}.csv", index=False)
    shown = []
    for rank, raw in enumerate(rows.head(limit).to_dict("records"), start=1):
        tce = {str(k): v for k, v in raw.items()}
        name = f"{rank:02d}_tic{int(tce['tic_id'])}_{tce['kind']}.png"
        figure(root, tce, label, out / "figures" / name)
        shown.append({"rank": rank, "figure": name, **{k: tce.get(k) for k in SHOWN}})
    return shown


def truth(value: Any) -> bool:  # noqa: ANN401 - a table cell
    """Return a table cell read as a truth value (missing: False)."""
    return bool(value) if pd.notna(value) and str(value) != "False" else False


def tags(s: dict[str, Any]) -> str:
    """Return the novelty tags of a shown TCE as text."""
    return "; ".join(
        (
            "olay Hawthorn dışı sektörde"
            if truth(s["event_outside_hawthorn_sectors"])
            else "olay Hawthorn sektöründe",
            "yıldız Hawthorn örnekleminde"
            if truth(s["star_in_hawthorn_sample"])
            else "yıldız Hawthorn örnekleminde değil",
            "TESS-SPOC var" if truth(s["star_has_tess_spoc"]) else "yalnızca QLP",
        )
    )


def search_flags(s: dict[str, Any]) -> str:
    """Return the search's own flags of a shown TCE as text (a dash when none is set)."""
    out = ["arka plan"] if truth(s["background_flag"]) else []
    if pd.notna(s["star_flag"]) and str(s["star_flag"]).strip():
        out.append(f"yıldız: {s['star_flag']}")
    return "; ".join(out) or "-"


def table_lines(shown: list[dict[str, Any]]) -> list[str]:
    """Return the Markdown table of the shown TCEs, the reading left empty."""
    lines = [
        "| # | TIC | tür | SNR | olay (BTJD) | derinlik (ppt) | süre (saat) | Tmag | Teff (K) | R (R☉) | sınıf | eşlik eden ≥ (R_Jüp) | kenara uzaklık (gün) | ikinci ürün (sigma) | akı-arka plan r | bozuk kadans payı | aynı anda başka yıldız (beklenen) | arka plan sapması (sigma) | olay sonrası aşım (oran) | bitişik parlama (oran) | olayın sektöründe baz | yörünge başından gün | yenilik etiketleri | arama bayrakları | okuma |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in shown:
        when = number(s["t0_btjd"], ".2f") + (
            "; " + number(s["t0_2_btjd"], ".2f") if pd.notna(s["t0_2_btjd"]) else ""
        )
        second = (
            number(s["cross_product_sigma"], ".1f")
            if s["cross_product_state"] == "covered"
            else "-"
        )
        lines.append(
            f"| {s['rank']} | {int(s['tic_id'])} | {s['kind']} | {number(s['snr'], '.1f')} | {when} | {1e3 * float(s['depth']):.2f} | "
            f"{24 * float(s['duration_days']):.1f} | {number(s['tmag'], '.2f')} | {number(s['teff_k'], '.0f')} | {number(s['radius_rsun'], '.2f')} | "
            f"{s['lumclass'] if pd.notna(s['lumclass']) else '-'} | {number(s['companion_radius_rjup'], '.2f')} | {number(s['edge_days'], '.2f')} | "
            f"{second} | {number(s['flux_background_correlation'], '.2f')} | {number(s['bad_flux_fraction'], '.3f')} | "
            f"{number(s['same_time_stars'], '.0f')} ({number(s['same_time_expected'], '.1f')}) | "
            f"{number(s['background_excursion_sigma'], '.1f')} | {number(s['overshoot_ratio'], '.2f')} | {number(s['adjacent_spike_ratio'], '.2f')} | "
            f"{s['event_basis_state']} | {number(s['orbit_days_from_start'], '.2f')}{'; ' + number(s['orbit_days_from_start_2'], '.2f') if pd.notna(s['orbit_days_from_start_2']) else ''} | "
            f"{tags(s)} | {search_flags(s)} |  |"
        )
    return lines


def main() -> None:
    """Write the triage table, the survivors and the confirmed set."""
    cfg = campaign_config(sys.argv[1] if len(sys.argv) > 1 else None)
    name = str(cfg["campaign"]["name"])
    root = campaign_dir(name)
    label = (root / "LABEL.txt").read_text(encoding="utf-8").strip()
    preview = preview_dir(name)
    table = triage(root, pd.read_csv(preview / "promoted_tces.csv"), cfg["triage"])
    table["label"] = label
    out = preview / "triage"
    out.mkdir(parents=True, exist_ok=True)
    table.to_csv(out / "triage_tces.csv", index=False)
    order = {"duo": 0, "periodic": 1, "single": 2}
    ranked = table.assign(_rank=table["kind"].map(order).fillna(3)).sort_values(
        ["_rank", "snr"], ascending=[True, False]
    )
    survivors = ranked[ranked["survives"]].drop(columns="_rank")
    limit = 2 * int(cfg["review"]["top_figures"])
    shown = write_set(root, survivors, out / "survivors", label, limit)
    confirmed = ranked[
        ~ranked["known_object"]
        & ~ranked["set_aside"].astype(bool)
        & ~ranked["cross_product_sign"].astype(bool)
        & ~ranked["flux_background_flag"].astype(bool)
        & (ranked["cross_product_state"] == "covered")
    ].drop(columns="_rank")
    confirmed_shown = write_set(root, confirmed, preview / "confirmed", label, len(confirmed))
    in_force = active_reasons(cfg["triage"])
    columns = [c for c, _ in in_force]
    review = table[~table["known_object"] & ~table["set_aside"].astype(bool)]
    remaining = table[~table["known_object"]]
    proposed = {
        text: {
            "adopted": (column, text) in set(in_force),
            "set_on_all_promoted": int(table[column].astype(bool).sum()),
            "set_on_survivors": int(survivors[column].astype(bool).sum()),
        }
        for column, text, _ in PROPOSED_REASONS
    }
    cumulative = []
    for column, text in in_force:
        before = len(remaining)
        remaining = remaining[~remaining[column].astype(bool)]
        cumulative.append(
            {"rule": text, "removed": before - len(remaining), "left": len(remaining)}
        )
    counts = {
        "label": label,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "note": "report columns only: not used by the search, nothing removed, no threshold changed",
        "config": cfg["triage"],
        "promoted": len(table),
        "promoted_by_kind": table["kind"].value_counts().to_dict(),
        "known_object": int(table["known_object"].sum()),
        "rule_set_on_all_promoted": {t: int(table[c].astype(bool).sum()) for c, t in in_force},
        "rule_set_on_those_for_review": {t: int(review[c].astype(bool).sum()) for c, t in in_force},
        "for_review": len(review),
        "only_rule_on_those_for_review": {
            t: int((review[c].astype(bool) & (review[columns].astype(bool).sum(axis=1) == 1)).sum())
            for c, t in in_force
        },
        "cumulative_in_order": cumulative,
        "rules_written_after_campaigns_4_to_6": proposed,
        "no_tic_radius": int(table["radius_rsun"].isna().sum()),
        "survivors": len(survivors),
        "survivors_by_kind": survivors["kind"].value_counts().to_dict(),
        "survivor_stars": int(survivors["tic_id"].nunique()),
        "survivors_shown": shown,
        "confirmed_by_second_product": len(confirmed),
        "confirmed_shown": confirmed_shown,
    }
    (out / "triage.json").write_text(json.dumps(counts, indent=2, default=str), encoding="utf-8")
    lines = [
        f"# {name}: ilk triyaj ({counts['written_utc']})",
        "",
        f"**Etiket: {label}.** Triyaj yalnızca rapor sütunlarıdır: arama bunları görmez, hiçbir veri ya da TCE çıkarılmaz, hiçbir eşik değişmez. Kurallar ve gerekçeleri `configs/exploratory.toml [triage]` ve `[flags]` içindedir; kenar, bozuk akı ve aynı-anda düzeyleri kampanya 1 ve 2'nin 32 elle okumasına dayanan bir ilk kalibrasyondur (`docs/reports/p3-triage-calibration.md`), ötekiler kalibre edilmemiştir. Hayatta kalan bir TCE doğrulanmış bir tespit değildir; hiçbir olaya gezegen denmez.",
        "",
        f"- Yükseltilmiş TCE: {counts['promoted']} ({counts['promoted_by_kind']}); bilinen nesne tablolarıyla eşleşen: {counts['known_object']}.",
        "",
        "| Kural (sırayla uygulandığında) | bu adımda düşen | kalan | tüm yükseltilmişlerde açık | incelemeye kalanlarda açık | incelemeye kalanlarda tek başına |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {step['rule']} | {step['removed']} | {step['left']} | {counts['rule_set_on_all_promoted'][step['rule']]} | {counts['rule_set_on_those_for_review'][step['rule']]} | {counts['only_rule_on_those_for_review'][step['rule']]} |"
        for step in cumulative
    ]
    lines += [
        "",
        f"- **Hayatta kalan: {counts['survivors']} TCE, {counts['survivor_stars']} yıldızda; türlere göre {counts['survivors_by_kind']}.** Tablo: `survivors/survivors.csv`; her TCE'nin kuralları: `triage_tces.csv`.",
        f"- TIC yarıçapı olmayan (derinlik kuralıyla yargılanmayan) TCE: {counts['no_tic_radius']}.",
        "",
        "Kampanya 4-6 okumalarından sonra yazılan kurallar (`configs/exploratory.toml [triage]`; yalnızca `adopted = true` olanlar hayatta kalmayı etkiler, ötekiler yalnızca sütundur; ölçüm: `docs/reports/p3-triage-recovery.md`):",
        "",
        "| Kural | yürürlükte | tüm yükseltilmişlerde açık | hayatta kalanlarda açık |",
        "|---|---|---|---|",
        *[
            f"| {text} | {'evet' if row['adopted'] else 'hayır (yalnızca sütun)'} | {row['set_on_all_promoted']} | {row['set_on_survivors']} |"
            for text, row in proposed.items()
        ],
        "",
        f"## Hayatta kalanlar (ilk {limit}; ikililer önce, SNR sırasıyla)",
        "",
        *table_lines(shown),
        "",
        "Şekiller `survivors/figures/` içinde: üstte her sektör (aranan ürün), ortada her olayın çevresi iki ürünle (yerel ortancaya bölünmüş), altta aranan ürünün arka planı.",
        "",
        "Sütunlar: *bozuk kadans payı* olayın sektöründe bayraksız kadanslardan akısı sayı olmayan ya da sıfıra yakın olanların payı; *aynı anda başka yıldız* aynı CCD-sektörde aynı anda tekil olay saptaması olan başka yıldız sayısı ve rastlantıyla beklenen sayı; *yenilik etiketleri* ve *arama bayrakları* ilk bakış tablosundan.",
    ]
    (out / "triage.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    lines = [
        f"# {name}: ikinci ürünün doğruladığı bayraksız TCE'ler ({counts['written_utc']})",
        "",
        f"**Etiket: {label}.** İncelemeye kalan, iki rapor bayrağından hiçbirini taşımayan ve olayı yıldızın ikinci ürününde de en az {cfg['flags']['cross_product_sign']['min_sigma']} sigma sönükleşme olarak görülen yükseltilmiş TCE'ler: {len(confirmed)}. Uyum yapılmadı; eşlik eden yarıçapı √derinlik × TIC yarıçapıdır ve bir alt sınırdır. Hiçbir olaya gezegen denmez.",
        "",
        *table_lines(confirmed_shown),
        "",
        "Şekiller `figures/` içinde. Triyaj kurallarının bu TCE'lerdeki sonucu `confirmed.csv` dosyasının `triage_reasons` sütunundadır.",
    ]
    (preview / "confirmed" / "confirmed.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(
        f"triage written to {out}: {len(table)} promoted, {len(survivors)} survive "
        f"{counts['survivors_by_kind']}, {len(confirmed)} confirmed by the second product"
    )


if __name__ == "__main__":
    main()
