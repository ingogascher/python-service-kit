"""Wartezeiten zwischen den Versuchen (003 S-011)."""

from datetime import timedelta

import pytest

from python_service_kit.messaging.events import RetryPlan
from tests.support import result_of


@pytest.mark.parametrize(("attempt", "seconds"), [(2, 30), (3, 60), (4, 120), (5, 240), (6, None)])
def test_tc_003_015_given_the_default_plan_when_asking_for_the_wait_then_doubled_each_time(
    attempt: int, seconds: int | None
) -> None:
    # given
    plan = RetryPlan()

    # when
    wait = result_of(lambda: plan.delay(attempt))

    # then
    assert wait == (None if seconds is None else timedelta(seconds=seconds))
