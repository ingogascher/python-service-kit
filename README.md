# python-service-kit

Python-Paket `python-service-kit` (Import `python_service_kit`) mit den Bausteinen der Python-Services aus den
Microservice-Projekten von `my-claude-template` — das Python-Gegenstück zu `go-service-kit` und `php-service-kit`.
Lizenz: MIT (`LICENSE`).

| Baustein | Modul | Zusatz |
|---|---|---|
| Token-Prüfung mit den Schlüsseln des Auth-Service | `auth`, `jwks` | keiner |
| Einstellungen aus der Umgebung | `settings` | keiner |
| FastAPI: angemeldeter Benutzer und Rollen, Gesundheit, JSON:API | `fastapi`, `health`, `jsonapi`, `plain_json` | `[fastapi]` |
| Logs nach dem Log-Vertrag | `logs` | `[logs]` |
| Datenbank über SQLAlchemy: Verbindungen, Repositories, Migrationen, Testdaten | `database`, `repository`, `seeding`, `testing` | `[database]` und der Treiber |
| Antworten fremder Quellen merken, in Redis, in Tests im Speicher | `cache` | `[cache]` |
| Events über RabbitMQ | `messaging` | `[messaging]`, mit Outbox dazu `[database]` |
| Sprachmodell über das Gateway des Projekts fragen | `language_model` | keiner |
| Fremde Quellen regelmäßig abfragen: stellbare Uhr, eine Anfrage mit Grenzen, Thread im Hintergrund | `clock`, `http_client`, `worker` | keiner |
| Noch zweimal fragen, wenn ein anderes System nicht erreichbar ist | `attempts` | keiner |
| Anfang eines deutschen Textes in ganzen Sätzen | `sentences` | keiner |
| Regeln für den Datenbankzugriff im Gate | `policy`, `database-rules.toml` | keiner |
| Prüfung gegen das Vertrags-Repo in Tests, Ersatz für andere Services | `contracts`, `fake_service` | `[contracts]` |
| Tokens für Testpersonen | `testing_tokens` | keiner |
| Unerwartete Fehler einer App im Log der Tests | `testing_errors` | `[fastapi]` |
| Übersicht eines Service | `overview` | `[overview]` |

Python ≥ 3.14 (das Gate prüft auf 3.15).

## Einbinden

Das Paket liegt nicht auf PyPI; ein Service holt es per uv direkt aus dem Git-Repo, in einer Version `vX.Y.Z`. Mit
dem Zusatz `fastapi` kommt FastAPI für die FastAPI-Abhängigkeiten mit; ohne ihn nur PyJWT (mit Kryptografie) und Pydantic:

```sh
uv add "python-service-kit[fastapi] @ git+https://github.com/ingogascher/python-service-kit.git@v0.17.0"
```

Das schreibt in `pyproject.toml`:

```toml
dependencies = [
    "python-service-kit[fastapi] @ git+https://github.com/ingogascher/python-service-kit.git@v0.17.0",
]
```

Mehrere Zusätze trennt ein Komma: `python-service-kit[fastapi,logs,database,messaging]`. `overview` und `contracts`
gehören zu den Werkzeugen des Service, nicht in sein Laufzeit-Image.

## Token-Prüfung

`TokenVerifier` prüft das Token des Auth-Service (ein mit EdDSA signiertes JWT) nach denselben Regeln wie `tokencheck`
aus `go-service-kit`, mit zwei Unterschieden: ein Spielraum beim Ablauf, und ein fehlerhafter Eintrag in der Liste der
Schlüssel wird übersprungen, statt die ganze Liste zu verwerfen. Die öffentlichen Schlüssel holt sie selbst vom
Auth-Service, einen fest eingestellten Schlüssel gibt es nicht.

### Einrichten

```python
import os

from python_service_kit.auth import InvalidToken, KeysUnavailable, TokenVerifier

verifier = TokenVerifier.from_env(os.environ)
try:
    user = verifier.verify(token)  # User(id=…, name=…, role=…, session_id=…)
except InvalidToken:
    ...  # abgelehnt
except KeysUnavailable:
    ...  # nicht prüfbar: noch kein Schlüssel des Auth-Service bekannt
```

| Variable | Bedeutung | Vorgabe (fehlt oder leer) |
|---|---|---|
| `AUTH_SERVICE_URL` | Adresse des Auth-Service; die Schlüssel kommen von `/.well-known/jwks.json` darunter | `http://auth-service:8080` |
| `AUTH_TOKEN_ISSUER` | Aussteller der Tokens | `auth-service` |

`from_env` ruft den Auth-Service nicht auf: Der Service startet auch ohne ihn. Je Prozess genügt eine `TokenVerifier`;
Threads dürfen sie sich teilen.

