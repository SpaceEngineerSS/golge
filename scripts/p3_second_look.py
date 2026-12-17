# ruff: noqa: E501, RUF001 - table rows and the Turkish text are kept on one line each
"""A second look at what the triage removed (configs/exploratory.toml [second_look]).

Usage: python scripts/p3_second_look.py <campaign>
       python scripts/p3_second_look.py measure

Pre-registration and results: docs/reports/p3-second-look.md. A report
beside the triage: it changes no survivor, no triage rule and nothing in
the search, and it searches nothing. No detection is called a planet; an
event of the list is a promoted TCE that has not been read.

``<campaign>``: reads the campaign's newest triage table that holds the
columns of the current triage (``<data>/previews/<campaign>[@<tag>]/triage/
triage_tces.csv``) and the fetched light curves of the listed stars, and
writes into ``<data>/previews/<campaign>[@<tag>]/second_look/`` (the tag is
``GOLGE_PREVIEW_TAG``, which scripts/p3_second_look.sh sets to the code's
commit):

- ``second_look.csv``: the list in its written order, with the triage
  columns, the group, the edge margin and the neighbour columns;
- ``figures/``: one figure per TCE in the layout of the survivor figures,
  for the first ``max_figures`` of the list;
- ``second_look.json`` and ``second_look.md``: the counts, the source table
  and a summary in Turkish; the reading of each figure is written by hand.

A finished second look (its ``second_look.json`` is written last) is never
written over; one that was stopped half-way is written again.

``measure``: the selection on the injected events of the triage recovery
measurement (``<data>/triage_recovery/events.parquet``, synthetic) and on
the observed triage tables of ``[triage.recovery] campaigns``; writes
``<data>/triage_recovery/second_look.json``.
"""

import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p3_campaign_triage as triage_script
from golge.campaign.explore import (
    active_reasons,
    preview_dir,
)
from golge.campaign.second_look import (
    GROUPS,
    REQUIRED,
    Place,
    conditions,
    funnel,
    neighbours,
    ordered,
    second_look_config,
    select,
    survives,
)
from golge.config import load_config
from golge.data.atomic import write_text
from golge.paths import data_dir
from golge.validation.injection import clopper_pearson

TABLE = Path("triage") / "triage_tces.csv"
SYNTHETIC = "exploratory, validation incomplete; synthetic (injected transits)"


