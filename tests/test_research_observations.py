"""Isolated publication/read tests; saved evidence is never marked human reviewed."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import uuid

import psycopg
from psycopg.rows import dict_row
import pytest

from research_engine.candidate_review import record_local_attestation, record_review
from research_engine.candidate_store import get_candidate, import_candidate
from research_engine.extraction_models import ExtractionResult
from research_engine.observations import publish_observation
from test_candidate_store import disposable_database
from test_promotion_preview import prepared
from test_research_explorer_path import detail_response, expand_schema, render


def test_unreviewed_research_is_not_implicitly_sent_to_the_model():
    from ai_agent.mcp_adapter import compact
    result = compact({'field': 'Computing', 'research_observations': [{'raw': 'untrusted'}]})
    assert result == {'field': 'Computing'}


def test_observation_read_does_not_suppress_database_errors():
    from mcp_server.research_observations import read_observations
    class Cursor:
        def fetchone(self): return {'present': True}
    class Broken:
        def execute(self, sql, *args):
            if 'to_regclass' in sql:
                return Cursor()
            raise RuntimeError('database failure')
    with pytest.raises(RuntimeError, match='database failure'):
        read_observations(Broken(), [1])


@pytest.fixture
def observation_db(disposable_database):
    with psycopg.connect(disposable_database, row_factory=dict_row) as conn:
        expand_schema(conn)
        conn.execute(Path('db/migrations/005_local_promotion.sql').read_text(encoding='utf8'))
        conn.execute(Path('db/migrations/006_research_observations.sql').read_text(encoding='utf8'))
        conn.commit()
    return disposable_database


def test_synthetic_scoped_facts_show_in_existing_detail(prepared, observation_db):
    url, cid, pid = prepared
    with psycopg.connect(url, row_factory=dict_row) as conn:
        before = conn.execute('SELECT field, tuition_amount, application_deadline, requirements FROM programs WHERE program_id=%s', (pid,)).fetchone()
        record_review(conn, cid, 'financial', 0, 'amount', 0, 'accepted', 'SYNTHETIC reviewer', 'Synthetic fixture')
        record_local_attestation(conn, cid, 'financial', 0, 'amount', 0,
                                 operator='SYNTHETIC operator', source_checked_at=datetime.now(timezone.utc),
                                 official_and_relevant=True, unconditional=False,
                                 scope_notes='Synthetic international category', notes='Synthetic test only')
        result = publish_observation(conn, cid)
        assert result['verification_status'] == 'automatically_extracted_unreviewed'
        publish_observation(conn, cid)
        assert conn.execute('SELECT count(*) AS n FROM research_program_observations WHERE candidate_id=%s', (cid,)).fetchone()['n'] == 1
        conn.commit()
        assert conn.execute('SELECT field, tuition_amount, application_deadline, requirements FROM programs WHERE program_id=%s', (pid,)).fetchone() == before
    payload = detail_response(url, pid)
    observation = payload['programs'][0]['research_observations'][0]
    assert observation['verification_status'] == 'automatically_extracted_unreviewed'
    assert any(r['section'] == 'financial' for r in observation['records'])
    fee = next(r for r in observation['records'] if r['section'] == 'financial')
    assert fee['fields']['amount']['value'] == 1700
    assert fee['fields']['applicant_category']['value'] == 'international'
    assert fee['fields']['academic_year']['value'] == '2027/28'
    assert fee['fields']['amount']['candidates'][0]['evidence'][0]['url'].startswith('https://example.org/')
    assert any(r['field_path'] == 'financial[0].amount' and r['review_type'] == 'local_review' for r in observation['field_reviews'])
    assert any(r['review_type'] == 'local_attestation' and r['unconditional_asserted'] is False for r in observation['field_reviews'])
    html = render(payload)
    assert 'Automatically researched' in html and 'international' in html and '1700' in html
    assert 'not independently authenticated' in html and 'local review' in html and 'unconditional asserted: no' in html


def test_publication_rechecks_identity_and_rolls_back(prepared, observation_db):
    url, cid, pid = prepared
    with psycopg.connect(url, row_factory=dict_row) as conn:
        publish_observation(conn, cid)
        conn.rollback()
        assert conn.execute('SELECT count(*) AS n FROM research_program_observations WHERE candidate_id=%s', (cid,)).fetchone()['n'] == 0
        conn.execute('UPDATE programs SET name=%s WHERE program_id=%s', ('Different program', pid))
        conn.commit()
        with pytest.raises(ValueError, match='unresolved or has changed'):
            publish_observation(conn, cid)


def test_new_observations_do_not_hide_earlier_reviews(prepared, observation_db):
    url, cid, pid = prepared
    with psycopg.connect(url, row_factory=dict_row) as conn:
        record_review(conn, cid, 'financial', 0, 'amount', 0, 'accepted', 'SYNTHETIC reviewer', 'Synthetic fixture')
        publish_observation(conn, cid)
        original, _ = get_candidate(conn, cid)
        for i in range(1, 7):
            newer = original.model_copy(deep=True)
            newer.extracted_at = original.extracted_at + timedelta(seconds=i)
            stored = import_candidate(conn, newer)
            publish_observation(conn, stored.candidate_id)
        conn.commit()
    observations = detail_response(url, pid)['programs'][0]['research_observations']
    assert len(observations) == 7
    original_item = next(o for o in observations if o['candidate_id'] == cid)
    assert any(r['decision'] == 'accepted' for r in original_item['field_reviews'])


def test_real_saved_research_flows_without_fabricated_review(observation_db):
    paths = [Path('outputs/milestone_20261223_freiburg_replay/extraction.json'),
             Path('outputs/milestone_20261223_rutgers/extraction.json')]
    if not all(p.exists() for p in paths):
        pytest.skip('Local real research outputs are not available')
    outputs = []
    with psycopg.connect(observation_db, row_factory=dict_row) as conn:
        for path in paths:
            result = ExtractionResult.model_validate_json(path.read_text(encoding='utf8'))
            pid = 3000000000000 + uuid.uuid4().int % 1000000000000
            conn.execute('INSERT INTO universities (university_id,name) VALUES (%s,%s)', (pid, result.target.university))
            conn.execute('INSERT INTO programs (program_id,university_id,name,program_url,degree_level) VALUES (%s,%s,%s,%s,%s)',
                         (pid, pid, 'Computer Science', result.target.program_url, 'Master'))
            candidate = import_candidate(conn, result)
            assert candidate.status == 'matched'
            publish_observation(conn, candidate.candidate_id)
            outputs.append((pid, candidate.candidate_id))
        conn.commit()
    for pid, cid in outputs:
        item = detail_response(observation_db, pid)['programs'][0]['research_observations'][0]
        assert item['candidate_id'] == cid and item['verification_status'] == 'automatically_extracted_unreviewed'
        assert item['field_reviews'] == []
    freiburg = detail_response(observation_db, outputs[0][0])['programs'][0]['research_observations'][0]
    assert any(r['section'] == 'study_options' for r in freiburg['records'])
    rutgers = detail_response(observation_db, outputs[1][0])
    obs = rutgers['programs'][0]['research_observations'][0]
    assert len([r for r in obs['records'] if r['section'] == 'academic']) == 1
    html = render(rutgers)
    assert 'prerequisite coursework' in html and 'Automated extraction' not in html
    assert 'Automatically researched' in html and 'not independently authenticated' in html
