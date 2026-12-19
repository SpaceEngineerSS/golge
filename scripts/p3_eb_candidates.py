# ruff: noqa: E501, RUF001 - table rows and the Turkish text are kept on one line each
"""Candidate long-period eclipsing binaries of a finished campaign (configs/exploratory.toml [eb_candidates]).

Usage: python scripts/p3_eb_candidates.py <campaign>

Pre-registration and results: docs/reports/p3-eb-candidates.md. A side
report: it changes nothing in the planet search, its triage or any
threshold, and it searches nothing. Nothing here is called confirmed: an
event on the list is a candidate long-period eclipsing binary until someone
checks it.

Reads the campaign's newest triage table with the columns of the current
triage (as the second look, ``scripts/p3_second_look.py``), the light curves
of the listed stars, the known-object tables in ``<data>/known/`` and one VSX
cone of the field from VizieR (``configs/endpoints.toml [vizier] asu_tsv``),
and writes into ``<data>/previews/<campaign>[@<tag>]/eb_candidates/`` (the
tag is ``GOLGE_PREVIEW_TAG``, which scripts/p3_eb_candidates.sh sets to the
code's commit):

- ``eb_candidates.csv``: the list in its written order, with the triage
  columns, the star counts and the known-object matches;
- ``known_binaries.csv``: the validation, one row per searched star near a
  known eclipsing binary, recovered or with the reason it was missed;
- ``vsx_cone.tsv`` and its ``.provenance.json``: the VSX reply as received;
- ``figures/``: one figure per event in the layout of the survivor figures,
  for the first ``max_figures`` of the list;
- ``eb_candidates.json`` and ``eb_candidates.md``: the counts and a summary
  in Turkish. ``eb_candidates.json`` is written last: a finished report is
  never written over, one stopped half-way is written again.
"""

import hashlib
import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import SkyCoord

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p3_campaign_triage as triage_script
import p3_second_look as second_look_script
from golge.campaign.eb_candidates import (
    LONG,
    NO_PERIOD,
    REQUIRED,
    SHORT,
    conditions,
    eb_config,
    ecliptic_columns,
    funnel,
    is_eclipsing,
    known_columns,
    miss_reason,
    period_class,
    star_counts,
)
from golge.campaign.explore import preview_dir
from golge.catalog.known import known_dir
from golge.config import load_config
from golge.data.atomic import write_text
from golge.endpoints import endpoint
from golge.net import get, network_backoff
from golge.validation.injection import clopper_pearson

# Known-object tables: (file stem, TIC column, RA and Dec columns in degrees or None).
# ExoFOP's coordinates are sexagesimal text: those two match by TIC only, as in the first look.
KNOWN = (
    ("exofop_toi", "TIC ID", None),
    ("exofop_ctoi", "TIC ID", None),
    ("nea_toi", "tid", ("ra", "dec")),
    ("nea_pscomppars", "tic_id", ("ra", "dec")),
    ("tess_ebs", "tess_id", ("ra", "dec")),
)
VSX_COLUMNS = "OID,Name,RAJ2000,DEJ2000,Type,Period"
CONE_MARGIN_DEG = 0.1  # beyond the field's radius, so a star at the edge has its 42 arcsec covered
LABEL_NOTE = "aday uzun dönemli örten çift; kimse denetlemedi"


def tic_number(value: object) -> int | None:
    """Return the TIC number in a catalogue cell ("TIC 123", "123", 123.0), or None."""
    digits = "".join(ch for ch in str(value).split(".")[0] if ch.isdigit())
    return int(digits) if digits else None


def coords(ra: pd.Series, dec: pd.Series) -> tuple[SkyCoord | None, np.ndarray]:
    """Return the sky positions of the rows with both coordinates, and which rows those are."""
    a = pd.to_numeric(ra, errors="coerce").to_numpy()
    d = pd.to_numeric(dec, errors="coerce").to_numpy()
    good = np.isfinite(a) & np.isfinite(d)
    return (SkyCoord(a[good] * u.deg, d[good] * u.deg) if good.any() else None), good


