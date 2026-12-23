"""Read explicitly published research without treating it as verified catalogue data."""
from __future__ import annotations

from datetime import datetime

from pydantic import ValidationError

from research_engine.candidate_review import review_selection
from research_engine.candidate_store import _snapshot, preview_program
from research_engine.extraction_models import ExtractionResult

from .tools.program_details import _public_source_url


SECTIONS = ('program', 'study_options', 'financial', 'deadlines', 'academic', 'language', 'professional', 'documents', 'application')


def available_programs(conn, program_ids):
    if not conn.execute("SELECT to_regclass('public.research_program_observations') IS NOT NULL AS present").fetchone()['present']:
        return set()
    return {row['program_id'] for row in conn.execute('SELECT DISTINCT program_id FROM research_program_observations WHERE program_id=ANY(%s)',(program_ids,))}


def _reviews(snapshot, rows):
    """Return exact field decisions only; never elevate the entire record."""
    out = []
    sources = {s['source_id']: s for s in snapshot['sources']}
    for row in rows:
        payload = row['applicability']
        if not isinstance(payload, dict):
            continue
        contract = payload.get('review_contract')
        if contract not in {'field_value_v1', 'local_attestation_v1'}:
            continue
        try:
            selection = review_selection(snapshot, payload['section'], payload['record_index'],
                                         payload['field'], payload['candidate_index'])
        except (ValueError, KeyError, TypeError, IndexError):
            continue
        expected = {'review_contract': contract, **selection}
        if contract == 'local_attestation_v1':
            expected['attestation'] = payload.get('attestation')
        selected = selection['selected_candidate']
        if (payload != expected or row['field_path'] != selection['field_path']
                or row['evidence'] != (selected['evidence'] if selected else [])):
            continue
        statement = payload.get('attestation') if contract == 'local_attestation_v1' else None
        if contract == 'local_attestation_v1':
            if not isinstance(statement, dict) or not selected:
                continue
            checked_sources = [{'source': sources.get(ref['source_id']), 'evidence': ref} for ref in selected['evidence']]
            try:
                checked = datetime.fromisoformat(statement.get('source_checked_at', '').replace('Z', '+00:00'))
            except (AttributeError, TypeError, ValueError):
                continue
            if (statement.get('checked_sources') != checked_sources or checked.tzinfo is None
                    or row['freshness_checked_at'] != checked):
                continue
        out.append({'field_path': row['field_path'], 'candidate_index': selection['candidate_index'],
                    'decision': row['decision'], 'review_type': 'local_attestation' if contract == 'local_attestation_v1' else 'local_review',
                    'reviewed_at': row['reviewed_at'].isoformat(),
                    'source_checked_at': row['freshness_checked_at'].isoformat() if row['freshness_checked_at'] else None,
                    'identity_authenticated': False,
                    'official_and_relevant_asserted': statement.get('official_and_relevant') if statement else None,
                    'unconditional_asserted': statement.get('unconditional') if statement else None})
    return out


def read_observations(conn, program_ids):
    exists = conn.execute("SELECT to_regclass('public.research_program_observations') IS NOT NULL AS present").fetchone()['present']
    if not exists:
        return {}
    rows = conn.execute('''SELECT o.candidate_id, o.program_id, o.published_at, c.extraction_result
        FROM public.research_program_observations o JOIN public.research_program_candidates c USING(candidate_id)
        WHERE o.program_id = ANY(%s) ORDER BY o.program_id, o.published_at DESC, o.candidate_id''', (program_ids,)).fetchall()
    if not rows:
        return {}
    reviews = conn.execute('SELECT * FROM public.research_candidate_reviews WHERE candidate_id = ANY(%s) ORDER BY review_id',
                           ([r['candidate_id'] for r in rows],)).fetchall()
    by_program = {}
    for row in rows:
        try:
            result = ExtractionResult.model_validate(row['extraction_result'])
            candidate_id, snapshot = _snapshot(result)
            if candidate_id != row['candidate_id']:
                continue
            match = preview_program(conn, result)
            if match.status != 'matched' or match.program_id != row['program_id']:
                continue
        except (ValidationError, ValueError, TypeError):
            continue
        sources = {s['source_id']: s for s in snapshot['sources']}
        records = []
        for section in SECTIONS:
            for index, record in enumerate([snapshot[section]] if section == 'program' else snapshot[section]):
                fields = {}
                for field, state in record['provenance'].items():
                    if section == 'program' and field != 'teaching_languages':
                        continue
                    if state['status'] == 'unknown' and record.get(field) is None:
                        continue
                    candidates = []
                    for candidate in state['candidates']:
                        evidence = []
                        for ref in candidate['evidence']:
                            src = sources.get(ref['source_id'], {})
                            url = _public_source_url(src.get('final_url'))
                            evidence.append({'url': url, 'title': src.get('title'), 'excerpt': ref['excerpt'],
                                             'source_completeness': src.get('completeness'),
                                             'retrieved_at': src.get('retrieved_at'),
                                             'headings': ref.get('headings', []),
                                             'applicant_category': ref.get('applicant_category'),
                                             'validity_period': ref.get('validity_period')})
                        candidates.append({'value': candidate['value'], 'evidence': evidence,
                                           'rejected_reason': candidate['rejected_reason']})
                    fields[field] = {'value': record.get(field), 'status': state['status'],
                                     'reason': state['reason'], 'candidates': candidates}
                if fields:
                    records.append({'section': section, 'record_index': index, 'fields': fields})
        selected_reviews = [r for r in reviews if r['candidate_id'] == candidate_id]
        by_program.setdefault(row['program_id'], []).append({
            'candidate_id': candidate_id, 'published_at': row['published_at'].isoformat(),
            'extracted_at': snapshot['extracted_at'], 'extraction_status': snapshot['extraction_status'],
            'research_status': snapshot['research_status'], 'research_gaps': snapshot['research_gaps'],
            'verification_status': 'automatically_extracted_unreviewed', 'records': records,
            'field_reviews': _reviews(snapshot, selected_reviews),
            'limitations': ['Automated extraction; verify each value and its scope with the official source.',
                            'A local review applies only to its selected field and value.',
                            'Local reviewer identity and source authority are not independently authenticated.']})
    return by_program
