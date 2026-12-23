"""Candidate-store tests. Database tests require an explicitly isolated local cluster."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import os

import psycopg
from psycopg.rows import dict_row
import pytest

from research_engine import extract_program
from research_engine.candidate_store import _snapshot, _url, get_candidate, import_candidate, preview_program
from test_extraction import PROGRAM, research_for


class Cursor:
    def __init__(self, rows):
        self.rows = rows
    def fetchall(self):
        return self.rows


class PreviewConnection:
    def __init__(self, rows):
        self.rows = rows
    def execute(self, sql, params):
        assert sql.lstrip().startswith('SELECT')
        return Cursor(self.rows)


def test_preview_requires_unique_url_name_and_institution():
    result = extract_program(research_for())
    row = {'program_id': 1, 'name': result.target.program_name,
           'university_name': result.target.university, 'program_url': PROGRAM, 'degree_level': 'Master'}
    assert preview_program(PreviewConnection([row]), result).program_id == 1
    assert preview_program(PreviewConnection([row, dict(row, program_id=2)]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([row, dict(row, program_id=2, name='Other program')]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([row, dict(row, program_id=2, name='Other program', program_url='HTTPS://EXAMPLE.ORG:443/program')]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([dict(row, program_url=PROGRAM + '-other')]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([dict(row, degree_level='Bachelor')]), result).status == 'unresolved'
    assert preview_program(PreviewConnection([dict(row, university_name='Another institution')]), result).status == 'unresolved'
    assert _url('HTTPS://EXAMPLE.ORG:443/program') == 'https://example.org/program'
    assert _url('https://example.org/program?x=1') != _url('https://example.org/program?x=2')


def test_snapshot_keeps_complete_evidence_and_repeat_identity():
    from research_engine.extraction_models import FieldState
    result = extract_program(research_for())
    result.program.provenance['campus'] = FieldState(status='unsupported', reason='No supporting source')
    first, payload = _snapshot(result)
    assert first == _snapshot(type(result).model_validate(payload))[0]
    assert payload == result.model_dump(mode='json')
    assert payload['sources'] and payload['program']['provenance']['name']['candidates'][0]['evidence']
    assert payload['program']['provenance']['campus']['status'] == 'unsupported'
    changed = result.model_copy(deep=True)
    changed.research_gaps.append('newly reported gap')
    assert first != _snapshot(changed)[0]


@pytest.fixture(scope='module')
def disposable_database():
    url = os.environ.get('CANDIDATE_TEST_DATABASE_URL')
    if not url:
        pytest.skip('Disposable PostgreSQL not configured')
    conn = psycopg.connect(url, row_factory=dict_row, autocommit=True)
    actual = conn.execute("SELECT current_database() AS db, current_setting('port') AS port, current_setting('data_directory') AS dir").fetchone()
    root = Path(__file__).resolve().parents[1] / 'outputs'
    expected = {'55489': (root / 'phase10_test_cluster').resolve(),
                '55490': (root / 'phase10_review_cluster').resolve()}
    test_db = actual['db'] == 'postgres' or actual['db'].startswith('phase10_test_')
    if not test_db or actual['port'] not in expected or Path(actual['dir']).resolve() != expected[actual['port']]:
        conn.close()
        pytest.fail('Refusing database writes outside the dedicated disposable cluster')
    conn.execute('CREATE TABLE IF NOT EXISTS universities (university_id bigint PRIMARY KEY, name text NOT NULL)')
    conn.execute('CREATE TABLE IF NOT EXISTS programs (program_id bigint PRIMARY KEY, university_id bigint NOT NULL REFERENCES universities, name text NOT NULL, program_url text, degree_level text)')
    migration = (Path(__file__).resolve().parents[1] / 'db/migrations/004_research_candidates.sql').read_text(encoding='utf-8')
    conn.execute(migration)
    conn.execute(migration)
    yield url
    conn.close()


def test_transactional_import_roundtrip_and_concurrent_duplicates(disposable_database):
    url = disposable_database
    result = extract_program(research_for())
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute('INSERT INTO universities VALUES (%s, %s) ON CONFLICT DO NOTHING', (21, result.target.university))
        conn.execute('INSERT INTO programs VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING',
                     (31, 21, result.target.program_name, result.target.program_url, 'Master'))
        conn.execute('INSERT INTO programs VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING',
                     (32, 21, 'Another MSc', 'https://example.org/other', 'Master'))
        conn.commit()
        before = conn.execute('SELECT * FROM programs ORDER BY program_id').fetchall()
        first = import_candidate(conn, result)
        conn.commit()
        assert first.program_id == 31
        saved, meta = get_candidate(conn, first.candidate_id)
        assert saved == result and meta['program_id'] == 31
        assert import_candidate(conn, result).candidate_id == first.candidate_id
        conn.commit()
        assert conn.execute('SELECT count(*) AS n FROM research_program_candidates WHERE candidate_id=%s', (first.candidate_id,)).fetchone()['n'] == 1
        assert conn.execute('SELECT * FROM programs ORDER BY program_id').fetchall() == before
        changed = result.model_copy(deep=True)
        changed.research_gaps.append('rollback check')
        changed_id = _snapshot(changed)[0]
        import_candidate(conn, changed)
        conn.rollback()
        assert get_candidate(conn, changed_id) is None
    concurrent = result.model_copy(deep=True)
    concurrent.research_gaps.append('concurrent test')
    def run():
        with psycopg.connect(url, row_factory=dict_row) as conn:
            return import_candidate(conn, concurrent).candidate_id
    with ThreadPoolExecutor(max_workers=2) as executor:
        ids = list(executor.map(lambda _: run(), range(2)))
    assert ids[0] == ids[1]
    with psycopg.connect(url, row_factory=dict_row) as conn:
        assert conn.execute('SELECT count(*) AS n FROM research_program_candidates WHERE candidate_id=%s', (ids[0],)).fetchone()['n'] == 1


def test_rejects_invalid_candidate_evidence_reference():
    result = extract_program(research_for())
    altered = result.model_copy(deep=True)
    altered.program.provenance['name'].candidates[0].evidence[0].chunk_id = 'unknown'
    with pytest.raises(ValueError, match='source and chunk metadata'):
        _snapshot(altered)


def test_unresolved_identity_does_not_claim_link():
    result = extract_program(research_for())
    altered = result.model_copy(deep=True)
    from research_engine.extraction_models import ProgramIdentity
    altered.program = ProgramIdentity()
    assert preview_program(PreviewConnection([]), altered).status == 'unresolved'


def test_scoped_records_and_shared_sources_roundtrip(disposable_database):
    from research_engine import prepare_evidence
    from test_extraction import PROGRAM, SUPPORT, content, verified
    from research_engine.extraction_validation import merge_records

    research = research_for(shared=True)
    research.sources[PROGRAM].content += (
        '\n\nInternational tuition EUR 1700 per semester for academic year 2027/28.'
        '\n\nInternational tuition EUR 1800 per semester for academic year 2026/27.'
        '\n\nIELTS Academic 6.5 or TOEFL iBT 90 required unless previous degree taught in English.'
        '\n\nApplication period for winter semester: 01.02. – 31.05.'
    )
    research.sources[PROGRAM].content += '\n\nApplication period for summer semester: 01.03.2027 - 31.05.2027.'
    index = prepare_evidence(research)
    result = extract_program(research)
    fee1 = verified(index, 'fee', '| International | EUR 1500 | per semester | 2026/27 |', {'fee_type': 'tuition', 'amount': 1500})
    fee2 = verified(index, 'fee', 'International tuition EUR 1700 per semester for academic year 2027/28.', {'fee_type': 'tuition', 'amount': 1700})
    deadline = verified(index, 'deadline', 'Application period for winter semester: 01.02. – 31.05.',
                        {'kind': 'application', 'closing_date': {'year': None, 'month': 5, 'day': 31, 'precision': 'partial'}})
    deadline2 = verified(index, 'deadline', 'Application period for summer semester: 01.03.2027 - 31.05.2027.',
                         {'kind': 'application', 'closing_date': {'year': 2027, 'month': 5, 'day': 31, 'precision': 'exact'}})
    language = verified(index, 'language', 'IELTS Academic 6.5 or TOEFL iBT 90 required.', {'test': 'ielts_academic', 'overall_score': 6.5})
    shared = verified(index, 'document', "All Master's applicants must supply academic transcripts.", {'document': 'academic transcripts'}, source=SUPPORT)
    assert shared.document == 'academic transcripts'
    result.financial = [fee1, fee2]
    result.deadlines = [deadline, deadline2]
    exemption = verified(index, 'language', 'IELTS Academic 6.5 or TOEFL iBT 90 required unless previous degree taught in English.',
                         {'test': 'ielts_academic', 'overall_score': 6.5})
    result.language = [language, exemption]
    result.documents = [shared]
    # Preserve a field conflict and unknown states, including original evidence.
    competing = verified(index, 'fee', 'International tuition EUR 1800 per semester for academic year 2026/27.', {'fee_type': 'tuition', 'amount': 1800})
    conflict, _ = merge_records('fee', fee1, competing, index)
    assert conflict.provenance['amount'].status == 'conflicting'
    result.financial.append(conflict)
    with psycopg.connect(disposable_database, row_factory=dict_row) as conn:
        saved_id = import_candidate(conn, result).candidate_id
        saved, _ = get_candidate(conn, saved_id)
        assert saved == result
        assert len(saved.financial) == 3
        assert saved.financial[2].provenance['amount'].status == 'conflicting'
        assert len(saved.financial[2].provenance['amount'].candidates) == 2
        assert saved.financial[0].academic_year != saved.financial[1].academic_year
        assert saved.deadlines[0].closing_date.year is None
        assert saved.deadlines[1].closing_date.year == 2027
        assert saved.deadlines[0].intake != saved.deadlines[1].intake
        assert saved.language[0].relationship == 'alternative'
        assert saved.language[1].condition and 'unless previous degree' in saved.language[1].condition
        assert saved.language[1].provenance['condition_expression'].status == 'needs_review'
        source_id = saved.documents[0].provenance['document'].candidates[0].evidence[0].source_id
        assert next(source for source in saved.sources if source.source_id == source_id).applicability == 'general'


def test_import_failure_rolls_back(disposable_database):
    result = extract_program(research_for())
    result.research_gaps.append('injected failure')
    class FailingConnection:
        def __init__(self, inner): self.inner = inner
        def transaction(self): return self.inner.transaction()
        def execute(self, sql, params):
            if 'SELECT program_id, match_status, match_reason FROM research_program_candidates' in sql:
                raise RuntimeError('simulated storage failure after insert')
            return self.inner.execute(sql, params)
    with psycopg.connect(disposable_database, row_factory=dict_row) as conn:
        with pytest.raises(RuntimeError, match='simulated storage failure'):
            import_candidate(FailingConnection(conn), result)
        assert get_candidate(conn, _snapshot(result)[0]) is None


def test_two_programs_keep_shared_policy_and_specific_exceptions(disposable_database):
    from research_engine import prepare_evidence
    from test_extraction import PROGRAM, SUPPORT, verified

    first_research = research_for(shared=True)
    second_research = research_for(shared=True)
    second_url = 'https://example.org/other'
    old_page = second_research.sources.pop(PROGRAM)
    old_page.requested_url = second_url
    old_page.final_url = second_url
    old_page.content = ('# Another MSc\n\nMinimum GPA 3.0 on a 4.0 grading scale.'
                        '\n\nAcademic transcripts are not required for this program.')
    second_research.sources[second_url] = old_page
    program = second_research.programs[0]
    program.name = 'Another MSc'
    program.url = second_url
    program.page = second_url
    first_index = prepare_evidence(first_research)
    second_index = prepare_evidence(second_research)
    first = extract_program(first_research)
    second = extract_program(second_research)
    quote = "All Master's applicants must supply academic transcripts."
    first.documents = [verified(first_index, 'document', quote, {'document': 'academic transcripts'}, source=SUPPORT)]
    second.documents = [verified(second_index, 'document', quote, {'document': 'academic transcripts'}, source=SUPPORT),
                        verified(second_index, 'document', 'Academic transcripts are not required for this program.',
                                 {'document': 'Academic transcripts'})]
    first.academic = [verified(first_index, 'academic', 'Minimum German grade 2.5; lower numbers are better. German grading scale.',
                               {'kind': 'grade', 'grade': 2.5})]
    second.academic = [verified(second_index, 'academic', 'Minimum GPA 3.0 on a 4.0 grading scale.',
                                {'kind': 'grade', 'grade': 3.0})]
    with psycopg.connect(disposable_database, row_factory=dict_row) as conn:
        a = import_candidate(conn, first)
        b = import_candidate(conn, second)
        saved_a, _ = get_candidate(conn, a.candidate_id)
        saved_b, _ = get_candidate(conn, b.candidate_id)
        assert (a.program_id, b.program_id) == (31, 32)
        assert (saved_a.academic[0].grade, saved_b.academic[0].grade) == (2.5, 3.0)
        ref_a = saved_a.documents[0].provenance['document'].candidates[0].evidence[0]
        ref_b = saved_b.documents[0].provenance['document'].candidates[0].evidence[0]
        assert ref_a.source_id == ref_b.source_id
        assert next(s for s in saved_b.sources if s.source_id == ref_b.source_id).applicability == 'general'
        assert saved_b.documents[1].requirement_status == 'not_required'
        exception = saved_b.documents[1].provenance['document'].candidates[0].evidence[0]
        assert next(s for s in saved_b.sources if s.source_id == exception.source_id).applicability == 'program_specific'
