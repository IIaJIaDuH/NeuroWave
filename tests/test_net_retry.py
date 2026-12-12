"""Общая политика повторов и HTTP-транспорт (WO-10b)."""

from __future__ import annotations

import random
import urllib.error
import urllib.request

import pytest

from neurowave.errors import ApiError, NetworkError
from neurowave.net.http import HttpResponse, UrllibTransport
from neurowave.net.retry import RetryPolicy, is_transient_status, parse_retry_after


def make_budget(policy: RetryPolicy, rng=None):
    sleeps: list[float] = []
    return policy.budget(sleeps.append, rng or random.Random(0)), sleeps


class ZeroRng:
    def uniform(self, a, b):
        return 0.0


def test_transient_statuses() -> None:
    assert is_transient_status(429)
    assert is_transient_status(500) and is_transient_status(599)
    assert not is_transient_status(404)
    assert not is_transient_status(401)
    assert not is_transient_status(200)


def test_wait_false_on_last_attempt_and_does_not_sleep() -> None:
    budget, sleeps = make_budget(RetryPolicy(retries=3))
    assert budget.wait(3) is False
    assert sleeps == []


def test_delays_double_with_bounded_jitter() -> None:
    budget, sleeps = make_budget(RetryPolicy(retries=5, backoff=0.5))
    assert budget.wait(1) and budget.wait(2)
    assert 0.5 <= sleeps[0] <= 0.5 * 1.2
    assert 1.0 <= sleeps[1] <= 1.0 * 1.2

    exact, exact_sleeps = make_budget(RetryPolicy(retries=5, backoff=0.5), ZeroRng())
    exact.wait(1)
    exact.wait(2)
    assert exact_sleeps == [0.5, 1.0]
    assert exact.waited == 1.5


def test_total_wait_never_exceeds_limit() -> None:
    budget, sleeps = make_budget(RetryPolicy(retries=10, backoff=10.0))
    assert budget.wait(1) is False
    assert sleeps == []

    budget, sleeps = make_budget(RetryPolicy(retries=10, backoff=0.5))
    attempt = 1
    while budget.wait(attempt):
        attempt += 1
    assert sum(sleeps) <= 4.0
    assert budget.waited == pytest.approx(sum(sleeps))


def test_retry_after_replaces_backoff() -> None:
    budget, sleeps = make_budget(RetryPolicy(retries=3, backoff=0.5))
    assert budget.wait(1, retry_after=2.0) is True
    assert sleeps == [2.0]


def test_too_large_retry_after_refuses_without_sleep() -> None:
    budget, sleeps = make_budget(RetryPolicy(retries=3))
    assert budget.wait(1, retry_after=30.0) is False
    assert sleeps == []


@pytest.mark.parametrize(
    "headers,expected",
    [
        ({"Retry-After": "2"}, 2.0),
        ({"retry-after": "2"}, 2.0),
        ({"RETRY-AFTER": " 1.5 "}, 1.5),
        ({"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}, None),
        ({"Retry-After": "-1"}, None),
        ({}, None),
    ],
)
def test_parse_retry_after(headers, expected) -> None:
    assert parse_retry_after(headers) == expected


def test_http_response_bad_json_names_service() -> None:
    class Demo(HttpResponse):
        service = "Демо"

    with pytest.raises(ApiError) as exc:
        Demo(status=200, body=b"{oops").json()
    assert "Демо вернул некорректный JSON" in str(exc.value)
    assert Demo(status=204).json() is None


def test_http_response_header_is_case_insensitive() -> None:
    response = HttpResponse(status=302, headers={"LoCaTiOn": "https://x/y"})
    assert response.header("location") == "https://x/y"
    assert response.header("missing") is None


def test_transport_maps_url_error_to_network_error(monkeypatch) -> None:
    def boom(*args, **kwargs):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(NetworkError):
        UrllibTransport().request("GET", "https://example.test/x", {}, None, 1.0)


def test_transport_returns_http_error_as_response(monkeypatch) -> None:
    import io

    def fail(*args, **kwargs):
        raise urllib.error.HTTPError(
            "https://example.test/x", 503, "busy", {"Retry-After": "1"}, io.BytesIO(b"err")
        )

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    response = UrllibTransport().request("GET", "https://example.test/x", {}, None, 1.0)
    assert response.status == 503
    assert response.header("retry-after") == "1"


def test_transport_closes_http_error_body_stream(monkeypatch) -> None:
    """HTTPError держит сокет в fp: после чтения тела он должен быть закрыт."""
    import io

    body = io.BytesIO(b"err")
    keep: list[urllib.error.HTTPError] = []  # исключение живо: закрытие не должно зависеть от сборщика мусора

    def fail(*args, **kwargs):
        error = urllib.error.HTTPError("https://example.test/x", 500, "boom", {}, body)
        keep.append(error)
        raise error

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    response = UrllibTransport().request("GET", "https://example.test/x", {}, None, 1.0)
    assert response.status == 500
    assert body.closed
