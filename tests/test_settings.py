"""Einstellungen beim Start (003 S-002)."""

from datetime import timedelta

import pytest

from python_service_kit.messaging import connection
from python_service_kit.settings import InvalidSettings, Settings
from tests.support import result_of

COMPLETE = {
    "RABBITMQ_URL": "amqp://rabbitmq:5672/",
    "RABBITMQ_USER": "notes-service",
    "RABBITMQ_PASSWORD": "hidden-value",
    "RABBITMQ_RETRY_INTERVAL": "1m30s",
}


def RabbitConfig(url: str, user: str, password: str, retry_interval: timedelta) -> connection.RabbitConfig:
    """Der erwartete Zugang; die Klasse selbst nimmt nur benannte Angaben."""
    return connection.RabbitConfig(url=url, user=user, password=password, retry_interval=retry_interval)


def test_tc_003_003_given_every_setting_when_reading_then_values() -> None:
    # given
    settings = Settings(COMPLETE)

    # when
    config = connection.RabbitConfig.from_settings(settings)

    # then
    settings.check()
    assert config == RabbitConfig(
        "amqp://rabbitmq:5672/", "notes-service", "hidden-value", timedelta(minutes=1, seconds=30)
    )


@pytest.mark.parametrize(
    ("changed", "named"),
    [
        pytest.param(
            {"RABBITMQ_USER": None, "RABBITMQ_PASSWORD": None}, ["USER", "PASSWORD"], id="two missing"
        ),
        pytest.param(
            {"RABBITMQ_USER": "", "RABBITMQ_RETRY_INTERVAL": "17 apples"},
            ["USER", "RETRY_INTERVAL"],
            id="empty, no duration",
        ),
        pytest.param(
            {"RABBITMQ_URL": "amqp://me:hidden-value@rabbitmq/"}, ["URL"], id="credentials in the address"
        ),
        pytest.param({"RABBITMQ_URL": "amqp://rabbitmq:abc/"}, ["URL"], id="port is no number"),
        pytest.param({"RABBITMQ_URL": "amqp://rabbitmq:5672/?foo=1"}, ["URL"], id="address with a query"),
    ],
)
def test_tc_003_003_given_wrong_settings_when_checking_then_every_variable_is_named_without_its_value(
    changed: dict[str, str | None], named: list[str]
) -> None:
    # given
    settings = Settings({name: value for name, value in (COMPLETE | changed).items() if value is not None})
    connection.RabbitConfig.from_settings(settings)

    # when
    result = result_of(settings.check)

    # then
    assert isinstance(result, InvalidSettings)
    assert [name for name in COMPLETE if name in str(result)] == [
        name for name in COMPLETE if name.removeprefix("RABBITMQ_") in named
    ]
    assert not any(value and value in str(result) for value in ("hidden-value", "17 apples"))


def test_tc_003_003_given_no_address_when_there_is_a_default_then_the_default() -> None:
    # given
    settings = Settings({})

    # when
    address = settings.address("SOURCE_URL", "https", default="https://example.org/api")

    # then
    settings.check()
    assert address == "https://example.org/api"
