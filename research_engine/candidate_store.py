"""Store immutable program extraction candidates without changing the catalogue.

The caller supplies a psycopg connection and controls access to it. No network
retrieval, model calls, promotion or database connection is performed here.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from psycopg.types.json import Jsonb

from .extraction_models import ExtractionResult
from .evidence import canonical
from mcp_server.normalization import normalize_degree_level


@dataclass(frozen=True)
class MatchPreview:
    candidate_id: str
    program_id: int | None
    status: str
    reason: str
    possible_program_ids: tuple[int, ...] = ()


def _snapshot(result: ExtractionResult) -> tuple[str, dict[str, Any]]:
    # Revalidate instances too, including nested state and JSON serialization.
    data = ExtractionResult.model_validate(result.model_dump(mode="json")).model_dump(mode="json")
    sources = {source.source_id: source for source in result.sources}
    chunks = {chunk.chunk_id: chunk for chunk in result.evidence_chunks}
    if len(sources) != len(result.sources) or len(chunks) != len(result.evidence_chunks):
        raise ValueError("Duplicate source or chunk identifiers in extraction result")
    if any(chunk.source_id not in sources for chunk in chunks.values()):
        raise ValueError("Evidence chunk references an unknown source")
    for _, record in result.records():
        for state in record.provenance.values():
            for candidate in state.candidates:
                for ref in candidate.evidence:
                    chunk = chunks.get(ref.chunk_id)
                    if (chunk is None or ref.source_id != chunk.source_id or ref.page_number != chunk.page_number
                            or ref.headings != chunk.headings or ref.table_header != chunk.table_header):
                        raise ValueError("Candidate evidence does not match the source and chunk metadata")
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode("utf-8")).hexdigest(), data


def _url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme.lower() not in {"http", "https"} or not parts.hostname or parts.username is not None
                or parts.password is not None or any(c.isspace() or ord(c) < 32 for c in value)
                or "\\" in value):
            return None
        port = parts.port
        authority = parts.hostname.lower()
        if ":" in authority:
            authority = f"[{authority}]"
        if port and port != (443 if parts.scheme.lower() == "https" else 80):
            authority += f":{port}"
        return urlunsplit((parts.scheme.lower(), authority, parts.path or "/", parts.query, parts.fragment))
    except ValueError:
        return None


def _same_name(a: str | None, b: str | None) -> bool:
    return bool(a and b and canonical(a).casefold() == canonical(b).casefold())


def _same_program_name(a: str | None, b: str | None) -> bool:
    """Allow only the same title tokens separated by spaces or hyphens."""
    return bool(a and b and canonical(re.sub(r'[-–—]', ' ', a)).casefold() == canonical(re.sub(r'[-–—]', ' ', b)).casefold())


def _master_title_subject(name: str) -> str | None:
    """Remove only an explicit master's designation at the title boundary."""
    designation = r'(?:M\.?\s*Sc\.?|M\.?\s*S\.?|M\.?\s*Eng\.?|Master of Science|Master of Engineering)'
    match = re.fullmatch(rf'(.+?)\s+(?:\({designation}\)|{designation})', name, re.I)
    if match:
        return re.sub(r'^Master\s+', '', match[1], flags=re.I)
    match = re.fullmatch(rf'(?:{designation}|Master)\s+(?:in\s+)?(.+)', name, re.I)
    return match[1] if match else None


def _redirect_alias(requested: str, final: str | None) -> str | None:
    """Accept only a same-host HTTPS destination of the recorded primary request."""
    final_url = _url(final)
    if not final_url:
        return None
    before, after = urlsplit(requested), urlsplit(final_url)
    if before.hostname == after.hostname and after.scheme == 'https':
        return final_url
    return None


