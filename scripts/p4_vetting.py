# ruff: noqa: E501 - table rows and reasons are kept on one line each
"""Stage-2 vetting of triage survivors (docs/preregistration-2.md, A4 to A6).

Usage: python scripts/p4_vetting.py snapshot <run> <TIC> [<TIC>...]
       python scripts/p4_vetting.py star <run> <TIC>
(``scripts/p4_vetting.sh`` runs both, for a list of stars.)

T1, T2, T4 and T5 are those of stage 1, by its own code
(``scripts/p3_vetting.py``; docs/reports/p3-vetting.md, Part A). Pre-registration
2 changes the rest, as its Part B adopted it:

- **A4, T3 v2**: a fit is judged only with data on both sides of the event,
  and a PASS needs a 95 % radius interval within a factor of 3;
- **A5, T7**: binarity from Gaia DR3 and DR4, with the RUWE condition; a
  candidate needs T7 PASS, and T7 FAIL gives "not a candidate (binary)";
- **A6, T6 v2**: ``snapshot`` asks every catalogue T6 and T7 use, for every
  star of the run, before any star is vetted. A service gets the existing
  retries (``configs/runtime.toml [http]``) and one more round after an hour.
  T6 and T7 are judged against the snapshot only. While it is incomplete, T6
  and T7 of every star are NOT RUN and the verdict is withheld, whatever the
  other tests say; a later run on the same stars asks for what is missing.
  VSX has a second VizieR mirror (``VSX_SECOND_MIRROR``), asked when the first
  one fails.

Writes under ``<data>/previews/vetting2[@<tag>]/``:

- ``runs/<run>/``: ``snapshot/<catalogue>.json`` (query, retrieval time,
  sha256 and answer) and ``manifest.json``;
- ``<TIC>/``: as in stage 1 (``table.csv``, ``figures/``, ``neighbours.csv``,
  ``periods.csv``, ``catalogues.csv``, ``vetting.md``, and ``vetting.json``
  written last: such a star is not vetted again). ``tests.json`` keeps T1 to
  T5 for a later run; a withheld verdict goes to ``withheld.json`` instead.

The events come from the newest stage-2 triage table that lists the star. A
star that matches a known object is refused (A3: it is not a new candidate).
Free, public services only. Every output is exploratory, validation
incomplete; nothing is called a planet.
"""

import functools
import hashlib
import json
import logging
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict
from io import StringIO
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy import units as u
from astropy.coordinates import SkyCoord

sys.path.insert(0, str(Path(__file__).resolve().parent))

import p3_eb_candidates as eb_script
import p3_vetting as stage1
import p4_prereg2_costs as part_b
from golge.campaign import prereg2
from golge.campaign.eb_candidates import eb_config
from golge.campaign.explore import preview_dir
from golge.catalog.gaia import gaia_from_config, match_dr2_to_dr3
from golge.catalog.known import known_dir
from golge.catalog.tap import run_query
from golge.catalog.tic import tic_from_config
from golge.config import load_config, search_config_hash
from golge.data.atomic import write_text
from golge.endpoints import endpoint
from golge.net import EndpointError, RetryPolicy, get
from golge.search.stitch import choose_products
from golge.vetting import catalogues, neighbours, shape
from p4_campaign_triage import READ_BEFORE

LABEL = stage1.LABEL
TRIAGE = Path("triage2") / "triage2_tces.csv"
OUT = "vetting2"
WITHHELD = "withheld: a catalogue did not answer"
EXIT_WITHHELD = 3
PASS, FAIL, NOT_RUN = prereg2.PASS, prereg2.FAIL, prereg2.NOT_RUN
WORST_FIRST = {FAIL: 0, prereg2.INCONCLUSIVE: 1, PASS: 2}
# The catalogues every test reads; without them a star cannot be tested at all.
BASE = ("tic", "gaia_dr3_sources")
# VizieR's mirror at IDIA (South Africa), asked for VSX only when the mirror of
# configs/endpoints.toml [vizier] does not answer (the author's decision of
# 2026-12-30, docs/preregistrations.md). It stands here and not in the
# configuration, because the carry-over rule (ADR 0001) fixes that file.
VSX_SECOND_MIRROR = "https://vizier.idia.ac.za/viz-bin/asu-tsv"
_LOG = logging.getLogger("p4_vetting")


def rules() -> dict[str, Any]:
    """Return ``configs/exploratory.toml [prereg2]``."""
    return dict(load_config("exploratory")["prereg2"])


def cell(value: Any) -> Any:  # noqa: ANN401 - a catalogue cell
    """Return a catalogue cell as JSON holds it (masked and not-a-number: None)."""
    if value is np.ma.masked:
        return None
    return stage1.plain(value.decode() if isinstance(value, bytes) else value)


def records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """Return a table's rows as JSON holds them."""
    return [
        {str(k): None if pd.isna(v) else cell(v) for k, v in row.items()}
        for row in frame.to_dict("records")
    ]


def digest(answer: Any) -> str:  # noqa: ANN401 - any JSON value
    """Return the sha256 of an answer, as ``prereg2.catalogue_snapshot`` writes it."""
    return hashlib.sha256(json.dumps(answer, sort_keys=True, default=str).encode()).hexdigest()


# --- the event ---------------------------------------------------------------


