-- Customers' answers to our questions. Written down before any worker reads them.
CREATE TABLE IF NOT EXISTS answers (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id  bigint NOT NULL REFERENCES requests (id),
    email       text NOT NULL,
    received_on date NOT NULL
);
