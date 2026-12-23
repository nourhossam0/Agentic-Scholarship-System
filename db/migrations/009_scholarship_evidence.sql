-- Evidence for formally named opportunities; university-linked does not imply eligibility for every program.
CREATE TABLE IF NOT EXISTS research_scholarship_evidence (
    scholarship_id bigint PRIMARY KEY REFERENCES scholarships(scholarship_id),
    opportunity_key text UNIQUE NOT NULL,
    source_url text NOT NULL,
    retrieved_at timestamptz NOT NULL,
    excerpt text NOT NULL,
    eligibility_scope text NOT NULL,
    verification_status text NOT NULL DEFAULT 'automatically_extracted_unreviewed',
    created_at timestamptz NOT NULL DEFAULT now()
);
