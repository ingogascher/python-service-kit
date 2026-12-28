"""Numbers several slices show."""

from shared.database import Customers


def customers_of_today() -> list[str]:
    return [str(Customers().count())]
