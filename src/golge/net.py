"""HTTP downloads with errors that name the URL and the status."""

import logging
import time
from collections.abc import Mapping

import requests

_LOG = logging.getLogger(__name__)

_RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class EndpointError(RuntimeError):
    """A request to a remote service failed."""

    def __init__(self, url: str, status: int | None, reason: str) -> None:
        status_text = "no response" if status is None else f"HTTP {status}"
        super().__init__(f"{status_text} from {url}: {reason}")
        self.url = url
        self.status = status
        self.reason = reason


def get(
    url: str,
    *,
    timeout_s: float,
    params: Mapping[str, str] | None = None,
    attempts: int = 1,
    retry_pause_s: float = 0.0,
) -> bytes:
    """Download a URL and return the response body.

    Parameters
    ----------
    url
        URL to fetch.
    timeout_s
        Per-request timeout.
    params
        Optional query parameters.
    attempts
        Total tries for a dropped connection, HTTP 429 or a 5xx status.
    retry_pause_s
        Pause between tries.

    Returns
    -------
    bytes
        Response body.

    Raises
    ------
    EndpointError
        On a connection failure, a timeout or a non-2xx status after the last
        try. The message includes the full URL and the status.
    ValueError
        If ``attempts`` is below 1.
    """
    if attempts < 1:
        msg = f"attempts must be at least 1, got {attempts}"
        raise ValueError(msg)
    error = EndpointError(url, None, "not attempted")
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(url, params=params, timeout=timeout_s)
        except requests.RequestException as exc:
            error = EndpointError(url, None, str(exc))
        else:
            if response.ok:
                _LOG.debug("Fetched %s (%d bytes)", response.url, len(response.content))
                return response.content
            error = EndpointError(response.url, response.status_code, response.reason or "error")
            if response.status_code not in _RETRY_STATUS:
                raise error
        if attempt < attempts:
            _LOG.warning("Attempt %d/%d failed (%s); retrying", attempt, attempts, error)
            time.sleep(retry_pause_s)
    raise error
