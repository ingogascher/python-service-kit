"""Der Thread im Hintergrund arbeitet bis zum Ende des Service weiter, auch nach einem Fehler."""

import logging
from collections.abc import Callable
from threading import Event
from typing import override

import pytest

from python_service_kit.clock import SystemClock
from python_service_kit.worker import Worker

# Beendet nur einen Test, der sonst nie endete.
PATIENCE = 5.0


class HurryingClock(SystemClock):
    """Wartet nie wirklich und merkt sich, wie lange es hätte sein sollen; nach zwei Malen steht sie still."""

    def __init__(self) -> None:
        super().__init__()
        self.waited: list[float] = []
        self.is_through = Event()

    @override
    def wait(self, seconds: float) -> None:
        self.waited.append(seconds)
        if len(self.waited) == 2:
            self.is_through.set()
            super().wait(PATIENCE)
        super().wait(0)


def nothing_to_do() -> float:
    return 1_000_000.0


def database_away() -> float:
    raise ConnectionError


def broken() -> float:
    raise RuntimeError


@pytest.mark.parametrize(
    ("work", "expected_wait", "expected_levels"),
    [
        pytest.param(nothing_to_do, 3600.0, set(), id="nothing to do for days"),
        pytest.param(database_away, 60.0, {logging.WARNING}, id="expected error"),
        pytest.param(broken, 60.0, {logging.ERROR}, id="unexpected error"),
    ],
)
def test_given_work_when_the_worker_runs_then_it_goes_on_until_stopped(
    caplog: pytest.LogCaptureFixture,
    work: Callable[[], float],
    expected_wait: float,
    expected_levels: set[int],
) -> None:
    # given
    clock = HurryingClock()
    worker = Worker(work, clock, expected=(ConnectionError,))

    # when
    worker.start()
    was_through = clock.is_through.wait(PATIENCE)
    worker.stop()

    # then
    assert was_through
    assert clock.waited == [expected_wait] * 2
    assert {record.levelno for record in caplog.records} == expected_levels