**Schlüssel.** Geholt wird beim ersten Token, danach spätestens nach 5 Minuten neu und bei einer unbekannten
Schlüssel-ID höchstens einmal je Minute; ein neuer Schlüssel des Auth-Service gilt so nach spätestens einer Minute ohne
Neustart. Scheitert das Holen (keine Antwort nach 5 Sekunden, kein brauchbarer Schlüssel), steht eine Warnung im Log,
und die bekannten Schlüssel gelten weiter. Ist keiner bekannt, wirft `verify` `KeysUnavailable` und versucht es
höchstens einmal je Sekunde.

**Benutzer.** `id` aus `sub`, `name`, `role` und `session_id` aus `sid`. `verify` wirft `InvalidToken`, wenn das Token
fehlt, die Signatur nicht passt oder nicht EdDSA ist, die Schlüssel-ID (`kid`) fehlt oder unbekannt ist, der Aussteller
ein anderer ist, `exp`, `iss`, `sub`, `name`, `role` oder `sid` fehlen, `sub` keine kanonische Kennung ist (UUID in
Kleinbuchstaben, nicht die Null-UUID; `is_canonical_id`) oder die Rolle nicht zum Rollensatz gehört. Ein Token, das
höchstens 30 Sekunden abgelaufen ist (`EXPIRY_LEEWAY_SECONDS`), gilt noch — es kann auf dem Weg vom Gateway ablaufen,
erneuern kann nur das Gateway.

Die Module `python_service_kit.auth` und `python_service_kit.jwks` importieren kein FastAPI.

### Eigener Rollensatz

Ohne Angabe gilt `admin`, `user`, `guest` (`DEFAULT_ROLES`). Ein Projekt mit eigenen Rollen nennt denselben Satz wie in
Gateway und Auth-Service; er ersetzt die Vorgabe:

```python
verifier = TokenVerifier.from_env(os.environ, roles=("admin", "editor"))
```

### FastAPI

Mit dem Zusatz `[fastapi]`. Beide Abhängigkeiten prüfen mit der `TokenVerifier`, die der Service beim Einrichten seiner
App in `app.state.verifier` hinterlegt, und liefern den Benutzer: `current_user` für jeden angemeldeten,
`require_roles(…)` nur für die genannten Rollen.

```python
from typing import Annotated

from fastapi import Depends, FastAPI

from python_service_kit.auth import TokenVerifier, User
from python_service_kit.fastapi import current_user, require_roles


def create_app(verifier: TokenVerifier) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.verifier = verifier

    @app.get("/me")
    def me(user: Annotated[User, Depends(current_user)]) -> dict[str, str]:
        return {"id": user.id, "name": user.name, "role": user.role}

    @app.delete("/entries")
    def clear(user: Annotated[User, Depends(require_roles("admin"))]) -> dict[str, str]:
        return {"cleared_by": user.name}

    return app
```

Die drei `None` schalten Schema und Oberflächen von FastAPI ab: Der Vertrag liegt im Vertrags-Repo, eigene Services
liefern keine Oberfläche.

Das Token kommt nur aus dem Header `Authorization: Bearer <token>`, den das Gateway setzt; ein Cookie zählt nicht.

| Antwort | Wann | Inhalt |
|---|---|---|
| 401 | kein `Bearer`-Token, oder es ist abgelehnt | `{"detail": "authentication required"}` |
| 403 | die Rolle des Benutzers ist für den Weg nicht genannt | `{"detail": "role not allowed"}` |
| 503 | noch kein Schlüssel des Auth-Service bekannt | `{"detail": "token keys unavailable"}` |

Das ist die Fehlerform von FastAPI, nicht die des Gateways (`{"error": …}`); mit `jsonapi.install` antwortet der Service in
der Form von JSON:API. Nennt ein Weg nur Rollen außerhalb des
Rollensatzes, antwortet er jedem Angemeldeten mit 403.

### Tests

`TokenIssuer` steht im Test für den Auth-Service: Er stellt gültige Tokens aus und liefert die Prüfung dazu, ohne Netz.

```python
from python_service_kit.testing_tokens import Person, TokenIssuer

ANNA = Person(id=UUID("0f0d0000-0000-4000-8000-000000000002"), name="anna", role="user")
issuer = TokenIssuer()

client = TestClient(create_app(issuer.verifier()))
client.get("/me", headers={"Authorization": f"Bearer {issuer.token(ANNA)}"})
```

Was die App nicht erwartet, loggt im Betrieb Uvicorn; der `TestClient` tut das nicht. `logging_errors(app)` (Modul `testing_errors`) holt es nach,
`logged_errors(caplog.records)` nennt alle Ausnahmen im Log:

