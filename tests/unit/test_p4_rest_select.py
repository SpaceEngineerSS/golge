"""The rest of a field: which campaigns there are and which stars they take."""

import importlib.util
import tomllib
from pathlib import Path
from types import ModuleType

import pandas as pd
import pytest

REPO = Path(__file__).resolve().parents[2]
CONFIG = tomllib.loads((REPO / "configs" / "exploratory.toml").read_text(encoding="utf-8"))
NOTHING_LEFT = {38}


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "p4_rest_select", REPO / "scripts" / "p4_rest_select.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_campaign_n_plus_44_has_the_field_of_campaign_n() -> None:
    fields = CONFIG["fields"]
    pairs = {f"campaign-{n + 44}": f"campaign-{n}" for n in range(21, 65) if n not in NOTHING_LEFT}
    assert list(fields)[64:] == list(pairs)
    source_of = _script().source_of
    for name, source in pairs.items():
        assert fields[name] == fields[source]
        assert source_of(name, fields) == source


def test_a_campaign_with_a_field_of_its_own_is_refused() -> None:
    with pytest.raises(ValueError, match="field of its own"):
        _script().source_of("campaign-64", CONFIG["fields"])


def test_the_rest_leaves_out_searched_and_held_out_stars() -> None:
    evaluated = pd.DataFrame(
        {
            "tic_id": [1, 2, 3, 4, 5, 6],
            "reason": ["", "", "", "", "not FFI-only", ""],
            "selected": [True, False, False, False, False, False],
        }
    )
    script = _script()
    # 6 was searched and helped a basis afterwards: the search is the reason given.
    table = script.rest(evaluated, {1: "campaign-21", 6: "campaign-22"}, {3, 5, 6})
    assert table["selected"].tolist() == [False, True, False, True, False, False]
    assert table["reason"].tolist() == [
        "searched in campaign-21",
        "",
        script.HELD_OUT,
        "",
        "not FFI-only",
        "searched in campaign-22",
    ]
    assert evaluated["selected"].tolist() == [True, False, False, False, False, False]
