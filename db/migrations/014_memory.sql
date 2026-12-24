-- What the assistant may remember across conversations: one short record per completed look-up.
-- Names and search filters only. Fees, deadlines, verdicts, chat text and document text are never stored.
CREATE TABLE IF NOT EXISTS memories (
    memory_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES user_accounts(user_id) ON DELETE CASCADE,
    conversation_id uuid NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    kind text NOT NULL,
    summary text NOT NULL CHECK (length(summary) <= 600),
    fingerprint text NOT NULL,
    search tsvector GENERATED ALWAYS AS (to_tsvector('english', summary)) STORED,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    UNIQUE (user_id, fingerprint)
);
CREATE INDEX IF NOT EXISTS memories_user_idx ON memories (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS memories_search_idx ON memories USING gin (search);
