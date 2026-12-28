"""Der Beispiel-Service als Ganzes: Fehler, Logs und Gesundheit (003 S-001, S-003, S-004, S-019)."""

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, suppress
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from python_service_kit.contracts import Contracts
from python_service_kit.database import migrate
from python_service_kit.health import health_router
from tests.broker_support import wait_until
from tests.notes_service import MIGRATIONS, create_app

ROOT = Path(__file__).parent.parent
REPOSITORY = ROOT / "tests" / "testdata" / "contracts"
NOBODY = "127.0.0.1:1"


def settings(database: str) -> dict[str, str]:
    """Einstellungen des Beispiel-Service; RabbitMQ ist nicht erreichbar."""
    return {
        "DATABASE_URL": database,
        "RABBITMQ_URL": f"amqp://{NOBODY}/",
        "RABBITMQ_USER": "notes-service",
        "RABBITMQ_PASSWORD": "unused",
    }


@pytest.fixture
def url(url: str) -> str:
    """Eine Datenbank mit Notizen und Outbox."""
    migrate(url, MIGRATIONS)
    return url


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return int(server.getsockname()[1])


def fetch(address: str) -> tuple[int, str]:
    """Status und Inhalt; 0, wenn niemand antwortet."""
    try:
        with urllib.request.urlopen(address, timeout=5) as answer:  # noqa: S310 — Adresse des eigenen Prozesses
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()
    except OSError:
        return 0, ""


@contextmanager
def running(env: dict[str, str], log: Path) -> Iterator[str]:
    """Der Beispiel-Service als eigener Prozess mit OTel-Auto-Instrumentierung, Ausgabe in `log`."""
    address = f"http://127.0.0.1:{env['PORT']}"
    command = ["opentelemetry-instrument", sys.executable, "-m", "tests.notes_service"]
    with log.open("wb") as output:
        process = subprocess.Popen(  # noqa: S603 — fester Befehl
            command, cwd=ROOT, env=os.environ | env, stdout=output, stderr=subprocess.STDOUT
        )
        try:
            assert wait_until(lambda: fetch(f"{address}/healthz")[0] == 200), log.read_text()
            yield address
        finally:
            process.terminate()
            process.wait(30)


def test_tc_003_002_given_a_running_service_when_a_request_fails_then_500_and_every_line_after_the_contract(
    url: str, tmp_path: Path
) -> None:
    # given
    log = tmp_path / "service.log"
    env = settings(url) | {
        "PORT": str(free_port()),
        "OTEL_SERVICE_NAME": "notes-service",
        "OTEL_RESOURCE_ATTRIBUTES": "service.version=1.0.0,deployment.environment.name=test",
        "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://{NOBODY}",
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
        "OTEL_EXPORTER_OTLP_TIMEOUT": "1",
        "OTEL_TRACES_EXPORTER": "otlp",
        "OTEL_METRICS_EXPORTER": "none",
        "OTEL_LOGS_EXPORTER": "none",
        "OTEL_BSP_SCHEDULE_DELAY": "100",
    }
    with running(env, log) as address:
        # when
        status, body = fetch(f"{address}/broken")

        # then
        assert status == 500
        assert '"code":"internal_error"' in body
        assert "secret detail" not in body
        assert fetch(f"{address}/notes") == (200, '{"data":[]}')
    lines = log.read_text().splitlines()
    contracts = Contracts(REPOSITORY)
    for line in lines:
        contracts.check_log_line(line)
    assert any('"exception.message": "secret detail"' in line for line in lines)


@contextmanager
def silent_server() -> Iterator[str]:
    """Nimmt Verbindungen an und antwortet nie."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield f"postgresql://test:test@127.0.0.1:{server.getsockname()[1]}/test"


@contextmanager
def silent_at_two_addresses() -> Iterator[str]:
    """Dasselbe unter einem Namen, der zu zwei Adressen führt (IPv4 und IPv6)."""
    with socket.create_server(("", 0), family=socket.AF_INET6, dualstack_ipv6=True) as server:
        port = server.getsockname()[1]
        yield f"postgresql://test:test@/test?host=127.0.0.1,::1&port={port},{port}"


@contextmanager
def after_connecting(answer: bytes = b"") -> Iterator[str]:
    """Meldet sich als PostgreSQL an und beantwortet eine Abfrage nur so; trennt erst nach 8 Sekunden."""

    def talk(connection: socket.socket) -> None:
        with connection, suppress(OSError):
            connection.recv(4096)
            connection.sendall(b"R\0\0\0\x08\0\0\0\0" + b"Z\0\0\0\x05I")
            if answer and connection.recv(4096):
                connection.sendall(b"E" + (len(answer) + 4).to_bytes(4) + answer)
                return
            time.sleep(8)

    def accept(server: socket.socket) -> None:
        with suppress(OSError):
            while True:
                threading.Thread(target=talk, args=(server.accept()[0],), daemon=True).start()

    with socket.create_server(("127.0.0.1", 0)) as server:
        threading.Thread(target=accept, args=(server,), daemon=True).start()
        yield (
            f"postgresql://test:test@127.0.0.1:{server.getsockname()[1]}/test"
            "?sslmode=disable&gssencmode=disable"
        )


def shutting_down() -> AbstractContextManager[str]:
    """Beantwortet jede Abfrage mit einem Fehler, wie PostgreSQL beim Herunterfahren."""
    return after_connecting(b"SFATAL\0C57P01\0Mshutting down\0\0")


SILENT = {
    "silent": silent_server,
    "two addresses": silent_at_two_addresses,
    "silent later": after_connecting,
    "error": shutting_down,
}


@pytest.mark.parametrize(
    ("kind_of_database", "status"),
    [
        pytest.param("sqlite", 200, id="sqlite answers, RabbitMQ unreachable"),
        pytest.param(
            "postgres", 200, id="postgres answers, RabbitMQ unreachable", marks=pytest.mark.postgres
        ),
        pytest.param("silent", 503, id="database does not answer"),
        pytest.param("two addresses", 503, id="database does not answer at two addresses"),
        pytest.param("silent later", 503, id="database falls silent after connecting"),
        pytest.param("error", 503, id="database answers with an error"),
        pytest.param("none", 200, id="without database"),
    ],
)
def test_tc_003_005_given_a_service_when_asking_for_its_health_then_status_within_five_seconds(
    url: str, kind_of_database: str, status: int
) -> None:
    # given
    with SILENT.get(kind_of_database, silent_server)() as silent:
        if kind_of_database == "none":
            app = FastAPI()
            app.include_router(health_router())
        else:
            app = create_app(settings(url if kind_of_database in ("sqlite", "postgres") else silent))
        with TestClient(app) as client:
            started = time.monotonic()

            # when
            answer = client.get("/healthz")

            # then
            assert answer.status_code == status
            assert time.monotonic() - started < 5
