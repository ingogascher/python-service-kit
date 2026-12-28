"""Die Kette der Migrationen: dieselbe beim Anwenden (`database`) und in der Übersicht (`overview`)."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from alembic.runtime.migration import MigrationStep, RevisionStep
from alembic.script import ScriptDirectory
from alembic.script.revision import RevisionError
from alembic.util import CommandError


class BrokenChain(Exception):
    """Die Kette ist nicht eindeutig oder nicht lesbar."""


class Chain:
    """Migrationen in ihrer Reihenfolge: Jede nennt ihre Vorgängerin."""

    def __init__(self, scripts: ScriptDirectory) -> None:
        self._scripts = scripts

    def files(self) -> list[Path]:
        """Ihre Dateien, die erste zuerst."""
        return [Path(revision.path) for revision in self._scripts.walk_revisions()][::-1]

    def steps_after(self, applied: Sequence[str]) -> list[RevisionStep]:
        """Was nach diesen, schon angewandten noch kommt."""
        with _named():
            missing = list(self._scripts.iterate_revisions("head", tuple(applied), implicit_base=True))
        return [
            MigrationStep.upgrade_from_script(self._scripts.revision_map, revision)
            for revision in reversed(missing)
        ]


def read_chain(directory: Path) -> Chain:
    """Liest die Migrationen des Verzeichnisses; wirft `BrokenChain`, wenn sie keine Kette sind."""
    with _named():
        scripts = ScriptDirectory(str(directory), version_locations=[str(directory)])
        scripts.get_current_head()  # wirft bei zwei Enden
    return Chain(scripts)


@contextmanager
def _named() -> Iterator[None]:
    try:
        yield
    except (CommandError, RevisionError) as error:
        raise BrokenChain(f"migrations: {error}") from error
