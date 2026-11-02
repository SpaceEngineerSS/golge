from pathlib import Path

import numpy as np
import pytest
from astropy.table import Table

from golge.catalog import gaia as gaia_module
from golge.catalog.gaia import GaiaDR3, best_dr3_match, gaia_from_config, normalise_neighbours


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


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "gaia"


def _fixture(name: str) -> Table:
    return Table.read(FIXTURES / f"{name}.ecsv", format="ascii.ecsv")


def test_archives_give_the_same_best_matches() -> None:
    esa = best_dr3_match(normalise_neighbours(_fixture("gaia_esa_dr2_neighbourhood")))
    ari = best_dr3_match(normalise_neighbours(_fixture("gaia_ari_dr2_neighbourhood")))
    assert len(esa) == 100
    assert list(esa["dr3_source_id"]) == list(ari["dr3_source_id"])
    assert int(np.sum(np.asarray(esa["n_candidates"]) > 1)) == 5


def test_normalised_neighbour_flags_agree() -> None:
    esa = normalise_neighbours(_fixture("gaia_esa_dr2_neighbourhood"))
    ari = normalise_neighbours(_fixture("gaia_ari_dr2_neighbourhood"))
    esa.sort(["dr2_source_id", "dr3_source_id"])
    ari.sort(["dr2_source_id", "dr3_source_id"])
    assert esa["proper_motion_propagation"].dtype == bool
    assert list(esa["proper_motion_propagation"]) == list(ari["proper_motion_propagation"])


def test_gaia_source_values_agree_between_archives() -> None:
    esa = _fixture("gaia_esa_gaia_source")
    ari = _fixture("gaia_ari_gaia_source")
    esa.sort("source_id")
    ari.sort("source_id")
    for column in ("ra", "dec", "parallax", "parallax_error", "pmra", "pmdec", "ruwe"):
        np.testing.assert_array_equal(np.asarray(esa[column]), np.asarray(ari[column]))
