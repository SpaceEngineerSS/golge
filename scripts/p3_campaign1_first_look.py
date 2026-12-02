# ruff: noqa: E501, RUF001 - table rows and the Turkish summary text are kept on one line each
"""First look at the exploratory campaign's search output (configs/exploratory.toml).

Usage: python scripts/p3_campaign1_first_look.py [campaign]

The campaign is the argument, else GOLGE_CAMPAIGN, else the default of
configs/exploratory.toml.

Reads the campaign's search tables and writes, into
``<data>/previews/<campaign>/``:

- ``promoted_tces.csv``: every promoted TCE with its measurements and flags,
  the star's flags, whether the star is set aside ([review]
  max_promoted_tces), its novelty cross-match and the two report flags of
  configs/exploratory.toml [flags] (cross_product_sign: the star's other
  product of the event's sector shows no dimming; flux_background_flag: the
  flux follows the product's background over the event). The flags are
  columns of this report only: the search does not see them and nothing is
  removed;
- ``novelty.csv``: the cross-match of every star with a promoted TCE against
  the local copies of the known-object tables (golge sync-known), by TIC ID
  and, where a table has coordinates in degrees, by position;
- ``figures/``: the light curve of the first [review] top_figures promoted
  TCEs that pass the cross-match, duos first, one TCE per star;
- ``first_look.json`` and ``ozet.md``: the counts and a one-page summary in
  Turkish. The summary's reading of each figure is written by hand after
  looking at it; this script leaves that line empty.

Every file carries the campaign label. Nothing is fitted, evaluated or
exported; no detection is called a planet.
"""

import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import SkyCoord

from golge.campaign.explore import campaign_config, event_flags, novelty_columns, set_aside
from golge.campaign.store import campaign_dir
from golge.catalog.known import known_dir
from golge.config import load_config
from golge.paths import data_dir
from golge.search.stitch import choose_products

# Known-object tables: (file stem, TIC column or None, RA and Dec columns in degrees or None).
KNOWN = (
    ("exofop_toi", "TIC ID", None),
    ("exofop_ctoi", "TIC ID", None),
    ("nea_toi", "tid", ("ra", "dec")),
    ("nea_pscomppars", "tic_id", ("ra", "dec")),
    ("tess_ebs", "tess_id", ("ra", "dec")),
    ("hawthorn2024", "tic_id", ("ra_deg", "dec_deg")),
)
# Two TESS pixels (21 arcsec each): a known object this close shares the aperture.
MATCH_ARCSEC = 42.0
TCE_COLUMNS = [
    "tce_id",
    "tic_id",
    "kind",
    "promotion",
    "t0_btjd",
    "t0_err_days",
    "t0_2_btjd",
    "period_days",
    "duration_days",
    "depth",
    "depth_err",
    "snr",
    "sde",
    "depth_z",
    "duration_z",
    "transit_count",
    "n_aliases_surviving",
    "products",
    "sectors",
    "measurement_pass",
    "background_flag",
    "background_events",
    "flux_err_p2p_fraction",
    "far_rate_per_star",
]


FLAG_COLUMNS = [
    "cross_product_state",
    "cross_product_sigma",
    "cross_product_sign",
    "flux_background_state",
    "flux_background_correlation",
    "flux_background_flag",
]


