"""Zugriff auf die Datenbank eines Service (Zusatz `[database]`): Basisklasse des Repositorys einer Entity.

Eines für ein Aggregate aus mehreren Tabellen oder nur zum Lesen gestaltet der Service frei, ohne sie.
"""

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from pydantic import BaseModel
from sqlalchemy import JSON, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapper

from python_service_kit.database import Transaction

# So oft beginnt das Speichern neu, wenn ein anderer denselben Schlüssel gerade angelegt oder gelöscht hat.
_ROUNDS = 3


class Repository[Row: DeclarativeBase, Model: BaseModel, Key]:
    """Die gängigen Befehle zu einer Tabelle; hinein und heraus kommen nur Modelle.

    Ein Service leitet ab, nennt Tabelle und Modell und ergänzt seine fachlichen Abfragen:

        class Notes(Repository[NoteRow, Note, str]):
            table = NoteRow
            model = Note

    Jedes Feld des Modells ist eine gleichnamige Spalte; heißt oder liegt es anders, überschreibt der Service
    `_model_of` und `_values_of`. Der Schlüssel ist der Primärschlüssel, ein zusammengesetzter ein Tupel.
    Es arbeitet in der übergebenen Transaktion; öffnen und bestätigen muss sie der Ablauf
    (`with database.transaction() as session:`).
    """

    table: type[Row]
    model: type[Model]
    # Die Spalte, an der `keep_newest` erkennt, welcher Stand der neuere ist.
    version = "version"

    def __init__(self, session: Transaction) -> None:
        self._session = session

    def get_by_id(self, key: Key) -> Model | None:
        """Das Modell unter diesem Schlüssel."""
        row = self._session.get(self.table, key)
        return None if row is None else self._model_of(row)

    def get(self, **fields: object) -> Model | None:
        """Das eine Modell mit diesen Feldwerten; passen mehrere, wirft es `MultipleResultsFound`."""
        row = self._session.scalars(select(self.table).filter_by(**fields)).one_or_none()
        return None if row is None else self._model_of(row)

    def get_all(self) -> list[Model]:
        """Alle, nach Schlüssel geordnet."""
        ordered = select(self.table).order_by(*self._mapper().primary_key)
        return [self._model_of(row) for row in self._session.scalars(ordered)]

    def save(self, model: Model) -> None:
        """Legt das Modell an oder ersetzt das unter demselben Schlüssel."""
        self._store(model, lambda _: True)

    def save_all(self, models: Iterable[Model]) -> None:
        """Wie `save` für jedes, mit wenigen Abfragen."""
        raise NotImplementedError

    def keep_newest(self, model: Model) -> bool:
        """Speichert das Modell, wenn unter seinem Schlüssel kein neueres steht; ob es gespeichert wurde.

        Doppelte, verspätete und vertauschte Events schaden so nicht; ein gleich alter Stand wird übernommen.
        """
        received = getattr(model, self.version)

        def is_not_newer(row: Row) -> bool:
            stored = getattr(row, self.version)
            return stored is None or stored <= received

        return self._store(model, is_not_newer)

    def delete(self, key: Key) -> bool:
        """Löscht, was unter diesem Schlüssel steht; ob dort etwas stand."""
        row = self._locked(key)
        if row is None:
            return False
        self._session.delete(row)
        self._session.flush()
        return True

    def _model_of(self, row: Row) -> Model:
        """Das geprüfte Modell zu einer Zeile."""
        return self.model.model_validate({name: getattr(row, name) for name in self.model.model_fields})

    def _values_of(self, model: Model) -> Mapping[str, object]:
        """Die Werte der Spalten zu einem Modell; eine JSON-Spalte bekommt nur, was JSON kennt."""
        values, as_json = model.model_dump(), model.model_dump(mode="json")
        columns = self._mapper().columns
        return {
            name: as_json[name] if isinstance(columns[name].type, JSON) else value
            for name, value in values.items()
        }

    def _store(self, model: Model, replaces: Callable[[Row], bool]) -> bool:
        """Ersetzt die Zeile, wenn sie nach `replaces` weichen darf, und legt sie an, wenn es keine gibt.

        Legt ein anderer denselben Schlüssel gleichzeitig an, wartet das Einfügen auf ihn und scheitert dann:
        In der nächsten Runde steht seine Zeile da.
        """
        values = self._values_of(model)
        mapper = self._mapper()
        key: Any = tuple(values[mapper.get_property_by_column(column).key] for column in mapper.primary_key)
        collisions = 0
        while (row := self._locked(key)) is None:
            try:
                with self._session.begin_nested():
                    self._session.add(self.table(**values))
                return True
            except IntegrityError:
                collisions += 1
                if collisions == _ROUNDS:
                    raise
        return self._replace(row, values, replaces)

    def _replace(self, row: Row, values: Mapping[str, object], replaces: Callable[[Row], bool]) -> bool:
        if not replaces(row):
            return False
        for name, value in values.items():
            setattr(row, name, value)
        self._session.flush()
        return True

    def _locked(self, key: Key) -> Row | None:
        """Die Zeile, wie sie jetzt gespeichert ist; bis zum Ende der Transaktion ändert sie kein anderer."""
        return self._session.get(self.table, key, with_for_update=True, populate_existing=True)

    def _mapper(self) -> Mapper[Row]:
        return inspect(self.table)
