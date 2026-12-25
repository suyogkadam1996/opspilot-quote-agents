-- Agents of other teams that may ask our Pricer. We store only a scrambled copy of each key.
CREATE TABLE IF NOT EXISTS partners (
    name        text PRIMARY KEY,
    key_hash    text NOT NULL UNIQUE,
    active      boolean NOT NULL DEFAULT true,
    created_at  timestamptz NOT NULL DEFAULT now()
);
