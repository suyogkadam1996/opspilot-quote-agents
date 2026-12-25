-- One row per email. It is written BEFORE any worker starts, so no request can get lost.
-- LangGraph keeps the detailed progress in its own tables (checkpoints...).

CREATE TABLE IF NOT EXISTS requests (
    id          bigint GENERATED ALWAYS AS IDENTITY (START WITH 1001) PRIMARY KEY,
    sender      text NOT NULL,
    subject     text NOT NULL,
    email       text NOT NULL,
    received_on date NOT NULL,
    status      text NOT NULL DEFAULT 'new',
    problem     text,                           -- why it stopped, if it stopped
    updated_at  timestamptz NOT NULL DEFAULT now()
);
