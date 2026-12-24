-- Least privilege for the MCP tool server: catalogue is read-only, and accounts, sessions,
-- conversations and messages are not reachable at all. Applied after every migration run.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM studyqa_tools;
GRANT SELECT ON universities, programs, scholarships, research_program_candidates, research_candidate_reviews,
    research_program_observations, research_enrichment_audit, research_program_availability, research_promotion_audit,
    research_scholarship_evidence, research_scholarship_regulation_audit, program_costs,
    program_reviews, program_requirements, program_deadlines TO studyqa_tools;
-- Uploaded files: the tools see that a file exists, never its content or the values read from it.
GRANT SELECT (document_id, student_id, program_id, document_type, file_name, status) ON student_documents TO studyqa_tools;
GRANT SELECT, INSERT, UPDATE ON students, applications, application_documents, pending_actions TO studyqa_tools;
GRANT SELECT, INSERT ON application_status_history TO studyqa_tools;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO studyqa_tools;
