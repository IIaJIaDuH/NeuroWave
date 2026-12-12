"""Debouncer с фейковыми часами: без Qt, без сети, без sleep."""

from __future__ import annotations

from neurowave.ui.data import Debouncer


class FakeClock:
    """Часы, которые двигает тест."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make(delay: float = 0.5) -> tuple[Debouncer, FakeClock]:
    clock = FakeClock()
    return Debouncer(delay=delay, clock=clock), clock


def test_nothing_pushed_is_not_due() -> None:
    debouncer, clock = _make()
    clock.advance(10)
    assert debouncer.due() is None


def test_value_not_due_before_delay() -> None:
    debouncer, clock = _make(0.5)
    debouncer.push("ab")
    clock.advance(0.25)
    assert debouncer.due() is None


def test_value_due_exactly_at_delay() -> None:
    debouncer, clock = _make(0.5)
    debouncer.push("ab")
    clock.advance(0.5)
    assert debouncer.due() == "ab"


def test_value_is_issued_only_once() -> None:
    debouncer, clock = _make()
    debouncer.push("ab")
    clock.advance(1)
    assert debouncer.due() == "ab"
    assert debouncer.due() is None


def test_fast_pushes_yield_only_the_last_value() -> None:
    debouncer, clock = _make(0.5)
    debouncer.push("a")
    clock.advance(0.25)
    debouncer.push("ab")
    clock.advance(0.25)
    debouncer.push("abc")
    clock.advance(0.25)
    assert debouncer.due() is None
    clock.advance(0.25)
    assert debouncer.due() == "abc"
    assert debouncer.due() is None


def test_each_push_restarts_the_timer() -> None:
    debouncer, clock = _make(0.5)
    debouncer.push("a")
    clock.advance(0.25)
    debouncer.push("ab")
    clock.advance(0.25)
    # От первого push прошло 0.5 с, но таймер сброшен вторым.
    assert debouncer.due() is None
    clock.advance(0.25)
    assert debouncer.due() == "ab"


def test_value_is_stripped() -> None:
    debouncer, clock = _make()
    debouncer.push("  ab  ")
    clock.advance(1)
    assert debouncer.due() == "ab"


def test_empty_string_is_issued() -> None:
    debouncer, clock = _make()
    debouncer.push("")
    clock.advance(1)
    assert debouncer.due() == ""


def test_whitespace_only_is_issued_as_empty_string() -> None:
    debouncer, clock = _make()
    debouncer.push("   ")
    clock.advance(1)
    assert debouncer.due() == ""


def test_same_value_twice_in_a_row_is_not_reissued() -> None:
    debouncer, clock = _make()
    debouncer.push("ab")
    clock.advance(1)
    assert debouncer.due() == "ab"
    debouncer.push("ab")
    clock.advance(1)
    assert debouncer.due() is None


def test_same_value_after_a_different_one_is_issued_again() -> None:
    debouncer, clock = _make()
    debouncer.push("ab")
    clock.advance(1)
    assert debouncer.due() == "ab"
    debouncer.push("abc")
    clock.advance(1)
    assert debouncer.due() == "abc"
    debouncer.push("ab")
    clock.advance(1)
    assert debouncer.due() == "ab"


def test_pending_value_equal_to_last_issued_is_dropped() -> None:
    debouncer, clock = _make()
    debouncer.push("ab")
    clock.advance(1)
    assert debouncer.due() == "ab"
    # Пользователь набрал лишнее и стёр его до уже показанного запроса.
    debouncer.push("abc")
    clock.advance(0.1)
    debouncer.push("ab")
    clock.advance(1)
    assert debouncer.due() is None
    assert debouncer.due() is None


def test_cancel_drops_pending_value() -> None:
    debouncer, clock = _make()
    debouncer.push("ab")
    debouncer.cancel()
    clock.advance(1)
    assert debouncer.due() is None


def test_cancel_keeps_last_issued_value_in_memory() -> None:
    debouncer, clock = _make()
    debouncer.push("ab")
    clock.advance(1)
    assert debouncer.due() == "ab"
    debouncer.push("ab")
    debouncer.cancel()
    clock.advance(1)
    assert debouncer.due() is None


def test_push_after_cancel_works_again() -> None:
    debouncer, clock = _make()
    debouncer.push("ab")
    debouncer.cancel()
    debouncer.push("abc")
    clock.advance(1)
    assert debouncer.due() == "abc"


def test_default_delay_is_300_ms() -> None:
    clock = FakeClock(0.0)
    debouncer = Debouncer(clock=clock)
    debouncer.push("ab")
    clock.advance(0.2)
    assert debouncer.due() is None
    clock.advance(0.1)
    assert debouncer.due() == "ab"


def test_default_clock_is_monotonic_and_does_not_fail_without_push() -> None:
    debouncer = Debouncer()
    assert debouncer.due() is None
    debouncer.cancel()
