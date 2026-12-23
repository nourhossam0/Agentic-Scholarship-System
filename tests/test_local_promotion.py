from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
import pytest

from research_engine.candidate_review import record_review
from research_engine.local_promotion import (PromotionBlocked, _same_confirmation, confirm_local_promotion,
                                             prepare_local_promotion)
from test_candidate_store import disposable_database
from test_promotion_preview import prepared, attest


@pytest.fixture
def ready(prepared):
    migration = Path('db/migrations/005_local_promotion.sql').read_text(encoding='utf-8')
    with psycopg.connect(prepared[0], row_factory=dict_row, autocommit=True) as conn:
        conn.execute(migration)
        conn.execute(migration)
    attest(prepared)
    return prepared


def prepare(item):
    with psycopg.connect(item[0], row_factory=dict_row) as conn:
        return prepare_local_promotion(conn, item[1])


def confirm(item, receipt, *, confirmed=True, confirmation=None, operator='Local operator'):
    with psycopg.connect(item[0], row_factory=dict_row) as conn:
        return confirm_local_promotion(conn, receipt['preview_id'],
                                       confirmation=receipt['confirmation'] if confirmation is None else confirmation,
                                       confirmed=confirmed, operator=operator)


def state(item, preview_id):
    with psycopg.connect(item[0], row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
        field = conn.execute('SELECT field FROM programs WHERE program_id=%s', (item[2],)).fetchone()['field']
        audit = conn.execute('SELECT * FROM research_promotion_audit WHERE preview_id=%s', (preview_id,)).fetchall()
        return field, audit


def test_confirmation_compares_types():
    assert _same_confirmation({'program_id': 1}, {'program_id': 1})
    assert not _same_confirmation({'program_id': True}, {'program_id': 1})


def test_confirm_audits_and_retry_is_idempotent(ready):
    receipt = prepare(ready)
    assert state(ready, receipt['preview_id']) == ('Old field', [])
    result = confirm(ready, receipt)
    field, audits = state(ready, receipt['preview_id'])
    assert result['status'] == 'applied' and field == 'Data Engineering' and len(audits) == 1
    audit = audits[0]
    assert (audit['previous_value'], audit['new_value'], audit['operator_name']) == ('Old field', 'Data Engineering', 'Local operator')
    assert audit['confirmation'] == receipt['confirmation']
    evidence = audit['evidence_snapshot']
    assert evidence['choice']['local_attestation']['reviewer'] == 'Local reviewer'
    assert evidence['choice']['supporting_sources'][0]['evidence']['excerpt']
    assert evidence['snapshot']['financial'][0]['applicant_category'] == 'international'
    again = confirm(ready, receipt)
    assert again['status'] == 'already_applied' and again['audit_id'] == result['audit_id']
    assert len(state(ready, receipt['preview_id'])[1]) == 1
    with pytest.raises(PromotionBlocked, match='differs'):
        confirm(ready, receipt, operator='Someone else')


def test_no_confirmation_or_modified_change(ready):
    receipt = prepare(ready)
    with pytest.raises(PromotionBlocked, match='Explicit confirmation'):
        confirm(ready, receipt, confirmed=False)
    changed = receipt['confirmation'] | {'new_value': 'Unreviewed'}
    with pytest.raises(PromotionBlocked, match='exact previewed'):
        confirm(ready, receipt, confirmation=changed)
    assert state(ready, receipt['preview_id']) == ('Old field', [])


def test_expired_receipt(ready):
    receipt = prepare(ready)
    with psycopg.connect(ready[0], row_factory=dict_row) as conn:
        conn.execute("UPDATE research_promotion_previews SET created_at=clock_timestamp()-interval '16 minutes' WHERE preview_id=%s", (receipt['preview_id'],))
    with pytest.raises(PromotionBlocked, match='expired'):
        confirm(ready, receipt)
    assert state(ready, receipt['preview_id']) == ('Old field', [])


def test_changed_catalogue_or_review_blocks(ready):
    receipt = prepare(ready)
    with psycopg.connect(ready[0], row_factory=dict_row) as conn:
        conn.execute('UPDATE programs SET field=%s WHERE program_id=%s', ('Changed by another user', ready[2]))
    with pytest.raises(PromotionBlocked, match='changed'):
        confirm(ready, receipt)
    assert state(ready, receipt['preview_id']) == ('Changed by another user', [])

    second = prepare(ready)
    with psycopg.connect(ready[0], row_factory=dict_row) as conn:
        record_review(conn, ready[1], 'program', None, 'field', 0, 'needs_review', 'reviewer', 'Reconsider')
    with pytest.raises(PromotionBlocked):
        confirm(ready, second)
    assert state(ready, second['preview_id']) == ('Changed by another user', [])


def test_changed_identity_blocks(ready):
    receipt = prepare(ready)
    with psycopg.connect(ready[0], row_factory=dict_row) as conn:
        conn.execute('UPDATE programs SET name=%s WHERE program_id=%s', ('Different name', ready[2]))
    with pytest.raises(PromotionBlocked):
        confirm(ready, receipt)
    assert state(ready, receipt['preview_id']) == ('Old field', [])


def test_changed_attestation_blocks(ready):
    receipt = prepare(ready)
    with psycopg.connect(ready[0], row_factory=dict_row) as conn:
        conn.execute('UPDATE research_candidate_reviews SET freshness_checked_at=NULL WHERE candidate_id=%s', (ready[1],))
    with pytest.raises(PromotionBlocked):
        confirm(ready, receipt)
    assert state(ready, receipt['preview_id']) == ('Old field', [])


def test_audit_failure_rolls_back_update(ready):
    receipt = prepare(ready)
    class FailAudit:
        def __init__(self, conn): self.conn = conn
        def __getattr__(self, name): return getattr(self.conn, name)
        def execute(self, sql, *args, **kwargs):
            if 'INSERT INTO research_promotion_audit' in sql:
                raise RuntimeError('Injected audit failure')
            return self.conn.execute(sql, *args, **kwargs)
    with psycopg.connect(ready[0], row_factory=dict_row) as conn:
        with pytest.raises(RuntimeError, match='Injected audit failure'):
            confirm_local_promotion(FailAudit(conn), receipt['preview_id'], confirmation=receipt['confirmation'],
                                    confirmed=True, operator='Local operator')
    assert state(ready, receipt['preview_id']) == ('Old field', [])


def test_concurrent_retry_updates_once(ready):
    receipt = prepare(ready)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: confirm(ready, receipt), range(2)))
    assert sorted(r['status'] for r in results) == ['already_applied', 'applied']
    assert results[0]['audit_id'] == results[1]['audit_id']
    assert state(ready, receipt['preview_id'])[0] == 'Data Engineering'
    assert len(state(ready, receipt['preview_id'])[1]) == 1


def test_two_previews_cannot_both_update(ready):
    receipts = [prepare(ready), prepare(ready)]
    def run(receipt):
        try:
            return confirm(ready, receipt)['status']
        except PromotionBlocked:
            return 'blocked'
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, receipts))
    assert sorted(results) == ['applied', 'blocked']
    assert sum(len(state(ready, r['preview_id'])[1]) for r in receipts) == 1
    assert state(ready, receipts[0]['preview_id'])[0] == 'Data Engineering'
