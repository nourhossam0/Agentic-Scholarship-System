"""Conservative canonical mapping of evidence-backed research snapshots."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import re
from urllib.parse import urlsplit

from psycopg import sql
from psycopg.types.json import Jsonb

from .candidate_store import import_candidate, preview_program, _redirect_alias, _url, _same_name, _master_title_subject
from .observations import publish_observation
from mcp_server.normalization import normalize_language, normalize_degree_level, languages_in


def grounded(result, record, name):
    state = record.provenance[name]
    if state.status != 'supported' or len(state.candidates) != 1:
        return None
    candidate = state.candidates[0]
    if candidate.rejected_reason or candidate.value != record.model_dump(mode='json')[name]:
        return None
    sources = {source.source_id: source for source in result.sources}
    evidence = []
    now = datetime.now(timezone.utc)
    for ref in candidate.evidence:
        source = sources.get(ref.source_id)
        if (not source or source.applicability != 'program_specific'
                or source.processing not in ('researched', 'partial')
                or not source.final_url or ref.applicant_category or ref.validity_period
                or not now - timedelta(days=90) <= source.retrieved_at <= now):
            return None
        evidence.append({'source': source.model_dump(mode='json'), 'reference': ref.model_dump(mode='json')})
    return evidence or None


def historical_url(url):
    match = re.search(r'\b(19\d{2}|20\d{2})[-_/](19\d{2}|20\d{2})\b', urlsplit(url or '').path)
    return bool(match and int(match[2]) < datetime.now(timezone.utc).year)


def preview(conn, result, expected_id):
    match = preview_program(conn, result)
    row = conn.execute('''SELECT p.*,u.website AS university_website FROM programs p
        JOIN universities u USING(university_id) WHERE p.program_id=%s''', (expected_id,)).fetchone()
    if row is None:
        raise ValueError('Program no longer exists')
    fields = unresolved_fields(row)
    if match.status != 'matched' or match.program_id != expected_id:
        return {'program_id': expected_id, 'candidate_id': match.candidate_id, 'status': 'identity_unresolved', 'fields': fields}
    university_host = (urlsplit(row['university_website'] or '').hostname or '').removeprefix('www.')
    program_host = (urlsplit(row['program_url'] or '').hostname or '').removeprefix('www.')
    if university_host and not (program_host == university_host or program_host.endswith('.' + university_host)):
        exists = conn.execute("SELECT to_regclass('public.research_enrichment_audit') IS NOT NULL AS present").fetchone()['present']
        if exists:
            audit = conn.execute("""SELECT evidence FROM research_enrichment_audit WHERE program_id=%s AND field_name='program_url'
                AND new_value=to_jsonb(%s::text) ORDER BY audit_id DESC LIMIT 1""",(expected_id,row['program_url'])).fetchone()
            for item in audit['evidence'] if audit else []:
                redirect = item.get('institution_redirect') or {}
                root = (urlsplit(redirect.get('final_url') or '').hostname or '').removeprefix('www.')
                if root and _url(redirect.get('requested_url')) == _url(row['university_website']) and (program_host==root or program_host.endswith('.'+root)):
                    university_host = root
                    break
    if not university_host or not (program_host == university_host or program_host.endswith('.' + university_host)):
        return {'program_id': expected_id, 'candidate_id': match.candidate_id,
                'status': 'institution_domain_unresolved', 'fields': fields}
    if historical_url(row['program_url']) or any(historical_url(source.final_url) for source in result.sources
                                                if source.applicability == 'program_specific'):
        return {'program_id': expected_id, 'candidate_id': match.candidate_id,
                'status': 'historical_source_unresolved', 'fields': fields}

    def propose(name, value, evidence):
        if value is None or not evidence:
            return
        old = row[name]
        equal = old == value or (name == 'language' and sorted(languages_in(old)) == sorted(languages_in(value)))
        status = 'confirmed' if equal else 'populate' if old is None or old == '' else 'correct'
        if status == 'correct' and name != 'program_url':
            # A fragment or a more specific title is insufficient to erase a catalogue value.
            complete = all(item['source']['completeness'] == 'complete' for item in evidence)
            explicit_field = any(re.search(r'\b(?:academic field|field of study|subject area|discipline)\b',
                                           item['reference']['excerpt'], re.I) for item in evidence)
            if not complete or name == 'description' or (name == 'field' and not explicit_field):
                status = 'unresolved_difference'
        fields[name] = {'old': old, 'new': value, 'evidence': evidence, 'status': status}

    for name in ('field', 'description'):
        propose(name, getattr(result.program, name), grounded(result, result.program, name))
    # The redirect itself is directly observed, independent of page completeness.
    identity_evidence = grounded(result, result.program, 'name')
    target_url = _url(result.target.program_url)
    if identity_evidence and target_url:
        title = result.program.name or ''
        if (_same_name(row['name'], title) or _same_name(row['name'], _master_title_subject(title))
                or (_same_name(row['name'], result.program.field) and grounded(result,result.program,'field'))):
            fields['name'] = {'old':row['name'],'new':row['name'],'evidence':identity_evidence,'status':'confirmed'}
        destinations = {_redirect_alias(target_url, item['source']['final_url']) for item in identity_evidence
                        if _url(item['source']['requested_url']) == target_url}
        destinations.discard(None)
        if len(destinations) == 1:
            destination = next(iter(destinations))
            if _url(row['program_url']) in {target_url, destination} and destination != _url(row['program_url']):
                propose('program_url', destination, identity_evidence)
        if any(_url(item['source']['final_url']) == _url(row['program_url']) for item in identity_evidence):
            fields['program_url'] = {'old':row['program_url'],'new':row['program_url'],'evidence':identity_evidence,'status':'confirmed'}
    degree_evidence = grounded(result,result.program,'degree_level')
    degree = normalize_degree_level(result.program.degree_level or '')
    if degree_evidence and degree and degree == normalize_degree_level(row['degree_level'] or ''):
        fields['degree_level'] = {'old':row['degree_level'],'new':row['degree_level'],'evidence':degree_evidence,'status':'confirmed'}
    languages = result.program.teaching_languages
    if languages and all(normalize_language(v) for v in languages):
        language_evidence = grounded(result, result.program, 'teaching_languages')
        if language_evidence and not any(re.search(r'\b(?:and/or|or)\b', item['reference']['excerpt'], re.I) for item in language_evidence):
            propose('language', ', '.join(languages), language_evidence)
    # Do not flatten distinct modes/intakes or assume that a semester has a fixed length.
    if len(result.study_options) == 1:
        option = result.study_options[0]
        if option.duration and option.duration_unit in ('years', 'months') and not any(
                (option.attendance not in (None, 'full_time'), option.study_mode, option.campus, option.intake, option.academic_year)):
            quantity = grounded(result, option, 'duration')
            unit = grounded(result, option, 'duration_unit')
            attendance = grounded(result, option, 'attendance') if option.attendance else []
            if quantity and unit and (attendance or option.attendance is None):
                propose('duration_months', Decimal(str(option.duration)) * (12 if option.duration_unit == 'years' else 1), quantity + unit + attendance)
    # Legacy fee and deadline columns cannot encode periods, categories or intakes.
    return {'program_id': expected_id, 'candidate_id': match.candidate_id, 'status': 'matched', 'fields': fields}


def unresolved_fields(row):
    return {name: {'old': row[name], 'status': 'unresolved'} for name in (
        'field', 'duration_months', 'language', 'description', 'tuition_amount', 'tuition_currency',
        'application_deadline', 'requirements', 'name', 'degree_level', 'program_url', 'source_url', 'last_verified_at')}


def apply(conn, result, expected_id, approved_preview):
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute('LOCK TABLE universities, programs, research_program_candidates IN SHARE ROW EXCLUSIVE MODE')
        plan = preview(conn, result, expected_id)
        if plan != approved_preview or plan['status'] != 'matched':
            raise ValueError('Research identity or catalogue changed after preview')
        candidate = import_candidate(conn, result)
        publish_observation(conn, candidate.candidate_id)
        changed = []
        for name, entry in plan['fields'].items():
            if entry['status'] not in ('populate', 'correct'):
                continue
            old, new = entry['old'], entry['new']
            cursor = conn.execute(sql.SQL('UPDATE programs SET {}=%s WHERE program_id=%s AND {} IS NOT DISTINCT FROM %s').format(
                sql.Identifier(name), sql.Identifier(name)), (new, expected_id, old))
            if cursor.rowcount != 1:
                raise ValueError('Catalogue changed')
            conn.execute('''INSERT INTO research_enrichment_audit
                (program_id,candidate_id,field_name,previous_value,new_value,evidence)
                VALUES (%s,%s,%s,%s,%s,%s)''', (expected_id, candidate.candidate_id, name,
                Jsonb(str(old) if isinstance(old, Decimal) else old), Jsonb(str(new) if isinstance(new, Decimal) else new), Jsonb(entry['evidence'])))
            changed.append(name)
        return changed
