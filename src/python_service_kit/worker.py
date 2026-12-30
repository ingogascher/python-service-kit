"""Der Thread, in dem ein Service nebenher arbeitet, etwa eine fremde Quelle regelmäßig abfragt."""

import logging
from collections.abc import Callable
from threading import Thread

from python_service_kit.clock import Stopped, SystemClock

_LOG = logging.getLogger(__name__)
# Es entscheidet die Tageszeit, nicht das Warten: Das steht still, solange der Rechner schläft.
_LONGEST_WAIT = 3600.0
_AFTER_AN_ERROR = 60.0
# Innerhalb der 10 Sekunden, die Docker lässt. Nur eine Antwort, die noch unterwegs ist, dauert länger und
# wird verworfen.
_PATIENCE = 4.0


class Worker:
    """Ruft `work` von `start` bis `stop` immer wieder auf. Es liefert die Sekunden, bis wieder etwas zu tun
    ist; spätestens nach einer Stunde wird es trotzdem gefragt.

    Ein Fehler beendet den Thread nie, nach einer Minute geht es weiter. Einer aus `expected`, etwa ein
    Ausfall der Datenbank, steht als Warnung im Log, jeder andere als Fehler mit Verlauf.
    """

    def __init__(
        self,
        work: Callable[[], float],
        clock: SystemClock,
        *,
        name: str = "worker",
        expected: tuple[type[Exception], ...] = (),
    ) -> None:
        self._do_work = work
        self._clock = clock
        self._expected = expected
        self._thread = Thread(target=self._run, name=name, daemon=True)

    def start(self) -> None:
        """Beginnt und kehrt sofort zurück."""
        self._thread.start()

    def stop(self) -> None:
        """Endet schnell, auch mitten im Warten."""
        self._clock.stop()
        self._thread.join(_PATIENCE)

    def _run(self) -> None:
        try:
            while True:
                self._clock.wait(min(self._work(), _LONGEST_WAIT))
        except Stopped:
            _LOG.debug("%s stopped", self._thread.name)

    def _work(self) -> float:
        try:
            return self._do_work()
        except Stopped:
            raise
        except self._expected as error:
            _LOG.warning("%s did nothing: %s", self._thread.name, type(error).__name__)
        except Exception:
            _LOG.exception("%s failed", self._thread.name, extra={"event.name": "worker.failed"})
        return _AFTER_AN_ERROR
