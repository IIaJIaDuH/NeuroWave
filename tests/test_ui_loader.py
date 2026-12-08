"""UI-02 B4: фоновый загрузчик. Без sleep: синхронизация через Event."""

from __future__ import annotations

import threading
import pytest

from neurowave.errors import ApiError, AuthError, CapabilityMissing, NetworkError
from neurowave.ui.data import PageStatus
from neurowave.ui.data.loader import Loader, LoadResult

WAIT = 5.0


@pytest.fixture
def loader():
    instance = Loader(max_workers=2)
    yield instance
    instance.close()


def _collect(loader: Loader, count: int) -> list[LoadResult]:
    """Дождаться ``count`` результатов (drain — как из Qt-таймера)."""
    results: list[LoadResult] = []
    while len(results) < count:
        results.extend(loader.drain())
        if len(results) >= count:
            break
        item = loader._results.get(timeout=WAIT)  # блокирующее ожидание без sleep
        loader._results.put(item)
    return results


def test_ready_result(loader: Loader) -> None:
    gen = loader.request("liked", lambda: [1, 2], "загрузить медиатеку")
    (result,) = _collect(loader, 1)
    assert result.key == "liked"
    assert result.generation == gen
    assert result.state.status is PageStatus.READY
    assert result.state.items == (1, 2)


def test_empty_result_uses_message(loader: Loader) -> None:
    loader.request("recent", lambda: [], "загрузить историю", empty_message="Пока пусто")
    (result,) = _collect(loader, 1)
    assert result.state.status is PageStatus.EMPTY
    assert result.state.message == "Пока пусто"


def test_stale_generation_is_dropped(loader: Loader) -> None:
    release_first = threading.Event()
    started = threading.Event()

    def slow() -> list[str]:
        started.set()
        assert release_first.wait(WAIT)
        return ["ab"]

    first = loader.request("search", slow, "найти")
    assert started.wait(WAIT)
    second = loader.request("search", lambda: ["abc"], "найти")
    assert second == first + 1
    (fresh,) = _collect(loader, 1)
    assert fresh.generation == second and fresh.state.items == ("abc",)
    release_first.set()
    # Старый ответ приходит позже — он не должен попасть в drain.
    loader._executor.shutdown(wait=True)
    assert loader.drain() == []


def test_cancel_drops_result(loader: Loader) -> None:
    gate = threading.Event()
    started = threading.Event()

    def work() -> list[int]:
        started.set()
        assert gate.wait(WAIT)
        return [1]

    loader.request("search", work, "найти")
    assert started.wait(WAIT)
    loader.cancel("search")
    gate.set()
    loader._executor.shutdown(wait=True)
    assert loader.drain() == []


def test_keys_are_independent(loader: Loader) -> None:
    loader.request("a", lambda: [1], "x")
    loader.request("b", lambda: [2], "x")
    results = {r.key: r for r in _collect(loader, 2)}
    assert results["a"].state.items == (1,)
    assert results["b"].state.items == (2,)


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (AuthError("Bearer SECRET"), PageStatus.AUTH_REQUIRED),
        (NetworkError("Bearer SECRET"), PageStatus.OFFLINE),
        (CapabilityMissing("Нет возможности"), PageStatus.UNSUPPORTED),
        (ApiError("Bearer SECRET"), PageStatus.ERROR),
        (RuntimeError("Bearer SECRET"), PageStatus.ERROR),
    ],
)
def test_error_maps_to_status(loader: Loader, error: Exception, status: PageStatus) -> None:
    def boom() -> list[int]:
        raise error

    loader.request("liked", boom, "загрузить медиатеку")
    (result,) = _collect(loader, 1)
    assert result.state.status is status
    assert "SECRET" not in repr(result.state)


def test_log_has_type_but_not_text(loader: Loader, caplog: pytest.LogCaptureFixture) -> None:
    import logging

    def boom() -> list[int]:
        raise ApiError("Bearer SECRET-TOKEN")

    with caplog.at_level(logging.DEBUG, logger="neurowave.ui.data.loader"):
        loader.request("liked", boom, "загрузить медиатеку")
        _collect(loader, 1)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "ApiError" in text
    assert "SECRET" not in text
    assert all(r.exc_info is None for r in caplog.records)


def test_request_after_close_returns_generation_without_result() -> None:
    loader = Loader()
    loader.close()
    loader.close()  # идемпотентно
    gen = loader.request("search", lambda: [1], "найти")
    assert gen == 1
    assert loader.request("search", lambda: [1], "найти") == 2
    assert loader.drain() == []


def test_max_workers_limits_parallelism() -> None:
    loader = Loader(max_workers=2)
    try:
        lock = threading.Lock()
        running = 0
        peak = 0
        two_running = threading.Event()
        release = threading.Event()

        def work() -> list[int]:
            nonlocal running, peak
            with lock:
                running += 1
                peak = max(peak, running)
                if running == 2:
                    two_running.set()
            assert release.wait(WAIT)
            with lock:
                running -= 1
            return [1]

        for i in range(4):
            loader.request(f"k{i}", work, "x")
        assert two_running.wait(WAIT)
        with lock:
            assert running == 2  # третья и четвёртая задачи ждут свободного потока
        release.set()
        assert len(_collect(loader, 4)) == 4
        assert peak == 2
    finally:
        loader.close()


def test_worker_thread_name(loader: Loader) -> None:
    names: list[str] = []

    def work() -> list[int]:
        names.append(threading.current_thread().name)
        return [1]

    loader.request("k", work, "x")
    _collect(loader, 1)
    assert names[0].startswith("neurowave-ui-load")