def nearest(
    stars: pd.DataFrame, table: pd.DataFrame, ra: str, dec: str, arcsec: float
) -> list[int | None]:
    """Return per star the row number in ``table`` of the nearest entry within ``arcsec``, or None."""
    out: list[int | None] = [None] * len(stars)
    catalogue, good = coords(table[ra], table[dec])
    if catalogue is None or stars.empty:
        return out
    rows = np.flatnonzero(good)
    here = SkyCoord(stars["ra_deg"].to_numpy() * u.deg, stars["dec_deg"].to_numpy() * u.deg)
    index, separation, _ = here.match_to_catalog_sky(catalogue)
    for i, (j, sep) in enumerate(zip(index, separation.arcsec, strict=True)):
        if sep <= arcsec:
            out[i] = int(rows[int(j)])
    return out


def known_matches(stars: pd.DataFrame, arcsec: float) -> tuple[list[list[str]], list[str]]:
    """Return per star the known tables it matches, and the tables read with their dates."""
    matched: list[list[str]] = [[] for _ in range(len(stars))]
    used = []
    for name, tic_column, position in KNOWN:
        path = known_dir() / f"{name}.parquet"
        if not path.is_file():
            used.append(f"{name}: not on disk")
            continue
        table = pd.read_parquet(path)
        record = json.loads(path.with_suffix(".provenance.json").read_text(encoding="utf-8"))
        used.append(f"{name}: {len(table)} rows, retrieved {record.get('retrieved_utc', '?')}")
        tics = {tic_number(v) for v in table[tic_column]}
        near = nearest(stars, table, *position, arcsec) if position else [None] * len(stars)
        for i, tic in enumerate(stars["tic_id"].astype(int)):
            if tic in tics:
                matched[i].append(f"{name} (TIC)")
            elif near[i] is not None:
                matched[i].append(f"{name} (within {arcsec:.0f} arcsec)")
    return matched, used


def field_of(name: str) -> dict[str, float]:
    """Return the campaign's field (ra, dec, radius_deg) from configs/exploratory.toml."""
    field = load_config("exploratory")["fields"][name]
    return {k: float(field[k]) for k in ("ra", "dec", "radius_deg")}


