"""HTTP downloads with errors that name the URL and the status."""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import requests
from requests.adapters import HTTPAdapter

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


def get(  # noqa: PLR0913 - one request and its two retry modes
    url: str,
    *,
    timeout_s: float,
    params: Mapping[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    retry: RetryPolicy | None = None,
    backoff: "Backoff | None" = None,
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
    backoff
        Instead of ``retry``: retry transient failures (``is_transient``)
        with exponential backoff within a time budget.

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
    if backoff is not None:
        return retry_transient(
            lambda: get(url, timeout_s=timeout_s, params=params, headers=headers),
            backoff,
            f"GET {url}",
        )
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
            error.__cause__ = exc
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


class DefaultTimeout(HTTPAdapter):
    """Send every request that carries no timeout with one (connect, read), in seconds.

    ``requests`` waits without limit when a request has no timeout, and a
    client library that passes none (astroquery's MAST classes, 0.4.11)
    blocks for as long as the server sends nothing: explore-select of
    campaign 5 waited 70 minutes in one read without a line in its log
    (2026-12-10). The read limit is the longest silence accepted between two
    pieces of an answer, not a limit on the whole answer.
    """

    def __init__(self, connect_s: float, read_s: float) -> None:
        self.limits = (float(connect_s), float(read_s))
        super().__init__()

    def send(self, request: Any, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401, D102
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = self.limits
        return super().send(request, *args, **kwargs)


def bound(session: requests.Session, connect_s: float, read_s: float) -> None:
    """Give a session the default timeout (``DefaultTimeout``); repeating it changes nothing."""
    wanted = (float(connect_s), float(read_s))
    for prefix in ("https://", "http://"):
        current = session.get_adapter(prefix)
        if not (isinstance(current, DefaultTimeout) and current.limits == wanted):
            session.mount(prefix, DefaultTimeout(*wanted))


TRANSIENT_STATUS = _RETRY_STATUS


def is_transient(error: BaseException) -> bool:
    """Return whether an error is a transient server or network failure worth retrying.

    Transient: HTTP 429, 500, 502, 503 and 504; dropped or reset connections;
    timeouts. Other HTTP statuses (client errors) are not. An ``EndpointError``
    without a status is judged by the error it was raised from, if any (no
    response at all counts as transient).
    """
    if isinstance(error, EndpointError):
        if error.status is not None:
            return error.status in TRANSIENT_STATUS
        cause = error.__cause__
        return True if cause is None else is_transient(cause)
    if isinstance(error, requests.HTTPError):
        response = error.response
        return response is None or response.status_code in TRANSIENT_STATUS
    if isinstance(
        error,
        requests.ConnectionError | requests.Timeout | requests.exceptions.ChunkedEncodingError,
    ):
        return True
    return isinstance(error, ConnectionError | TimeoutError)


@dataclass(frozen=True, slots=True)
class Backoff:
    """Exponential backoff for transient failures, within a total time budget per call."""

    budget_s: float = 7200.0
    first_pause_s: float = 30.0
    max_pause_s: float = 1200.0

    @classmethod
    def from_config(cls, network: Mapping[str, object]) -> "Backoff":
        """Build from the ``[network]`` table of ``configs/runtime.toml``."""
        return cls(
            budget_s=float(str(network["transient_budget_s"])),
            first_pause_s=float(str(network["first_pause_s"])),
            max_pause_s=float(str(network["max_pause_s"])),
        )


def retry_transient[T](
    call: Callable[[], T],
    backoff: Backoff,
    what: str,
    *,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
) -> T:
    """Run ``call``, retrying transient failures (``is_transient``) with exponential backoff.

    Pauses start at ``first_pause_s`` and double up to ``max_pause_s``; the
    last error is raised when the next pause would end beyond ``budget_s``
    from the first try. Any other error is raised at once.
    """
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    started = clock()
    pause = backoff.first_pause_s
    attempt = 1
    while True:
        try:
            return call()
        except Exception as error:
            if not is_transient(error):
                raise
            waited = clock() - started
            if waited + pause > backoff.budget_s:
                _LOG.warning(
                    "%s failed after %.0f s of retries (%s); giving up", what, waited, error
                )
                raise
            _LOG.warning(
                "%s failed (%s); attempt %d, retrying in %.0f s", what, error, attempt, pause
            )
            sleep(pause)
            pause = min(2.0 * pause, backoff.max_pause_s)
            attempt += 1


def network_backoff() -> Backoff:
    """Return the configured backoff (``configs/runtime.toml [network]``)."""
    from golge.config import load_config  # noqa: PLC0415

    return Backoff.from_config(load_config("runtime")["network"])
