-- A published closure notice is evidence, not a deletion or a new programme mapping.
CREATE TABLE IF NOT EXISTS research_program_availability (
    program_id bigint NOT NULL REFERENCES programs(program_id),
    status text NOT NULL CHECK (status IN ('closure_announced')),
    source_url text NOT NULL,
    retrieved_at timestamptz NOT NULL,
    excerpt text NOT NULL,
    source_hash text NOT NULL,
    verification_status text NOT NULL DEFAULT 'automatically_extracted_unreviewed',
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(program_id,source_hash)
);
