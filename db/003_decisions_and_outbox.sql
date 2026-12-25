-- Who decided what about which draft. Nothing is ever changed here, only added.
CREATE TABLE IF NOT EXISTS decisions (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id  bigint NOT NULL REFERENCES requests (id),
    draft_no    integer NOT NULL,              -- 1 = first draft, 2 = after one change, ...
    decision    text NOT NULL CHECK (decision IN ('approve', 'change', 'reject')),
    decided_by  text NOT NULL CHECK (decided_by <> ''),
    comment     text,
    decided_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (request_id, draft_no),             -- one decision per draft
    UNIQUE (id, request_id, draft_no, decision)
);

-- Emails to customers. This demo stops here; a mail service would pick them up.
--   A row must point to a decision about the same draft, and that decision must be 'approve'.
--   So the database itself refuses an email that nobody approved.
--   One row per draft: the same email can't be sent twice.
CREATE TABLE IF NOT EXISTS outbox (
    decision_id bigint NOT NULL,
    request_id  bigint NOT NULL,
    draft_no    integer NOT NULL,
    decision    text NOT NULL DEFAULT 'approve' CHECK (decision = 'approve'),
    recipient   text NOT NULL,
    subject     text NOT NULL,
    body        text NOT NULL,
    sent_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (request_id, draft_no),
    FOREIGN KEY (decision_id, request_id, draft_no, decision)
        REFERENCES decisions (id, request_id, draft_no, decision)
);
