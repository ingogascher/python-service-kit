"""JSON:API für einen Service mit FastAPI (Zusatz `[fastapi]`): Antworten, Fehler, Medientyp.

`install(app)` gilt für jeden Weg des Service. Verknüpfungen, Blättern und der Header `Accept` gehören nicht
dazu.
"""

from collections.abc import Iterable
from http import HTTPStatus

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

MEDIA_TYPE = "application/vnd.api+json"


class JsonApiResponse(JSONResponse):
    """Eine Antwort im Medientyp von JSON:API."""

    media_type = MEDIA_TYPE


class Resource[A: BaseModel](BaseModel):
    """Ein Objekt aus Typ, Kennung und Attributen."""

    type: str
    id: str
    attributes: A


class NewResource[A: BaseModel](BaseModel):
    """Ein Objekt in einer Anfrage; seine Kennung vergibt der Service."""

    type: str
    attributes: A


class RequestDocument[A: BaseModel](BaseModel):
    """Der Inhalt einer Anfrage: `{"data": {"type": …, "attributes": …}}`."""

    data: NewResource[A]


def document[A: BaseModel](
    data: Resource[A] | Iterable[Resource[A]], status_code: int = HTTPStatus.OK
) -> JsonApiResponse:
    """Die Antwort mit einem Objekt oder einer Liste; fehlende Werte stehen nicht darin."""
    raise NotImplementedError("document")


def install(app: FastAPI, unavailable: Iterable[type[Exception]] = ()) -> None:
    """Jeder Fehler der App in der Form von JSON:API; Ausnahmen aus `unavailable` antworten 503.

    Einen unerwarteten Fehler loggt der Webserver; in der Antwort steht nur, dass es ihn gab.
    """
    raise NotImplementedError("install")
