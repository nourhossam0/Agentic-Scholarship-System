-- Automated canonical enrichment is distinct from human-reviewed promotion.
CREATE TABLE IF NOT EXISTS research_enrichment_audit (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    program_id bigint NOT NULL REFERENCES programs(program_id),
    candidate_id text NOT NULL REFERENCES research_program_candidates(candidate_id),
    field_name text NOT NULL CHECK (field_name IN ('field','duration_months','language','description')),
    previous_value jsonb,
    new_value jsonb NOT NULL,
    evidence jsonb NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(),
    verification_status text NOT NULL DEFAULT 'automatically_extracted_unreviewed',
    UNIQUE (program_id, candidate_id, field_name)
);
