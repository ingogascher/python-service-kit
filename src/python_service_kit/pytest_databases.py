"""Jeder Test auf SQLite und auf PostgreSQL (Zusatz `[database]`; pytest bringt der Service mit).

In `tests/conftest.py` einbinden: `kind_of_database` und `empty_url`. Beispiele mit PostgreSQL tragen den
Marker `postgres` und brauchen `TEST_DATABASE_URL`.
"""

import os
from collections.abc import Iterator
from contextlib import AbstractContextManager

import pytest
from _pytest.mark import ParameterSet

from python_service_kit.testing import empty_database

SQLITE, POSTGRES = "sqlite", "postgres"
DATABASES = [pytest.param(SQLITE), pytest.param(POSTGRES, marks=pytest.mark.postgres)]
# Für die wenigen Tests, die nur Postgres kann: gleichzeitige Zugriffe, Ausfall, gescheiterte Migration.
only_postgres = pytest.mark.parametrize("kind_of_database", DATABASES[1:], indirect=True)


def on_postgres(*values: object, id: str) -> ParameterSet:
    """Ein Beispiel nur für Postgres; der erste Wert ist `kind_of_database`."""
    return pytest.param(POSTGRES, *values, marks=pytest.mark.postgres, id=f"{POSTGRES}, {id}")


def on_both(*values: object, id: str) -> list[ParameterSet]:
    """Ein Beispiel für jede Datenbank; der erste Wert ist `kind_of_database`."""
    return [pytest.param(SQLITE, *values, id=f"{SQLITE}, {id}"), on_postgres(*values, id=id)]


def empty_database_on(kind_of_database: str) -> AbstractContextManager[str]:
    """Die Adresse einer neuen, leeren Datenbank dieser Art."""
    return empty_database(os.environ["TEST_DATABASE_URL"] if kind_of_database == POSTGRES else "")


@pytest.fixture(params=DATABASES)
def kind_of_database(request: pytest.FixtureRequest) -> str:
    """Die Art der Datenbank, einmal jede."""
    return str(request.param)


@pytest.fixture
def empty_url(kind_of_database: str) -> Iterator[str]:
    """Die Adresse einer leeren Datenbank nur für diesen Test."""
    with empty_database_on(kind_of_database) as url:
        yield url
