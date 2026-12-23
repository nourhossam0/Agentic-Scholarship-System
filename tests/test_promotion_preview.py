from datetime import datetime, timedelta, timezone
import uuid

import psycopg
from psycopg.rows import dict_row
import pytest

from research_engine import extract_program, prepare_evidence
from research_engine.candidate_review import record_local_attestation, record_review
from research_engine.candidate_store import get_candidate, import_candidate
from research_engine.extraction_models import ProgramIdentity
from research_engine.promotion_preview import _age, preview_promotion
from test_candidate_store import disposable_database
from test_extraction import PROGRAM, research_for, verified


@pytest.fixture
def prepared(disposable_database):
    research = research_for()
    research.university += ' ' + uuid.uuid4().hex
    research.programs[0].university = research.university
    unique_url = PROGRAM + '-' + uuid.uuid4().hex
    page = research.sources.pop(PROGRAM)
    page.requested_url = page.final_url = unique_url
    page.content += '\n\nInternational tuition EUR 1700 per semester for academic year 2027/28.'
    research.sources[unique_url] = page
    research.programs[0].url = research.programs[0].page = unique_url
    for evidence in research.programs[0].evidence:
        evidence.linked_from = unique_url
    result = extract_program(research)
    index = prepare_evidence(research)
    result.financial = [verified(index, 'fee', 'International tuition EUR 1700 per semester for academic year 2027/28.',
                                 {'fee_type': 'tuition', 'amount': 1700})]
    program = result.program.model_dump(mode='json')
    candidate = dict(program['provenance']['name']['candidates'][0])
    candidate.update(value='Data Engineering', original='Data Engineering')
    program['field'] = 'Data Engineering'
    program['provenance']['field'] = {'status': 'supported', 'candidates': [candidate], 'reason': None}
    result.program = ProgramIdentity.model_validate(program)
    ident = 1000000000000 + (uuid.uuid4().int % 1000000000000)
    # Each test uses a unique identity and URL to prevent unrelated fixture rows matching.
    # The catalogue identity must still be the exact target from the snapshot.
    with psycopg.connect(disposable_database, row_factory=dict_row) as conn:
        conn.execute('ALTER TABLE programs ADD COLUMN IF NOT EXISTS field text')
        conn.execute('INSERT INTO universities (university_id, name) VALUES (%s,%s)', (ident, result.target.university))
        conn.execute('INSERT INTO programs (program_id, university_id, name, program_url, degree_level, field) VALUES (%s,%s,%s,%s,%s,%s)',
                     (ident, ident, result.target.program_name, result.target.program_url, 'master', 'Old field'))
        candidate_id = import_candidate(conn, result).candidate_id
        conn.commit()
    return disposable_database, candidate_id, ident


def run_preview(prepared, **kwargs):
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        return preview_promotion(conn, prepared[1], **kwargs)


def review(prepared):
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        record_review(conn, prepared[1], 'program', None, 'field', 0, 'accepted', 'reviewer', 'Checked source')
        conn.commit()


def attest(prepared, **overrides):
    args = {'operator': 'Local reviewer', 'source_checked_at': datetime.now(timezone.utc),
            'official_and_relevant': True, 'unconditional': True,
            'scope_notes': 'No conditions on this program field.', 'notes': 'Checked source and excerpt.'}
    args.update(overrides)
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        record_local_attestation(conn, prepared[1], 'program', None, 'field', 0, **args)
        conn.commit()


def choice(preview):
    return preview['mappings'][0]['choices'][0]


def test_unknown_invalid_and_future_freshness():
    now = datetime.now(timezone.utc)
    assert _age(None, now) == 'unknown'
    assert _age('not-a-date', now) == 'unknown'
    assert _age(datetime.now(), now) == 'unknown'
    assert _age(now + timedelta(seconds=1), now) == 'future'


