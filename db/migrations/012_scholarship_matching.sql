-- Structured, source-backed scholarship facts for search and per-condition matching.
ALTER TABLE scholarships
    ADD COLUMN IF NOT EXISTS slug text UNIQUE,
    ADD COLUMN IF NOT EXISTS study_countries text[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS study_levels text[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS amount_period text,
    ADD COLUMN IF NOT EXISTS cycle text,
    ADD COLUMN IF NOT EXISTS cycle_status text NOT NULL DEFAULT 'see_source'
        CHECK (cycle_status IN ('closed', 'upcoming', 'dated', 'rolling', 'see_source')),
    ADD COLUMN IF NOT EXISTS opens_on date,
    ADD COLUMN IF NOT EXISTS deadline_note text,
    ADD COLUMN IF NOT EXISTS note text,
    ADD COLUMN IF NOT EXISTS conditions jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS evidence jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS verification_status text NOT NULL DEFAULT 'automatically_extracted_unreviewed'
        CHECK (verification_status IN ('automatically_extracted_unreviewed', 'source_text_matched', 'human_confirmed')),
    ADD COLUMN IF NOT EXISTS confirmed_by text,
    ADD COLUMN IF NOT EXISTS confirmed_on date,
    ADD CONSTRAINT scholarships_confirmation_check
        CHECK (verification_status <> 'human_confirmed' OR (confirmed_by IS NOT NULL AND confirmed_on IS NOT NULL));

-- Scholarships recorded earlier belong to a university, so their country of study is known.
UPDATE scholarships s SET study_countries = ARRAY[u.country], study_levels = ARRAY['Master']
FROM universities u WHERE u.university_id = s.university_id AND s.slug IS NULL AND s.study_countries = '{}';
