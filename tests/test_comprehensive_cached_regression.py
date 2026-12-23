"""Hand-labelled cached-source regression cases (not a dataset-wide metric)."""
import json
from pathlib import Path
import pytest
from research_engine import ResearchResult, extract_program

ROOT = Path('outputs/catalogue_enrichment')


def replay(pid):
    path = ROOT / str(pid) / 'research.json'
    if not path.exists():
        pytest.skip('Retained official research required')
    return extract_program(ResearchResult.model_validate_json(path.read_text(encoding='utf-8')))


def test_trier_explicit_tuition_and_separate_fee():
    result = replay(3)
    assert [(x.fee_type,x.amount) for x in result.financial] == [('tuition',0),('semester_contribution',None)]
    assert any(x.duration==3 and x.duration_unit=='semesters' for x in result.study_options)


def test_freiburg_conditional_deadline_ranges_and_languages():
    result = replay(70)
    actual = {(x.intake.lower(),x.applicant_category,x.opening_date.month,x.opening_date.day,x.closing_date.month,x.closing_date.day)
              for x in result.deadlines if x.opening_date and x.closing_date}
    assert {('winter semester','non-EU',4,15,5,31),('winter semester','EU',4,15,7,15),
            ('summer semester','non-EU',11,1,12,15),('summer semester','EU',11,1,1,15)} <= actual
    assert all(x.closing_date.year is None for x in result.deadlines if x.closing_date)
    assert result.program.teaching_languages == ['German','English']
    assert any('and/or' in ref.excerpt for c in result.program.provenance['teaching_languages'].candidates for ref in c.evidence)


def test_cornell_linked_application_deadline():
    result = replay(101)
    assert any(x.closing_date and x.closing_date.month==1 and x.closing_date.day==18 and x.closing_date.year is None and x.intake=='Fall' for x in result.deadlines)


@pytest.mark.parametrize('pid,expected',[(20,{(4,'semesters')}),(65,{(4,'semesters'),(6,'semesters')}),(6,{(2,'years')})])
def test_preserve_existing_duration_facts(pid,expected):
    result = replay(pid)
    assert expected <= {(x.duration,x.duration_unit) for x in result.study_options}
    if pid==65:
        assert {(4,'full_time'),(6,'part_time')} <= {(x.duration,x.attendance) for x in result.study_options}
    if pid==6:
        assert result.program.teaching_languages==['English']


def test_gottingen_languages():
    assert replay(10).program.teaching_languages==['English','German']


def test_no_assessment_date_as_application_deadline():
    from research_engine.extraction_validation import _date_support
    from research_engine.extraction_models import DateValue
    value=DateValue(year=2027,month=3,day=3,precision='exact')
    assert not _date_support(value,'closing_date','Test date application period summer semester 2027: 03 March, 2027','Important Dates and Deadlines')


def test_passau_application_paths():
    result=replay(20)
    winter={(x.pathway,x.opening_date.day,x.closing_date.day) for x in result.deadlines if x.intake=='winter semester' and x.opening_date and x.closing_date}
    assert {('direct applications',15,31),('applications via uni-assist e.V.',1,31)} <= winter


def test_recovered_royal_holloway_fee_footnote_and_course_options():
    paths=list(Path('outputs/catalogue_comprehensive/86').glob('replacement_*_research.json'))
    if not paths:pytest.skip('Recovered official page required')
    result=extract_program(ResearchResult.model_validate_json(paths[0].read_text(encoding='utf-8')))
    assert not any(x.duration==2 and x.attendance=='full_time' for x in result.study_options)
    assert {(x.amount,x.currency,x.period,x.applicant_category,x.academic_year,x.study_mode) for x in result.financial} >= {
        (12500,'GBP','annual','domestic','2027/28','full_time'),(25500,'GBP','annual','EU and international students','2027/28','full_time')}


def test_recovered_notre_dame_separate_deadline_statements():
    paths=list(Path('outputs/catalogue_comprehensive/26').glob('replacement_*_research.json'))
    if not paths:pytest.skip('Recovered official page required')
    result=extract_program(ResearchResult.model_validate_json(paths[0].read_text(encoding='utf-8')))
    assert {(x.intake,x.closing_date.month,x.closing_date.day,x.closing_date.year) for x in result.deadlines if x.closing_date} >= {('fall semester',12,15,None),('spring semester',10,15,None)}


def test_closed_program_notice_is_scoped_to_named_program():
    import json,hashlib
    from research_engine.retrieval import ContentResult
    from research_engine.program_availability import closure_proposal
    root=Path('outputs/catalogue_comprehensive'); paths=list((root/'73').glob('replacement_*_primary.json'))
    if not paths:pytest.skip('Retrieved official closure notice required')
    row=next(x for x in json.loads((root/'baseline.json').read_text(encoding='utf-8')) if x['program_id']==73)
    home=ContentResult.model_validate_json((root/'urls'/(hashlib.sha256(row['university_url'].encode()).hexdigest()+'.json')).read_text(encoding='utf-8'))
    page=ContentResult.model_validate_json(paths[0].read_text(encoding='utf-8'))
    assert closure_proposal(row,page,home)['status']=='closure_announced'
    assert closure_proposal(dict(row,name='Computer Science'),page,home) is None
