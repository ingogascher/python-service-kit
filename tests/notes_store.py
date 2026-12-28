"""Die Notizen des Beispiel-Service in der Datenbank: Tabelle, Modell und Repository."""

from datetime import datetime

from pydantic import AwareDatetime, BaseModel
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from python_service_kit.database import COLUMN_TYPES
from python_service_kit.repository import Repository


class Base(DeclarativeBase):
    """Die Tabellen des Beispiel-Service."""

    type_annotation_map = COLUMN_TYPES


class NoteRow(Base):
    """Eine gespeicherte Notiz."""

    __tablename__ = "note"

    id: Mapped[str] = mapped_column(primary_key=True)
    version: Mapped[datetime | None]
    title: Mapped[str | None]


class StoredNote(BaseModel):
    """Eine Notiz, wie sie gespeichert ist."""

    id: str
    version: AwareDatetime | None = None
    title: str | None = None


class NumberedNoteRow(Base):
    """Eine Notiz, deren Schlüssel die Datenbank vergibt."""

    __tablename__ = "numbered_note"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str]


class NumberedNote(BaseModel):
    """Eine Notiz, ohne Schlüssel, solange sie nicht gespeichert ist."""

    id: int | None = None
    title: str


class Notes(Repository[NoteRow, StoredNote, str]):
    """Alle Notizen."""

    table = NoteRow
    model = StoredNote


class NumberedNotes(Repository[NumberedNoteRow, NumberedNote, int]):
    """Alle Notizen, deren Schlüssel die Datenbank vergibt."""

    table = NumberedNoteRow
    model = NumberedNote