```python
client = TestClient(logging_errors(app), raise_server_exceptions=False)
```

## Bausteine eines Service

Ein Service mit allem zusammen: `tests/notes_service.py` (Notizen mit JSON:API, Datenbank und Events).

### Einstellungen

```python
settings = Settings(os.environ)
url = settings.text("DATABASE_URL")
timeout = settings.duration("FETCH_TIMEOUT", timedelta(seconds=5))  # 5s, 1h30m, 500ms
source = settings.address("SOURCE_URL", "https", default="https://example.org/api")
broker = RabbitConfig.from_settings(settings)
logs.configure(settings=settings)  # ohne [logs]: settings.check()
```

Fehlt etwas oder ist es ungültig, werfen `check` und `configure` `InvalidSettings` mit allen betroffenen Variablen auf einmal, ohne
ihre Werte; `configure` nennt dazu die für die Logs. Vorher nichts mit den Werten tun.

### Logs und Traces

```python
logs.configure(settings=settings)
uvicorn.run(app, host="0.0.0.0", port=8080, log_config=None)
```

`configure` ersetzt die Ausgabe für alles, was über `logging` läuft, auch Uvicorn und andere Bibliotheken; ohne
`log_config=None` setzt Uvicorn seine eigene wieder ein. Eine Ausnahme, die den Prozess beendet, steht als
Zeile mit der Stufe FATAL dabei. Nicht erfasst sind Bibliotheken mit eigenem Handler. Name, Version und Umgebung kommen aus `OTEL_SERVICE_NAME` und `OTEL_RESOURCE_ATTRIBUTES`
(`service.version`, `deployment.environment.name`); fehlt etwas davon oder verbietet es der Vertrag, startet der
Service nicht; nur dann steht der Grund auf stderr, denn ohne sie gibt es keine gültige Zeile. Eigene Angaben gehen als
`extra={"event.name": "note.stored", "count": 3}` mit; was der Vertrag nicht erlaubt, fällt weg und wird in
`log.dropped_attributes` gezählt.

Traces entstehen durch den Start mit `opentelemetry-instrument`; der Service bindet dafür `opentelemetry-distro`, den
OTLP-Exporter und die Instrumentierung seiner Bibliotheken ein. Senden und Verarbeiten von Events setzen den Trace fort.

### Datenbank

Der Zugriff läuft nur über SQLAlchemy; welche Datenbank es ist, sagt allein `DATABASE_URL`. Den Treiber bindet der Service selbst
ein, für PostgreSQL `psycopg[binary]` (`postgresql://…`).

```python
database = open_database(url)  # verbindet erst bei der ersten Anfrage

with database.transaction() as session:  # am Ende bestätigt, bei einer Ausnahme verworfen
    Notes(session).save(note)
    outbox.add(session, new_event("note.changed.v1", payload))
```

| Aufruf | Was |
|---|---|
| `open_database(url, max_size=10)` | die Verbindungen des Service; vor jeder Ausgabe gefragt, eine verstummte wird ersetzt. Ohne Antwort scheitert die Anfrage mit einem Fehler aus `UNAVAILABLE`, bei PostgreSQL auch jede Abfrage nach 3 Sekunden |
| `answers(url)` | ob die Datenbank antwortet, nach spätestens 4 Sekunden für Verbinden und Abfrage zusammen; für `health_router(lambda: answers(url))` |
| `migrate(url, Path("migrations"))` | jede neue Migration von Alembic in der Reihenfolge ihrer Kette, je eine Transaktion; liefert ihre Kennungen. Scheitert eine, bleibt von ihr nichts, und `MigrationFailed` nennt sie |
| `UtcDateTime` | Spaltentyp für Zeitpunkte: nimmt nur welche mit Zeitzone und liefert immer UTC. Mit `type_annotation_map = COLUMN_TYPES` in der Basisklasse der Tabellen gilt er für jedes `Mapped[datetime]` |
| `DatabaseError` | was ein Ablauf fängt, wenn die Datenbank scheitert, egal woran |
| `Transaction` | der Typ von `session`, damit nur Repositories SQLAlchemy einbinden |

**Drei Sekunden, fest.** Bei PostgreSQL bricht jede Abfrage nach 3 Sekunden ab, das Warten auf eine Sperre zählt mit; von ihrer Transaktion bleibt nichts.
Bei jeder Datenbank gilt dieselbe Zeit für eine neue Verbindung und für das Warten auf eine freie. Die Adresse kann das nicht ändern. Nur die Abfragen einer
Migration haben keine Grenze.

**Bricht die Leitung ab,** endet eine laufende Abfrage mit diesen Angaben in der Adresse:
`postgresql://…/shop?tcp_user_timeout=10000&keepalives_idle=5&keepalives_interval=5&keepalives_count=2`.

