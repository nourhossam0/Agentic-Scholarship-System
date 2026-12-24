-- What a program costs, for each group of applicants, with the official link and wording.
CREATE TABLE IF NOT EXISTS program_costs (
    cost_id serial PRIMARY KEY,
    program_id integer NOT NULL REFERENCES programs(program_id) ON DELETE CASCADE,
    applicant_group text NOT NULL CHECK (applicant_group IN ('all', 'eu_eea', 'non_eu_eea', 'home', 'international')),
    status text NOT NULL CHECK (status IN ('fee', 'no_tuition', 'not_published', 'inaccessible', 'extraction_failed')),
    amount numeric(12, 2) CHECK (amount > 0),
    currency char(3),
    period text CHECK (period IN ('year', 'semester', 'quarter', 'credit', 'program')),
    academic_year text,
    semester_contribution numeric(8, 2),
    note text,
    source_url text NOT NULL,
    excerpt text,
    checked_on date NOT NULL,
    UNIQUE (program_id, applicant_group),
    CHECK ((status = 'fee') = (amount IS NOT NULL AND currency IS NOT NULL AND period IS NOT NULL)),
    CHECK (status NOT IN ('fee', 'no_tuition') OR excerpt IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS program_costs_program ON program_costs (program_id);

-- A scholarship of one university must never be offered for the programs of another one.
ALTER TABLE scholarships ADD COLUMN IF NOT EXISTS scope text NOT NULL DEFAULT 'general' CHECK (scope IN ('general', 'university'));
UPDATE scholarships SET scope = 'university' WHERE university_id IS NOT NULL OR program_id IS NOT NULL;
