CREATE TABLE demo_catalog (
    product_id INTEGER PRIMARY KEY REFERENCES products(id),
    name TEXT NOT NULL
) STRICT;

CREATE TABLE simulated_stock (
    product_id INTEGER PRIMARY KEY REFERENCES products(id),
    orchard INTEGER NOT NULL DEFAULT 0 CHECK (orchard >= 0),
    harbor INTEGER NOT NULL DEFAULT 0 CHECK (harbor >= 0)
) STRICT;
