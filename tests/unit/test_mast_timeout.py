"""A MAST endpoint that does not answer ends as a logged failure within the timeout.

The endpoint is a local socket that accepts connections and never sends a
byte; the catalogue rows are synthetic, made up here.
"""

import logging
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import requests
from astropy.table import Table
from astroquery.mast import Catalogs
from requests.adapters import HTTPAdapter

from golge import config
from golge.catalog.tic import TICv82, tic_from_config
from golge.net import Backoff, bound, is_transient

READ_S = 1.0
# Generous for a loaded machine; the point is seconds, not the 70 minutes of 2026-12-10.
LIMIT_S = 60.0


@pytest.fixture
def silent() -> Iterator[str]:
    """Yield the URL of a server that accepts every connection and never answers."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(16)
    server.settimeout(0.2)
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        while not stop.is_set():
            try:
                held.append(server.accept()[0])
            except TimeoutError:
                continue
            except OSError:
                return

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.getsockname()[1]}/invoke"
    stop.set()
    thread.join(timeout=5)
    for connection in held:
        connection.close()
    server.close()


@pytest.fixture
def mast_at(silent: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[str]:
    """Point the astroquery TIC client at the silent server, with short limits."""
    real = config.load_config

    def load(name: str) -> dict[str, Any]:
        cfg = real(name)
        if name != "runtime":
            return cfg
        mast = {
            **cfg["mast"],
            "connect_timeout_s": 5.0,
            "read_timeout_s": READ_S,
            "tic_box_budget_s": 3.0,
            "tic_cone_tile_deg": 1.0,
        }
        return {**cfg, "mast": mast}

    quick = Backoff(budget_s=3.0, first_pause_s=0.5, max_pause_s=0.5)
    monkeypatch.setattr("golge.mast_limit.load_config", load)
    monkeypatch.setattr("golge.catalog.tic.load_config", load)
    monkeypatch.setattr("golge.catalog.tic.network_backoff", lambda: quick)
    monkeypatch.setenv("GOLGE_DATA_DIR", str(tmp_path / "data"))
    portal = Catalogs._portal_api_connection  # noqa: SLF001 - the client under test
    monkeypatch.setattr(portal, "MAST_REQUEST_URL", silent)
    monkeypatch.setattr(portal, "COLUMNS_CONFIG_URL", silent)
    yield silent
    for prefix in ("https://", "http://"):
        Catalogs._session.mount(prefix, HTTPAdapter())  # noqa: SLF001


def test_a_session_without_a_timeout_gets_the_read_limit(silent: str) -> None:
    session = requests.Session()
    bound(session, 5.0, READ_S)
    bound(session, 5.0, READ_S)  # repeating it changes nothing
    started = time.monotonic()
    with pytest.raises(requests.exceptions.ReadTimeout) as caught:
        session.get(silent)  # no timeout given, as astroquery's MAST classes do
    assert time.monotonic() - started < LIMIT_S
    assert is_transient(caught.value)
    # A timeout the caller gives is kept.
    started = time.monotonic()
    with pytest.raises(requests.exceptions.ReadTimeout):
        session.get(silent, timeout=0.2)
    assert time.monotonic() - started < READ_S


def test_a_silent_tic_service_ends_as_a_logged_failure(
    mast_at: str, caplog: pytest.LogCaptureFixture
) -> None:
    assert mast_at
    tic = tic_from_config()
    started = time.monotonic()
    with caplog.at_level(logging.WARNING), pytest.raises(Exception) as caught:  # noqa: PT011
        tic.bright_cone(270.0, 30.0, 0.5, (10.0, 13.5))
    assert time.monotonic() - started < LIMIT_S
    assert is_transient(caught.value)
    text = caplog.text
    # The box query was retried and given up, the cones were tried, and they failed too.
    assert "TIC box query failed" in text
    assert "TIC box query gave no answer" in text
    assert "TIC cone query failed after" in text
    assert "giving up" in text


def test_a_silent_filtered_query_falls_back_to_the_cones(
    mast_at: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assert mast_at
    rng = np.random.default_rng(11)
    n = 4000
    stars = Table(
        {
            "ID": rng.permutation(np.arange(500000, 500000 + n)),
            "ra": 270.0 + rng.uniform(-1.0, 1.0, n),
            "dec": 30.0 + rng.uniform(-0.9, 0.9, n),
            "Tmag": np.ma.masked_invalid(
                np.where(rng.uniform(size=n) < 0.02, np.nan, rng.uniform(8.0, 16.0, n))
            ),
        }
    )
    stars["Tmag"][:2] = (10.0, 13.5)  # both ends of the range are kept
    from astropy.coordinates import SkyCoord  # noqa: PLC0415

    where = SkyCoord(stars["ra"], stars["dec"], unit="deg")

    def region(_self: TICv82, ra: float, dec: float, radius: float) -> Table:
        return Table(stars[where.separation(SkyCoord(ra, dec, unit="deg")).deg <= radius])

    monkeypatch.setattr(TICv82, "region", region)
    tic = tic_from_config()
    started = time.monotonic()
    with caplog.at_level(logging.WARNING):
        got = tic.bright_cone(270.0, 30.0, 0.5, (10.0, 13.5))
    assert time.monotonic() - started < LIMIT_S
    assert "TIC box query gave no answer" in caplog.text
    tmag = np.ma.filled(stars["Tmag"].astype(float), np.nan)
    inside = where.separation(SkyCoord(270.0, 30.0, unit="deg")).deg <= 0.5
    want = np.sort(np.asarray(stars["ID"])[inside & (tmag >= 10.0) & (tmag <= 13.5)])
    assert len(want) > 50
    assert np.array_equal(np.asarray(got["ID"]), want)