def test_reviewed_representable_value_and_conditional_fee(prepared):
    review(prepared)
    result = run_preview(prepared)
    c = choice(result)
    assert c['mapping_representable'] is True and c['proposed_value'] == 'Data Engineering'
    assert c['current_value'] == 'Old field' and c['supporting_sources'][0]['evidence']['excerpt']
    assert c['reviews'][0]['decision'] == 'accepted'
    assert c['status'] == 'blocked' and result['can_promote'] is False
    assert 'local_attestation_missing' in c['reasons']
    fee = result['unmapped_records']['financial'][0]
    assert fee['applicant_category'] == 'international' and fee['academic_year'] == '2027/28'
    assert result['snapshot']['financial'][0] == fee


def test_valid_local_attestation_makes_one_value_eligible(prepared):
    attest(prepared)
    result = run_preview(prepared)
    c = choice(result)
    assert c['status'] == 'eligible_for_confirmation' and result['eligible_for_confirmation']
    assert not result['can_promote'] and not c['reasons']
    row = c['local_attestation']
    assert row['reviewer'] == 'Local reviewer'
    assert row['freshness_checked_at'] and row['applicability']['attestation']['official_and_relevant'] is True
    assert row['applicability']['attestation']['checked_sources'][0]['evidence'] == row['evidence'][0]
    assert result['unmapped_records']['financial'][0]['applicant_category'] == 'international'


@pytest.mark.parametrize('overrides', [{'official_and_relevant': False}, {'unconditional': False}])
def test_inadequate_attestation_blocks(prepared, overrides):
    attest(prepared, **overrides)
    assert 'local_attestation_incomplete_or_inapplicable' in choice(run_preview(prepared))['reasons']


def test_attestation_rollback_and_input_validation(prepared):
    kwargs = dict(operator='reviewer', source_checked_at=datetime.now(timezone.utc),
                  official_and_relevant=True, unconditional=True, scope_notes='No conditions', notes='checked')
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        record_local_attestation(conn, prepared[1], 'program', None, 'field', 0, **kwargs)
        conn.rollback()
        with pytest.raises(ValueError, match='scope notes'):
            record_local_attestation(conn, prepared[1], 'program', None, 'field', 0, **(kwargs | {'scope_notes': ''}))
        with pytest.raises(ValueError, match='not in the future'):
            record_local_attestation(conn, prepared[1], 'program', None, 'field', 0,
                                     **(kwargs | {'source_checked_at': datetime.now(timezone.utc) + timedelta(days=1)}))
    assert 'local_attestation_missing' in choice(run_preview(prepared))['reasons']


def test_old_or_tampered_attestation_blocks(prepared):
    attest(prepared)
    stale = run_preview(prepared, now=datetime.now(timezone.utc) + timedelta(days=91))
    assert 'attestation_freshness_unknown_or_stale' in choice(stale)['reasons']
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        conn.execute("UPDATE research_candidate_reviews SET freshness_checked_at = NULL WHERE candidate_id=%s", (prepared[1],))
    assert 'attestation_freshness_unknown_or_stale' in choice(run_preview(prepared))['reasons']


