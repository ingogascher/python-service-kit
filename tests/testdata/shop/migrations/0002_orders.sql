CREATE TABLE IF NOT EXISTS orders (
    id uuid PRIMARY KEY,
    customer_id uuid NOT NULL REFERENCES customers (id),
    ordered_at timestamptz NOT NULL DEFAULT now()
);
