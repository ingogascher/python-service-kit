"""Fragt ein Sprachmodell über das Gateway, das in einem Projekt als einziges Anbieter und Modelle kennt.

Nur für die LLM-Services eines Service: Prompt, Form der Antwort und ihre Prüfung liegen dort.
"""

from typing import Literal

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
        raise NotImplementedError
