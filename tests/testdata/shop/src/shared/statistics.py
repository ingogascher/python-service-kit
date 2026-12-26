"""Numbers several slices show."""

from shared.database import execute


def customers_of_today() -> list[str]:
    return execute("SELECT count(*) FROM customers", "")
