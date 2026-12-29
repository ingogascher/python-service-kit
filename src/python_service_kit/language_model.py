"""Fragt ein Sprachmodell über das Gateway, das in einem Projekt als einziges Anbieter und Modelle kennt.

Nur für die LLM-Services eines Service: Prompt, Form der Antwort und ihre Prüfung liegen dort.
"""

import urllib.request
from http import HTTPStatus
from http.client import HTTPException
from typing import Literal
from urllib.error import HTTPError

from pydantic import BaseModel, ConfigDict, Field, JsonValue

# Eine Antwort dauert bis zu zwei Minuten; das Gateway bricht selbst ab und antwortet dann noch.
ANSWER_TIMEOUT_SECONDS = 130.0


class Question(BaseModel, frozen=True):
    """Eine Aufgabe für das Modell. Fremder Inhalt gehört in `text`, nie in `instruction`.

    `answer_schema`: JSON Schema der verlangten Antwort, mit einem Objekt als Wurzel.
    """

    model_config = ConfigDict(serialize_by_alias=True)

    level: Literal["light", "heavy"]
    instruction: str = Field(min_length=1)
    text: str = Field(pattern=r"\S")
    answer_schema: dict[str, JsonValue] = Field(serialization_alias="schema")


class LanguageModelError(Exception):
    """Keine Antwort; `code` sagt, warum."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class LanguageModelUnavailable(LanguageModelError):
    """Gerade ist nichts zu bekommen, eine spätere Anfrage kann gelingen."""


class QuestionRejected(LanguageModelError):
    """Auf diese Anfrage gibt es keine brauchbare Antwort."""


class LanguageModel:
    """Das Gateway unter dieser Adresse."""

    def __init__(self, address: str, timeout_seconds: float = ANSWER_TIMEOUT_SECONDS) -> None:
        self._address = f"{address.rstrip('/')}/answers"
        self._timeout_seconds = timeout_seconds

    def answer(self, question: Question) -> JsonValue:
        """Die Daten der Antwort, noch ungeprüft; sonst `LanguageModelUnavailable` oder `QuestionRejected`.
        Fragt genau einmal, jede Anfrage kostet Geld.
        """
        request = urllib.request.Request(  # noqa: S310 — die Adresse kommt aus der Einstellung des Service
            self._address,
            data=question.model_dump_json().encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_seconds) as response:  # noqa: S310
                return _Answer.model_validate_json(response.read()).data
        except HTTPError as error:
            raise _failure(error) from error
        except ValueError as error:  # auch der Fehler von Pydantic
            raise LanguageModelUnavailable("no usable answer") from error
        except (OSError, HTTPException) as error:
            raise LanguageModelUnavailable("not reachable") from error


class _Answer(BaseModel, frozen=True):
    data: JsonValue


class _Refusal(BaseModel, frozen=True):
    code: str


def _failure(error: HTTPError) -> LanguageModelError:
    """Nur der Code des Gateways; seine Meldung kann Inhalt der Anfrage nennen und gehört in kein Log."""
    try:
        code = _Refusal.model_validate_json(error.read()).code
    except OSError, HTTPException, ValueError:
        return LanguageModelUnavailable(f"status {error.code}")
    rejected = error.code in (HTTPStatus.BAD_REQUEST, HTTPStatus.UNPROCESSABLE_CONTENT)
    return QuestionRejected(code) if rejected else LanguageModelUnavailable(code)
