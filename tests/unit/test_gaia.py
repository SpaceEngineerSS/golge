import pytest
from astropy.table import Table

from golge.catalog import gaia as gaia_module
from golge.catalog.gaia import GaiaDR3, best_dr3_match, gaia_from_config


def test_best_match_picks_smallest_distance_and_counts_candidates() -> None:
    neighbours = Table(
        {
            "dr2_source_id": [10, 10, 10, 20],
            "dr3_source_id": [101, 102, 103, 201],
            "angular_distance": [0.9, 0.1, 0.5, 0.2],
            "magnitude_difference": [0.3, 0.01, 0.2, 0.0],
            "proper_motion_propagation": [True, True, True, True],
        }
    )
    best = best_dr3_match(neighbours)
    by_dr2 = {int(r["dr2_source_id"]): r for r in best}
    assert int(by_dr2[10]["dr3_source_id"]) == 102
    assert int(by_dr2[10]["n_candidates"]) == 3
    assert int(by_dr2[20]["dr3_source_id"]) == 201
    assert int(by_dr2[20]["n_candidates"]) == 1


def test_best_match_of_empty_table_has_columns() -> None:
    empty = best_dr3_match(Table())
    assert len(empty) == 0
    assert "n_candidates" in empty.colnames


def test_queries_are_chunked(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def fake_query(_url: str, adql: str) -> Table:
        seen.append(adql)
        return Table({"source_id": [1]})

    monkeypatch.setattr(gaia_module, "run_query", fake_query)
    catalog = GaiaDR3(tap_url="https://tap.invalid", source_columns=("source_id",), ids_per_query=2)
    result = catalog.fetch_by_ids([1, 2, 3, 4, 5])
    assert len(seen) == 3
    assert "IN (1,2)" in seen[0]
    assert "IN (5)" in seen[2]
    assert len(result) == 3


def test_config_selects_endpoint() -> None:
    assert gaia_from_config().tap_url.startswith("https://gea.esac.esa.int")
    assert gaia_from_config("gaia_ari").tap_url.startswith("https://gaia.ari.uni-heidelberg.de")
