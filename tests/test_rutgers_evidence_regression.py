"""Offline regressions: explicit evidence, no real review or network access."""
from research_engine import extract_program, prepare_evidence
from research_engine.candidate_store import _snapshot, preview_program
from test_candidate_store import PreviewConnection
from test_extraction import PROGRAM, SUPPORT, content, research_for, verified


def researched(text, *, name='M.S. Program'):
    research = research_for()
    research.programs[0].name = name
    research.programs[0].evidence = []
    research.sources[PROGRAM].content = text
    return research


def test_generic_heading_preserves_specific_degree_heading_without_matching():
    research = researched('# M.S. Program\n\n### Master of Science (M.S.) in Computer Science\n')
    result = extract_program(research)
    assert result.target.program_name == 'M.S. Program'
    assert result.program.name == 'Master of Science (M.S.) in Computer Science'
    assert result.program.provenance['name'].status == 'supported'
    assert result.program.provenance['url'].candidates[0].evidence[0].excerpt == '# M.S. Program'
    assert result.program.field == 'Computer Science' and result.program.degree_level == 'master'
    assert result.program.provenance['field'].candidates[0].evidence[0].excerpt == '### Master of Science (M.S.) in Computer Science'
    row = {'program_id': 1, 'name': 'Computer Science', 'university_name': result.target.university,
           'program_url': PROGRAM, 'degree_level': 'Master'}
    assert preview_program(PreviewConnection([row]), result).status == 'matched'
    assert preview_program(PreviewConnection([dict(row, name='Biology')]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([dict(row, degree_level='Bachelor')]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([dict(row, degree_level=None)]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([dict(row, university_name='Other University')]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([row, dict(row, program_id=2)]), result).status == 'unresolved'


def shared_admissions(statement, *, link=True, second_heading=''):
    research = research_for(shared=True)
    research.programs[0].name = 'M.S. Program'
    research.sources[PROGRAM].content = ('# M.S. Program\n\n### Master of Science (M.S.) in Computer Science\n\n'
        + second_heading + ('\n\n[Admission Requirements](' + SUPPORT + ')' if link else ''))
    research.sources[SUPPORT] = content(SUPPORT, '# Admission Requirements\n\n' + statement, pdf=True)
    return research


def test_explicit_linked_shared_statement_retains_identity_scope_evidence():
    text = ('Applicants to the M.S. in Computer Science program must have completed an accredited undergraduate degree '
            'in Computer Science or have completed the core prerequisite coursework.')
    result = extract_program(shared_admissions(text))
    record = next(r for r in result.academic if r.kind == 'prior_degree')
    assert record.requirement == text and record.relationship == 'alternative'
    assert record.provenance['condition_expression'].status == 'needs_review'
    refs = record.provenance['requirement'].candidates[0].evidence
    assert len(refs) == 3 and refs[0].excerpt == text
    assert 'Master of Science (M.S.) in Computer Science' in refs[1].excerpt
    assert 'Admission Requirements' in refs[2].excerpt
    assert any(d.code == 'program_scope_review' for d in result.diagnostics)
    assert _snapshot(result)[0]


def test_shared_policy_without_explicit_linked_matching_identity_abstains():
    for text, link, second in (
        ('Applicants must have completed an accredited undergraduate degree or prerequisite coursework.', True, ''),
        ('Applicants to the M.S. in Biology program must have completed an accredited undergraduate degree or prerequisite coursework.', True, ''),
        ('Applicants to the M.S. in Computer Science program must have completed an accredited undergraduate degree or prerequisite coursework.', False, ''),
        ('Applicants to the M.S. in Computer Science program and the M.S. in Biology program must have completed an accredited undergraduate degree or prerequisite coursework.', True, ''),
        ('Applicants to the M.S. in Computer Science program and the M.A. in Biology program must have completed an accredited undergraduate degree or prerequisite coursework.', True, ''),
        ('Applicants to the M.S. in Computer Science program must have completed an accredited undergraduate degree or prerequisite coursework.', True, '\n### Master of Science (M.S.) in Biology'),
    ):
        result = extract_program(shared_admissions(text, link=link, second_heading=second))
        assert not any(r.kind == 'prior_degree' for r in result.academic)


def test_generic_heading_does_not_make_a_linked_general_policy_specific():
    research = shared_admissions('Applicants must have completed an accredited undergraduate degree or prerequisite coursework.')
    research.sources[SUPPORT] = content(SUPPORT, '# M.S. Program\n\nApplicants must have completed an accredited undergraduate degree or prerequisite coursework.', pdf=True)
    research.programs[0].evidence[0].scope = 'program-linked'
    research.shared_sources = []
    result = extract_program(research)
    assert not result.academic


def test_shared_page_does_not_propagate_scope_to_other_paragraphs():
    text = ('Applicants to the M.S. in Computer Science program must have completed an accredited undergraduate degree '
            'or prerequisite coursework.\n\nFor international applicants, the GRE is optional but highly encouraged.\n\n'
            '## Application Deadlines\n\nInternational Students:\n\n- - Spring Term: September 15th Deadline\n'
            '  - Fall Term: February 1st Deadline')
    result = extract_program(shared_admissions(text))
    assert any(r.kind == 'prior_degree' for r in result.academic)
    assert not any(r.kind == 'gre' for r in result.academic) and not result.deadlines


def test_other_or_multiple_program_headings_do_not_establish_subject():
    for body in (
        '# M.S. Program\n\n## Other programs\n\n### Master of Science (M.S.) in Biology\n',
        '# M.S. Program\n\n### Master of Science (M.S.) in Biology\n\n### Master of Science (M.S.) in Physics\n',
        '# M.S. Program\n\n### Discover Computer Science\n',
    ):
        result = extract_program(researched(body))
        assert result.program.field is None and result.program.degree_level is None
        row = {'program_id': 2, 'name': 'Biology', 'university_name': result.target.university,
               'program_url': PROGRAM, 'degree_level': 'Master'}
        assert preview_program(PreviewConnection([row]), result).status == 'unresolved'


def test_gre_optional_and_recommendation_preserve_scope_and_wording():
    sentence = 'For international applicants, the GRE is optional but highly encouraged.'
    result = extract_program(researched('# Data Engineering MSc\n\n' + sentence, name='Data Engineering MSc'))
    gre = next(r for r in result.academic if r.kind == 'gre')
    assert gre.requirement_status == 'optional' and gre.applicant_category == 'international'
    assert gre.requirement == sentence and gre.provenance['requirement'].candidates[0].evidence[0].excerpt == sentence
    assert gre.condition_expression is not None


def test_ambiguous_gre_scope_must_abstain():
    sentence = 'The GRE is optional but highly encouraged for international applicants.'
    research = researched('# Data Engineering MSc\n\n' + sentence, name='Data Engineering MSc')
    result = extract_program(research)
    assert not any(r.kind == 'gre' for r in result.academic)
    proposed = verified(prepare_evidence(research), 'academic', sentence, {'kind': 'gre', 'requirement': sentence})
    assert proposed.kind is None and proposed.provenance['kind'].status == 'needs_review'


def test_nested_term_deadlines_retain_categories_and_no_year():
    text = ('# Data Engineering MSc\n\n## Application Deadlines\n\nInternational Students:\n\n'
            '- - Spring Term: September 15th Deadline\n  - Fall Term: February 1st Deadline\n\n'
            'US Citizens and Permanent Residents\n\n'
            '- - Spring Term: October 15th Deadline\n  - Fall Term: March 1st Deadline\n')
    result = extract_program(researched(text, name='Data Engineering MSc'))
    got = {(r.applicant_category, r.intake, r.closing_date.month, r.closing_date.day, r.closing_date.year)
           for r in result.deadlines if r.closing_date}
    assert got == {('international', 'Spring Term', 9, 15, None),
                   ('international', 'Fall Term', 2, 1, None),
                   ('US Citizens and Permanent Residents', 'Spring Term', 10, 15, None),
                   ('US Citizens and Permanent Residents', 'Fall Term', 3, 1, None)}
    assert all(r.closing_date.precision == 'partial' for r in result.deadlines)
    assert all(r.provenance['closing_date'].candidates[0].evidence for r in result.deadlines)


def test_nested_list_with_continuation_is_not_split_or_flattened():
    text = ('# Data Engineering MSc\n\n## Application Deadlines\n\nInternational Students:\n\n'
            '- - Spring Term: September 15th Deadline\n  - Fall Term: February 1st Deadline\n'
            '  Only for applicants with a visa.\n')
    result = extract_program(researched(text, name='Data Engineering MSc'))
    assert not any(r.closing_date for r in result.deadlines)


def test_portal_conflict_and_absent_values_remain_explicit():
    text = ('# Data Engineering MSc\n\n[Apply now](https://example.org/apply-a)\n\n'
            '[Apply now](https://example.org/apply-b)\n')
    result = extract_program(researched(text, name='Data Engineering MSc'))
    assert result.application[0].portal_url is None
    assert result.application[0].provenance['portal_url'].status == 'conflicting'
    assert len(result.application[0].provenance['portal_url'].candidates) == 2
    assert not result.financial and not result.deadlines


def test_standard_period_of_study_keeps_semesters_without_inventing_months():
    text = '# Data Engineering MSc\n\n## Standard Period of Study\n\n4 semesters required for the full degree programme.'
    result = extract_program(researched(text, name='Data Engineering MSc'))
    assert result.study_options[0].duration == 4
    assert result.study_options[0].duration_unit == 'semesters'
    assert result.study_options[0].duration_months is None
