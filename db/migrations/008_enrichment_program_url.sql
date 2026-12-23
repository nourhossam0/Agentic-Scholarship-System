-- Permit audited replacement of a catalogue URL after a verified same-host HTTPS redirect.
ALTER TABLE research_enrichment_audit DROP CONSTRAINT research_enrichment_audit_field_name_check;
ALTER TABLE research_enrichment_audit ADD CONSTRAINT research_enrichment_audit_field_name_check
    CHECK (field_name IN ('field','duration_months','language','description','program_url'));
