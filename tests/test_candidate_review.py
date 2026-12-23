import pytest

from research_engine.candidate_review import record_review, review_selection, reviewed_record
from test_candidate_store import disposable_database


def test_review_selects_complete_scoped_record():
    record = {"amount": 100, "academic_year": "2027", "provenance": {"amount": {"evidence": ["source"]}}}
    assert reviewed_record({"financial": [record]}, "financial", 0) == record


@pytest.mark.parametrize("section,index", [("financial", -1), ("financial", None), ("sources", 0)])
def test_review_rejects_invalid_selection(section, index):
    with pytest.raises(ValueError):
        reviewed_record({"financial": [{}]}, section, index)


@pytest.fixture
def scoped_snapshot():
    evidence_a = {"source_id": "official", "chunk_id": "a", "excerpt": "International fee 1500 per semester"}
    evidence_b = {"source_id": "official", "chunk_id": "b", "excerpt": "International fee 1800 per semester"}
    return {"financial": [{"amount": None, "currency": "EUR", "academic_year": "2027/28",
        "applicant_category": "international", "period": "semester", "condition": "if international",
        "provenance": {
            "amount": {"status": "conflicting", "candidates": [
                {"value": 1500, "evidence": [evidence_a]}, {"value": 1800, "evidence": [evidence_b]}]},
            "currency": {"status": "supported", "candidates": [{"value": "EUR", "evidence": [evidence_a]}]},
            "period": {"status": "unknown", "candidates": []},
        }}]}


def test_selection_keeps_conflict_and_unapproved_scope(scoped_snapshot):
    selected = review_selection(scoped_snapshot, "financial", 0, "amount", 0)
    assert selected["field_path"] == "financial[0].amount"
    assert selected["field_state"]["status"] == "conflicting"
    assert len(selected["field_state"]["candidates"]) == 2
    assert selected["selected_candidate"]["value"] == 1500
    assert selected["selected_candidate"]["evidence"][0]["chunk_id"] == "a"
    assert selected["record_context"]["condition"] == "if international"
    assert selected["record_context"]["academic_year"] == "2027/28"
    assert selected["record_context"]["applicant_category"] == "international"
    assert selected["record_context"]["period"] == "semester"
    selected["record_context"]["condition"] = "changed"
    assert scoped_snapshot["financial"][0]["condition"] == "if international"


@pytest.mark.parametrize("field,candidate", [("absent", 0), ("provenance", 0), ("amount", -1),
                                            ("amount", 2), ("amount", True), ("period", 0)])
def test_invalid_field_or_candidate_selection(scoped_snapshot, field, candidate):
    with pytest.raises(ValueError):
        review_selection(scoped_snapshot, "financial", 0, field, candidate)


def test_unknown_and_competing_values_are_explicit(scoped_snapshot):
    unknown = review_selection(scoped_snapshot, "financial", 0, "period")
    assert unknown["field_state"]["status"] == "unknown"
    assert unknown["selected_candidate"] is None
    assert review_selection(scoped_snapshot, "financial", 0, "amount", 1)["selected_candidate"]["value"] == 1800


def test_review_database_commit_and_rollback(disposable_database):
    import psycopg
    from psycopg.rows import dict_row
    from research_engine import extract_program, prepare_evidence
    from research_engine.candidate_store import import_candidate
    from research_engine.extraction_validation import merge_records
    from test_extraction import research_for, verified, PROGRAM

    research = research_for()
    research.sources[PROGRAM].content += ('\n\nInternational tuition EUR 1700 per semester for academic year 2027/28.'
                                          '\n\nInternational tuition EUR 1800 per semester for academic year 2027/28.')
    index = prepare_evidence(research)
    result = extract_program(research)
    first = verified(index, 'fee', 'International tuition EUR 1700 per semester for academic year 2027/28.',
                     {'fee_type': 'tuition', 'amount': 1700})
    second = verified(index, 'fee', 'International tuition EUR 1800 per semester for academic year 2027/28.',
                      {'fee_type': 'tuition', 'amount': 1800})
    conflict, _ = merge_records('fee', first, second, index)
    result.financial = [conflict]
    with psycopg.connect(disposable_database, row_factory=dict_row) as conn:
        candidate_id = import_candidate(conn, result).candidate_id
        conn.commit()
        record_review(conn, candidate_id, 'financial', 0, 'amount', 0, 'accepted', 'local reviewer', 'Checked amount')
        record_review(conn, candidate_id, 'financial', 0, 'amount', 1, 'needs_review', 'local reviewer', 'Conflicting source')
        record_review(conn, candidate_id, 'financial', 0, 'currency', 0, 'rejected', 'local reviewer', 'Needs correction')
        record_review(conn, candidate_id, 'financial', 0, 'minimum_amount', None, 'needs_review', 'local reviewer', 'No value found')
        rows = conn.execute('SELECT * FROM research_candidate_reviews WHERE candidate_id=%s ORDER BY review_id', (candidate_id,)).fetchall()
        assert [r['decision'] for r in rows] == ['accepted', 'needs_review', 'rejected', 'needs_review']
        a = rows[0]['applicability']
        assert a['field_path'] == 'financial[0].amount'
        assert a['field_state']['status'] == 'conflicting'
        assert len(a['field_state']['candidates']) == 2
        assert a['selected_candidate']['value'] == 1700
        assert a['record_context']['academic_year'] == '2027/28'
        assert a['record_context']['applicant_category'] == 'international'
        assert rows[0]['evidence'] == a['selected_candidate']['evidence']
        assert rows[2]['field_path'] == 'financial[0].currency'
        assert rows[3]['applicability']['field_state']['status'] == 'unknown'
        assert rows[3]['applicability']['selected_candidate'] is None and rows[3]['evidence'] == []
        conn.rollback()
        assert conn.execute('SELECT count(*) AS n FROM research_candidate_reviews WHERE candidate_id=%s', (candidate_id,)).fetchone()['n'] == 0
        record_review(conn, candidate_id, 'financial', 0, 'amount', 0, 'accepted', 'local reviewer', 'Checked amount')
        conn.commit()
        assert conn.execute('SELECT count(*) AS n FROM research_candidate_reviews WHERE candidate_id=%s', (candidate_id,)).fetchone()['n'] == 1
        with pytest.raises(ValueError, match='Select a candidate'):
            record_review(conn, candidate_id, 'financial', 0, 'amount', None, 'accepted', 'local reviewer', 'No selection')
        with pytest.raises(ValueError, match='Select a candidate'):
            record_review(conn, candidate_id, 'financial', 0, 'minimum_amount', None, 'rejected', 'local reviewer', 'No selection')
        with pytest.raises(ValueError, match='Invalid candidate'):
            record_review(conn, candidate_id, 'financial', 0, 'amount', 99, 'accepted', 'local reviewer', 'Invalid')
    with psycopg.connect(disposable_database, row_factory=dict_row, autocommit=True) as conn:
        with pytest.raises(ValueError, match='non-autocommit'):
            record_review(conn, candidate_id, 'financial', 0, 'amount', 0, 'accepted', 'reviewer', 'notes')
