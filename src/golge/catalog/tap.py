"""Synchronous TAP queries with errors that name the service."""

import logging

import pyvo
from astropy.table import Table

from golge.net import EndpointError

_LOG = logging.getLogger(__name__)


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
        If the service fails or rejects the query; the message names the URL
        and, when known, the HTTP status.
    """
    _LOG.debug("TAP %s: %s", url, adql)
    try:
        return pyvo.dal.TAPService(url).run_sync(adql).to_table()
    except pyvo.dal.DALServiceError as exc:
        raise EndpointError(url, getattr(exc, "code", None), str(exc)) from exc
    except pyvo.dal.DALQueryError as exc:
        raise EndpointError(url, None, f"query rejected: {exc}") from exc
