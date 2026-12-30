"""Campaigns 21 to 64 are the ranking of 2026-12-18, in its order, copied and not typed.

``tests/fixtures/campaign_ranking_20261218.json`` holds the places, centres
and radii of the ranking file (``<data>/runs/``, not in the repository) and
that file's sha256.
"""

import hashlib
import importlib.util
import itertools
import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from golge.paths import data_dir

REPO = Path(__file__).resolve().parents[2]
RANKING = json.loads(
    (REPO / "tests" / "fixtures" / "campaign_ranking_20261218.json").read_text(encoding="utf-8")
)
CONFIG = tomllib.loads((REPO / "configs" / "exploratory.toml").read_text(encoding="utf-8"))
FIRST = 21  # place 1 of the ranking is campaign 21


@pytest.mark.parametrize("row", RANKING["queue"], ids=lambda r: f"campaign-{r['queue'] + 20}")
def test_a_field_table_equals_its_row_of_the_ranking(row: dict[str, Any]) -> None:
    table = CONFIG["fields"][f"campaign-{row['queue'] + FIRST - 1}"]
    assert table == {
        "ra": row["ra"],
        "dec": row["dec"],
        "radius_deg": row["radius_deg"],
        "ring": CONFIG["field_rule"]["novelty_ring"],
        "flag": "",
    }


def test_every_place_is_a_campaign_and_the_ecliptic_band_runs_last() -> None:
    assert [r["queue"] for r in RANKING["queue"]] == list(range(1, 45))
    names = [f"campaign-{n}" for n in range(1, 65)]
    assert list(CONFIG["fields"])[:64] == names
    assert CONFIG["field_rule"]["earlier_campaigns"] == names
    assert CONFIG["queue"]["series"] == list(range(28, 65))
    assert CONFIG["queue"]["enabled"] is False
    inside = [r["queue"] + 20 for r in RANKING["queue"] if r["ecl_lat_below_minimum"]]
    assert inside == list(range(49, 65))


def test_no_field_from_21_on_overlaps_another() -> None:
    spec = importlib.util.spec_from_file_location(
        "campaign_requeue_fields", REPO / "scripts" / "p3_campaign_requeue.py"
    )
    assert spec is not None
    assert spec.loader is not None
    requeue = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(requeue)
    # From 65 on a campaign has the field of an earlier one (test_p4_rest_select.py).
    pairs = itertools.combinations(list(CONFIG["fields"].items())[:64], 2)
    clash = [
        (a, b)
        for (a, first), (b, second) in pairs
        if int(b.split("-")[1]) >= FIRST and not requeue._apart(first, second)  # noqa: SLF001 - the ranking's own test
    ]
    assert clash == []


def test_the_fixture_is_the_ranking_file() -> None:
    path = data_dir() / "runs" / "p3_campaign_requeue_20261218_b.json"
    if not path.is_file():
        pytest.skip("the ranking file is on the development machine only")
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == RANKING["sha256"]
    rows = json.loads(raw)["queue"]
    assert [{k: r[k] for k in RANKING["queue"][0]} for r in rows] == RANKING["queue"]
