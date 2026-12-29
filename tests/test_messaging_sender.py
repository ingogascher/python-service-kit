"""Der Eintrag eines empfangenen Events im Trace nennt den sendenden Service (074)."""

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from python_service_kit.messaging import receiver
from python_service_kit.messaging.events import Delivery
from tests.broker_support import EVENT, RECEIVER, SENDER, config_of, empty_queues, publish, wait_until

pytestmark = pytest.mark.broker


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    """Die Einträge des Empfängers."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(receiver, "_TRACER", provider.get_tracer("test"))
    return exporter


@pytest.mark.parametrize("sender", [SENDER, None], ids=["named", "unnamed"])
def test_074_given_an_event_tried_twice_when_receiving_then_each_entry_names_the_sender_if_known(
    spans: InMemorySpanExporter, sender: str | None
) -> None:
    # given
    outcomes = iter([RuntimeError("not yet"), None])

    def fail_once(_: Delivery) -> None:
        if error := next(outcomes):
            raise error

    empty_queues()
    publish(b"{}", user_id=sender)
    receiving = receiver.Receiver(config_of(RECEIVER), EVENT, fail_once)

    # when
    receiving.start()
    arrived = wait_until(lambda: len(spans.get_finished_spans()) == 2)
    receiving.stop()

    # then
    assert arrived
    found = [(span.attributes or {}).get("messaging.sender") for span in spans.get_finished_spans()]
    assert found == [sender, sender]
