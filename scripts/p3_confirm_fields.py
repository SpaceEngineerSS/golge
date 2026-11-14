"""Choose the CCD-sectors of the ADR 0005 confirmatory test (metadata only).

Usage: python scripts/p3_confirm_fields.py

Applies the field rule of ``configs/cotrend.toml [confirm]`` with TESScut
sector lists and MAST QLP observation counts; no light curve is downloaded.
Counts come from small cone queries (``cone_rows``), cached in
``<confirm>/tiles`` so a rerun repeats no query; a count stops at
``min_qlp_stars`` (recorded as that number when reached).
Writes ``<data>/campaigns/cotrend/<directory>/fields.json`` (the chosen
fields and CCD-sectors, every draw, the inputs and the query date) and prints
it.
"""

import functools
import hashlib
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from golge.campaign.store import campaign_dir
from golge.config import load_config
from golge.cotrend.confirm import Key, cone_rows, cvz_ccd_sectors, draw_fields, tile_query
from golge.cotrend.sample import _with_retries
from golge.data import mast


def _keys(path: Path) -> set[Key]:
    frame = pd.read_parquet(path, columns=["sector", "camera", "ccd"]).drop_duplicates()
    return {(int(s), int(c), int(d)) for s, c, d in frame.to_numpy()}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _paced[T](pause_s: float, call: functools.partial[T]) -> T:
    started = time.monotonic()
    result = _with_retries(call)
    time.sleep(max(0.0, pause_s - (time.monotonic() - started)))
    return result


def main() -> None:
    """Apply the rule and write fields.json."""
    cotrend = load_config("cotrend")
    cfg = cotrend["confirm"]
    root = campaign_dir("cotrend")
    out = root / str(cfg["directory"])
    out.mkdir(parents=True, exist_ok=True)
    pause = float(load_config("runtime")["campaign"]["mast_min_interval_s"])
    pilot_root = campaign_dir(load_config("selection")["sample"]["name"])
    inputs = {
        "pilot_ccd_sectors": root / "diagnostic" / "stage2" / "pilot_ccd_sectors.parquet",
        "stage1_sample": root / "sample.parquet",
        "stage1b_sample": root / str(cotrend["stage1b"]["directory"]) / "sample.parquet",
        "pilot_selection": pilot_root / "selection.parquet",
    }
    pilot_keys = _keys(inputs["pilot_ccd_sectors"])
    study_keys = _keys(inputs["stage1_sample"]) | _keys(inputs["stage1b_sample"])
    tiers = [pilot_keys, study_keys]
    selection = pd.read_parquet(inputs["pilot_selection"])
    pilot = selection[selection["selected"]]
    fields = {str(f["name"]): f for f in cotrend["field"]}
    avoid = [(float(f["ra_deg"]), float(f["dec_deg"])) for f in fields.values()]
    avoid += list(zip(pilot["ra_deg"].astype(float), pilot["dec_deg"].astype(float), strict=True))
    sectors = load_config("tess_sectors")["sector"]
    year_of = {int(s): int(str(v["start"])[:4]) for s, v in sectors.items()}

    def placements_at(ra: float, dec: float) -> list[Key]:
        return _paced(pause, functools.partial(mast.observed_ccds, ra, dec))

    # MAST's count service timed out at these cone sizes (2026-11-13/14), so
    # the cone is read as small tiles (golge.cotrend.confirm.cone_rows): the
    # same QLP observations within cone_radius_deg, counted until
    # min_qlp_stars is reached, which decides the rule's ">=" test.
    tile = float(load_config("runtime")["cotrend"]["cone_tile_deg"])

    def qlp_count(ra: float, dec: float, sector: int) -> int:
        rows = cone_rows(
            (ra, dec),
            float(cfg["cone_radius_deg"]),
            tile,
            tile_query([sector], out / "tiles", pause),
            stop_at=int(cfg["min_qlp_stars"]),
        )
        return int(rows["tic_id"].nunique())

    rng = np.random.default_rng(int(cfg["seed"]))
    groups: list[dict[str, Any]] = []
    for name in ("south_cvz", "north_cvz"):
        field = fields[name]
        ra, dec = float(field["ra_deg"]), float(field["dec_deg"])
        keys = cvz_ccd_sectors(placements_at(ra, dec), cfg, year_of, tiers, rng)
        counts = {f"{s}-{c}-{d}": qlp_count(ra, dec, s) for s, c, d in keys}
        groups.append(
            {"name": name, "ra_deg": ra, "dec_deg": dec, "ccd_sectors": keys, "qlp_stars": counts}
        )
    accepted, log = draw_fields(cfg, avoid, tiers, placements_at, qlp_count)
    groups += accepted
    for group in groups:
        group["tiers"] = {
            f"{s}-{c}-{d}": {
                "pilot": (s, c, d) in pilot_keys,
                "stage1_or_b": (s, c, d) in study_keys,
            }
            for s, c, d in group["ccd_sectors"]
        }
    report = {
        "rule": "configs/cotrend.toml [confirm], golge.cotrend.confirm",
        "queried_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "inputs": {k: {"path": str(v), "sha256": _sha256(v)} for k, v in inputs.items()},
        "fields": groups,
        "n_ccd_sectors": sum(len(g["ccd_sectors"]) for g in groups),
        "draws": log,
    }
    (out / "fields.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("fields", "n_ccd_sectors")}, indent=2))


if __name__ == "__main__":
    main()
