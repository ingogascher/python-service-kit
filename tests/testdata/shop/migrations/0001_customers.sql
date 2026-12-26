CREATE TABLE IF NOT EXISTS schema_migrations (
    name text PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS customers (
    id uuid PRIMARY KEY,
    mail text NOT NULL UNIQUE
);