**Fehler nennen keine Werte,** weder im Log noch im Trace des Service: Von jeder Meldung der Datenbank bleibt die erste Zeile. PostgreSQL schreibt
die Werte auch in sein eigenes Log; mit `-c log_error_verbosity=terse` im Befehl seines Containers nicht. Ausnahme: Lässt sich ein Wert nicht umwandeln, steht er schon in der ersten
Zeile. Was als Pydantic-Modell hineingeht, hat seinen Typ bereits.

**Repositories.** Nur sie bauen Abfragen und kennen Tabellenklassen; heraus und hinein gehen Pydantic-Modelle. Das einer Entity erbt die
gängigen Befehle, eines für ein Aggregate oder nur zum Lesen gestaltet der Service frei:

```python
class Base(DeclarativeBase):
    type_annotation_map = COLUMN_TYPES


class NoteRow(Base):
    __tablename__ = "note"

    id: Mapped[str] = mapped_column(primary_key=True)
    version: Mapped[datetime]
    title: Mapped[str]


class Notes(Repository[NoteRow, Note, str]):  # Tabelle, Modell, Typ des Schlüssels
    table = NoteRow
    model = Note

    def titled(self, text: str) -> list[Note]:
        found = self._session.scalars(
            select(NoteRow).where(NoteRow.title.contains(text)).order_by(NoteRow.id)
        )
        return [self._model_of(row) for row in found]
```

| Befehl | Was |
|---|---|
| `get_by_id(key)` | das Modell oder `None`; bei einem zusammengesetzten Schlüssel ein Tupel |
| `get(title="Milk")` | das eine mit diesen Feldwerten oder `None`; passen mehrere, `MultipleResultsFound` |
| `get_all()` | alle, nach Schlüssel geordnet |
| `count(title="Milk")` | wie viele es mit diesen Feldwerten gibt, ohne Angabe alle |
| `save(note)` | legt an oder ersetzt unter demselben Schlüssel, auch wenn ein anderer ihn gerade anlegt. Ohne Schlüssel (`None`) vergibt ihn die Datenbank |
| `save_all(notes)` | wie `save` für jedes, mit wenigen Abfragen; für einen Schreiber zur Zeit und nicht für zusammengesetzte Schlüssel |
| `keep_newest(note)` | speichert nur, wenn unter dem Schlüssel nichts Neueres steht, und sagt, ob; so schaden doppelte, verspätete und vertauschte Events nicht. Neuer sagt die Spalte `version` |
| `delete(key)` | löscht und sagt, ob es etwas gab |

Jedes Feld des Modells ist eine gleichnamige Spalte; wo nicht, überschreibt das Repository `_model_of` und `_values_of`. Es beginnt
und bestätigt nie eine Transaktion.

**Migrationen** liegen als `migrations/0001_note.py`, `0002_….py` in einem Verzeichnis; eine `env.py` oder `alembic.ini` gibt es nicht. Jede
nennt ihre Vorgängerin, `revision` hat höchstens 32 Zeichen:

```python
import sqlalchemy as sa
from alembic import op

revision = "0002_note"
down_revision = "0001_start"  # None bei der ersten


def upgrade() -> None:
    op.create_table(
        "note",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("version", sa.DateTime(timezone=True), nullable=False),
    )
```

**Für jede Datenbank gleich:** ein von selbst zählender Schlüssel ist `sa.Integer()`, nicht `BigInteger` (SQLite zählt sonst nicht weiter);
Listen und JSON sind `sa.JSON()`, mit `none_as_null=True`, wenn `None` „kein Wert“ heißt; abhängige Zeilen löscht der Service selbst.

**Testdaten:** `fill(url, os.environ, reference, write)` ruft `write(seed)` in einer Transaktion auf, nur wenn
`DEPLOYMENT_ENVIRONMENT_NAME` `dev` oder `test` ist und `OTEL_RESOURCE_ATTRIBUTES` keine andere Umgebung nennt. `seed.id("name")`, `seed.random` und `seed.ago(…)` liefern bei jedem
Lauf mit demselben Bezugsdatum dieselben Werte; wer mit `Notes(seed.session).save(…)` oder `keep_newest` schreibt, verdoppelt nichts.

**Tests** laufen auf SQLite und auf PostgreSQL. `tests/conftest.py` bindet die Fixtures `kind_of_database` und `empty_url` aus dem Modul
`pytest_databases` ein:

```python
from python_service_kit.pytest_databases import empty_url, kind_of_database


@pytest.fixture
def database_url(empty_url: str) -> str:
    migrate(empty_url, MIGRATIONS)
    return empty_url
```

