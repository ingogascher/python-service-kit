"""Events eines Service über RabbitMQ (Zusatz `[messaging]`), im selben Aufbau wie `messaging` aus
go-service-kit.

Senden: `events.Event` mit `outbox.add` in der Transaktion der Änderung speichern, `outbox.OutboxSender`
sendet. Empfangen: je Event ein `receiver.Receiver`. Warteschlangen und Rechte legt `rabbitmq-setup` an, der
Service nie.
"""
