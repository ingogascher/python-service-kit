"""Access to the service's own PostgreSQL."""

import os

import psycopg


def execute(statement: str, value: str) -> list[str]:
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        return [str(row) for row in connection.execute(statement.encode(), (value,))]
