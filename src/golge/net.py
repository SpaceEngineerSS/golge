"""HTTP downloads with errors that name the URL and the status."""

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass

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


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """How often to retry a dropped connection, HTTP 429 or a 5xx status."""

    attempts: int = 1
    pause_s: float = 0.0

    @classmethod
    def from_config(cls, http: Mapping[str, object]) -> "RetryPolicy":
        """Build from the ``[http]`` table of ``configs/runtime.toml``."""
        return cls(attempts=int(str(http["attempts"])), pause_s=float(str(http["retry_pause_s"])))


def get(
    url: str,
    *,
    timeout_s: float,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    retry: RetryPolicy | None = None,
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
    headers
        Optional request headers, for example ``Range``.
    retry
        Retry policy; by default a single attempt.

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
        If the retry policy allows fewer than one attempt.
    """
    policy = retry or RetryPolicy()
    if policy.attempts < 1:
        msg = f"attempts must be at least 1, got {policy.attempts}"
        raise ValueError(msg)
    error = EndpointError(url, None, "not attempted")
    for attempt in range(1, policy.attempts + 1):
        try:
            response = requests.get(url, params=params, headers=headers, timeout=timeout_s)
        except requests.RequestException as exc:
            error = EndpointError(url, None, str(exc))
        else:
            if response.ok:
                _LOG.debug("Fetched %s (%d bytes)", response.url, len(response.content))
                return response.content
            error = EndpointError(response.url, response.status_code, response.reason or "error")
            if response.status_code not in _RETRY_STATUS:
                raise error
        if attempt < policy.attempts:
            _LOG.warning("Attempt %d/%d failed (%s); retrying", attempt, policy.attempts, error)
            time.sleep(policy.pause_s)
    raise error
