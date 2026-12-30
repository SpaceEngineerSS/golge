"""Select the rest of an earlier campaign's field: the eligible stars it did not draw.

``explore-select`` draws at most ``[targets] stars`` eligible stars of a field.
A campaign from 65 on has the field of an earlier campaign and searches the
stars that draw left out (docs/reports/p4-campaign-plan.md, note of
2026-12-31). This script stands in for the ``explore-select`` step of such a
campaign and writes the same three tables; every later step is unchanged.

No star is tested again and none is drawn: the earlier campaign's stored
selection says which stars passed the eligibility tests. From those it leaves
out, and records why:

- the stars that any campaign has searched ("searched in campaign-N");
- the stars held out as ``explore-select`` holds them out, with the state of
  today: validation stars and every star of a cotrending basis or of its
  retention test, now also those of the earlier campaign's bases. A star that
  helped to build a basis can lose part of its own transit to it.

Everything else is selected. The step is done once: an existing selection is
never written again.

usage: GOLGE_CAMPAIGN=campaign-<N> python scripts/p4_rest_select.py
"""

import sys
from collections.abc import Mapping
from typing import Any

import pandas as pd

from golge.campaign.explore import regular_sectors
from golge.campaign.jobs import STELLAR_COLUMNS
from golge.campaign.store import campaign_dir, record_run
from golge.cli import (
    _bases_exclusions,
    _basis_star_tics,
    _explore_cfg,
    _explore_field_tic,
    _explore_label,
    _explore_root,
    _explore_sectors,
)
from golge.config import load_config
from golge.data import bulk_index
from golge.paths import data_dir

HELD_OUT = "held out (validation, basis or retention star)"
PLACE = ("ra", "dec", "radius_deg", "ring", "flag")


def source_of(name: str, fields: Mapping[str, Mapping[str, Any]]) -> str:
    """Return the first campaign with the same field as ``name``, which must come before it."""
    place = [fields[name][k] for k in PLACE]
    first = next(n for n, f in fields.items() if [f[k] for k in PLACE] == place)
    if first == name:
        msg = f"{name} has a field of its own; it is drawn with explore-select"
        raise ValueError(msg)
    return first


def rest(evaluated: pd.DataFrame, searched: Mapping[int, str], held_out: set[int]) -> pd.DataFrame:
    """Return the earlier evaluation with the reasons of today and the rest selected.

    ``evaluated`` is the stored selection of the earlier campaign; ``searched``
    names the campaign that searched a star; ``held_out`` the stars no
    campaign may search. A star that was not eligible keeps its reason.
    """
    table = evaluated.copy()
    tics = table["tic_id"].astype(int)
    eligible = table["reason"] == ""
    before = tics.map(searched)
    table.loc[eligible & tics.isin(held_out), "reason"] = HELD_OUT
    drawn = eligible & before.notna()
    table.loc[drawn, "reason"] = "searched in " + before[drawn].astype(str)
    table["selected"] = table["reason"] == ""
    return table


def searched_stars(name: str) -> dict[int, str]:
    """Return every star selected by a campaign other than ``name``, with that campaign."""
    found: dict[int, str] = {}
    paths = sorted((data_dir() / "campaigns").glob("campaign-*/selection.parquet"))
    for path in paths:
        if path.parent.name != name:
            table = pd.read_parquet(path, columns=["tic_id", "selected"])
            for t in table.loc[table["selected"], "tic_id"]:
                found.setdefault(int(t), path.parent.name)
    return found


def main() -> int:
    """Write ``selection.parquet``, ``files.parquet`` and ``tic_params.parquet``."""
    root = _explore_root()
    name = root.name
    if (root / "selection.parquet").is_file():
        print(f"{name}: the selection is already written; not redone")
        return 0
    source = source_of(name, load_config("exploratory")["fields"])
    label = _explore_label(root)
    digest = record_run(root, f"p4_rest_select (rest of {source})")
    evaluated = pd.read_parquet(campaign_dir(source) / "selection.parquet")
    held_out = _bases_exclusions(load_config("cotrend"))[0] | _basis_star_tics()
    table = rest(evaluated, searched_stars(name), held_out)
    # Filled from the light-curve headers after the fetch, as in explore-select.
    table["observed_sectors"] = table["lc_sectors"]
    table["observed_ccds"] = [[] for _ in range(len(table))]
    table["label"] = label
    table["config_hash"] = digest
    chosen = {int(t) for t in table.loc[table["selected"], "tic_id"]}

    sectors = regular_sectors(
        _explore_sectors(root, _explore_cfg()["field"]),
        load_config("selection")["baseline"]["non_regular_sectors"],
    )
    found = []
    for product in bulk_index.TABLES:
        links = bulk_index.page_links(product)
        indexed = [s for s in sectors if s in links]
        for sector in indexed:
            bulk_index.build_index(product, sector, links[sector])
        found.append(bulk_index.lookup(product, indexed, sorted(chosen)))
    files = pd.concat(found, ignore_index=True).assign(label=label)
    tic = _explore_field_tic()
    stellar = tic[tic["ID"].astype(int).isin(chosen)][
        [c for c in STELLAR_COLUMNS if c in tic.columns]
    ].copy()
    stellar["ID"] = stellar["ID"].astype(int)
    stellar["retrieved_utc"] = pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")
    missing = chosen - set(stellar["ID"]) | chosen - set(files["tic_id"].astype(int))
    if missing:
        print(f"{name}: {len(missing)} stars without TIC row or light curve; nothing written")
        return 1
    files.to_parquet(root / "files.parquet", index=False)
    stellar.to_parquet(root / "tic_params.parquet", index=False)
    table.to_parquet(root / "selection.parquet", index=False)
    reasons = table["reason"].replace("", "eligible").value_counts().to_dict()
    print(
        f"{label}: rest of {source}: {len(table)} TIC stars {reasons}; selected {len(chosen)}; "
        f"{len(files)} files ({files.groupby('product').size().to_dict()})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
