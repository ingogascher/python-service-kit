"""Zugriff auf die Datenbank eines Service (Zusatz `[database]`): Basisklasse der Repositories."""

from pydantic import BaseModel
from sqlalchemy.orm import DeclarativeBase, Session


class Repository[Row: DeclarativeBase, Model: BaseModel, Key]:
    """Die gängigen Befehle zu einer Tabelle; hinein und heraus kommen nur Modelle.

    Ein Service leitet ab, nennt Tabelle und Modell und ergänzt seine fachlichen Abfragen:

        class Notes(Repository[NoteRow, Note, str]):
            table = NoteRow
            model = Note

    Es arbeitet in der Transaktion der übergebenen Sitzung; öffnen und bestätigen muss sie der Ablauf.
    """

    table: type[Row]
    model: type[Model]

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, key: Key) -> Model | None:
        """Das Modell unter diesem Schlüssel."""
        raise NotImplementedError

    def get(self, **fields: object) -> Model | None:
        """Das eine Modell mit diesen Feldwerten; passen mehrere, wirft es `MultipleResultsFound`."""
        raise NotImplementedError

    def get_all(self) -> list[Model]:
        """Alle, nach Schlüssel geordnet."""
        raise NotImplementedError

    def save(self, model: Model) -> None:
        """Legt das Modell an oder ersetzt das unter demselben Schlüssel."""
        raise NotImplementedError

    def delete(self, key: Key) -> bool:
        """Löscht, was unter diesem Schlüssel steht; ob dort etwas stand."""
        raise NotImplementedError
