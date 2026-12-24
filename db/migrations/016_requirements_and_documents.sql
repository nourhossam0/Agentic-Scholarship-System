-- What our check of each program found. Only 'active' programs are searched and recommended; nothing is deleted.
CREATE TABLE IF NOT EXISTS program_reviews (
    program_id integer PRIMARY KEY REFERENCES programs(program_id) ON DELETE CASCADE,
    status text NOT NULL CHECK (status IN ('active', 'unresolved', 'closed', 'duplicate', 'wrong_level')),
    reason text NOT NULL,
    current_name text,
    official_url text,
    source_url text,
    excerpt text,
    duplicate_of integer REFERENCES programs(program_id),
    requirements_status text NOT NULL CHECK (requirements_status IN ('verified', 'partial', 'not_published', 'inaccessible', 'extraction_failed', 'not_checked')),
    requirements_note text,
    checked_on date NOT NULL,
    CHECK ((status = 'duplicate') = (duplicate_of IS NOT NULL)),
    CHECK (status <> 'closed' OR excerpt IS NOT NULL)
);

-- One admission requirement of one program, with the official link and wording.
CREATE TABLE IF NOT EXISTS program_requirements (
    requirement_id serial PRIMARY KEY,
    program_id integer NOT NULL REFERENCES programs(program_id) ON DELETE CASCADE,
    category text NOT NULL CHECK (category IN ('academic', 'language', 'document', 'additional')),
    kind text NOT NULL CHECK (kind IN ('degree', 'field', 'excluded_field', 'gpa', 'credits', 'subject',
        'ielts', 'toefl', 'english_level', 'german_level', 'english_proof', 'document', 'experience', 'test', 'interview', 'fee', 'other')),
    applies text NOT NULL DEFAULT 'mandatory' CHECK (applies IN ('mandatory', 'optional', 'conditional')),
    condition text,
    applicant_group text NOT NULL DEFAULT 'all' CHECK (applicant_group IN ('all', 'eu_eea', 'non_eu_eea', 'home', 'international')),
    any_of text,                 -- requirements of a program with the same value are alternatives: one is enough
    summary text NOT NULL,
    min_value numeric(8, 2),
    scale numeric(8, 2),         -- maximum of the grading scale or test, when min_value refers to one
    min_component numeric(5, 1), -- lowest accepted part score of a language test
    level text,                  -- CEFR level or UK degree class
    subjects text[] NOT NULL DEFAULT '{}',
    document_type text,
    quantity integer NOT NULL DEFAULT 1 CHECK (quantity > 0),
    cycle text,
    source_url text NOT NULL,
    excerpt text NOT NULL,
    checked_on date NOT NULL,
    CHECK ((kind = 'document') = (document_type IS NOT NULL)),
    CHECK (applies <> 'conditional' OR condition IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS program_requirements_program ON program_requirements (program_id);
CREATE INDEX IF NOT EXISTS program_requirements_document ON program_requirements (document_type) WHERE document_type IS NOT NULL;

-- Official application deadlines. closes_on has a year; repeats_on (MM-DD) is a deadline that the page states without one.
CREATE TABLE IF NOT EXISTS program_deadlines (
    deadline_id serial PRIMARY KEY,
    program_id integer NOT NULL REFERENCES programs(program_id) ON DELETE CASCADE,
    applicant_group text NOT NULL DEFAULT 'all' CHECK (applicant_group IN ('all', 'eu_eea', 'non_eu_eea', 'home', 'international')),
    intake text NOT NULL,
    opens_on date,
    closes_on date,
    repeats_on text CHECK (repeats_on ~ '^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'),
    note text,
    source_url text NOT NULL,
    excerpt text NOT NULL,
    checked_on date NOT NULL,
    CHECK ((closes_on IS NULL) <> (repeats_on IS NULL))
);
CREATE INDEX IF NOT EXISTS program_deadlines_program ON program_deadlines (program_id);

-- Files of one student. The content stays in the database, so nobody can reach it without the owner's session.
CREATE TABLE IF NOT EXISTS student_documents (
    document_id bigserial PRIMARY KEY,
    student_id bigint NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    program_id integer REFERENCES programs(program_id) ON DELETE SET NULL, -- only for a document written for one program
    document_type text NOT NULL,
    file_name text NOT NULL,
    media_type text NOT NULL,
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 5000000),
    sha256 text NOT NULL,
    content bytea NOT NULL,
    status text NOT NULL CHECK (status IN ('uploaded', 'read', 'unreadable', 'quarantined', 'confirmed')),
    extracted jsonb NOT NULL DEFAULT '{}'::jsonb,
    note text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS student_documents_owner ON student_documents (student_id, document_type);

ALTER TABLE students ADD COLUMN IF NOT EXISTS ielts_lowest numeric(2, 1) CHECK (ielts_lowest BETWEEN 0 AND 9);
ALTER TABLE students ADD COLUMN IF NOT EXISTS german_level text;
