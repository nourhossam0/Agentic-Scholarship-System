-- Additional exact regulatory evidence and old/new values for a scholarship update.
CREATE TABLE IF NOT EXISTS research_scholarship_regulation_audit (
    regulation_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scholarship_id bigint NOT NULL REFERENCES scholarships(scholarship_id),
    source_url text NOT NULL,
    retrieved_at timestamptz NOT NULL,
    source_hash text NOT NULL,
    excerpt text NOT NULL,
    previous_values jsonb NOT NULL,
    new_values jsonb NOT NULL,
    verification_status text NOT NULL DEFAULT 'automatically_extracted_unreviewed',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(scholarship_id,source_hash)
);