def report_flags(root: Path, table: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    """Return the report flags of every TCE of ``table`` (configs/exploratory.toml [flags])."""
    priority = list(load_config("search")["stitch"]["priority"])
    rows: list[dict[str, Any]] = []
    index: list[Any] = []
    for tic, group in table.groupby("tic_id"):
        star = int(str(tic))
        points = pd.read_parquet(root / "lightcurves" / f"tic{star}_points.parquet")
        segments = pd.read_parquet(root / "lightcurves" / f"tic{star}_segments.parquet")
        chosen = {int(k): str(v) for k, v in choose_products(segments, priority).items()}
        for label, tce in group.iterrows():
            epochs = [float(tce["t0_btjd"])]
            if pd.notna(tce.get("t0_2_btjd")):
                epochs.append(float(tce["t0_2_btjd"]))
            rows.append(event_flags(points, chosen, epochs, float(tce["duration_days"]), cfg))
            index.append(label)
    return pd.DataFrame(rows, index=index, columns=FLAG_COLUMNS)


def flag_cell(known: bool, value: object, flag: object, spec: str) -> str:  # noqa: FBT001
    """Return a summary cell: the value, in bold with BAYRAK when flagged, or a dash."""
    if not known:
        return "-"
    text = format(float(str(value)), spec)
    return f"**{text} BAYRAK**" if bool(flag) else text


def tic_number(value: object) -> int | None:
    """Return the TIC number in a catalogue cell ("TIC 123", "123", 123.0), or None."""
    digits = "".join(ch for ch in str(value).split(".")[0] if ch.isdigit())
    return int(digits) if digits else None


def cross_match(stars: pd.DataFrame) -> pd.DataFrame:
    """Return one row per star with the known tables it matches (empty text: none)."""
    out = stars[["tic_id", "ra_deg", "dec_deg"]].copy()
    position = SkyCoord(out["ra_deg"].to_numpy() * u.deg, out["dec_deg"].to_numpy() * u.deg)
    matched: list[list[str]] = [[] for _ in range(len(out))]
    used = []
    for name, tic_column, coordinates in KNOWN:
        path = known_dir() / f"{name}.parquet"
        if not path.is_file():
            used.append(f"{name}: not on disk")
            continue
        table = pd.read_parquet(path)
        record = json.loads(path.with_suffix(".provenance.json").read_text(encoding="utf-8"))
        used.append(f"{name}: {len(table)} rows, retrieved {record.get('retrieved_utc', '?')}")
        tics = {tic_number(v) for v in table[tic_column]} if tic_column in table else set()
        near = np.zeros(len(out), dtype=bool)
        if coordinates is not None and len(out):
            ra = pd.to_numeric(table[coordinates[0]], errors="coerce")
            dec = pd.to_numeric(table[coordinates[1]], errors="coerce")
            good = (ra.notna() & dec.notna()).to_numpy()
            if good.any():
                catalogue = SkyCoord(ra.to_numpy()[good] * u.deg, dec.to_numpy()[good] * u.deg)
                _, separation, _ = position.match_to_catalog_sky(catalogue)
                near = separation.arcsec <= MATCH_ARCSEC
        for i, tic in enumerate(out["tic_id"].astype(int)):
            if tic in tics:
                matched[i].append(f"{name} (TIC)")
            elif near[i]:
                matched[i].append(f"{name} (within {MATCH_ARCSEC:.0f} arcsec)")
    out["known_matches"] = ["; ".join(m) for m in matched]
    out["passes_novelty"] = out["known_matches"] == ""
    out.attrs["tables"] = used
    return out


def figure(root: Path, tce: dict[str, Any], label: str, path: Path) -> None:
    """Draw a TCE's stitched light curve and a zoom on each of its events."""
    tic = int(tce["tic_id"])
    points = pd.read_parquet(root / "lightcurves" / f"tic{tic}_points.parquet")
    segments = pd.read_parquet(root / "lightcurves" / f"tic{tic}_segments.parquet")
    chosen = choose_products(segments, list(load_config("search")["stitch"]["priority"]))
    keep = [
        chosen.get(int(s)) == p
        for s, p in zip(points["sector"], points["source_product"], strict=True)
    ]
    points = points[np.asarray(keep) & (points["quality"] == 0)]
    events = [float(tce["t0_btjd"])]
    if pd.notna(tce.get("t0_2_btjd")):
        events.append(float(tce["t0_2_btjd"]))
    half = max(1.0, 3.0 * float(tce["duration_days"]))
    sectors = sorted({int(s) for s in points["sector"]})
    fig, axes = plt.subplots(
        2,
        max(len(sectors), len(events)),
        figsize=(4.2 * max(len(sectors), len(events)), 6.5),
        squeeze=False,
    )
    for ax, sector in zip(axes[0], sectors, strict=False):
        part = points[points["sector"] == sector]
        ax.plot(part["time_btjd"], part["flux_norm"], ".", ms=1.5, color="0.25")
        for t0 in events:
            if part["time_btjd"].min() <= t0 <= part["time_btjd"].max():
                ax.axvline(t0, color="tab:red", lw=0.8, alpha=0.7)
        ax.set_title(f"Sector {sector} ({chosen.get(sector)})", fontsize=9)
        ax.set_xlabel("BTJD")
    for ax in axes[0][len(sectors) :]:
        ax.axis("off")
    for ax, t0 in zip(axes[1], events, strict=False):
        part = points[np.abs(points["time_btjd"] - t0) <= half]
        ax.plot(part["time_btjd"] - t0, part["flux_norm"], ".", ms=3, color="0.25")
        ax.axvspan(
            -float(tce["duration_days"]) / 2,
            float(tce["duration_days"]) / 2,
            color="tab:red",
            alpha=0.12,
        )
        ax.set_title(f"event at BTJD {t0:.3f}", fontsize=9)
        ax.set_xlabel("days from the event")
    for ax in axes[1][len(events) :]:
        ax.axis("off")
    axes[0][0].set_ylabel("normalised flux")
    axes[1][0].set_ylabel("normalised flux")
    fig.suptitle(
        f"TIC {tic}  {tce['tce_id']}  {tce['kind']}  SNR {float(tce['snr']):.1f}  "
        f"depth {1e3 * float(tce['depth']):.2f} ppt  duration {24 * float(tce['duration_days']):.1f} h\n"
        f"[{label}] not a validated detection",
        fontsize=10,
    )
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main() -> None:  # noqa: PLR0915 - one linear report
    """Write the first-look tables, figures and summary."""
    cfg = campaign_config(sys.argv[1] if len(sys.argv) > 1 else None)
    name = str(cfg["campaign"]["name"])
    root = campaign_dir(name)
    label = (root / "LABEL.txt").read_text(encoding="utf-8").strip()
    out = data_dir() / "previews" / name
    (out / "figures").mkdir(parents=True, exist_ok=True)
    selection = pd.read_parquet(root / "selection.parquet")
    selected = selection[selection["selected"]].set_index("tic_id")
    frames, summaries = [], 0
    states: dict[str, int] = {}
    for tic in selected.index.astype(int):
        summary = root / "search" / "observed" / f"tic{tic}_summary.json"
        summaries += summary.is_file()
        path = root / "search" / "observed" / f"tic{tic}_tces.parquet"
        if path.is_file():
            frames.append(pd.read_parquet(path))
    if (root / "search_status.parquet").is_file():
        for text in pd.read_parquet(root / "search_status.parquet")["keys"]:
            for state in json.loads(text).values():
                states[state] = states.get(state, 0) + 1
    tces = pd.concat([f for f in frames if len(f)], ignore_index=True) if frames else pd.DataFrame()
    promoted = (
        tces[tces["promotion"].astype(str).str.endswith("promoted")].copy() if len(tces) else tces
    )
    per_star: dict[int, int] = dict(
        Counter(int(t) for t in promoted["tic_id"].tolist()) if len(promoted) else {}
    )
    aside = set_aside(per_star, int(cfg["review"]["max_promoted_tces"]))
    stars = (
        selected.loc[sorted(per_star)].reset_index()
        if per_star
        else selected.iloc[0:0].reset_index()
    )
    novelty = cross_match(stars)
    novelty["label"] = label
    novelty.to_csv(out / "novelty.csv", index=False)
    table = (
        promoted[[c for c in TCE_COLUMNS if c in promoted.columns]].copy()
        if len(promoted)
        else pd.DataFrame(columns=TCE_COLUMNS)
    )
    table["tmag"] = table["tic_id"].map(selected["tmag"])
    table["star_flag"] = table["tic_id"].map(selected["flag"])
    table["promoted_tces_on_star"] = table["tic_id"].map(per_star)
    # Novelty tags (ADR 0001): the event's sectors against the sectors
    # Hawthorn et al. (2024) used, and the star's TESS-SPOC light curves.
    files = pd.read_parquet(root / "files.parquet")
    spoc: dict[int, list[int]] = {}
    for tic, product, sector in zip(
        files["tic_id"].tolist(), files["product"].tolist(), files["sector"].tolist(), strict=True
    ):
        if product == "TESS-SPOC":
            spoc.setdefault(int(tic), []).append(int(sector))
    used = [int(s) for s in load_config("selection")["novelty"]["hawthorn_sectors"]]
    hawthorn = {int(t) for t in pd.read_parquet(known_dir() / "hawthorn2024.parquet")["tic_id"]}
    tags = [
        novelty_columns(
            [int(s) for s in sectors],
            spoc.get(int(tic), []),
            used,
            in_hawthorn=int(tic) in hawthorn,
        )
        for tic, sectors in zip(table["tic_id"].tolist(), table["sectors"].tolist(), strict=True)
    ]
    for column in (
        "event_outside_hawthorn_sectors",
        "star_has_tess_spoc",
        "star_in_hawthorn_sample",
    ):
        table[column] = [t[column] for t in tags]
    table["set_aside"] = table["tic_id"].isin(aside)
    table = table.join(report_flags(root, table, cfg["flags"]))
    table = table.merge(
        novelty[["tic_id", "known_matches", "passes_novelty"]], on="tic_id", how="left"
    )
    table["label"] = label
    order = {"duo": 0, "periodic": 1, "single": 2}
    table["_rank"] = table["kind"].map(order).fillna(3)
    table = table.sort_values(["_rank", "snr"], ascending=[True, False]).drop(columns="_rank")
    table.to_csv(out / "promoted_tces.csv", index=False)
    review = table[table["passes_novelty"].astype(bool) & ~table["set_aside"]]
    top = review.drop_duplicates("tic_id").head(int(cfg["review"]["top_figures"]))
    shown = []
    for rank, raw in enumerate(top.to_dict("records"), start=1):
        tce = {str(k): v for k, v in raw.items()}
        target = out / "figures" / f"{rank:02d}_tic{int(tce['tic_id'])}_{tce['kind']}.png"
        figure(root, tce, label, target)
        shown.append(
            {
                "rank": rank,
                "figure": target.name,
                **{
                    k: tce[k]
                    for k in (
                        "tic_id",
                        "tce_id",
                        "kind",
                        "snr",
                        "depth",
                        "duration_days",
                        "t0_btjd",
                        "t0_2_btjd",
                        "tmag",
                        "products",
                        "sectors",
                        "background_flag",
                        "promoted_tces_on_star",
                        "event_outside_hawthorn_sectors",
                        "star_has_tess_spoc",
                        "star_in_hawthorn_sample",
                        *FLAG_COLUMNS,
                    )
                },
            }
        )
    counts = {
        "label": label,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "stars_selected": len(selected),
        "stars_searched": int(summaries),
        "qlp_star_sectors_by_state": states,
        "tces": len(tces),
        "tces_by_promotion": tces["promotion"].value_counts().to_dict() if len(tces) else {},
        "promoted_by_kind": promoted["kind"].value_counts().to_dict() if len(promoted) else {},
        "stars_with_promoted": len(per_star),
        "stars_set_aside": sorted(aside),
        "promoted_on_set_aside_stars": int(table["set_aside"].sum()),
        "promoted_stars_matching_known": int((~novelty["passes_novelty"]).sum()),
        "promoted_for_review": len(review),
        "promoted_with_event_outside_hawthorn_sectors": int(
            table["event_outside_hawthorn_sectors"].sum()
        ),
        "promoted_on_stars_with_tess_spoc": int(table["star_has_tess_spoc"].sum()),
        "promoted_on_stars_in_hawthorn_sample": int(table["star_in_hawthorn_sample"].sum()),
        "report_flags": {
            "config": cfg["flags"],
            "note": "report columns only: not used by the search, nothing removed",
            "promoted_for_review": {
                "cross_product_covered": int((review["cross_product_state"] == "covered").sum()),
                "cross_product_sign": int(review["cross_product_sign"].astype(bool).sum()),
                "flux_background_measured": int(
                    (review["flux_background_state"] == "measured").sum()
                ),
                "flux_background_flag": int(review["flux_background_flag"].astype(bool).sum()),
                "either": int(
                    (
                        review["cross_product_sign"].astype(bool)
                        | review["flux_background_flag"].astype(bool)
                    ).sum()
                ),
            },
        },
        "known_tables": novelty.attrs.get("tables", []),
        "figures": shown,
    }
    (out / "first_look.json").write_text(
        json.dumps(counts, indent=2, default=str), encoding="utf-8"
    )
    lines = [
        f"# {name}: ilk bakış ({counts['written_utc']})",
        "",
        f"**Etiket: {label}.** Doğrulama kapısı geçilmedi; buradaki hiçbir şey doğrulanmış bir tespit değildir, hiçbir olaya gezegen denmez, dışa aktarım ve ExoFOP kilitlidir. Periyodik uyum sonucu yoktur (b1 düzeltilmedi); hiçbir TCE'ye uyum yapılmadı.",
        "",
        f"- Seçilen yıldız: {counts['stars_selected']}; aranan: {counts['stars_searched']}.",
        f"- QLP yıldız-sektör durumu: {states}.",
        f"- TCE: {counts['tces']}; yükseltilen (promoted) türlere göre: {counts['promoted_by_kind']}; {counts['stars_with_promoted']} yıldızda.",
        f"- 20'den fazla yükseltilmiş TCE'si olduğu için kenara ayrılan yıldız: {len(aside)} ({counts['promoted_on_set_aside_stars']} TCE).",
        f"- Bilinen nesne tablolarıyla eşleşen yıldız: {counts['promoted_stars_matching_known']}; incelemeye kalan yükseltilmiş TCE: {counts['promoted_for_review']}.",
        f"- Yenilik ekseni 3: olayı Hawthorn vd. (2024) kullanmadığı bir sektöre düşen yükseltilmiş TCE: {counts['promoted_with_event_outside_hawthorn_sectors']}; TESS-SPOC ışık eğrisi olan yıldızlardaki TCE: {counts['promoted_on_stars_with_tess_spoc']}; Hawthorn örnekleminin kapsayabildiği yıldızlardaki TCE: {counts['promoted_on_stars_in_hawthorn_sample']}.",
        f"- Rapor bayrakları (yalnızca bu raporun sütunları; arama bunları görmez, hiçbir veri ya da TCE çıkarılmaz; düzeyler `configs/exploratory.toml [flags]`): incelemeye kalan {counts['promoted_for_review']} TCE'nin {counts['report_flags']['promoted_for_review']['cross_product_covered']} tanesinde olay ikinci bir ürünle örtülü, bunların {counts['report_flags']['promoted_for_review']['cross_product_sign']} tanesinde ikinci ürün aynı yönde sönükleşme göstermiyor (`cross_product_sign`); {counts['report_flags']['promoted_for_review']['flux_background_flag']} tanesinde akı arka planı izliyor (`flux_background_flag`); en az biri: {counts['report_flags']['promoted_for_review']['either']}.",
        "- Tablolar: `promoted_tces.csv` (her yükseltilmiş TCE, bayraklarıyla), `novelty.csv` (çapraz eşleştirme).",
        "",
        "## Yenilik sınamasını geçen ilk adaylar (ikili olaylar önce, yıldız başına bir TCE)",
        "",
        "| # | TIC | tür | SNR | derinlik (ppt) | süre (saat) | Tmag | arka plan bayrağı | Hawthorn dışı sektör | TESS-SPOC | ikinci ürün (sigma) | akı-arka plan r | okuma |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {s['rank']} | {int(s['tic_id'])} | {s['kind']} | {float(s['snr']):.1f} | {1e3 * float(s['depth']):.2f} | "
        f"{24 * float(s['duration_days']):.1f} | {float(s['tmag']):.2f} | {bool(s['background_flag'])} | {bool(s['event_outside_hawthorn_sectors'])} | {bool(s['star_has_tess_spoc'])} | {flag_cell(s['cross_product_state'] == 'covered', s['cross_product_sigma'], s['cross_product_sign'], '.1f')} | {flag_cell(s['flux_background_state'] == 'measured', s['flux_background_correlation'], s['flux_background_flag'], '.2f')} |  |"
        for s in shown
    ]
    lines += ["", "Bilinen nesne tabloları: " + "; ".join(counts["known_tables"]) + "."]
    (out / "ozet.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"first look written to {out}: {len(table)} promoted TCEs, {len(shown)} figures")


if __name__ == "__main__":
    main()