Jeder Test mit `database_url` läuft so einmal je Datenbank, der mit PostgreSQL unter dem Marker `postgres` und mit `TEST_DATABASE_URL`.
`@only_postgres` beschränkt einen Test darauf, `on_both(…, id=…)` und `on_postgres(…, id=…)` ein einzelnes Beispiel. Ohne pytest gibt
`with empty_database() as url:` (Modul `testing`) eine leere SQLite-Datei, `empty_database(server)` ein eigenes Schema in einem PostgreSQL.

`with database_away(url):` (Modul `testing`) stellt einen Ausfall nach, nur mit PostgreSQL: Jede Verbindung zur Datenbank endet, neue lehnt der Server
bis zum Ende des Blocks ab. Das trifft auch andere Tests in derselben Datenbank.

### Regeln im Gate

Der Linter verbietet Treiber, SQL als Text, den Teil von SQLAlchemy für nur eine Datenbank und Datenklassen ohne Pydantic. Die Liste kommt
mit dem Kit, in der `pyproject.toml` des Service (`python3.15`: die Version seines `.venv`):

```toml
[tool.ruff]
extend = ".venv/lib/python3.15/site-packages/python_service_kit/database-rules.toml"

[tool.ruff.lint]
select = ["E", "F", "TID251"]  # die bisherigen und TID251
```

Was der Linter nicht sieht, findet `python -m python_service_kit.policy src tests migrations`: SQL als Text in Aufrufen wie `op.execute`, Angaben für
nur eine Datenbank wie `postgresql_where` und Ausnahmen ohne Grund. Eine Ausnahme nennt ihn in ihrer Zeile:

```python
import psycopg  # noqa: TID251 — prüft den Treiber selbst

op.execute("…")  # policy: allow — diese Datenbank kennt keinen anderen Weg
```

### Fremde Quelle abfragen

```python
from python_service_kit.clock import SystemClock
from python_service_kit.http_client import HttpRequest, send
from python_service_kit.worker import Worker


def collect() -> float:
    answer = send(HttpRequest(address=settings.source_url, headers={"User-Agent": "Shop/1.4"}))
    ...
    return 3600.0  # so viele Sekunden, bis wieder etwas zu tun ist


worker = Worker(collect, SystemClock(), name="collector", expected=(DatabaseError,))
worker.start()  # beim Start des Service; `worker.stop()` am Ende, auch mitten im Warten
```

- `send` fragt genau einmal, folgt keiner Umleitung und liefert jeden Status als Antwort. Es wirft `OSError` oder `HTTPException`, wenn die Antwort zu lange
  dauert (`patience`, 30 Sekunden), zu groß ist (`largest_body`, 20 MB) oder abbricht.
- Ohne `User-Agent` in `headers` geht keiner hinaus, auch nicht der Name der Bibliothek.
- `answer.advised_wait(now)` nennt die Frist aus `Retry-After`. Tempo und Pausen gegenüber der Quelle legt der Service selbst fest.
- `Attempts(clock).send("source", request)` fragt nach 10 und nach weiteren 20 Sekunden noch einmal, wenn keine ganze Antwort kommt oder ein Status ab 500, außer
  mit `Retry-After`. War ein System dreimal nicht zu erreichen, gibt es bis `begin()`, dem nächsten Lauf, nur noch einen Versuch je Frage. Nur für Arbeit,
  auf die niemand wartet; `LanguageModel(address, attempts)` hält sich an dieselbe Regel.
- Ein Fehler beendet den Thread nie; nach einer Minute geht es weiter. Die aus `expected` stehen als Warnung im Log, andere als Fehler.
- Im Test ersetzt eine gestellte Uhr die echte; sie braucht nur `now`, `monotonic` und `wait` (`Clock`).

### Cache

Mit dem Zusatz `python-service-kit[cache]` merkt sich ein Service, was er bei einer fremden Quelle geholt hat, in Redis:

```python
from python_service_kit.cache import Cache, CacheConfig, Fresh, SourceFailed

pages = Cache(CacheConfig.from_settings(settings)).area("page", version=1)


def load() -> Fresh:
    answer = client.get(address)
    if answer.status_code == 404:
        raise SourceFailed("not-found")
    return Fresh(content=answer.content, lifetime=timedelta(days=7))


content = pages.fetch(address, load)
```

| Variable | Bedeutung |
|---|---|
| `CACHE_URL` | Adresse ohne Zugangsdaten, etwa `redis://shop-cache:6379` |
| `CACHE_USER`, `CACHE_PASSWORD` | Benutzer und Passwort des Service |
| `CACHE_LOCATION` | `redis` (Vorgabe) oder `memory`: im Speicher des Prozesses, ohne die übrigen Variablen. Nur mit `DEPLOYMENT_ENVIRONMENT_NAME=test`, sonst meldet `settings.check()` einen Fehler |

