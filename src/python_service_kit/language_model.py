"""Fragt ein Sprachmodell über das Gateway, das in einem Projekt als einziges Anbieter und Modelle kennt.

Nur für die LLM-Services eines Service: Prompt, Form der Antwort und ihre Prüfung liegen dort.
"""

import urllib.request
from http import HTTPStatus
from http.client import HTTPException
from typing import Literal
from urllib.error import HTTPError

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from python_service_kit.attempts import Attempts

# Eine Antwort dauert bis zu zwei Minuten; das Gateway bricht selbst ab und antwortet dann noch.
ANSWER_TIMEOUT_SECONDS = 130.0
# So heißt es im Log einer Wiederholung.
_SYSTEM = "language model"
# Niemand hat dem Gateway gesagt, welches Modell es fragen soll; das ändert sich nicht in Sekunden.
_NOT_CONFIGURED = "not_configured"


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
    """Gerade ist nichts zu bekommen, eine spätere Anfrage kann gelingen. `is_outage`: schon in Sekunden."""

    def __init__(self, code: str, *, is_outage: bool = True) -> None:
        super().__init__(code)
        self.is_outage = is_outage


class QuestionRejected(LanguageModelError):
    """Auf diese Anfrage gibt es keine brauchbare Antwort."""


class LanguageModel:
    """Das Gateway unter dieser Adresse. Mit `attempts` wird es bei einem Ausfall noch zweimal gefragt: nur
    für Arbeit, auf die niemand wartet.
    """

    def __init__(self, address: str, attempts: Attempts | None = None) -> None:
        self._address = f"{address.rstrip('/')}/answers"
        self._attempts = attempts

    def answer(self, question: Question) -> JsonValue:
        """Die Daten der Antwort, noch ungeprüft; sonst `LanguageModelUnavailable` oder `QuestionRejected`.
        Ohne `attempts` fragt es genau einmal, jede Anfrage kostet Geld.
        """
        turn = self._attempts.at(_SYSTEM) if self._attempts else None
        while True:
            try:
                return self._ask(question)
            except LanguageModelUnavailable as error:
                if turn is None or not error.is_outage or not turn.goes_on(error.code):
                    raise

    def _ask(self, question: Question) -> JsonValue:
        request = urllib.request.Request(  # noqa: S310 — die Adresse kommt aus der Einstellung des Service
            self._address,
            data=question.model_dump_json().encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=ANSWER_TIMEOUT_SECONDS) as response:  # noqa: S310
                return _Answer.model_validate_json(response.read()).data
        except HTTPError as error:
            raise _failure(error) from error
        except ValueError as error:  # auch der Fehler von Pydantic
            raise LanguageModelUnavailable("no usable answer", is_outage=False) from error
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
        code = f"status {error.code}"
    else:
        if error.code in (HTTPStatus.BAD_REQUEST, HTTPStatus.UNPROCESSABLE_CONTENT):
            return QuestionRejected(code)
    is_outage = error.code >= HTTPStatus.INTERNAL_SERVER_ERROR and code != _NOT_CONFIGURED
    return LanguageModelUnavailable(code, is_outage=is_outage)
