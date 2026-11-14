"""Transient-failure retries with exponential backoff (golge.net.retry_transient)."""

import http.client

import pytest
import requests

from golge import net
from golge.config import load_config
from golge.data import mast
from golge.net import Backoff, EndpointError, get, is_transient, retry_transient

URL = "https://example.invalid/data"


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(f"{status} Server Error", response=response)


@pytest.mark.parametrize(
    ("error", "transient"),
    [
        (EndpointError(URL, 502, "Bad Gateway"), True),
        (EndpointError(URL, 500, "Internal Server Error"), True),
        (EndpointError(URL, 503, "Service Unavailable"), True),
        (EndpointError(URL, 504, "Gateway Timeout"), True),
        (EndpointError(URL, 429, "Too Many Requests"), True),
        (EndpointError(URL, None, "no response"), True),
        (EndpointError(URL, 404, "Not Found"), False),
        (EndpointError(URL, 400, "Bad Request"), False),
        (_http_error(502), True),
        (_http_error(403), False),
        (requests.ConnectionError("reset"), True),
        (requests.Timeout("read timed out"), True),
        (ConnectionResetError(10054, "forcibly closed"), True),
        (http.client.RemoteDisconnected("closed"), True),
        (TimeoutError("Timeout limit of 600 exceeded."), True),
        (ValueError("bad table"), False),
        (KeyError("column"), False),
    ],
)
def test_transient_errors_are_server_and_network_failures_only(
    error: BaseException,
    transient: bool,  # noqa: FBT001
) -> None:
    assert is_transient(error) is transient


def test_an_error_wrapped_without_a_status_is_judged_by_its_cause() -> None:
    wrapped = EndpointError(URL, None, "query failed")
    wrapped.__cause__ = ValueError("parse")
    assert not is_transient(wrapped)
    wrapped.__cause__ = _http_error(503)
    assert is_transient(wrapped)


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.pauses: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds

    def __call__(self) -> float:
        return self.now


def test_pauses_double_up_to_the_cap_until_success() -> None:
    clock = _Clock()
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] < 7:
            raise EndpointError(URL, 502, "Bad Gateway")
        return "ok"

    backoff = Backoff(budget_s=7200.0, first_pause_s=30.0, max_pause_s=600.0)
    assert retry_transient(flaky, backoff, "test", sleep=clock.sleep, clock=clock) == "ok"
    assert clock.pauses == [30.0, 60.0, 120.0, 240.0, 480.0, 600.0]


def test_retries_give_up_within_the_time_budget() -> None:
    clock = _Clock()

    def down() -> str:
        msg = "reset"
        raise requests.ConnectionError(msg)

    backoff = Backoff(budget_s=7200.0, first_pause_s=30.0, max_pause_s=1200.0)
    with pytest.raises(requests.ConnectionError):
        retry_transient(down, backoff, "test", sleep=clock.sleep, clock=clock)
    assert sum(clock.pauses) <= 7200.0
    assert sum(clock.pauses) > 7200.0 - 1200.0
    assert clock.pauses[:4] == [30.0, 60.0, 120.0, 240.0]


def test_client_errors_fail_at_once() -> None:
    clock = _Clock()

    def missing() -> str:
        raise EndpointError(URL, 404, "Not Found")

    with pytest.raises(EndpointError):
        retry_transient(missing, Backoff(), "test", sleep=clock.sleep, clock=clock)
    assert clock.pauses == []


def test_the_configured_budget_is_about_two_hours() -> None:
    backoff = Backoff.from_config(load_config("runtime")["network"])
    assert backoff.budget_s == 7200.0
    assert backoff.first_pause_s < backoff.max_pause_s < backoff.budget_s


class _Response:
    def __init__(self, status: int, body: bytes = b"") -> None:
        self.status_code = status
        self.content = body
        self.reason = "reason"
        self.url = URL

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300


def test_get_with_backoff_retries_a_bad_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = [_Response(502), _Response(503), _Response(200, b"body")]
    monkeypatch.setattr(requests, "get", lambda *_a, **_k: replies.pop(0))
    monkeypatch.setattr(net.time, "sleep", lambda _s: None)
    assert get(URL, timeout_s=5, backoff=Backoff(first_pause_s=1.0)) == b"body"
    assert not replies


def test_get_with_backoff_fails_at_once_on_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = [_Response(404), _Response(200, b"body")]
    monkeypatch.setattr(requests, "get", lambda *_a, **_k: replies.pop(0))
    monkeypatch.setattr(net.time, "sleep", lambda _s: pytest.fail("no retry expected"))
    with pytest.raises(EndpointError, match="HTTP 404"):
        get(URL, timeout_s=5, backoff=Backoff(first_pause_s=1.0))


def test_mast_calls_retry_a_bad_gateway_before_reporting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(net.time, "sleep", lambda _s: None)
    calls = {"n": 0}

    def portal() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise _http_error(502)
        return "table"

    assert mast._call("test query", portal) == "table"  # noqa: SLF001
    assert calls["n"] == 3

    def refused() -> str:
        raise _http_error(401)

    with pytest.raises(EndpointError, match="HTTP 401"):
        mast._call("test query", refused)  # noqa: SLF001