def find_table(name: str) -> Path:
    """Return the campaign's newest triage table that holds the columns of the current triage.

    The tables of the re-triages (``<campaign>@<tag>``), the newest first,
    then the first report's.
    """
    previews = data_dir() / "previews"
    tagged = sorted(
        previews.glob(f"{name}@*/{TABLE.as_posix()}"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for path in (*tagged, previews / name / TABLE):
        if path.is_file() and not set(REQUIRED) - set(pd.read_csv(path, nrows=0).columns):
            return path
    number = name.rsplit("-", 1)[-1]
    msg = (
        f"{name}: no triage table with the columns of the current triage under {previews}; "
        f"write one first: bash scripts/p3_campaign_retriage.sh {number}"
    )
    raise SystemExit(msg)


def triage_config() -> dict[str, Any]:
    """Return ``configs/exploratory.toml [triage]``: the levels shared by every campaign."""
    return {str(k): dict(v) for k, v in load_config("exploratory")["triage"].items()}


def campaign_root(name: str) -> Path:
    """Return the campaign's directory; it must exist (nothing is created)."""
    root = data_dir() / "campaigns" / name
    if not (root / "LABEL.txt").is_file():
        msg = f"{name}: no campaign under {root}"
        raise SystemExit(msg)
    return root


def searched_stars(root: Path) -> int:
    """Return the number of stars of the campaign with a search summary."""
    return len(list((root / "search" / "observed").glob("tic*_summary.json")))


def places_of(root: Path, rows: pd.DataFrame) -> list[Place]:
    """Return (TCE label, star, (sector, camera, CCD), time) of every event of the listed TCEs."""
    out: list[Place] = []
    for tic, group in rows.groupby("tic_id", sort=False):
        star = int(str(tic))
        points, _ = triage_script.load_star(root, star)
        for label, tce in group.iterrows():
            reach = 1.0 + float(tce["duration_days"])
            for key, _, when in triage_script.event_places(
                points, triage_script.epochs_of(tce), reach
            ):
                out.append((label, star, key, when))
    return out


def listed(
    root: Path, table: pd.DataFrame, triage: Mapping[str, Any], cfg: Mapping[str, Any]
) -> pd.DataFrame:
    """Return the second-look list of a triage table in its written order, with the neighbour columns."""
    done = select(table, triage, cfg)
    rows = done[done["second_look"]].copy()
    places = places_of(root, rows)
    near = neighbours(places, float(cfg["neighbour_days"]))
    where: dict[Any, list[str]] = {}
    for label, _, (sector, camera, ccd), _ in places:
        where.setdefault(label, []).append(f"s{sector}-{camera}-{ccd}")
    rows["event_ccd_sectors"] = [" ".join(where.get(label, [])) for label in rows.index]
    rows["second_look_neighbours"] = [len(near.get(label, [])) for label in rows.index]
    rows["second_look_neighbour_tics"] = [
        " ".join(str(t) for t in near.get(label, [])) for label in rows.index
    ]
    return ordered(rows)


def cell(value: Any, spec: str) -> str:  # noqa: ANN401 - a table cell
    """Return a table cell: the formatted number, or a dash when missing."""
    return format(float(str(value)), spec) if pd.notna(value) else "-"


def table_lines(shown: list[dict[str, Any]]) -> list[str]:
    """Return the Markdown table of the list, the reading left empty."""
    lines = [
        "| # | TIC | tür | SNR | olay (BTJD) | derinlik (ppt) | süre (saat) | Tmag | R (R☉) | eşlik eden ≥ (R_Jüp) | grup | kenar payı (gün) | ikinci ürün (sigma) | aynı anda başka yıldız (beklenen) | arka plan sapması (sigma) | yörünge başından gün | olayın sektöründe baz | CCD-sektör | komşu yıldız | şekil | okuma |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in shown:
        when = cell(s["t0_btjd"], ".2f") + (
            "; " + cell(s["t0_2_btjd"], ".2f") if pd.notna(s["t0_2_btjd"]) else ""
        )
        orbit = cell(s["orbit_days_from_start"], ".2f") + (
            "; " + cell(s.get("orbit_days_from_start_2"), ".2f")
            if pd.notna(s.get("orbit_days_from_start_2"))
            else ""
        )
        lines.append(
            f"| {s['rank']} | {int(s['tic_id'])} | {s['kind']} | {cell(s['snr'], '.1f')} | {when} | {1e3 * float(s['depth']):.2f} | "
            f"{24 * float(s['duration_days']):.1f} | {cell(s.get('tmag'), '.2f')} | {cell(s.get('radius_rsun'), '.2f')} | {cell(s['companion_radius_rjup'], '.2f')} | "
            f"{s['second_look_group']} | {cell(s['edge_margin_days'], '.2f')} | {cell(s['cross_product_sigma'], '.1f')} | "
            f"{cell(s['same_time_stars'], '.0f')} ({cell(s['same_time_expected'], '.1f')}) | {cell(s['background_excursion_sigma'], '.1f')} | "
            f"{orbit} | {s['event_basis_state']} | {s['event_ccd_sectors']} | {s['second_look_neighbour_tics'] or '-'} | {s['figure'] or '-'} |  |"
        )
    return lines


def second_look(name: str, cfg: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Write the second-look list of one finished campaign; return its counts."""
    cfg = second_look_config() if cfg is None else cfg
    triage = triage_config()
    root = campaign_root(name)
    label = (root / "LABEL.txt").read_text(encoding="utf-8").strip()
    out = preview_dir(name) / "second_look"
    if (out / "second_look.json").exists():
        msg = f"{out} holds a finished second look; nothing written"
        raise SystemExit(msg)
    source = find_table(name)
    table = pd.read_csv(source)
    rows = listed(root, table, triage, cfg)
    cap = int(cfg["max_figures"])
    (out / "figures").mkdir(parents=True, exist_ok=True)
    names = []
    for rank, raw in enumerate(rows.to_dict("records"), start=1):
        tce = {str(k): v for k, v in raw.items()}
        figure = ""
        if rank <= cap:
            figure = f"{rank:02d}_tic{int(tce['tic_id'])}_{tce['kind']}.png"
            triage_script.figure(
                root, tce, f"{label}; second look, not read", out / "figures" / figure
            )
        names.append(figure)
    rows.insert(0, "rank", range(1, len(rows) + 1))
    rows["figure"] = names
    rows["label"] = label
    rows.to_csv(out / "second_look.csv", index=False)
    stars = searched_stars(root)
    without = max(0, len(rows) - cap)
    counts: dict[str, Any] = {
        "label": label,
        "campaign": name,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "note": "a report beside the triage: no survivor, rule or threshold changes; the events have not been read",
        "triage_table_read": str(source),
        "second_look_config": dict(cfg),
        "rules_in_force": [text for _, text in active_reasons(triage)],
        "searched_stars": stars,
        "promoted": len(table),
        "conditions_in_order": funnel(conditions(table, triage, cfg)),
        "listed": len(rows),
        "listed_per_2000_stars": 2000.0 * len(rows) / stars if stars else float("nan"),
        "listed_stars": int(rows["tic_id"].nunique()),
        "listed_by_group": {g: int((rows["second_look_group"] == g).sum()) for g in GROUPS},
        "listed_by_kind": rows["kind"].value_counts().to_dict(),
        "listed_with_a_neighbour": int((rows["second_look_neighbours"] > 0).sum()),
        "listed_without_a_tic_radius": int(rows["companion_radius_rjup"].isna().sum()),
        "max_figures": cap,
        "figures": len(rows) - without,
        "cap_hit": without > 0,
        "listed_without_a_figure": without,
    }
    write_text(out / "second_look.json", json.dumps(counts, indent=2, default=str))
    shown = [{str(k): v for k, v in r.items()} for r in rows.to_dict("records")]
    cap_line = (
        f"**Şekil sınırı aşıldı:** listede {len(rows)} TCE var, yalnızca ilk {cap} tanesinin şekli çizildi; {without} TCE'nin şekli yok (tabloda hepsi duruyor)."
        if without
        else f"Şekil sınırı ({cap}) aşılmadı: listedeki her TCE'nin şekli var."
    )
    lines = [
        f"# {name}: ikinci bakış ({counts['written_utc']})",
        "",
        f"**Etiket: {label}.** Triyajın yalnızca kenar kuralı ve/veya aynı-anda kurallarıyla elediği, yıldızın ikinci ürününün de en az {cfg['min_second_product_sigma']} sigma sönükleşme gösterdiği yükseltilmiş tekil ve ikili TCE'ler. Bu, triyajın yanında ayrı bir rapordur: hayatta kalanları, hiçbir kuralı, hiçbir eşiği ve aramayı değiştirmez. Listedeki olaylar okunmamıştır; hiçbirine gezegen denmez. Seçim ve düzeyleri önceden yazılmıştır: `docs/reports/p3-second-look.md`, `configs/exploratory.toml [second_look]`.",
        "",
        f"- Okunan triyaj tablosu: `{source}` ({len(table)} yükseltilmiş TCE, {stars} aranmış yıldız).",
        f"- **Listede {len(rows)} TCE, {counts['listed_stars']} yıldızda** (2.000 yıldız başına {counts['listed_per_2000_stars']:.1f}); gruplara göre {counts['listed_by_group']}; türlere göre {counts['listed_by_kind']}.",
        f"- Aynı CCD-sektörde {cfg['neighbour_days']} gün içinde başka bir yıldızın listedeki olayı bulunan: {counts['listed_with_a_neighbour']}. TIC yarıçapı olmayan (derinlikle yargılanmayan): {counts['listed_without_a_tic_radius']}.",
        f"- {cap_line}",
        "",
        "| Koşul (sırayla) | tek başına sağlayan | bu adımdan sonra kalan |",
        "|---|---|---|",
        *[
            f"| {s['condition']} | {s['pass']} | {s['left']} |"
            for s in counts["conditions_in_order"]
        ],
        "",
        "## Liste (sıra: önce komşusu olmayanlar; sonra kenar, aynı an, ikisi; sonra ikinci ürün sigması büyükten küçüğe)",
        "",
        *table_lines(shown),
        "",
        "Şekiller `figures/` içinde, hayatta kalanların şekilleriyle aynı düzende: üstte her sektör (aranan ürün), ortada her olayın çevresi iki ürünle, altta aranan ürünün arka planı.",
        "",
        "Sütunlar kural değildir: *kenar payı* kenara uzaklık eksi sürenin yarısıdır (0,45 günün altında kenar kuralı açıktır); *komşu yıldız* aynı CCD-sektörde yakın zamanda listede olayı bulunan başka yıldızlardır; *arka plan sapması* benimsenmemiş kuralın ölçüsüdür.",
    ]
    write_text(out / "second_look.md", "\n".join(lines) + "\n")
    print(
        f"{name}: second look written to {out}: {len(rows)} listed of {len(table)} promoted "
        f"({counts['listed_by_group']}), {counts['figures']} figures"
        + (f", CAP HIT: {without} listed TCEs have no figure" if without else "")
    )
    return counts


def share(k: int, n: int) -> dict[str, Any]:
    """Return a count, its total, the share and its 95 % interval (Clopper-Pearson)."""
    low, high = clopper_pearson(k, n) if n else (float("nan"), float("nan"))
    return {
        "k": int(k),
        "n": int(n),
        "share": k / n if n else float("nan"),
        "low": float(low),
        "high": float(high),
    }


def by(frame: pd.DataFrame, column: Any, on: str = "_listed") -> dict[str, Any]:  # noqa: ANN401 - a column or a binning
    """Return the listed share of ``frame`` per value of ``column``."""
    return {
        str(value): share(int(group[on].sum()), len(group))
        for value, group in frame.groupby(column, observed=True)
    }


def measure() -> dict[str, Any]:
    """Measure the gain on the injected events and the load on the observed campaigns."""
    triage, cfg = triage_config(), second_look_config()
    target = data_dir() / "triage_recovery"
    events = pd.read_parquet(target / "events.parquet")
    base = events[events["passes_novelty"].astype(bool)].copy()
    base["_alive"] = survives(base, triage)
    base["_planet"] = ~(base["companion_radius_rjup"] > float(triage["depth"]["max_radius_rjup"]))
    found = {
        "events": len(base),
        "survive": int(base["_alive"].sum()),
        "planet_sized": int(base["_planet"].sum()),
        "planet_sized_survive": int((base["_alive"] & base["_planet"]).sum()),
    }
    expected = {str(k): int(v) for k, v in cfg["recovery_check"].items()}
    if found != expected:
        msg = f"the recovery measurement is not reproduced: {found} against {expected}; nothing measured"
        raise SystemExit(msg)
    done = select(base, triage, cfg)
    base["_listed"] = done["second_look"]
    base["_group"] = done["second_look_group"]
    base["_margin"] = done["edge_margin_days"]
    removed = base[base["_planet"] & ~base["_alive"]].copy()
    gain = share(int(removed["_listed"].sum()), len(removed))
    together = int(base.loc[base["_planet"], "_alive"].sum()) + int(removed["_listed"].sum())
    edges = [-np.inf, 0.0, 0.15, 0.30, 0.45, 1.0, 2.0, np.inf]
    result: dict[str, Any] = {
        "label": SYNTHETIC,
        "written_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "second_look_config": dict(cfg),
        "recovery_reproduced": found,
        "planet_sized_removed_by_the_triage": len(removed),
        "gain": gain,
        "listed_among_all_measured": share(int(base["_listed"].sum()), len(base)),
        "listed_not_among_the_removed_planet_sized": int(
            (base["_listed"] & ~(base["_planet"] & ~base["_alive"])).sum()
        ),
        "planet_sized_kept_by_triage_and_second_look": share(together, found["planet_sized"]),
        "conditions_on_the_removed_planet_sized": funnel(conditions(removed, triage, cfg)),
        "second_product_state_of_the_removed": removed["cross_product_state"]
        .astype(str)
        .value_counts()
        .to_dict(),
        "gain_by_group": by(removed[removed["_group"] != ""], "_group"),
        "removed_with_no_edge_or_same_time_rule": int((removed["_group"] == "").sum()),
        "gain_by_mode": by(removed, "mode"),
        "gain_by_source": by(removed, "source"),
        "gain_by_edge_margin_days": by(removed, pd.cut(removed["_margin"], edges, right=False)),
    }
    load: dict[str, Any] = {}
    total, stars_total = 0, 0
    for name in triage["recovery"]["campaigns"]:
        root = campaign_root(str(name))
        source = find_table(str(name))
        table = pd.read_csv(source)
        picked = select(table, triage, cfg)
        count, stars = int(picked["second_look"].sum()), searched_stars(root)
        load[str(name)] = {
            "triage_table_read": str(source),
            "promoted": len(table),
            "searched_stars": stars,
            "listed": count,
            "listed_per_2000_stars": 2000.0 * count / stars,
            "listed_by_group": {
                g: int((picked.loc[picked["second_look"], "second_look_group"] == g).sum())
                for g in GROUPS
            },
        }
        total += count
        stars_total += stars
    per_2000 = 2000.0 * total / stars_total
    result["load"] = load
    result["load_per_2000_stars_together"] = per_2000
    low_gain = bool(gain["share"] < float(cfg["min_recovered_share"]))
    high_load = bool(per_2000 > float(cfg["max_events_per_2000_stars"]))
    result["verdict"] = {
        "gain_under_the_level": low_gain,
        "load_over_the_level": high_load,
        "worth_reading_as_defined": not (low_gain or high_load),
    }
    write_text(target / "second_look.json", json.dumps(result, indent=2, default=str))
    print(json.dumps(result, indent=2, default=str))
    return result


if __name__ == "__main__":
    if len(sys.argv) != 2:  # noqa: PLR2004 - the command
        raise SystemExit(__doc__)
    if sys.argv[1] == "measure":
        measure()
    else:
        second_look(sys.argv[1])
