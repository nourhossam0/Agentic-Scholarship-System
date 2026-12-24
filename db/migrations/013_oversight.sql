-- Human oversight: how much the assistant may do alone, cases handed to a person, and an append-only log.
ALTER TABLE user_accounts ADD COLUMN IF NOT EXISTS autonomy text NOT NULL DEFAULT 'automatic'
    CHECK (autonomy IN ('ask_first', 'automatic'));

CREATE TABLE IF NOT EXISTS escalations (
    escalation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES user_accounts(user_id) ON DELETE CASCADE,
    conversation_id uuid REFERENCES conversations(conversation_id) ON DELETE SET NULL,
    reason text NOT NULL,
    details jsonb NOT NULL,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    resolution text,
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    CHECK ((status = 'resolved') = (resolved_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS escalations_user_idx ON escalations (user_id, status, created_at DESC);

-- user_id has no foreign key: a log entry outlives the account, and it holds no names or message text.
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL,
    actor text NOT NULL CHECK (actor IN ('student', 'assistant', 'system')),
    event text NOT NULL,
    details jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_log_user_idx ON audit_log (user_id, audit_id DESC);
CREATE OR REPLACE FUNCTION audit_log_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only';
END $$;
CREATE OR REPLACE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_is_append_only();
CREATE OR REPLACE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_is_append_only();