def find_tce(tic: int) -> tuple[dict[str, Any], Path]:
    """Return the star's TCE from the newest stage-2 triage table that lists it.

    As stage 1 chooses it: the surviving TCE of highest SNR, or, with none
    surviving, the TCE of highest SNR, marked so. The other survivors of the
    star are named in it.
    """
    previews = preview_dir(OUT).parent
    tables = sorted(
        [
            *previews.glob(f"campaign-*[0-9]/{TRIAGE.as_posix()}"),
            *previews.glob(f"campaign-*@*/{TRIAGE.as_posix()}"),
        ],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for path in dict.fromkeys(tables):
        frame = pd.read_csv(path, low_memory=False)
        rows = frame[frame["tic_id"].astype("int64") == tic]
        if rows.empty:
            continue
        if rows["known_object"].astype(bool).any():
            msg = f"TIC {tic} matches a known object ({rows['known_matches'].iloc[0]}) in {path}: not vetted as a new candidate (A3)"
            raise SystemExit(msg)
        kept = rows[rows["survives"].astype(bool)]
        ordered = (kept if not kept.empty else rows).sort_values("snr", ascending=False)
        tce = {str(k): (None if pd.isna(v) else v) for k, v in ordered.iloc[0].to_dict().items()}
        tce["survives_triage"] = not kept.empty
        tce["other_surviving_tces"] = [str(t) for t in kept["tce_id"] if t != tce["tce_id"]]
        return tce, path
    msg = f"TIC {tic}: no stage-2 triage table under {previews} lists it (scripts/p4_campaign_triage.sh)"
    raise SystemExit(msg)


# --- the snapshot (A6) -------------------------------------------------------


def ask_tic(tic: int, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return a star's TIC row and the TIC stars within ``neighbour_arcsec``."""
    row = {str(k): cell(v) for k, v in stage1.tic_row(tic).items()}
    cone = tic_from_config().region(
        float(row["ra"]), float(row["dec"]), float(cfg["neighbour_arcsec"]) / 3600.0
    )
    stars = zip(cone["ID"], cone["ra"], cone["dec"], strict=True)
    return {"row": row, "cone": [[int(i), float(a), float(d)] for i, a, d in stars]}


def ask_gaia(row: Mapping[str, Any], cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Return the Gaia DR3 sources around a star and which of them is the star.

    As ``p3_vetting.dr3_source`` finds it, but with the TIC's Gaia DR2
    identifier read as an integer: as a float it loses its last digits.
    """
    gaia = stage1.gaia_cone(float(row["ra"]), float(row["dec"]), float(cfg["neighbour_arcsec"]))
    source, how = int(gaia.iloc[0]["source_id"]), "nearest Gaia DR3 source to the TIC position"
    dr2 = str(row.get("GAIA") or "").strip()
    if dr2.isdigit():
        found = match_dr2_to_dr3(gaia_from_config(), [int(dr2)])
        if len(found) and int(found["dr3_source_id"][0]) in set(gaia["source_id"]):
            source, how = int(found["dr3_source_id"][0]), f"Gaia DR2 {dr2} via dr2_neighbourhood"
    return {"sources": records(gaia), "target": source, "matched_by": how}


def ask_simbad(row: Mapping[str, Any], radius: float) -> dict[str, Any]:
    """Return the SIMBAD objects around a star, with the path of each object type."""
    objects, paths, url = stage1.simbad_cone(float(row["ra"]), float(row["dec"]), radius)
    kinds = {str(t).strip() for t in objects["otype"]}
    return {
        "objects": records(objects),
        "paths": {k: v for k, v in paths.items() if k in kinds},
        "source_url": url,
    }


def vsx_rows(body: bytes) -> list[dict[str, Any]]:
    """Return the rows of a VizieR answer on VSX, or raise when it is not one."""
    lines = [
        line
        for line in body.decode("utf-8", errors="replace").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    if not lines:
        # VizieR answers an empty cone with comment lines only; an error page
        # would come with a status that is not 200, or name itself here.
        if b"#" not in body or b"Error" in body:
            msg = f"VizieR's answer holds no table: {body[:200]!r}"
            raise ValueError(msg)
        return []
    if lines[0].split("\t")[0].strip() != eb_script.VSX_COLUMNS.split(",")[0]:
        msg = f"VizieR's answer is not the VSX table: {lines[0][:200]}"
        raise ValueError(msg)
    # The header, a line of units and a line of dashes come before the rows.
    frame = pd.read_csv(StringIO("\n".join([lines[0], *lines[3:]])), sep="\t", dtype=str)
    frame.columns = [c.strip() for c in frame.columns]
    return [
        {k: None if v is None else str(v).strip() for k, v in r.items()} for r in records(frame)
    ]


def ask_vsx(row: Mapping[str, Any], radius: float) -> dict[str, Any]:
    """Return the VSX stars around a star: ``p3_vetting.vsx_cone`` with A6's retries.

    The mirror of ``configs/endpoints.toml`` is asked first; only when its
    attempts fail is ``VSX_SECOND_MIRROR`` asked the same question. The answer
    names the server and the version line of the table it served.
    """
    params = {
        "-source": str(eb_config()["vsx_table"]),
        "-c": f"{float(row['ra']):.6f} {float(row['dec']):+.6f}",
        "-c.rs": f"{radius:.1f}",
        "-out": eb_script.VSX_COLUMNS,
        "-out.max": "unlimited",
    }
    retry = RetryPolicy.from_config(load_config("runtime")["http"])
    first = endpoint("vizier", "asu_tsv")
    for url in (first, VSX_SECOND_MIRROR):
        try:
            body = get(url, params=params, timeout_s=300.0, retry=retry)
            rows = vsx_rows(body)
        except (EndpointError, ValueError) as error:
            if url != first:
                raise
            _LOG.warning("VSX: %s failed (%s); asking %s", first, error, VSX_SECOND_MIRROR)
            continue
        title = [t for t in body.decode("utf-8", errors="replace").splitlines() if "Title" in t[:8]]
        return {"rows": rows, "source_url": url, "table": title[0].lstrip("# ") if title else ""}
    raise AssertionError  # the loop returns or raises


def ask_known(rows: Mapping[int, Mapping[str, Any]], radius: float) -> dict[str, Any]:
    """Return the matches of every star in the local known-object tables (TESS EBs, TOIs, planets)."""
    stars = pd.DataFrame(
        {
            "tic_id": list(rows),
            "ra_deg": [float(r["ra"]) for r in rows.values()],
            "dec_deg": [float(r["dec"]) for r in rows.values()],
        }
    )
    matched, used = eb_script.known_matches(stars, radius)
    files = [known_dir() / f"{name}.parquet" for name, _, _ in eb_script.KNOWN]
    return {
        "matches": {str(t): m for t, m in zip(rows, matched, strict=True)},
        "tables": used,
        "sha256": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files},
    }


def ask_all(items: Mapping[str, Callable[[], Any]], kept: dict[str, Any]) -> dict[str, Any]:
    """Return every item's answer, asking only for those not in ``kept``, which it fills.

    An item that fails does not keep the others from being asked; the first
    error is raised at the end, so that the next round asks for what is left.
    """
    errors = []
    for name, ask in items.items():
        if name not in kept:
            try:
                kept[name] = ask()
            except Exception as error:  # noqa: BLE001 - raised below, when every item was asked
                errors.append((name, error))
    if errors:
        _LOG.warning("no answer for %s", ", ".join(name for name, _ in errors))
        raise errors[0][1]
    return kept


def match_dr4(sources: Sequence[int]) -> dict[str, int]:
    """Return the DR4 source of each DR3 source: the nearest probable match (``dr3_neighbourhood``)."""
    found = run_query(
        gaia_from_config().tap_url,
        "SELECT source_id, dr3_source_id, angular_distance FROM gaiadr4.dr3_neighbourhood "  # noqa: S608 - numbers only
        f"WHERE dr3_source_id IN ({', '.join(str(int(s)) for s in sources)})",
    ).to_pandas()
    nearest = found.sort_values("angular_distance").drop_duplicates("dr3_source_id")
    pairs = zip(nearest["dr3_source_id"], nearest["source_id"], strict=True)
    return {str(int(a)): int(b) for a, b in pairs}


def ask_binarity(release: str, sources: Sequence[int], kept: dict[str, Any]) -> dict[str, Any]:
    """Return the A5 tables of one Gaia release for DR3 sources, as Part B read them.

    ``kept`` holds the answers of an earlier round.
    """
    if "match" not in kept:
        dr4 = release == "dr4"
        kept["match"] = match_dr4(sources) if dr4 else {str(s): int(s) for s in sources}
    ids = sorted(set(kept["match"].values()))
    url = gaia_from_config().tap_url

    def rows(table: str, columns: str) -> Any:  # noqa: ANN401 - rows as JSON holds them
        return stage1.plain(part_b.gaia_rows(url, table, columns, ids)) if ids else []

    items = {
        name: functools.partial(rows, table, columns)
        for name, (table, columns) in part_b.A5_TABLES.items()
        if name.startswith(release)
    }
    return {"match": kept["match"], "tables": ask_all(items, kept.setdefault("tables", {}))}


def take_snapshot(
    tics: Sequence[int],
    cfg: Mapping[str, Any],
    sleep: Callable[[float], None] = time.sleep,
    earlier: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Return A6's snapshot: one entry per catalogue, asked once for every star of the run.

    The three attempts, 15 s apart, are made inside each request
    (``configs/runtime.toml [http]``); ``prereg2.catalogue_snapshot`` adds the
    round after ``retry_after_hours``, which asks only for what is still
    without an answer. A catalogue whose question needs another one's answer
    is not asked when that one is incomplete. ``earlier`` holds the complete
    catalogues of an incomplete snapshot of the same stars: they are kept, with
    their own retrieval times.
    """
    radius = float(cfg["catalogue_arcsec"])
    taken: dict[str, dict[str, Any]] = {k: dict(v) for k, v in (earlier or {}).items()}

    def answer(name: str) -> Any:  # noqa: ANN401 - a catalogue's answer
        return taken[name]["answer"]

    def row(tic: int) -> Any:  # noqa: ANN401 - a TIC row
        return answer("tic")[str(tic)]["row"]

    def each(ask: Callable[[int], Any]) -> Callable[[], Any]:
        items = {str(t): functools.partial(ask, t) for t in tics}
        kept: dict[str, Any] = {}
        return lambda: ask_all(items, kept)

    def variability() -> dict[str, list[dict[str, Any]]]:
        near = {
            tic: {s["source_id"] for s in star["sources"] if s["separation_arcsec"] <= radius}
            for tic, star in answer("gaia_dr3_sources").items()
        }
        rows = records(stage1.gaia_variability(sorted(set().union(*near.values()))))
        return {tic: [r for r in rows if r["source_id"] in own] for tic, own in near.items()}

    def targets() -> list[int]:
        return sorted({int(a["target"]) for a in answer("gaia_dr3_sources").values()})

    cone, wide = f"within {radius:g} arcsec", f"within {float(cfg['neighbour_arcsec']):g} arcsec"
    gaia_url = gaia_from_config().tap_url
    of_dr3: dict[str, Any] = {}
    of_dr4: dict[str, Any] = {}
    tables = {
        r: ", ".join(t for n, (t, _) in part_b.A5_TABLES.items() if n.startswith(r))
        for r in ("dr3", "dr4")
    }
    # name: what is asked, of whom, the catalogues it needs first, and the question itself.
    asked: dict[str, tuple[str, str, tuple[str, ...], Callable[[], Any]]] = {
        "tic": (
            f"TIC v8.2 row of each star and the TIC stars {wide}",
            "MAST catalogs service",
            (),
            each(lambda t: ask_tic(t, cfg)),
        ),
        "gaia_dr3_sources": (
            f"gaiadr3.gaia_source {wide}; gaiadr3.dr2_neighbourhood of the TIC's Gaia DR2 source",
            gaia_url,
            ("tic",),
            each(lambda t: ask_gaia(row(t), cfg)),
        ),
        "gaia_dr3_vari_summary": (
            f"gaiadr3.vari_summary of every Gaia DR3 source {cone}",
            gaia_url,
            BASE,
            variability,
        ),
        "gaia_dr3_binarity": (
            f"{tables['dr3']} of each star's DR3 source",
            gaia_url,
            BASE,
            lambda: ask_binarity("dr3", targets(), of_dr3),
        ),
        "gaia_dr4_binarity": (
            f"gaiadr4.dr3_neighbourhood of each star's DR3 source, then {tables['dr4']}",
            gaia_url,
            BASE,
            lambda: ask_binarity("dr4", targets(), of_dr4),
        ),
        "vsx": (
            f"{eb_config()['vsx_table']} {cone}",
            f"{endpoint('vizier', 'asu_tsv')}, then {VSX_SECOND_MIRROR}; each answer names its own",
            ("tic",),
            each(lambda t: ask_vsx(row(t), radius)),
        ),
        "simbad": (
            f"SIMBAD basic {cone}, with the path of each object type (otypedef)",
            "the mirrors of configs/endpoints.toml [simbad]; each answer names its own",
            ("tic",),
            each(lambda t: ask_simbad(row(t), radius)),
        ),
        "known_tables": (
            f"TESS eclipsing binaries and the other local known-object tables: by TIC, or {cone}",
            str(known_dir()),
            ("tic",),
            lambda: ask_known({t: row(t) for t in tics}, radius),
        ),
    }
    for name, (query, source, needs, question) in asked.items():
        if name in taken:
            print(f"snapshot {name}: kept, retrieved {taken[name]['retrieved_utc']}", flush=True)
            continue
        missing = [n for n in needs if not taken[n]["complete"]]
        if missing:
            entry: dict[str, Any] = {
                "complete": False,
                "retrieved_utc": stage1.now(),
                "error": f"not asked: {', '.join(missing)} incomplete",
            }
        else:
            entry = prereg2.catalogue_snapshot(
                {name: question},
                attempts=1,
                pause_s=0.0,
                retry_after_s=3600.0 * float(rules()["catalogues"]["retry_after_hours"]),
                sleep=sleep,
                now=stage1.now,
            )["catalogues"][name]
        taken[name] = {"catalogue": name, "query": query, "source": source, **entry}
        state = "complete" if entry["complete"] else f"INCOMPLETE: {entry['error']}"
        print(f"snapshot {name}: {state}", flush=True)
    return taken


def run_dir(run: str) -> Path:
    """Return the directory of a vetting run."""
    return preview_dir(OUT) / "runs" / run


def earlier_answers(tics: Sequence[int]) -> dict[str, dict[str, Any]]:
    """Return the complete catalogues of the last run on the same stars, when its snapshot is incomplete."""
    done = sorted((preview_dir(OUT) / "runs").glob("*/manifest.json"))
    if not done:
        return {}
    last = json.loads(done[-1].read_text(encoding="utf-8"))
    if last["stars"] != [int(t) for t in tics] or last["snapshot_complete"]:
        return {}
    return {n: e for n, e in read_snapshot(str(last["run"])).items() if e["complete"]}


def write_snapshot(run: str, tics: Sequence[int], taken: Mapping[str, Mapping[str, Any]]) -> bool:
    """Write a snapshot, one file per catalogue, and the run's manifest; return whether it is complete."""
    out = run_dir(run)
    (out / "snapshot").mkdir(parents=True)
    for name, entry in taken.items():
        write_text(out / "snapshot" / f"{name}.json", json.dumps(entry, indent=1, default=str))
    complete = all(e["complete"] for e in taken.values())
    manifest = {
        "label": LABEL,
        "note": READ_BEFORE,
        "run": run,
        "written_utc": stage1.now(),
        "code": preview_dir(OUT).name,
        "config_hash": search_config_hash(),
        "stars": [int(t) for t in tics],
        "snapshot_complete": complete,
        "snapshot": {
            name: {
                "file": f"snapshot/{name}.json",
                **{k: v for k, v in entry.items() if k not in {"catalogue", "answer"}},
            }
            for name, entry in taken.items()
        },
    }
    write_text(out / "manifest.json", json.dumps(manifest, indent=1, default=str))
    return complete


def read_snapshot(run: str) -> dict[str, dict[str, Any]]:
    """Return a run's snapshot as written; stop when a file is not the one the manifest names."""
    out = run_dir(run)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    taken = {}
    for name, listed in manifest["snapshot"].items():
        entry = json.loads((out / listed["file"]).read_text(encoding="utf-8"))
        if entry["complete"] != listed["complete"] or (
            entry["complete"] and digest(entry["answer"]) != listed["sha256"]
        ):
            msg = f"{out / listed['file']} is not the answer recorded in manifest.json"
            raise SystemExit(msg)
        taken[name] = entry
    return taken


# --- T6 and T7, against the snapshot -----------------------------------------


def snapshot_entries(
    tic: int, taken: Mapping[str, Mapping[str, Any]], cfg: Mapping[str, Any]
) -> list[catalogues.Entry]:
    """Return the T6 entries of a star: what ``p3_vetting.catalogue_entries`` makes of the same answers."""
    key = str(tic)
    star = taken["tic"]["answer"][key]
    gaia = taken["gaia_dr3_sources"]["answer"][key]
    here = SkyCoord(float(star["row"]["ra"]) * u.deg, float(star["row"]["dec"]) * u.deg)
    tic_stars = [(int(i), float(a), float(d)) for i, a, d in star["cone"]]
    entries = [
        catalogues.Entry(
            item.split(" ", 1)[0],
            item,
            catalogues.ECLIPSING if item.startswith("tess_ebs ") else catalogues.LISTED,
            "(TIC)" in item,
            float("nan"),
        )
        for item in taken["known_tables"]["answer"]["matches"][key]
    ]

    def placed(catalogue: str, name: str, kind: str, at: tuple[Any, Any], detail: str) -> None:
        ra, dec = stage1.number(at[0]), stage1.number(at[1])
        if np.isfinite(ra) and np.isfinite(dec):
            entries.append(
                catalogues.Entry(
                    catalogue,
                    name,
                    kind,
                    catalogues.nearest_is_target((ra, dec), tic_stars, tic),
                    float(here.separation(SkyCoord(ra * u.deg, dec * u.deg)).arcsec),
                    detail,
                )
            )

    eclipsing = eb_config()["vsx_eclipsing_types"]
    for r in taken["vsx"]["answer"][key]["rows"]:
        kind = catalogues.vsx_kind(str(r["Type"]), eclipsing)
        detail = f"type {r['Type']}, period {r['Period']}"
        placed("VSX", str(r["Name"]), kind, (r["RAJ2000"], r["DEJ2000"]), detail)
    separation = {int(s["source_id"]): float(s["separation_arcsec"]) for s in gaia["sources"]}
    for r in taken["gaia_dr3_vari_summary"]["answer"][key]:
        source = int(r["source_id"])
        flags = [k for k, v in r.items() if k.startswith("in_vari_") and str(v).lower() == "true"]
        entries.append(
            catalogues.Entry(
                "Gaia DR3 vari_summary",
                f"Gaia DR3 {source}",
                catalogues.gaia_kind(r["in_vari_eclipsing_binary"]),
                source == int(gaia["target"]),
                separation.get(source, float("nan")),
                ", ".join(flags),
            )
        )
    simbad = taken["simbad"]["answer"][key]
    variable = [str(v) for v in cfg["simbad_variable_types"]]
    for r in simbad["objects"]:
        kind = catalogues.simbad_kind(str(r["otype"]), simbad["paths"], variable)
        placed("SIMBAD", str(r["main_id"]), kind, (r["ra"], r["dec"]), f"otype {r['otype']}")
    return entries


def binarity(
    tic: int, epochs: Sequence[float], taken: Mapping[str, Mapping[str, Any]]
) -> tuple[str, str, dict[str, Any]]:
    """Run T7 (A5) on a star: the verdict of Part B's reading of the Gaia tables.

    The worst verdict over the TCE's events and over the radial-velocity
    statistics of DR4 and DR3; the larger RUWE of the two releases.
    """
    rule = rules()["binarity"]
    s3 = int(taken["gaia_dr3_sources"]["answer"][str(tic)]["target"])
    s4 = taken["gaia_dr4_binarity"]["answer"]["match"].get(str(s3))
    tables = {
        **taken["gaia_dr3_binarity"]["answer"]["tables"],
        **taken["gaia_dr4_binarity"]["answer"]["tables"],
    }
    m1 = stage1.number(taken["tic"]["answer"][str(tic)]["row"].get("mass"))

    def first(name: str, source: int | None) -> dict[str, Any]:
        rows = [r for r in tables[name] if source is not None and int(r["source_id"]) == source]
        return rows[0] if rows else {}

    snap = {"tables": tables}
    orbits = part_b.host_orbits(s3, "dr3", snap, m1) + part_b.host_orbits(s4, "dr4", snap, m1)
    double = any("SB2" in o.solution_type for o in orbits) or bool(first("dr4_eb", s4))
    acceleration = bool(first("dr3_acceleration", s3) or first("dr4_acceleration", s4))
    velocities = [
        {
            "transits": float(r["rv_nb_transits"]),
            "pvalue": 1.0 if r.get("rv_chisq_pvalue") is None else float(r["rv_chisq_pvalue"]),
            "gof": 0.0 if r.get("rv_renormalised_gof") is None else float(r["rv_renormalised_gof"]),
        }
        for r in (first("dr4_rvs", s4), first("dr3_source", s3))
        if r.get("rv_nb_transits") is not None
    ]
    ruwes = [
        float(r["ruwe"])
        for r in (first("dr3_source", s3), first("dr4_source", s4))
        if r.get("ruwe") is not None
    ]
    ruwe = max(ruwes, default=float("nan"))
    statistics: list[dict[str, float] | None] = [*velocities] or [None]
    found = [
        prereg2.binarity_verdict(
            orbits,
            float(event),
            sb2_or_eb=double,
            acceleration=acceleration,
            rv=rv,
            ruwe=ruwe,
            cfg=rule,
        )
        for event in epochs
        for rv in statistics
    ]
    result, reason = min(found, key=lambda v: WORST_FIRST[v[0]])
    parts = [reason or "no sign of a stellar companion"]
    if s4 is None:
        parts.append("no DR4 match: judged on DR3 alone")
    numbers = {
        "dr3_source_id": s3,
        "dr4_source_id": s4,
        "tic_mass_msun": m1,
        "ruwe": ruwe,
        "orbits": [asdict(o) for o in orbits],
        "sb2_or_eclipsing_entry": double,
        "acceleration": acceleration,
        "radial_velocities": velocities,
    }
    return result, "; ".join(parts), numbers


# --- one star ----------------------------------------------------------------


def shape_test(
    star: stage1.Star, event: stage1.Event, fit_input: shape.Star, cfg: Mapping[str, Any]
) -> tuple[str, str, dict[str, Any], shape.Data, shape.ShapeResult]:
    """Run T3 v2 (A4) on one event: the stage-1 fit, judged with the two added conditions."""
    rule = rules()["t3"]
    t14 = float(star.tce["duration_days"])
    data = stage1.fit_data(star, event, t14, cfg)
    fitted = shape.fit(data, fit_input, {"t0_btjd": event.t0, "duration_days": t14}, cfg)
    before, text = shape.verdict(fitted, cfg)
    cover = prereg2.t3_side_coverage(
        data.time, event.t0, t14, data.cadence_days, rule, float(cfg["fit_window_t14"])
    )
    radius = [fitted.radius_rjup_p2_5, fitted.radius_rjup_p97_5]
    result, why = prereg2.t3_v2(
        before,
        radius,
        coverage_ok=cover["coverage_ok"],
        factor=float(rule["max_radius_width_factor"]),
    )
    numbers = {
        "sector": event.sector,
        "product": event.product,
        "points": len(data.time),
        "sigma": data.sigma,
        "percentiles": fitted.percentiles,
        "grazing_probability": fitted.grazing_probability,
        "radius_rjup_p2_5": radius[0],
        "radius_rjup_p97_5": radius[1],
        "coverage": cover,
        "stage1_result": before,
        "log_evidence": fitted.log_evidence,
        "ncall": fitted.ncall,
    }
    reason = text if why in {"", "as stage 1"} else f"{why}; stage 1 gives {before}: {text}"
    return result, reason, numbers, data, fitted


def load_star(tic: int, taken: Mapping[str, Mapping[str, Any]], out: Path) -> stage1.Star:
    """Return what the tests read about a star; its TIC row comes from the snapshot."""
    tce, table = find_tce(tic)
    campaign = stage1.campaign_of(table)
    points, segments, source = stage1.load_lightcurves(tic, campaign, out)
    priority = list(load_config("search")["stitch"]["priority"])
    products = {int(k): str(v) for k, v in choose_products(segments, priority).items()}
    row = {
        k: float("nan") if v is None else v
        for k, v in taken["tic"]["answer"][str(tic)]["row"].items()
    }
    star = stage1.Star(tic, row, tce, str(table), campaign, points, products, source)
    star.events = stage1.events_of(star)
    return star


def gaia_frame(tic: int, taken: Mapping[str, Mapping[str, Any]]) -> tuple[pd.DataFrame, int, str]:
    """Return the Gaia DR3 sources around a star, its own source and how that was found."""
    answer = taken["gaia_dr3_sources"]["answer"][str(tic)]
    frame = pd.DataFrame(answer["sources"])
    for column in ("phot_g_mean_mag", "ruwe", "non_single_star"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(float)
    return frame, int(answer["target"]), str(answer["matched_by"])


def pixel_and_shape_tests(
    star: stage1.Star, taken: Mapping[str, Mapping[str, Any]], cfg: Mapping[str, Any], out: Path
) -> dict[str, Any]:
    """Run T1 to T5 on a star, in the order of stage 1, and return their results and numbers."""
    tic, figures = star.tic, out / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    ra, dec, t14 = (
        float(star.row["ra"]),
        float(star.row["dec"]),
        float(star.tce["duration_days"]),
    )
    rows: list[dict[str, str]] = []

    def record(test: str, event: str, result: str, reason: str) -> None:
        rows.append({"test": test, "event": event, "result": result, "reason": reason})

    gaia, target, matched_by = gaia_frame(tic, taken)
    table = neighbours.neighbour_table(
        gaia, target, float(star.tce["depth"]), float(cfg["max_needed_depth"])
    )
    table.to_csv(out / "neighbours.csv", index=False)
    t2, t2_reason = neighbours.verdict(table)
    own = gaia[gaia["source_id"] == target].iloc[0]
    flags = {
        "gaia_dr3_source_id": target,
        "gaia_dr3_matched_by": matched_by,
        "ruwe": float(own["ruwe"]),
        "non_single_star": float(own["non_single_star"]),
        "phot_variable_flag": str(own["phot_variable_flag"]),
    }
    record("T2", "all", t2, t2_reason)

    tic_stars = [
        (int(i), float(a), float(d)) for i, a, d in taken["tic"]["answer"][str(tic)]["cone"]
    ]
    cutouts: dict[int, stage1.Cutout] = {}
    t1, t1_numbers = [], []
    for event in star.events:
        if event.sector not in cutouts:
            cutouts[event.sector] = stage1.tesscut(
                ra, dec, event.sector, int(cfg["cutout_px"]), tic
            )
        cut = cutouts[event.sector]
        placed = stage1.stars_on(cut, gaia, target, tic_stars)
        result, reason, numbers, found, _ = stage1.pixel_test(cut, event, t14, placed, table, cfg)
        n = event.index
        stage1.figure_pixels(
            figures / f"t1_difference_event{n}.png", tic, event, cut, found, placed
        )
        stage1.figure_pixel_curves(
            figures / f"t1_pixels_event{n}.png", tic, event, cut, numbers["target_px"], t14
        )
        record("T1", str(n), result, reason)
        t1.append(result)
        t1_numbers.append(numbers)

    fit_input = stage1.fit_star(star)
    fits, t3, t3_numbers = [], [], []
    for event in star.events:
        result, reason, numbers, data, fitted = shape_test(star, event, fit_input, cfg)
        stage1.figure_fit(
            figures / f"t3_fit_event{event.index}.png", tic, event, data, fitted, reason
        )
        record("T3", str(event.index), result, reason)
        fits.append(fitted)
        t3.append(result)
        t3_numbers.append(numbers)

    results = {"T1": stage1.combine(t1), "T2": t2, "T3": stage1.combine(t3)}
    extra: dict[str, Any] = {}
    if len(star.events) == 2:  # noqa: PLR2004 - a duo
        results["T4"], reason, extra["T4"] = stage1.duo_test(star, fits, cfg, out)
        record("T4", "both", results["T4"], reason)
    if tic in {int(t) for t in cfg["aperture_test_tics"]}:
        event = star.events[0]
        cut = cutouts[event.sector]
        placed = stage1.stars_on(cut, gaia, target, tic_stars)
        results["T5"], reason, extra["T5"] = stage1.aperture_test(
            star, event, cut, placed, t14, cfg, figures
        )
        record("T5", str(event.index), results["T5"], reason)
    done: dict[str, Any] = stage1.plain(
        {
            "results": results,
            "rows": rows,
            "gaia_target": flags,
            "neighbours": len(table),
            "fit_star": asdict(fit_input),
            "T1": t1_numbers,
            "T3": t3_numbers,
            **extra,
        }
    )
    return done


def kept_tests(
    star: stage1.Star, taken: Mapping[str, Mapping[str, Any]], cfg: Mapping[str, Any], out: Path
) -> dict[str, Any]:
    """Return T1 to T5: those of an earlier run of this code on the same event and stars, or run now."""
    path = out / "tests.json"
    given = {
        "tce_id": star.tce["tce_id"],
        "triage_table": star.triage_table,
        "star": digest({name: taken[name]["answer"][str(star.tic)] for name in BASE}),
    }
    if path.is_file():
        stored: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        if stored["given"] == given:
            return stored
    tests = {"given": given, **pixel_and_shape_tests(star, taken, cfg, out)}
    write_text(path, json.dumps(tests, indent=1, default=str))
    return tests


def decide(results: Mapping[str, str]) -> tuple[str, list[str]]:
    """Return the verdict (stage 1's A3 with A5's T7, and A6's withheld one) and what decides it."""
    if missing := {"T1", "T2", "T3", "T6", "T7"} - results.keys():
        msg = f"no verdict without {', '.join(sorted(missing))}"
        raise ValueError(msg)
    if not_run := [name for name, value in results.items() if value == NOT_RUN]:
        return WITHHELD, not_run
    verdict, deciding = catalogues.overall(results)
    return ("not a candidate (binary)" if results["T7"] == FAIL else verdict), deciding


def vet(tic: int, run: str, cfg: Mapping[str, Any]) -> dict[str, Any]:
    """Run the tests on one star against a run's snapshot, write its outputs and return the summary."""
    out = preview_dir(OUT) / str(tic)
    if (out / "vetting.json").is_file():
        done: dict[str, Any] = json.loads((out / "vetting.json").read_text(encoding="utf-8"))
        return done
    taken = read_snapshot(run)
    out.mkdir(parents=True, exist_ok=True)
    began = time.time()
    held = prereg2.t6_withheld({"catalogues": taken})
    summary: dict[str, Any] = {"label": LABEL, "note": READ_BEFORE, "tic_id": tic, "run": run}
    results: dict[str, str] = dict.fromkeys(("T1", "T2", "T3"), NOT_RUN)
    rows: list[dict[str, str]] = []
    star = None
    if all(taken[name]["complete"] for name in BASE):
        star = load_star(tic, taken, out)
        tests = kept_tests(star, taken, cfg, out)
        results, rows = dict(tests["results"]), list(tests["rows"])
        summary |= {k: v for k, v in tests.items() if k not in {"results", "rows", "given"}}
        summary |= {
            "tce": star.tce,
            "triage_table": star.triage_table,
            "campaign": star.campaign,
            "light_curves": star.lightcurve_source,
            "products_by_sector": star.products,
            "events": [asdict(e) for e in star.events],
            "tic": taken["tic"]["answer"][str(tic)]["row"],
        }
    if held is not None or star is None:
        reason = held[1] if held is not None else "no snapshot"
        results |= {"T6": NOT_RUN, "T7": NOT_RUN}
        rows += [
            {"test": t, "event": "all", "result": NOT_RUN, "reason": reason} for t in ("T6", "T7")
        ]
    else:
        entries = snapshot_entries(tic, taken, cfg)
        pd.DataFrame(
            [asdict(e) for e in entries], columns=list(catalogues.Entry.__dataclass_fields__)
        ).to_csv(out / "catalogues.csv", index=False)
        results["T6"], t6_reason = catalogues.verdict(entries, [])
        epochs = [e.t0 for e in star.events]
        results["T7"], t7_reason, summary["T7"] = binarity(tic, epochs, taken)
        rows += [
            {"test": "T6", "event": "all", "result": results["T6"], "reason": t6_reason},
            {"test": "T7", "event": "all", "result": results["T7"], "reason": t7_reason},
        ]
        summary["catalogue_entries"] = [asdict(e) for e in entries]
    results = {k: results[k] for k in sorted(results)}
    verdict, deciding = decide(results)
    summary |= {
        "verdict": verdict,
        "deciding_tests": deciding,
        "results": results,
        "tests": rows,
        "code": preview_dir(OUT).name,
        "config_hash": search_config_hash(),
        "written_utc": stage1.now(),
        "run_s": round(time.time() - began, 1),
    }
    pd.DataFrame([{"tic_id": tic, **r, "label": LABEL} for r in rows]).to_csv(
        out / "table.csv", index=False
    )
    write_text(out / "vetting.md", page(summary))
    name = "withheld.json" if verdict == WITHHELD else "vetting.json"
    write_text(out / name, json.dumps(stage1.plain(summary), indent=2, default=str))
    return summary


def page(s: Mapping[str, Any]) -> str:
    """Return the one-page summary of one star."""
    lines = [
        f"# TIC {s['tic_id']}: stage-2 vetting ({s['label']})",
        "",
        f"Rules: docs/preregistration-2.md, A4 to A6, over docs/reports/p3-vetting.md, Part A. Code {s['code']}, run {s['run']}. Written {s['written_utc']}.",
        "",
        f"**Verdict: {s['verdict']}**"
        + (f" ({', '.join(s['deciding_tests'])})" if s["deciding_tests"] else ""),
        "",
    ]
    if "tce" in s:
        tce = s["tce"]
        events = ", ".join(
            f"BTJD {e['t0']:.2f} (S{e['sector']}, {e['product']})" for e in s["events"]
        )
        others = ", ".join(tce["other_surviving_tces"]) or "none"
        lines += [
            f"- TCE {tce['tce_id']}: {tce.get('kind')} from {s['campaign']}, events {events}; triage depth {1e3 * float(tce['depth']):.1f} ppt, duration {24 * float(tce['duration_days']):.1f} h; survives the stage-2 triage: {tce['survives_triage']}. Other surviving TCEs of the star, not vetted here: {others}.",
            f"- Star: Teff {s['tic'].get('Teff')}, radius {s['tic'].get('rad')} Rsun, mass {s['tic'].get('mass')} Msun; Gaia DR3 {s['gaia_target']['gaia_dr3_source_id']}, RUWE {s['gaia_target']['ruwe']}.",
            f"- Light curves: {s['light_curves']}.",
            "",
        ]
    lines += ["| Test | Event | Result | Reason |", "|---|---|---|---|"]
    lines += [f"| {r['test']} | {r['event']} | {r['result']} | {r['reason']} |" for r in s["tests"]]
    lines += [
        "",
        f"The catalogues as asked: runs/{s['run']}/snapshot/. Every number is in the JSON file beside this page.",
        "",
        f"{s['note']} Nothing here is a confirmation: a candidate after this vetting is still exploratory, validation incomplete.",
        "",
    ]
    return "\n".join(lines)


def snapshot_step(run: str, tics: Sequence[int], cfg: Mapping[str, Any]) -> None:
    """Take and write the snapshot of the stars that have no verdict yet."""
    missing = [
        name for name, _, _ in eb_script.KNOWN if not (known_dir() / f"{name}.parquet").is_file()
    ]
    if missing:
        msg = f"known-object tables not on disk: {', '.join(missing)}; run `golge sync-known`"
        raise SystemExit(msg)
    left = [t for t in tics if not (preview_dir(OUT) / str(t) / "vetting.json").is_file()]
    for tic in left:
        find_tce(tic)
    if not left:
        print("every star has its verdict; no snapshot taken")
        return
    complete = write_snapshot(run, left, take_snapshot(left, cfg, earlier=earlier_answers(left)))
    print(
        f"snapshot {'complete' if complete else 'INCOMPLETE (every verdict is withheld)'} for "
        f"{len(left)} stars -> {run_dir(run)}"
    )


def main() -> None:
    """Take a run's snapshot, or vet one star against it."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    words = sys.argv[1:]
    if len(words) < 3 or words[0] not in {"snapshot", "star"}:  # noqa: PLR2004 - a command, a run, a star
        raise SystemExit(__doc__)
    cfg = stage1.cfg_vetting()
    run, tics = words[1], [int(t) for t in words[2:]]
    if words[0] == "snapshot":
        snapshot_step(run, tics, cfg)
        return
    held = False
    for tic in tics:
        summary = vet(tic, run, cfg)
        held |= summary["verdict"] == WITHHELD
        print(
            f"TIC {tic}: {summary['verdict']}; "
            + ", ".join(f"{k} {v}" for k, v in summary["results"].items())
            + f" -> {preview_dir(OUT) / str(tic)}"
        )
    if held:
        raise SystemExit(EXIT_WITHHELD)


if __name__ == "__main__":
    main()
