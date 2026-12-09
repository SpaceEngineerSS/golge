"""The cost terms of the field rule, on synthetic candidate rows."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

REPO = Path(__file__).resolve().parents[2]
RULE = {"max_qlp_sectors": 8, "max_fraction_30min": 0.334, "last_30min_sector": 26}


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "campaign_requeue", REPO / "scripts" / "p3_campaign_requeue.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["campaign_requeue"] = module
    spec.loader.exec_module(module)
    return module


def _field(ra: float, sectors: list[int], **more: Any) -> dict[str, Any]:  # noqa: ANN401 - any column of a row
    """Return a synthetic qualifying candidate with one CCD per sector."""
    return {
        "ra": ra,
        "dec": 0.0,
        "radius_deg": 2.0,
        "reason": "",
        "sectors": sectors,
        "qlp_ccd_sectors": [[s, 1, 1] for s in sectors],
        "no_basis_decisions": 0,
        "tic_stars_in_radius": 1000,
        "seasons": 2,
        "rank": 1,
        **more,
    }


def test_a_field_with_too_many_sectors_or_too_many_slow_ones_is_left_out() -> None:
    requeue = _module()
    nine = _field(0.0, [30, 31, 32, 33, 34, 35, 36, 37, 38])
    slow = _field(20.0, [10, 11, 40, 41])  # 2 of 4 at 30 min
    third = _field(40.0, [10, 11, 40, 41, 60, 61])  # exactly a third
    assert not requeue.passes(nine, RULE)
    assert not requeue.passes(slow, RULE)
    assert requeue.passes(third, RULE)
    assert requeue.cost(third, RULE) == (6, 6, 2)


def test_the_queue_keeps_the_rule_order_and_skips_overlaps() -> None:
    requeue = _module()
    rows = [
        _field(0.0, [40, 60]),
        _field(20.0, [40, 60, 61, 62]),
        _field(40.0, [40, 60, 61], no_basis_decisions=1),
        _field(60.0, [40, 60, 61, 62, 63], reason="not two seasons"),
        _field(21.0, [40, 60, 61], tic_stars_in_radius=5000),  # overlaps the field at 20
        _field(100.0, [41, 60, 61]),  # overlaps a campaign already drawn
    ]
    taken = [{"ra": 101.0, "dec": 0.0, "radius_deg": 2.0}]
    queue = requeue.requeue(rows, RULE, taken)
    # The most sectors first among the fields without a "no basis" decision, then the rest.
    assert [q["ra"] for q in queue] == [20.0, 0.0, 40.0]
    assert queue[0]["cost"] == {"sectors": 4, "ccd_sectors": 4, "at_30min": 0}