def test_check_cannot_predate_retrieval_and_policy_is_configurable(prepared):
    with pytest.raises(ValueError, match='must not precede'):
        attest(prepared, source_checked_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    attest(prepared)
    assert run_preview(prepared)['eligible_for_confirmation']
    strict = run_preview(prepared, max_age_days=1)
    assert not strict['eligible_for_confirmation']
    assert 'source_freshness_or_completeness_uncertain' in choice(strict)['reasons']
    with pytest.raises(ValueError, match='max_age_days'):
        run_preview(prepared, max_age_days=0)


def test_scoped_evidence_blocks_even_with_attestation(prepared):
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        result, _ = get_candidate(conn, prepared[1])
        data = result.program.model_dump(mode='json')
        data['provenance']['field']['candidates'][0]['evidence'][0]['applicant_category'] = 'international'
        result.program = ProgramIdentity.model_validate(data)
        scoped_id = import_candidate(conn, result).candidate_id
        conn.commit()
    scoped = (prepared[0], scoped_id, prepared[2])
    attest(scoped)
    assert 'scope_not_representable' in choice(run_preview(scoped))['reasons']


def test_unreviewed_or_mismatched_evidence_is_blocked(prepared):
    assert 'exact_review_missing_or_evidence_mismatch' in choice(run_preview(prepared))['reasons']
    review(prepared)
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        conn.execute("UPDATE research_candidate_reviews SET evidence = '[]'::jsonb WHERE candidate_id=%s", (prepared[1],))
    assert 'exact_review_missing_or_evidence_mismatch' in choice(run_preview(prepared))['reasons']


def test_ambiguous_and_changed_matches_blocked(prepared):
    attest(prepared)
    assert run_preview(prepared)['eligible_for_confirmation']
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        conn.execute('INSERT INTO programs (program_id, university_id, name, program_url, degree_level) SELECT %s, university_id, name, program_url, degree_level FROM programs WHERE program_id=%s',
                     (prepared[2] + 1, prepared[2]))
    assert not run_preview(prepared)['identity_ok']
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        conn.execute('DELETE FROM programs WHERE program_id=%s', (prepared[2] + 1,))
        conn.execute('UPDATE programs SET name=%s WHERE program_id=%s', ('Changed program', prepared[2]))
    assert not run_preview(prepared)['identity_ok']


def test_changed_catalogue_and_freshness_are_visible(prepared):
    attest(prepared)
    before = run_preview(prepared)
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        assert conn.execute('SELECT field FROM programs WHERE program_id=%s', (prepared[2],)).fetchone()['field'] == 'Old field'
        conn.execute('UPDATE programs SET field=%s WHERE program_id=%s', ('Changed field', prepared[2]))
    after = run_preview(prepared)
    assert after['state_fingerprint'] != before['state_fingerprint']
    assert choice(after)['current_value'] == 'Changed field'
    stale = run_preview(prepared, now=datetime.now(timezone.utc) + timedelta(days=91))
    assert 'attestation_freshness_unknown_or_stale' in choice(stale)['reasons']
    assert 'source_freshness_or_completeness_uncertain' in choice(stale)['reasons']


def test_conflicting_field_values_remain_blocked(prepared):
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        result, _ = get_candidate(conn, prepared[1])
        data = result.program.model_dump(mode='json')
        other = dict(data['provenance']['field']['candidates'][0])
        other['value'] = 'Computer Science'
        data['field'] = None
        data['provenance']['field']['status'] = 'conflicting'
        data['provenance']['field']['candidates'].append(other)
        result.program = ProgramIdentity.model_validate(data)
        conflict_id = import_candidate(conn, result).candidate_id
        record_review(conn, conflict_id, 'program', None, 'field', 0, 'accepted', 'reviewer', 'One candidate only')
        record_local_attestation(conn, conflict_id, 'program', None, 'field', 0, operator='reviewer',
                                 source_checked_at=datetime.now(timezone.utc), official_and_relevant=True,
                                 unconditional=True, scope_notes='Unconditional', notes='Checked one')
        conn.commit()
    conflict = run_preview((prepared[0], conflict_id, prepared[2]))
    assert len(conflict['mappings'][0]['choices']) == 2
    assert all('field_uncertain_or_competing' in c['reasons'] for c in conflict['mappings'][0]['choices'])
    assert not conflict['can_promote']


def test_preview_does_not_mutate_rows(prepared):
    attest(prepared)
    def rows():
        with psycopg.connect(prepared[0], row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
            return (conn.execute('SELECT * FROM programs WHERE program_id=%s', (prepared[2],)).fetchall(),
                    conn.execute('SELECT * FROM research_program_candidates WHERE candidate_id=%s', (prepared[1],)).fetchall(),
                    conn.execute('SELECT * FROM research_candidate_reviews WHERE candidate_id=%s ORDER BY review_id', (prepared[1],)).fetchall())
    before = rows()
    assert run_preview(prepared)['eligible_for_confirmation']
    assert rows() == before


def test_preview_requires_idle_connection(prepared):
    with psycopg.connect(prepared[0], row_factory=dict_row) as conn:
        conn.execute('SELECT 1')
        with pytest.raises(ValueError, match='idle'):
            preview_promotion(conn, prepared[1])
