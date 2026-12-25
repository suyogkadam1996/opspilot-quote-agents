-- What the worker needs to know: how often a request failed, and when to try again.
ALTER TABLE requests ADD COLUMN IF NOT EXISTS attempts integer NOT NULL DEFAULT 0;
ALTER TABLE requests ADD COLUMN IF NOT EXISTS next_try_at timestamptz;

-- Recognises an email that arrives twice. Older rows have none, and that is fine.
ALTER TABLE requests ADD COLUMN IF NOT EXISTS fingerprint text UNIQUE;
