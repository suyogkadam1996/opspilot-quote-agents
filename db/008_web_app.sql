-- People who may sign in to the web app.
CREATE TABLE IF NOT EXISTS users (
    email         text PRIMARY KEY,
    name          text NOT NULL,
    role          text NOT NULL CHECK (role IN ('sales', 'manager', 'finance')),
    password_hash text NOT NULL
);

-- In the public demo, every visitor sees only the requests of their own visit. Empty = no demo.
ALTER TABLE requests ADD COLUMN IF NOT EXISTS visitor text;
CREATE INDEX IF NOT EXISTS requests_visitor ON requests (visitor);