def vsx_cone(name: str, out: Path, cfg: Mapping[str, Any]) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return the VSX stars of the field, asking VizieR once and keeping the reply with its provenance."""
    raw = out / "vsx_cone.tsv"
    sidecar = raw.with_name(raw.name + ".provenance.json")
    if not (raw.is_file() and sidecar.is_file()):
        field = field_of(name)
        url = endpoint("vizier", "asu_tsv")
        params = {
            "-source": str(cfg["vsx_table"]),
            "-c": f"{field['ra']:.5f} {field['dec']:+.5f}",
            "-c.rd": f"{field['radius_deg'] + CONE_MARGIN_DEG:.3f}",
            "-out": VSX_COLUMNS,
            "-out.max": "unlimited",
        }
        body = get(url, params=params, timeout_s=300.0, backoff=network_backoff())
        raw.write_bytes(body)
        write_text(
            sidecar,
            json.dumps(
                {
                    "source_url": url,
                    "params": params,
                    "table": str(cfg["vsx_table"]),
                    "sha256": hashlib.sha256(body).hexdigest(),
                    "retrieved_utc": datetime.now(UTC).isoformat(timespec="seconds"),
                    "size_bytes": len(body),
                },
                indent=2,
            ),
        )
    record = json.loads(sidecar.read_text(encoding="utf-8"))
    lines = [
        line
        for line in raw.read_text(encoding="utf-8", errors="replace").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    # ASU tab-separated: the header, a line of units, a line of dashes, then the rows.
    if len(lines) < 3:  # noqa: PLR2004 - an empty cone
        frame = pd.DataFrame(columns=VSX_COLUMNS.split(","))
    else:
        frame = pd.read_csv(StringIO("\n".join([lines[0], *lines[3:]])), sep="\t", dtype=str)
        frame.columns = [c.strip() for c in frame.columns]
        frame = frame.apply(lambda col: col.str.strip())
    frame["eclipsing"] = [is_eclipsing(t, cfg["vsx_eclipsing_types"]) for t in frame["Type"]]
    return frame, record


def vsx_matches(stars: pd.DataFrame, vsx: pd.DataFrame, arcsec: float) -> list[dict[str, Any]]:
    """Return per star the nearest VSX star within ``arcsec``: name, type, period, eclipsing."""
    near = nearest(stars, vsx, "RAJ2000", "DEJ2000", arcsec)
    out = []
    for j in near:
        if j is None:
            out.append(
                {"vsx_name": "", "vsx_type": "", "vsx_period_days": np.nan, "vsx_eclipsing": False}
            )
        else:
            row = vsx.iloc[j]
            out.append(
                {
                    "vsx_name": str(row["Name"]),
                    "vsx_type": str(row["Type"]),
                    "vsx_period_days": pd.to_numeric(row["Period"], errors="coerce"),
                    "vsx_eclipsing": bool(row["eclipsing"]),
                }
            )
    return out


def searched(root: Path) -> pd.DataFrame:
    """Return the selected stars with a search summary, with their positions."""
    selection = pd.read_parquet(root / "selection.parquet")
    chosen = selection[selection["selected"]][["tic_id", "ra_deg", "dec_deg"]].copy()
    chosen["tic_id"] = chosen["tic_id"].astype(int)
    done = {
        int(p.name[3:].split("_")[0])
        for p in (root / "search" / "observed").glob("tic*_summary.json")
    }
    return chosen[chosen["tic_id"].isin(done)].reset_index(drop=True)


def validation(
    stars: pd.DataFrame,
    table: pd.DataFrame,
    passed: pd.DataFrame,
    vsx: pd.DataFrame,
    cfg: Mapping[str, Any],
) -> pd.DataFrame:
    """Return one row per searched star near a known eclipsing binary, recovered or why not (A5)."""
    arcsec = float(cfg["match_arcsec"])
    ebs = pd.read_parquet(known_dir() / "tess_ebs.parquet")
    near_ebs = nearest(stars, ebs, "ra", "dec", arcsec)
    near_vsx = vsx_matches(stars, vsx[vsx["eclipsing"]].reset_index(drop=True), arcsec)
    rows = []
    for i, star in enumerate(stars.to_dict("records")):
        source, period = [], np.nan
        hit = near_ebs[i]
        if hit is not None:
            entry = ebs.iloc[hit]
            source.append(f"tess_ebs TIC {tic_number(entry['tess_id'])}")
            period = pd.to_numeric(entry["period"], errors="coerce")
        if near_vsx[i]["vsx_name"]:
            source.append(f"VSX {near_vsx[i]['vsx_name']} ({near_vsx[i]['vsx_type']})")
            if not np.isfinite(period):
                period = near_vsx[i]["vsx_period_days"]
        if not source:
            continue
        mine = table["tic_id"].astype(int) == int(star["tic_id"])
        reason = miss_reason(table[mine], passed[mine])
        rows.append(
            {
                "tic_id": int(star["tic_id"]),
                "known_as": "; ".join(source),
                "catalogue_period_days": period,
                "period_class": period_class(period, float(cfg["min_period_days"])),
                "promoted_tces": int(mine.sum()),
                "recovered": reason == "",
                "missed_because": reason,
            }
        )
    return pd.DataFrame(
        rows,
        columns=[
            "tic_id",
            "known_as",
            "catalogue_period_days",
            "period_class",
            "promoted_tces",
            "recovered",
            "missed_because",
        ],
    )


def share(k: int, n: int) -> dict[str, Any]:
    """Return a count, its total, the share and its 95 % interval (Clopper-Pearson)."""
    if n == 0:
        return {"k": 0, "n": 0, "share": None, "interval_95": None}
    low, high = clopper_pearson(k, n)
    return {"k": k, "n": n, "share": k / n, "interval_95": [low, high]}


def cell(value: Any, spec: str) -> str:  # noqa: ANN401 - a table cell
    """Return a table cell: the formatted number, or a dash when missing."""
    number = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    return format(float(number), spec) if np.isfinite(number) else "-"


def table_lines(shown: list[dict[str, Any]]) -> list[str]:
    """Return the Markdown table of the list, the reading left empty."""
    lines = [
        "| # | TIC | tür | SNR | olay (BTJD) | derinlik (ppt) | süre (saat) | Tmag | R (R☉) | Teff (K) | eşlik eden ≥ (R_Jüp) | ikinci ürün (sigma) | yıldızdaki ayrı olay | yıldızın periyodik TCE'leri (gün) | bilinen | VSX | ekliptik enlem (°) | şekil | okuma |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in shown:
        when = cell(s["t0_btjd"], ".2f") + (
            "; " + cell(s["t0_2_btjd"], ".2f") if pd.notna(s["t0_2_btjd"]) else ""
        )
        vsx = f"{s['vsx_name']} ({s['vsx_type']})" if s["vsx_name"] else "-"
        lines.append(
            f"| {s['rank']} | {int(s['tic_id'])} | {s['kind']} | {cell(s.get('snr'), '.1f')} | {when} | {1e3 * float(s['depth']):.1f} | "
            f"{24 * float(s['duration_days']):.1f} | {cell(s.get('tmag'), '.2f')} | {cell(s.get('radius_rsun'), '.2f')} | {cell(s.get('teff_k'), '.0f')} | "
            f"{cell(s['companion_radius_rjup'], '.1f')} | {cell(s['cross_product_sigma'], '.1f')} | {int(s['distinct_events_on_star'])} | "
            f"{s['periodic_periods_on_star'] or '-'} | {s['known_matches'] or 'bilinmiyor'} | {vsx} | {cell(s['ecl_lat_deg'], '+.1f')}{' (kuşakta)' if s['in_ecliptic_band'] else ''} | {s['figure'] or '-'} |  |"
        )
    return lines


def eb_candidates(name: str, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:  # noqa: PLR0915 - one report, written in order
    """Write the candidate list and the validation of one finished campaign; return its counts."""
    cfg = eb_config() if cfg is None else cfg
    triage = second_look_script.triage_config()
    root = second_look_script.campaign_root(name)
    label = (root / "LABEL.txt").read_text(encoding="utf-8").strip()
    out = preview_dir(name) / "eb_candidates"
    if (out / "eb_candidates.json").exists():
        msg = f"{out} holds a finished report; nothing written"
        raise SystemExit(msg)
    source = second_look_script.find_table(name)
    table = pd.read_csv(source)
    missing = sorted(set(REQUIRED) - set(table.columns))
    if missing:
        msg = f"{name}: the triage table {source} lacks {missing}"
        raise SystemExit(msg)
    out.mkdir(parents=True, exist_ok=True)
    vsx, vsx_record = vsx_cone(name, out, cfg)
    passed = conditions(table, triage, cfg)
    listed = passed.all(axis=1)
    counts_of_star = star_counts(table, float(cfg["min_period_days"]))
    rows = table[listed].copy()
    rows = rows.drop(columns=[c for c in counts_of_star.columns if c in rows]).join(
        counts_of_star, on="tic_id"
    )
    positions = pd.read_parquet(root / "selection.parquet")[["tic_id", "ra_deg", "dec_deg"]]
    positions["tic_id"] = positions["tic_id"].astype(int)
    rows["tic_id"] = rows["tic_id"].astype(int)
    rows = rows.merge(positions, on="tic_id", how="left")
    matches, tables_used = known_matches(rows, float(cfg["match_arcsec"]))
    near = vsx_matches(rows, vsx, float(cfg["match_arcsec"]))
    rows = pd.concat([rows.reset_index(drop=True), known_columns(matches, near)], axis=1)
    band = float(load_config("exploratory")["field_rule"]["min_abs_ecl_lat_deg"])
    rows = pd.concat([rows, ecliptic_columns(rows["ra_deg"], rows["dec_deg"], band)], axis=1)
    rows["duo_separation_days"] = pd.to_numeric(rows["t0_2_btjd"], errors="coerce") - pd.to_numeric(
        rows["t0_btjd"], errors="coerce"
    )
    rows = rows.sort_values(
        ["known", "companion_radius_rjup"], ascending=[True, False], kind="stable"
    ).reset_index(drop=True)
    cap = int(cfg["max_figures"])
    (out / "figures").mkdir(exist_ok=True)
    names = []
    for rank, raw in enumerate(rows.to_dict("records"), start=1):
        tce = {str(k): v for k, v in raw.items()}
        figure = ""
        if rank <= cap:
            figure = f"{rank:02d}_tic{int(tce['tic_id'])}_{tce['kind']}.png"
            triage_script.figure(
                root,
                tce,
                f"{label}; candidate eclipsing binary, not checked",
                out / "figures" / figure,
            )
        names.append(figure)
    rows.insert(0, "rank", range(1, len(rows) + 1))
    rows["figure"] = names
    rows["label"] = label
    rows.to_csv(out / "eb_candidates.csv", index=False)

    stars = searched(root)
    known = validation(stars, table, passed, vsx, cfg)
    known.to_csv(out / "known_binaries.csv", index=False)
    by_class = {
        group: share(
            int(known.loc[known["period_class"] == group, "recovered"].sum()),
            int((known["period_class"] == group).sum()),
        )
        for group in (SHORT, LONG, NO_PERIOD)
    }
    reasons = {
        group: known[(known["period_class"] == group) & ~known["recovered"]]["missed_because"]
        .value_counts()
        .to_dict()
        for group in (SHORT, LONG, NO_PERIOD)
    }
    without = max(0, len(rows) - cap)
    counts: dict[str, Any] = {
        "label": label,
        "campaign": name,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "note": "a side report: nothing in the planet search, its triage or a threshold changes; every listed event is a candidate until someone checks it",
        "triage_table_read": str(source),
        "eb_candidates_config": dict(cfg),
        "known_tables": tables_used,
        "vsx": {**vsx_record, "rows": len(vsx), "eclipsing_rows": int(vsx["eclipsing"].sum())},
        "searched_stars": len(stars),
        "promoted": len(table),
        "stellar_depth_without_tic_radius": int(
            pd.to_numeric(table["companion_radius_rjup"], errors="coerce").isna().sum()
        ),
        "conditions_in_order": funnel(passed),
        "listed": len(rows),
        "listed_stars": int(rows["tic_id"].nunique()),
        "listed_by_kind": rows["kind"].value_counts().to_dict(),
        "listed_known": int(rows["known"].sum()),
        "listed_known_eclipsing": int((rows["known_kind"] == "known eclipsing binary").sum()),
        "listed_not_known": int((~rows["known"]).sum()),
        "listed_in_ecliptic_band": int(rows["in_ecliptic_band"].sum()),
        "known_binaries_among_searched": len(known),
        "recovered_by_period_class": by_class,
        "missed_reasons_by_period_class": reasons,
        "max_figures": cap,
        "figures": len(rows) - without,
        "cap_hit": without > 0,
        "listed_without_a_figure": without,
    }
    shown = [{str(k): v for k, v in r.items()} for r in rows.to_dict("records")]
    cap_line = (
        f"**Şekil sınırı aşıldı:** listede {len(rows)} olay var, yalnızca ilk {cap} tanesinin şekli çizildi; {without} olayın şekli yok (tabloda hepsi duruyor)."
        if without
        else f"Şekil sınırı ({cap}) aşılmadı: listedeki her olayın şekli var."
    )
    recovered_lines = [
        f"| {group} | {c['n']} | {c['k']} | {'-' if c['share'] is None else f'{100 * c["share"]:.0f} %'} | {reasons[group] or '-'} |"
        for group, c in by_class.items()
    ]
    lines = [
        f"# {name}: aday uzun dönemli örten çiftler ({counts['written_utc']})",
        "",
        f"**Etiket: {label}.** Triyajın yıldız derinliği kuralıyla (eşlik eden > 2 Jüpiter yarıçapı) elediği, ikinci ürünün en az {cfg['min_second_product_sigma']} sigma ile gördüğü, artefakt kurallarına, kenar ve aynı-an kurallarına takılmayan tekil ve ikili TCE'ler. Gezegen aramasını, triyajı ve hiçbir eşiği değiştirmez; arama yapmaz. **Hiçbiri doğrulanmış değildir: her olay, biri denetleyene kadar {LABEL_NOTE}.** Seçim önceden yazıldı: `docs/reports/p3-eb-candidates.md`, Bölüm A.",
        "",
        f"- Okunan triyaj tablosu: `{source}` ({len(table)} yükseltilmiş TCE, {len(stars)} aranmış yıldız).",
        f"- **Listede {len(rows)} olay, {counts['listed_stars']} yıldızda**; türlere göre {counts['listed_by_kind']}. Bilinmeyen: {counts['listed_not_known']}; bilinen örten çift: {counts['listed_known_eclipsing']}; başka bilinen nesne ya da değişen: {counts['listed_known'] - counts['listed_known_eclipsing']}. Ekliptik kuşağında (|enlem| < {band:.0f}°, hareketli cisimler tek olay üretir): {counts['listed_in_ecliptic_band']}.",
        f"- VSX: {vsx_record['table']}, {vsx_record['retrieved_utc']} tarihinde {vsx_record['source_url']} üzerinden alındı ({len(vsx)} satır, {counts['vsx']['eclipsing_rows']} örten tür). Bilinen tablolar: {'; '.join(tables_used)}.",
        f"- {cap_line}",
        "",
        "| Koşul (sırayla) | tek başına sağlayan | bu adımdan sonra kalan |",
        "|---|---|---|",
        *[
            f"| {s['condition']} | {s['pass']} | {s['left']} |"
            for s in counts["conditions_in_order"]
        ],
        "",
        "## Doğrulama: aranmış yıldızlar arasındaki bilinen örten çiftler",
        "",
        "| Katalog periyodu | bilinen çift | listede | pay | kaçırılma nedeni |",
        "|---|---|---|---|---|",
        *recovered_lines,
        "",
        "## Liste (sıra: önce bilinmeyenler; sonra eşlik eden yarıçapı büyükten küçüğe)",
        "",
        *table_lines(shown),
        "",
        "Şekiller `figures/` içinde, hayatta kalanların şekilleriyle aynı düzende. *Eşlik eden* yarıçapı TIC yarıçapıyla, kenar kararması ve seyrelme olmadan hesaplanmış alt sınırdır. İki ürün aynı piksellerden yapılır: açıklıktaki komşu bir örten çift ikisini de söndürür.",
    ]
    write_text(out / "eb_candidates.md", "\n".join(lines) + "\n")
    write_text(out / "eb_candidates.json", json.dumps(counts, indent=2, default=str))
    print(
        f"{name}: eclipsing-binary candidates written to {out}: {len(rows)} listed of {len(table)} promoted "
        f"({counts['listed_not_known']} not known), {len(known)} known binaries among the searched stars, "
        f"{counts['figures']} figures"
        + (f", CAP HIT: {without} listed events have no figure" if without else "")
    )
    return counts


def main() -> None:
    """Write the report of the campaign named on the command line."""
    if len(sys.argv) != 2:  # noqa: PLR2004 - the campaign
        raise SystemExit(__doc__)
    eb_candidates(sys.argv[1])


if __name__ == "__main__":
    main()
