-- Explicit, non-destructive publication of complete candidate snapshots.
-- No legacy program, fee or requirement column is overwritten.
CREATE TABLE IF NOT EXISTS research_program_observations (
    candidate_id text PRIMARY KEY REFERENCES research_program_candidates(candidate_id) ON DELETE RESTRICT,
    program_id bigint NOT NULL REFERENCES programs(program_id) ON DELETE RESTRICT,
    published_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS research_program_observations_program_idx
    ON research_program_observations (program_id, published_at DESC);
