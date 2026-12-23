"""Regression checks for catalogue redirect identity and labelled languages."""
from research_engine import extract_program
from research_engine.candidate_store import preview_program
from research_engine.catalogue_enrichment import historical_url
from research_engine.extraction_validation import teaching_language_values
from test_candidate_store import PreviewConnection
from test_extraction import PROGRAM, research_for


def test_same_host_https_redirect_requires_unique_grounded_identity():
    research = research_for()
    old = PROGRAM.replace('https:', 'http:')
    new = PROGRAM + '-new'
    page = research.sources.pop(PROGRAM)
    page.requested_url = old
    page.final_url = new
    research.sources[old] = page
    research.university_url = old
    program = research.programs[0]
    program.url = old
    program.page = old
    result = extract_program(research)
    row = {'program_id': 1, 'name': result.target.program_name, 'university_name': result.target.university,
           'program_url': old, 'degree_level': 'Master'}
    assert preview_program(PreviewConnection([row]), result).program_id == 1
    assert preview_program(PreviewConnection([dict(row, program_url=new)]), result).program_id == 1
    assert preview_program(PreviewConnection([row, dict(row, program_id=2, program_url=new)]), result).status == 'unresolved'
    page.final_url = 'https://outside.example/program'
    assert preview_program(PreviewConnection([row]), extract_program(research)).status == 'unresolved'


def test_language_labels_and_historical_catalogue():
    assert teaching_language_values('Teaching Language:\n: English and German', 'Programme facts') == ['English', 'German']
    assert teaching_language_values('- English', 'Language of instruction') == ['English']
    assert teaching_language_values('Language: English', 'Admission requirements') == []
    assert teaching_language_values('German and/or English', 'Language of instruction') == []
    assert historical_url('https://example.org/catalogs/2016-2017/program')
    assert not historical_url('https://example.org/program/12345')
