"""Der Ersatz für einen anderen Service hält dessen Vertrag (052, wie 003 S-016)."""

import urllib.request
from urllib.error import HTTPError

import pytest
from pydantic import JsonValue

from python_service_kit.contracts import Contracts
from python_service_kit.fake_service import FakeAnswer, FakeService
from tests.test_contracts import REPOSITORY


@pytest.mark.parametrize(
    ("asked", "content", "status", "violations"),
    [
        pytest.param("/shared", {"title": "Milk"}, 200, 0, id="follows the contract"),
        pytest.param("/unknown", {"title": "Milk"}, 500, 1, id="unknown way"),
        pytest.param("/shared", {"title": 1}, 500, 1, id="answer of another form"),
    ],
)
def test_tc_003_019_given_a_fake_service_when_asking_then_it_keeps_the_contract(
    asked: str, content: JsonValue, status: int, violations: int
) -> None:
    # given
    answer = FakeAnswer(status=200, content=content)
    with FakeService(Contracts(REPOSITORY), "ways-service", lambda *_: answer) as service:
        # when
        try:
            answered = urllib.request.urlopen(f"{service.url}{asked}").status  # noqa: S310
        except HTTPError as error:
            answered = error.code

    # then
    assert (answered, len(service.violations)) == (status, violations)
