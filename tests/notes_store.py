"""Die Notizen des Beispiel-Service in der Datenbank: Tabelle, Modell und Repository."""

from datetime import datetime

from pydantic import AwareDatetime, BaseModel
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from python_service_kit.database import UtcDateTime
from python_service_kit.repository import Repository


class Base(DeclarativeBase):
    """Die Tabellen des Beispiel-Service."""


class NoteRow(Base):
    """Eine gespeicherte Notiz."""

    __tablename__ = "note"

    id: Mapped[str] = mapped_column(primary_key=True)
    version: Mapped[datetime | None] = mapped_column(UtcDateTime)
    title: Mapped[str | None]


class StoredNote(BaseModel):
    """Eine Notiz, wie sie gespeichert ist."""

    id: str
    version: AwareDatetime | None = None
    title: str | None = None


class Notes(Repository[NoteRow, StoredNote, str]):
    """Alle Notizen."""

    table = NoteRow
    model = StoredNote
