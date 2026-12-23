"""Publish existing candidate snapshots without changing legacy catalogue values."""
from __future__ import annotations

from .candidate_store import _snapshot, get_candidate, preview_program


def publish_observation(conn, candidate_id: str) -> dict:
    """Publish an exact machine-matched snapshot as unreviewed; caller owns commit.

    Requires an existing transaction and a non-autocommit dict-row connection.
    Never treats model output or a match suggestion as a human review.
    """
    if conn.autocommit:
        raise ValueError('A non-autocommit connection is required')
    conn.execute('LOCK TABLE universities, programs, research_program_candidates IN SHARE ROW EXCLUSIVE MODE')
    found = get_candidate(conn, candidate_id)
    if found is None:
        raise ValueError('Candidate not found')
    result, linkage = found
    if _snapshot(result)[0] != candidate_id:
        raise ValueError('Candidate snapshot does not match its identifier')
    match = preview_program(conn, result)
    if linkage['match_status'] != 'matched' or match.status != 'matched' or linkage['program_id'] != match.program_id:
        raise ValueError('Candidate identity is unresolved or has changed')
    conn.execute('''INSERT INTO research_program_observations (candidate_id, program_id)
                    VALUES (%s,%s) ON CONFLICT (candidate_id) DO NOTHING''', (candidate_id, match.program_id))
    return {'candidate_id': candidate_id, 'program_id': match.program_id,
            'verification_status': 'automatically_extracted_unreviewed'}