- **Lebensdauer:** zwischen 1 ms und einer Woche; Lesen verlängert sie nicht. Eine andere Dauer ist ein `ValueError`.
- **Zugleich gefragt:** Innerhalb eines Prozesses holt nur einer, die anderen bekommen dieselbe Antwort oder denselben Fehler.
- **Fehler:** `SourceFailed` gilt 10 Sekunden. Hat der Service die Quelle gar nicht gefragt, etwa wegen einer eigenen Grenze, wirft `load`
  eine andere Ausnahme; sie wird nicht gemerkt.
- **Version:** Bereitet der Service Antworten anders auf, erhöht er `version`; ältere Einträge zählen dann nicht mehr und laufen von selbst ab.
- **Ausfall:** Antwortet Redis nicht, kostet das eine Anfrage höchstens eine halbe Sekunde; dann bleibt Redis 30 Sekunden lang außen vor.
  In die Prüfung unter `/healthz` gehört der Cache deshalb nicht.
- **Zugang:** Jeder Eintrag beginnt mit dem Namen des Benutzers. In Redis genügen `~<benutzer>:* +get +set`.
- **Messwert:** `cache.lookups` zählt je `cache.area` und `cache.result` (`hit`, `miss`), nur wenn Redis geantwortet hat.

**Tests** laufen mit dem Cache im Speicher und in Redis, über eine Fixture mit `params=CACHE_PLACES`, die
`empty_cache(request.param, "shop-service")` liefert (Modul `pytest_cache`). `cache()` ist der Cache eines frisch gestarteten Service, `environment`
führt einen ganzen Service dorthin, `entries()` nennt jeden Eintrag mit seiner Restdauer, `let_expire()` lässt alle ablaufen. Redis läuft unter dem
Marker `cache` und braucht `TEST_CACHE_URL` und `TEST_CACHE_PASSWORD`.

In den Cache gehört nichts, was es nur dort gibt, und nichts Personenbezogenes.

### Events

Warteschlangen und Rechte legt `rabbitmq-setup` aus go-service-kit an, der Service nie. Senden, in der Transaktion der
Änderung (die Tabellen `event_outbox` und `event_outbox_sender` stehen als Migration im Docstring von `messaging.outbox`):

```python
with database.transaction() as session:
    Notes(session).save(note)
    outbox.add(session, new_event("note.changed.v1", payload))
sender.wake()  # sender = OutboxSender(database, broker); sender.start() beim Start des Service
```

Viele Events auf einmal: `outbox.add_all(session, events)`, in ihrer Reihenfolge und mit wenigen Abfragen.

Empfangen:

```python
receiver = Receiver(broker, "note.changed.v1", typed(NoteChanged, store))  # store(delivery, payload)
receiver.start()
```

Wirft `store`, kommt das Event nach 30 Sekunden, 1, 2 und 4 Minuten erneut, danach liegt es in der Fehler-Warteschlange;
ein unlesbares (`Unreadable`, von `typed` bei fehlenden und falschen Feldern) sofort. Lässt sich eine Wiederholung nicht
ablegen, geht nur dieses Event zurück. Unbekannte Felder stören nicht, Werte vom falschen Typ schon (`"5"` ist keine Zahl). Ein
Feld ohne Wert (`None`) fehlt im gesendeten Event. Kein
Logeintrag des Kits nennt den Inhalt. Fällt RabbitMQ aus, läuft der Service weiter und verbindet sich alle `RABBITMQ_RETRY_INTERVAL`
(Vorgabe 5 Sekunden) neu; gespeicherte Events gehen danach in ihrer Reihenfolge hinaus.

| Variable | Bedeutung |
|---|---|
| `RABBITMQ_URL` | Adresse ohne Zugangsdaten, etwa `amqp://rabbitmq:5672/` |
| `RABBITMQ_USER` | Name des Service in der Registry der Events |
| `RABBITMQ_PASSWORD` | sein Passwort |
| `RABBITMQ_RETRY_INTERVAL` | Abstand zwischen zwei Versuchen, zu verbinden oder zu senden; Vorgabe `5s` |

### JSON:API

`jsonapi.install(app, unavailable=UNAVAILABLE)` gibt jedem Fehler der App die Form von JSON:API,
auch 401 und 403 der Token-Prüfung; Ausnahmen aus `unavailable` werden 503 und stehen als Fehler im Log, ungültige Eingaben 400 mit ihrer Stelle, ein
Inhalt mit anderem Medientyp als `application/vnd.api+json` 415. `document(…)` antwortet mit einem `Resource` oder einer Liste,
`RequestDocument[Note]` liest eine Anfrage. Verknüpfungen, Blättern und der Header `Accept` gehören nicht dazu.

