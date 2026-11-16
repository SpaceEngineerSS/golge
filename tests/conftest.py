"""Shared test setup."""

import pytest

import golge.mast_limit


@pytest.fixture(autouse=True)
def _private_mast_slots(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Give the shared MAST limit a directory of the test's own.

    Without it, tests that call the MAST code paths (with mocked services)
    would take slots in the real data directory and write to its audit log,
    beside running chains.
    """
    directory = tmp_path_factory.mktemp("mast_slots")
    monkeypatch.setattr(golge.mast_limit, "data_dir", lambda: directory)
