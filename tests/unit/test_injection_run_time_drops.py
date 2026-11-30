"""Injection stars dropped for run time (operator decision 2026-12-01)."""

from golge.config import load_config
from golge.validation.injection import run_time_drops


def test_run_time_drops_come_from_the_runtime_config_and_default_to_none() -> None:
    assert run_time_drops({}) == set()
    assert run_time_drops({"injection": {"drop_for_run_time": [5, "7"]}}) == {5, 7}


def test_the_slow_southern_cvz_star_is_dropped_and_outside_the_search_hash() -> None:
    assert 35911383 in run_time_drops(load_config("runtime"))