### Einfaches JSON

`plain_json.install(app, unavailable=UNAVAILABLE)` ist das Gegenstück für einen Service, den kein Browser anspricht: Jeder Fehler ist
`{"error": Code}`, mit denselben Codes und demselben Umgang mit `unavailable`.

### Prüfung gegen den Vertrag

```python
contracts = Contracts(Path("schemas"))  # das Vertrags-Repo als Submodul
contracts.check_event("note.changed.v1", body)
contracts.check_response("notes-service", "GET", "/notes/1", 200, media_type, body)
contracts.check_request("notes-service", "POST", "/notes", media_type, body)  # im Ersatz für ihn
contracts.check_log_line(line)
for sample in contracts.samples("note.changed.v1"):  # Beispiele und Gegenbeispiele für einen Empfänger
    ...  # sample.body verarbeiten, wenn sample.accepted, sonst ablehnen
```

`FakeService` steht im Test für einen anderen Service und hält dessen Vertrag, bei jeder Anfrage und jeder Antwort:

```python
with FakeService(
    contracts, "notes-service", lambda path, body: FakeAnswer(status=200, content=note)
) as notes:
    ...  # den eigenen Service mit notes.url starten und fragen
assert notes.violations == []
```

## Übersicht eines Service

`python -m python_service_kit.overview` schreibt und prüft die Übersicht eines Service mit FastAPI unter `docs/overview/`:
Zweck, Slices mit Diagramm, Wege mit Zugang, Events, Datenmodell und Tests mit Testverweis. Aufbau und Marken sind
dieselben wie bei den Go-Services (`overview` in `go-service-kit`), die Übersicht des Haupt-Repos liest beide.

| Befehl | Was | Braucht |
|---|---|---|
| `… generate <verzeichnis>` | Übersicht neu schreiben; ohne Änderung bleibt jede Datei gleich | nichts weiter; das Datenmodell entsteht aus den Migrationen in einer SQLite-Datei, die danach verschwindet |
| `… check <verzeichnis>` | Exit 1, wenn die eingecheckte Übersicht veraltet ist; noch keine eingecheckt: Exit 0 mit Hinweis | keine Datenbank; ändert keine Datei |

### Einrichten

Der Zusatz `overview` gehört zu den Werkzeugen des Service, nicht in sein Laufzeit-Image:

```toml
[project.optional-dependencies]
dev = [
    "python-service-kit[overview] @ git+https://github.com/ingogascher/python-service-kit.git@v0.17.0",
]
```

Im `Makefile` laufen beide Befehle im Dev-Container:

```make
OVERVIEW := $(DEV_EXEC) python -m python_service_kit.overview
cs cs-fast: docs-check

docs: dev-ensure ## Übersicht unter docs/overview/ neu erzeugen
	$(OVERVIEW) generate /app

docs-check: dev-ensure ## Übersicht aktuell? Ohne Datenbank (Teil von cs und cs-fast)
	@$(OVERVIEW) check /app
```

Was vom Üblichen abweicht, steht in der `pyproject.toml`:

```toml
[tool.python-service-kit.overview]
name = "user-data-service"               # Name in den Verträgen, wenn er nicht [project] name ist
app = "app:create_app"                   # die FastAPI-App oder die Funktion, die sie baut (Vorgabe: main:app)
migrations-table = "schema_migration"    # Tabelle der Migrations-Buchhaltung (Vorgabe: alembic_version)
```

Die App wird geladen, aber nie gestartet. Eine Funktion bekommt für jeden Parameter ohne Vorgabe einen Platzhalter; sie
passt besser als ein Modul, das beim Laden die Umgebung liest oder eine Verbindung öffnet.

### Woher die Angaben kommen

| Angabe | Quelle | Fehlt sie |
|---|---|---|
| Zweck | `description` in `pyproject.toml` | „Lücke: keine Beschreibung“ |
| Slices | Pakete unter `features/` (in `src/`, wenn es das gibt), je der erste Satz des Docstrings in `__init__.py` | „Lücke: kein Paketkommentar“ |
| Wege | die geladene App, ohne `/healthz`, gemountete Anwendungen und WebSockets; Beschreibung aus `schemas/schemas/http/<name>.openapi.yaml` | „Lücke: nicht im Vertrag“ |
| Zugang | `require_roles` (die Rollen) und `current_user` („angemeldet“) am Weg, an seinem Router oder in einer Abhängigkeit | „ohne eigene Prüfung“ |
| Events | `schemas/schemas/event-registry.yaml`, Felder aus `events/<event>.schema.json`; ein Slice nutzt ein Event, dessen Name in seinem Code oder in gemeinsam genutztem Code steht, den er aufruft | „Lücke: kein Schema“ |
| Tabellen eines Slice | Namen der Tabellen aus den Migrationen in den Zeichenketten seines Codes und des gemeinsam genutzten, den er aufruft (Näherung) | „keine“ |
| Datenmodell | die Migrationen von Alembic in `migrations/`, der Reihe nach auf eine frische SQLite-Datei angewandt, die danach wieder verschwindet; Typen mit ihrem allgemeinen Namen (`Uuid`, `DateTime`) | „keine Datenbank“ |
| Tests | pytest-Tests mit `NNN TC-###` im Test oder im Kommentar darüber oder `tc_NNN_###` im Namen | „keine“ |

