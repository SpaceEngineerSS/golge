"""HTTP downloads with errors that name the URL and the status."""

import logging
from collections.abc import Mapping

import requests

_LOG = logging.getLogger(__name__)


class EndpointError(RuntimeError):
    """A request to a remote service failed."""

    def __init__(self, url: str, status: int | None, reason: str) -> None:
        status_text = "no response" if status is None else f"HTTP {status}"
        super().__init__(f"{status_text} from {url}: {reason}")
        self.url = url
        self.status = status
        self.reason = reason


def get(url: str, *, timeout_s: float, params: Mapping[str, str] | None = None) -> bytes:
    """Download a URL and return the response body.

    Parameters
    ----------
    url
        URL to fetch.
    timeout_s
        Per-request timeout.
    params
        Optional query parameters.

    Returns
    -------
    bytes
        Response body.

    Raises
    ------
    EndpointError
        On a connection failure, a timeout or a non-2xx status. The message
        includes the full URL and the status.
    """
    try:
        response = requests.get(url, params=params, timeout=timeout_s)
    except requests.RequestException as exc:
        raise EndpointError(url, None, str(exc)) from exc
    full_url = response.url
    if not response.ok:
        raise EndpointError(full_url, response.status_code, response.reason or "error")
    _LOG.debug("Fetched %s (%d bytes)", full_url, len(response.content))
    return response.content
