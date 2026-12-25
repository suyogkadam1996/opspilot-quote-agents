-- What the shop sells and the rules for prices. Filled from the CSV files in data/shop/.
-- numeric, not float: float can't store 0.10 exactly, and money must be exact.

CREATE TABLE IF NOT EXISTS products (
    sku         text PRIMARY KEY,              -- the shop's own number for a product
    name        text NOT NULL,
    type        text NOT NULL,                 -- chair, table, ...
    tags        text[] NOT NULL,               -- words that describe it: oak, round, ...
    price       numeric(10, 2) NOT NULL CHECK (price > 0),   -- euros for one, without VAT
    stock       integer NOT NULL CHECK (stock >= 0),
    lead_days   integer NOT NULL CHECK (lead_days >= 0)      -- days to make more
);

CREATE TABLE IF NOT EXISTS discounts (
    min_quantity integer PRIMARY KEY CHECK (min_quantity > 1),
    percent      numeric(4, 1) NOT NULL CHECK (percent > 0 AND percent < 100)
);

CREATE TABLE IF NOT EXISTS delivery_towns (
    town    text PRIMARY KEY,                  -- in small letters
    price   numeric(10, 2) NOT NULL CHECK (price >= 0)
);
