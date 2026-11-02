import re

import pytest
import requests

from golge.endpoints import endpoint
from golge.net import EndpointError, RetryPolicy, get


class _FakeResponse:
    def __init__(self, status: int, body: bytes = b"", reason: str = "") -> None:
        self.status_code = status
        self.content = body
        self.reason = reason
        self.url = "https://example.invalid/data?x=1"

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300


def test_get_returns_body(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(requests, "get", lambda *_a, **_k: _FakeResponse(200, b"abc"))
    assert get("https://example.invalid/data", timeout_s=5) == b"abc"


def test_http_error_names_url_and_status(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(requests, "get", lambda *_a, **_k: _FakeResponse(503, reason="Busy"))
    with pytest.raises(EndpointError) as excinfo:
        get("https://example.invalid/data", timeout_s=5)
    assert excinfo.value.status == 503
    assert "HTTP 503" in str(excinfo.value)
    assert "https://example.invalid/data?x=1" in str(excinfo.value)


def test_connection_error_names_url(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        message = "refused"
        raise requests.ConnectionError(message)

    monkeypatch.setattr(requests, "get", fail)
    with pytest.raises(
        EndpointError, match=re.escape("no response from https://example.invalid/x")
    ):
        get("https://example.invalid/x", timeout_s=5)


def test_declared_endpoint_is_returned() -> None:
    assert endpoint("gaia_esa", "tap").startswith("https://")


def test_undeclared_endpoint_raises() -> None:
    with pytest.raises(KeyError, match=r"nowhere\.url"):
        endpoint("nowhere", "url")


def test_retries_transient_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = iter([_FakeResponse(503, reason="Busy"), _FakeResponse(200, b"ok")])
    monkeypatch.setattr(requests, "get", lambda *_a, **_k: next(responses))
    assert get("https://example.invalid/data", timeout_s=5, retry=RetryPolicy(2, 0.0)) == b"ok"


def test_client_errors_are_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def not_found(*_args: object, **_kwargs: object) -> _FakeResponse:
        calls.append(1)
        return _FakeResponse(404, reason="Not Found")

    monkeypatch.setattr(requests, "get", not_found)
    with pytest.raises(EndpointError, match="HTTP 404"):
        get("https://example.invalid/data", timeout_s=5, retry=RetryPolicy(3, 0.0))
    assert len(calls) == 1
