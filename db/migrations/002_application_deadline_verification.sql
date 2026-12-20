-- 002_application_deadline_verification.sql
-- Additive: lets an application record a deadline that a person confirmed on an official page.
-- applications.application_deadline is used ONLY for such confirmed deadlines; the program's
-- deadline (programs.application_deadline, imported from StudyQA) is reported as an estimate.
ALTER TABLE applications ADD COLUMN IF NOT EXISTS deadline_source_url  text;
ALTER TABLE applications ADD COLUMN IF NOT EXISTS deadline_verified_at timestamptz;
ALTER TABLE applications ADD COLUMN IF NOT EXISTS deadline_verified_by text;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'applications_deadline_verification_check') THEN
        -- table was empty when this was written, so every existing row satisfies it
        ALTER TABLE applications ADD CONSTRAINT applications_deadline_verification_check CHECK (
            deadline_verified_at IS NULL
            OR (application_deadline IS NOT NULL AND deadline_source_url IS NOT NULL AND deadline_verified_by IS NOT NULL));
    END IF;
END $$;