def preview_program(conn, result: ExtractionResult) -> MatchPreview:
    """Suggest an exact URL/name/institution match, otherwise leave it unresolved.

    Similar names are suggestions only. Source attribution is checked structurally;
    neither this nor an exact match constitutes independent verification.
    """
    candidate_id, _ = _snapshot(result)
    target = result.target
    target_url = _url(target.program_url)
    if not target_url or not target.program_name or not target.university:
        return MatchPreview(candidate_id, None, "unresolved", "Incomplete target identity.")
    primary_sources = [s for s in result.sources if s.applicability == "program_specific"
                  and s.processing in {"researched", "partial"}
                  and s.research_key == target.research_source_key
                  and _url(s.program_url) == target_url
                  and (_url(s.final_url) == target_url or (_url(s.requested_url) == target_url
                       and _redirect_alias(target_url, s.final_url)))]
    source_ids = {s.source_id for s in primary_sources}
    aliases = {target_url} | {_redirect_alias(target_url, s.final_url) for s in primary_sources}
    aliases.discard(None)
    state = result.program.provenance.get("name")
    grounded = bool(result.program.name and _same_name(result.program.name, target.program_name)
                    and state and state.status == "supported" and any(
                        c.value == result.program.name and not c.rejected_reason
                        and any(ref.source_id in source_ids for ref in c.evidence)
                        for c in state.candidates))
    # A generic navigation heading may contain one separately grounded, explicit
    # degree-and-subject heading. Match its exact subject only if the name,
    # subject and degree share that same program-page citation. This remains a
    # machine suggestion, never a human identity attestation.
    identity_name = target.program_name
    qualified_identity = False
    generic = re.fullmatch(r"(?:m\.?s\.?|m\.?sc\.?|master(?:'s)?|graduate)\s+(?:degree\s+)?program(?:me)?",
                           target.program_name.strip(), re.I)
    if not grounded and generic and state and state.status == 'supported':
        field_state = result.program.provenance.get('field')
        degree_state = result.program.provenance.get('degree_level')
        title = result.program.name or ''
        subject = result.program.field or ''
        pattern = (r"^Master of Science(?:\s*\(M\.?S\.?\))?\s+in\s+" + re.escape(subject) + r"$")
        if subject and re.fullmatch(pattern, title, re.I) and result.program.degree_level == 'master':
            def grounded_chunks(field_state, value):
                return {(ref.source_id, ref.chunk_id) for candidate in field_state.candidates
                        if candidate.value == value and not candidate.rejected_reason
                        for ref in candidate.evidence if ref.source_id in source_ids}
            if field_state and degree_state and field_state.status == degree_state.status == 'supported':
                shared = (grounded_chunks(state, title) & grounded_chunks(field_state, subject)
                          & grounded_chunks(degree_state, 'master'))
                grounded = any(any(ref.chunk_id == chunk_id and ref.source_id == source_id
                                   and ref.excerpt.lstrip('# ').strip() == title
                                   for candidate in state.candidates for ref in candidate.evidence)
                               for source_id, chunk_id in shared)
                if grounded:
                    identity_name = subject
                    qualified_identity = True
    if not grounded:
        return MatchPreview(candidate_id, None, "unresolved", "Target identity lacks program-page evidence.")
    urls = []
    for alias in aliases:
        parts = urlsplit(alias)
        default_port = 443 if parts.scheme == 'https' else 80
        authorities = [parts.netloc]
        if parts.port is None:
            authorities.append(f'{parts.netloc}:{default_port}')
        urls.extend(urlunsplit((parts.scheme, authority, parts.path, parts.query, parts.fragment)) for authority in authorities)
        if parts.path == '/':
            urls.extend(urlunsplit((parts.scheme, authority, '', parts.query, parts.fragment)) for authority in authorities)
    rows = conn.execute(
        """SELECT p.program_id, p.name, p.program_url, p.degree_level, u.name AS university_name
           FROM programs p JOIN universities u ON u.university_id = p.university_id
           WHERE lower(p.program_url) = ANY(%s)
              OR (lower(p.name) = lower(%s) AND lower(u.name) = lower(%s))
           ORDER BY p.program_id LIMIT 101""",
        ([url.lower() for url in urls], identity_name, target.university),
    ).fetchall()
    possible = tuple(row["program_id"] for row in rows)
    if len(rows) > 100:
        return MatchPreview(candidate_id, None, "unresolved", "Too many identity candidates.", possible[:100])
    same_url = [row for row in rows if _url(row["program_url"]) in aliases]
    if len(same_url) != 1:
        return MatchPreview(candidate_id, None, "unresolved", "Official URL is missing or associated with multiple programs.", possible)
    matches = []
    for row in same_url:
        stored_degree = normalize_degree_level(row["degree_level"] or "")
        name_matches = _same_program_name(row['name'], identity_name) or (
            stored_degree == 'Master' and _same_program_name(row['name'], _master_title_subject(identity_name)))
        if not (name_matches and _same_name(row["university_name"], target.university)
                and _url(row["program_url"]) in aliases):
            continue
        candidate_degree = normalize_degree_level(result.program.degree_level or "")
        if qualified_identity and (not candidate_degree or not stored_degree):
            continue
        if candidate_degree and stored_degree and candidate_degree != stored_degree:
            continue
        matches.append(row["program_id"])
    if len(matches) == 1:
        return MatchPreview(candidate_id, matches[0], "matched", "Exact URL, institution and grounded program name or qualified subject; review required.", possible)
    return MatchPreview(candidate_id, None, "unresolved", "No unique exact URL and identity match.", possible)


def import_candidate(conn, result: ExtractionResult) -> MatchPreview:
    """Save one complete extraction snapshot atomically and idempotently.

    A repeated identical snapshot keeps its original match and review state. A
    caller with an open transaction owns its commit or rollback.
    """
    candidate_id, data = _snapshot(result)
    with conn.transaction():
        preview = preview_program(conn, result)
        conn.execute(
            """INSERT INTO research_program_candidates
               (candidate_id, program_id, match_status, match_reason, schema_version,
                target_program_url, extracted_at, research_status, extraction_status, extraction_result)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (candidate_id) DO NOTHING""",
            (candidate_id, preview.program_id, preview.status, preview.reason, result.schema_version,
             result.target.program_url, result.extracted_at, result.research_status,
             result.extraction_status, Jsonb(data)),
        )
        row = conn.execute(
            "SELECT program_id, match_status, match_reason FROM research_program_candidates WHERE candidate_id = %s",
            (candidate_id,),
        ).fetchone()
        return MatchPreview(candidate_id, row["program_id"], row["match_status"], row["match_reason"],
                            preview.possible_program_ids)


def get_candidate(conn, candidate_id: str) -> tuple[ExtractionResult, dict[str, Any]] | None:
    """Return the original typed extraction and stored linkage, or None."""
    row = conn.execute(
        """SELECT program_id, match_status, match_reason, extraction_result, created_at
           FROM research_program_candidates WHERE candidate_id = %s""", (candidate_id,),
    ).fetchone()
    if row is None:
        return None
    return ExtractionResult.model_validate(row["extraction_result"]), {
        "program_id": row["program_id"], "match_status": row["match_status"],
        "match_reason": row["match_reason"], "created_at": row["created_at"],
    }
