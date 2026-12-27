CREATE TABLE note (
    id      text PRIMARY KEY,
    version timestamptz NOT NULL,
    title   text NOT NULL
);