Ein Datenobjekt ist eine Klasse mit der Zeile `# overview:data` unmittelbar darüber, bei Dekoratoren über dem ersten; die
Tabelle zeigt ihre eigenen Felder mit Typ, keine geerbten:

```python
# overview:data
class SavedSearch(BaseModel):
    id: str
    name: str
```

### Sprachmodell

`LanguageModel` fragt das Gateway, das in einem Projekt als einziges die Anbieter kennt. Nur LLM-Services benutzen ihn: Je Aufgabe eine Klasse
im Slice mit Prompt, Form der Antwort und deren Prüfung.

```python
from python_service_kit.language_model import (
    LanguageModel,
    LanguageModelUnavailable,
    Question,
    QuestionRejected,
)

model = LanguageModel(settings.address("LLM_GATEWAY_URL", "http", "https"))
data = model.answer(
    Question(level="light", instruction="Wähle das Thema.", text=category, answer_schema=schema)
)
```

- **Erwartet** wird `POST /answers` mit `level`, `instruction`, `text` und `schema`; die Antwort trägt `data`, ein Fehler `code`.
- **Ergebnis:** die Daten der Antwort als JSON. Der LLM-Service prüft sie, bevor er sie weitergibt.
- **Fehler:** `LanguageModelUnavailable`, wenn eine spätere Anfrage gelingen kann; `QuestionRejected` bei 400 und 422. `code` nennt den Grund und
  darf ins Log; die Meldung des Gateways bleibt weg, sie kann Inhalt nennen.
- **Dauer:** bis zu 130 Sekunden, also nie, während jemand wartet. Der Client wiederholt nichts, denn jede Anfrage kostet Geld.

## Quality Gate

Alles läuft im Dev-Container (`make dev-up` baut ihn und installiert die Abhängigkeiten aus `uv.lock` nach `.venv/`;
`make dev-down` entfernt ihn), nie mit lokalem Python.

| Befehl | Was |
|---|---|
| `make quality` | komplettes Gate: cs → audit → tests — vor jedem Push und jedem Tag |
| `make quality-ci` | dasselbe Gate wie in der CI: veraltete Abhängigkeiten warnen nur |
| `make cs-fast` | schnelle Prüfung ohne Typprüfung und Tests (lint, complexity, duplication, policy) |
| `make test-namen` | Namen je Clone: alles, was `make` anlegt, trägt die Kennung des Clones (ohne Container) |
| `make format` | Lint-Befunde und Format korrigieren (ruff) |
| `make lock` | `uv.lock` nach einer Änderung an `pyproject.toml` nachziehen (bei laufendem Dev-Container) |
| `make update` | alle Abhängigkeiten auf die neuesten erlaubten Versionen heben |
| `make help` | alle Ziele |

Die Schritte: `lint` (ruff check und format, `uv lock --check`, hadolint), `typecheck` (mypy strict), `complexity`
(xenon), `dead-code` (vulture), `duplication` (pylint duplicate-code), `deps-audit` (pip-audit über `uv.lock`),
`secrets` (gitleaks über die Historie), `outdated` (`scripts/outdated.sh`: neuere Versionen ab sieben Tagen Alter),
`policy` (Regeln für den Datenbankzugriff), `test-unit` (pytest mit Abdeckung, auf SQLite und mit dem Cache im Speicher, ohne weitere
Container), `test-integration` (dieselben Tests gegen PostgreSQL und Redis, dazu die mit RabbitMQ; jeder Lauf legt alle drei neu an;
einzelne Tests mit `TESTS='-k 003_014'`), `coverage` (Untergrenze `fail_under` in `pyproject.toml`). `architecture`, `test-contract` und
`test-e2e` entfallen vorerst; `make` nennt je den Grund.

Ändert sich `pyproject.toml`, scheitert `make dev-up` an `uv sync --locked`, bis `make lock` `uv.lock` nachgezogen
hat; danach baut das nächste `make quality` den Dev-Container neu.

Die CI (`.github/workflows/ci.yml`) fährt `make quality-ci` beim Versions-Tag (`v*`) und von Hand.
