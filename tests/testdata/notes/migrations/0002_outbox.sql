CREATE TABLE event_outbox (
    position    bigserial PRIMARY KEY,
    id          uuid NOT NULL UNIQUE,
    name        text NOT NULL,
    occurred_at timestamptz NOT NULL,
    body        jsonb NOT NULL,
    trace       jsonb NOT NULL DEFAULT '{}'
);
