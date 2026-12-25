-- An accepted quote. The amounts are copies: a later price change must not change an old order.
CREATE TABLE IF NOT EXISTS orders (
    request_id  bigint PRIMARY KEY,            -- so one request can never become two orders
    draft_no    integer NOT NULL,
    deliver_by  date NOT NULL,
    town        text NOT NULL,
    delivery    numeric(10, 2) NOT NULL,
    net         numeric(12, 2) NOT NULL,
    vat         numeric(12, 2) NOT NULL,
    total       numeric(12, 2) NOT NULL CHECK (total = net + vat),
    created_at  timestamptz NOT NULL DEFAULT now(),
    -- The confirmation must be in the outbox, and that needs a person's approval.
    FOREIGN KEY (request_id, draft_no) REFERENCES outbox (request_id, draft_no)
);

CREATE TABLE IF NOT EXISTS order_lines (
    request_id  bigint NOT NULL REFERENCES orders (request_id),
    sku         text NOT NULL,
    name        text NOT NULL,
    quantity    integer NOT NULL CHECK (quantity > 0),
    unit_price  numeric(10, 2) NOT NULL,
    discount_percent numeric(4, 1) NOT NULL,
    total       numeric(12, 2) NOT NULL,
    PRIMARY KEY (request_id, sku)
);
