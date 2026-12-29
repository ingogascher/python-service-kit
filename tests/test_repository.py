"""Die gängigen Befehle der Basisklasse aller Repositories (049 S-015)."""

from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime

import pytest
from _pytest.mark import ParameterSet
from sqlalchemy import select
from sqlalchemy.exc import MultipleResultsFound
from sqlalchemy.orm import Session

from python_service_kit.database import open_database
from python_service_kit.pytest_databases import DATABASES, empty_database_on
from tests.database_support import create_notes, ids_and_titles, rows
from tests.notes_store import Notes, NumberedNote, NumberedNoteRow, NumberedNotes, StoredNote
from tests.support import result_of

VERSION = datetime(2026, 1, 1, 12, tzinfo=UTC)
FIRST = StoredNote(id="n1", version=VERSION, title="same")
SECOND = StoredNote(id="n2", title="same")
THIRD = StoredNote(id="n3", title="other")
FOURTH = StoredNote(id="n4", title="new")
REPLACED = StoredNote(id="n1", title="replaced")
ALL = [FIRST, SECOND, THIRD]


def example(
    name: str,
    command: Callable[[Notes], object],
    answer: object,
    stored: list[StoredNote],
    end: Callable[[Session], None] = Session.commit,
) -> ParameterSet:
    """Ein Befehl, seine Antwort und was danach gespeichert ist; `end` beendet die umgebende Transaktion."""
    return pytest.param(command, answer, stored, end, id=name)


@pytest.mark.parametrize("kind_of_database", DATABASES)
@pytest.mark.parametrize(
    ("command", "answer", "stored", "end"),
    [
        example("by key", lambda notes: notes.get_by_id("n1"), FIRST, ALL),
        example("by key, unknown", lambda notes: notes.get_by_id("n9"), None, ALL),
        example("by title, one", lambda notes: notes.get(title="other"), THIRD, ALL),
        example("by title, none", lambda notes: notes.get(title="none"), None, ALL),
        example("by title, two", lambda notes: notes.get(title="same"), MultipleResultsFound, ALL),
        example("all", lambda notes: notes.get_all(), ALL, ALL),
        example("count, by title", lambda notes: notes.count(title="same"), 2, ALL),
        example("count, all", lambda notes: notes.count(), 3, ALL),
        example("save, new key", lambda notes: notes.save(FOURTH), None, [*ALL, FOURTH]),
        example("save, known key", lambda notes: notes.save(REPLACED), None, [REPLACED, SECOND, THIRD]),
        example(
            "save several",
            lambda notes: notes.save_all([FOURTH, REPLACED]),
            None,
            [REPLACED, SECOND, THIRD, FOURTH],
        ),
        example(
            "save several, a new key twice",
            lambda notes: notes.save_all([StoredNote(id="n4", title="old"), FOURTH]),
            None,
            [*ALL, FOURTH],
        ),
        example("save, rolled back", lambda notes: notes.save(FOURTH), None, ALL, Session.rollback),
        example("delete", lambda notes: notes.delete("n1"), True, [SECOND, THIRD]),
        example("delete, unknown", lambda notes: notes.delete("n9"), False, ALL),
    ],
)
def test_tc_049_014_given_three_notes_when_using_an_inherited_command_then_its_answer_and_state(
    kind_of_database: str,
    command: Callable[[Notes], object],
    answer: object,
    stored: list[StoredNote],
    end: Callable[[Session], None],
) -> None:
    # given
    with empty_database_on(kind_of_database) as url:
        create_notes(url, THIRD, FIRST, SECOND)

        # when
        with closing(open_database(url)) as opened, opened.transaction() as session:
            result = result_of(lambda: command(Notes(session)))
            end(session)

        # then
        assert (type(result) if isinstance(result, Exception) else result) == answer
        assert ids_and_titles(url) == [(note.id, note.title) for note in stored]


def test_tc_049_014_given_a_table_that_numbers_itself_when_saving_without_a_key_then_it_has_one(
    url: str,
) -> None:
    # given
    create_notes(url)
    with closing(open_database(url)) as opened:
        with opened.transaction() as session:
            session.add_all([NumberedNoteRow(title=title) for title in ("same", "same", "other")])

        # when
        with opened.transaction() as session:
            result = result_of(lambda: NumberedNotes(session).save(NumberedNote(title="new")))

    # then
    assert result is None
    stored = rows(url, select(NumberedNoteRow.id, NumberedNoteRow.title).order_by(NumberedNoteRow.id))
    assert stored == [(1, "same"), (2, "same"), (3, "other"), (4, "new")]
