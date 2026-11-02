"""Synchronous TAP queries with errors that name the service."""

import logging
import time

import pyvo
from astropy.table import Table

from golge.config import load_config
from golge.net import EndpointError

_LOG = logging.getLogger(__name__)

_RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


def run_query(url: str, adql: str) -> Table:
    """Run one synchronous ADQL query.

    Parameters
    ----------
    url
        TAP service base URL.
    adql
        Query text.

    Returns
    -------
    astropy.table.Table
        The result.

    Raises
    ------
    EndpointError
        If the service rejects the query, or still fails after the configured
        attempts (``configs/runtime.toml``, ``[http]``); the message names the
        URL and, when known, the HTTP status.
    """
    http = load_config("runtime")["http"]
    for attempt in range(1, int(http["attempts"])):
        try:
            return _query_once(url, adql)
        except EndpointError as error:
            if error.status is not None and error.status not in _RETRY_STATUS:
                raise
            _LOG.warning("TAP attempt %d at %s failed (%s); retrying", attempt, url, error)
            time.sleep(float(http["retry_pause_s"]))
    return _query_once(url, adql)


def _query_once(url: str, adql: str) -> Table:
    _LOG.debug("TAP %s: %s", url, adql)
    try:
        return pyvo.dal.TAPService(url).run_sync(adql).to_table()
    except pyvo.dal.DALServiceError as exc:
        raise EndpointError(url, getattr(exc, "code", None), str(exc)) from exc
    except pyvo.dal.DALFormatError as exc:
        # Seen from the ESA archive on 2026-11-02 between HTTP 503 responses;
        # treated as transient (no status), so the call is retried.
        raise EndpointError(url, None, f"response was not a VOTable: {exc}") from exc
    except pyvo.dal.DALQueryError as exc:
        # A rejected query is not transient; status 400 stops the retries.
        raise EndpointError(url, 400, f"query rejected: {exc}") from exc
