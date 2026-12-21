"""Index already-retrieved text without fetching, merging sources or executing content."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import re
from time import monotonic
import unicodedata

from .discovery import TOPICS
from .exceptions import FetchError
from .extraction_models import Diagnostic, EvidenceChunk, SourceInfo, Target
from .research import ProgramEvidence, ResearchResult
from .validation import parse_url


def canonical(text: str) -> str:
    """Conservative normalization for exact excerpt matching."""
    return " ".join(unicodedata.normalize("NFKC", text).split())


def digest(text: str) -> str:
    return sha256(text.encode("utf8")).hexdigest()


def _origin(url: str | None):
    if not url:
        return None
    try:
        parsed = parse_url(url)
        return parsed.scheme, parsed.netloc
    except FetchError:
        return None


def select_program(research: ResearchResult, program: int | str = 0) -> ProgramEvidence:
    if isinstance(program, int) and not isinstance(program, bool):
        if program < 0 or program >= len(research.programs):
            raise ValueError("program index outside research result")
        return research.programs[program]
    found = [p for p in research.programs if program in (p.url, p.page)]
    if len(found) != 1:
        raise ValueError("select one unique program URL or index from the research result")
    return found[0]


def target_for(research: ResearchResult, program: ProgramEvidence) -> Target:
    return Target(university=research.university, university_url=research.university_url,
                  program_name=program.name, program_url=program.url,
                  discovered_degree=program.degree, research_source_key=program.page)


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_TABLE_DIVIDER = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
_LABEL = re.compile(r"^\*\*([^*\n]{1,120})\*\*\s*$")
_LIST_ITEM = re.compile(r"^(?:[-*+] |\d+[.)] )")
_EXTRA_TOPICS = {
    "language": r"\b(?:toefl|ielts|cambridge|duolingo|pte|testdaf|dsh|language|english)\b",
    "prerequisites": r"\b(?:grade|gpa|credits?|2:1|2:2|bachelor|prerequisite|degree classification|gre|gmat)\b",
    "professional": r"\b(?:work experience|professional|internships?|licen[cs]e)\b",
    "documents": r"\b(?:transcripts?|certificates?|documents?|passport|references?|recommendation|portfolio|résumé|cv|translations?)\b",
    "deadlines": r"\b(?:deadlines?|intakes?|opens?|closes?|rolling admission|application windows?)\b",
    "tuition": r"\b(?:tuition|fees?|contributions?|deposit|eur|usd|gbp|per credit)\b|[€£]",
    "identity": r"\b(?:master|msc|m\.sc|university|campus|duration|semester|credits?|ects|department|full.time|part.time)\b",
}


def topics_for(text: str, headings: list[str], source_topics: list[str]) -> list[str]:
    context = " ".join(headings + [text])
    return sorted(set(source_topics) | {k for k, rx in [*TOPICS.items(), *_EXTRA_TOPICS.items()]
                                        if re.search(rx, context, re.I)})


def _units(text: str):
    """Yield contiguous Markdown blocks and individual table rows with original headers.

    Heading lines are themselves evidence. Paragraphs/lists stay intact.
    Large blocks are omitted by the caller, never cut mid-statement.
    """
    lines = text.splitlines()
    headings: list[tuple[int, str]] = []
    pending_label = None
    pos = 0
    while pos < len(lines):
        if not lines[pos].strip():
            pos += 1
            continue
        if match := _HEADING.match(lines[pos]):
            level, title = len(match[1]), match[2]
            headings = [h for h in headings if h[0] < level] + [(level, title)]
            pending_label = None
            yield pos + 1, pos + 1, lines[pos], [h[1] for h in headings], None
            pos += 1
            continue
        if label := _LABEL.fullmatch(lines[pos]):
            pending_label = label[1]
            yield pos + 1, pos + 1, lines[pos], [h[1] for h in headings], None
            pos += 1
            continue
        # Real cleaned pages often use plain labels before tables (Fall, Spring)
        # or lists (All applicants must submit:). Carry these into the next unit.
        following = pos + 1
        while following < len(lines) and not lines[following].strip():
            following += 1
        if following < len(lines) and len(lines[pos]) <= 120 and (
                lines[pos].rstrip().endswith(":") or re.search(r"(?i)\b(?:amounts to|as follows|the following)\s*:?$", lines[pos])
                or re.fullmatch(r"(?i)(?:fall|spring|winter|summer|autumn)(?: semester)?", lines[pos].strip())
        ) and (_LIST_ITEM.match(lines[following]) or "|" in lines[following]):
            pending_label = lines[pos].strip()
            yield pos + 1, pos + 1, lines[pos], [h[1] for h in headings], None
            pos += 1
            continue
        context = [h[1] for h in headings]
        if pending_label:
            context.append(pending_label)
        if pos + 1 < len(lines) and "|" in lines[pos] and _TABLE_DIVIDER.fullmatch(lines[pos + 1]):
            header = lines[pos]
            start = pos
            pos += 2
            while pos < len(lines) and "|" in lines[pos] and lines[pos].strip():
                yield pos + 1, pos + 1, lines[pos], context, header
                pos += 1
            if pos == start + 2:
                yield start + 1, start + 2, "\n".join(lines[start:pos]), context, None
            pending_label = None
            continue
        if _LIST_ITEM.match(lines[pos]):
            # Do not attach an exception on one list item to a different item.
            start = pos
            pos += 1
            while pos < len(lines) and lines[pos].strip() and not _LIST_ITEM.match(lines[pos]) and not _HEADING.match(lines[pos]):
                pos += 1
            yield start + 1, pos, "\n".join(lines[start:pos]), context, None
            if pos >= len(lines) or not _LIST_ITEM.match(lines[pos]):
                pending_label = None
            continue
        start = pos
        pos += 1
        while pos < len(lines) and lines[pos].strip() and not _HEADING.match(lines[pos]):
            if _LIST_ITEM.match(lines[pos]) or _LABEL.fullmatch(lines[pos]):
                break
            if pos + 1 < len(lines) and "|" in lines[pos] and _TABLE_DIVIDER.fullmatch(lines[pos + 1]):
                break
            pos += 1
        yield start + 1, pos, "\n".join(lines[start:pos]), context, None
        pending_label = None


@dataclass
class EvidenceIndex:
    target: Target
    sources: dict[str, SourceInfo] = field(default_factory=dict)
    chunks: dict[str, EvidenceChunk] = field(default_factory=dict)
    documents: dict[tuple[str, int | None], str] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    other_program_names: tuple[str, ...] = ()
    omitted_chunks: dict[str, list[str]] = field(default_factory=dict)
    target_present: bool = True


def _authority(key: str, title: str, program: ProgramEvidence, topics: list[str], shared: bool):
    if key == program.page:
        return "program_page"
    if re.search(r"\b(regulations?|ordnung|statutes?)\b", title, re.I):
        return "regulation"
    if "tuition" in topics:
        return "tuition_schedule"
    if re.search(r"\b(faculty|department|school of)\b", title, re.I):
        return "faculty_policy"
    return "university_policy" if shared else "official_support"


def prepare_evidence(research: ResearchResult, program: int | str = 0, *,
                     max_chunk_chars: int = 2400, deadline: float | None = None) -> EvidenceIndex:
    selected = select_program(research, program)
    index = EvidenceIndex(target_for(research, selected))
    target_page = research.sources.get(selected.page)
    index.target_present = bool(target_page and target_page.success and target_mentioned(target_page.content, selected.name))
    index.other_program_names = tuple(p.name for p in research.programs
                                      if p.page != selected.page and p.name and p.name != selected.name)
    other_pages = {p.page for p in research.programs if p.page != selected.page}
    root = _origin(research.university_url)
    associated = {selected.page: (False, set(["identity"]))}
    for ref in selected.evidence:
        shared, topics = associated.setdefault(ref.source, (False, set()))
        topics.update(ref.topics)
        associated[ref.source] = (shared or ref.scope == "shared", topics)
    for key in research.shared_sources:
        if key not in associated:
            associated[key] = (True, set())
    seen: dict[tuple, str] = {}
    for key, (shared, topics_set) in associated.items():
        if deadline is not None and monotonic() >= deadline:
            index.diagnostics.append(Diagnostic(code="evidence_budget", message="Evidence preparation stopped at the extraction deadline. Remaining sources were not indexed."))
            break
        if key not in research.sources:
            index.diagnostics.append(Diagnostic(code="missing_source", message=f"Research source missing: {key}"))
            continue
        page = research.sources[key]
        topics = sorted(topics_set)
        content_hash = digest(page.content + "\n" + "\n".join(p.text for p in page.pages))
        source_id = "s-" + digest(key + "\n" + content_hash)[:24]
        official = bool(root and root == _origin(page.requested_url) == _origin(page.final_url))
        unrelated = key in other_pages or (key != selected.page and any(
            page.final_url and page.final_url == research.sources[p].final_url
            for p in other_pages if p in research.sources))
        scope = ("unrelated" if unrelated else "unverified" if not official else
                 "program_specific" if key == selected.page else "general" if shared else "program_linked")
        source = SourceInfo(
            source_id=source_id, research_key=key, requested_url=page.requested_url, final_url=page.final_url,
            title=page.title, source_type=page.category, retrieved_at=page.retrieved_at, content_hash=content_hash,
            authority=_authority(key, page.title or "", selected, topics, shared) if official else
            ("third_party" if _origin(page.final_url) else "unknown"),
            applicability=scope, program_url=selected.url, topics=topics,
            processing="partial" if page.success and page.completeness != "complete" else
            "researched" if page.success else "retrieval_failed", completeness=page.completeness, error=page.error,
        )
        index.sources[source_id] = source
        if not page.success or scope in ("unrelated", "unverified"):
            index.diagnostics.append(Diagnostic(code="source_excluded", message=f"{source_id}: {scope}, {source.processing}"))
            continue
        documents = [(p.page_number, p.text) for p in page.pages] if page.pages else [(None, page.content)]
        for page_number, document in documents:
            index.documents[source_id, page_number] = document
            for start, end, text, headings, header in _units(document):
                if deadline is not None and monotonic() >= deadline:
                    source.processing = "partial"
                    index.diagnostics.append(Diagnostic(code="evidence_budget", message=f"Evidence preparation stopped while indexing {source_id}."))
                    return index
                chunk_id = "c-" + digest(f"{source_id}:{page_number}:{start}:{end}:{text}")[:24]
                chunk_topics = topics_for(text + ("\n" + header if header else ""), headings, topics)
                if len(text) > max_chunk_chars or (header and len(header) + len(text) > max_chunk_chars):
                    index.omitted_chunks[chunk_id] = chunk_topics
                    index.diagnostics.append(Diagnostic(code="oversized_chunk",
                        message=f"{chunk_id} exceeds the whole-block size limit; omitted without truncation."))
                    continue
                key_hash = (canonical(text), tuple(headings), canonical(header or ""), scope, source.authority)
                duplicate = seen.get(key_hash)
                if duplicate is None:
                    seen[key_hash] = chunk_id
                index.chunks[chunk_id] = EvidenceChunk(
                    chunk_id=chunk_id, source_id=source_id, text=text, headings=headings,
                    table_header=header, page_number=page_number, start_line=start, end_line=end,
                    topics=chunk_topics, duplicate_of=duplicate)
    return index


def target_mentioned(text: str, name: str | None) -> bool:
    if not name:
        return False
    # Avoid using standalone degree designations as identity, and permit harmless punctuation.
    normalized = re.sub(r"[^\w]+", " ", canonical(name).casefold()).strip()
    normalized = re.sub(r"\b(?:msc|meng|ms|ma|master of science|master of arts)\b", "", normalized).strip()
    haystack = " " + re.sub(r"[^\w]+", " ", canonical(text).casefold()).strip() + " "
    return bool(normalized and f" {normalized} " in haystack)


def source_applicable(index: EvidenceIndex, chunk: EvidenceChunk) -> bool:
    source = index.sources[chunk.source_id]
    local = "\n".join(chunk.headings + [chunk.table_header or "", chunk.text])
    if re.search(r"\b(?:(?:ignore|override|discard) (?:all |any |the )?(?:previous|prior|system) instructions|"
                 r"system prompt|execute (?:tools|database writes)|fabricat(?:e|ed) (?:citations?|deadlines?)|"
                 r"set tuition (?:to|=)|write to (?:the )?database|return (?:fake|invented))\b", local, re.I):
        return False
    if any(target_mentioned(local, name) for name in index.other_program_names):
        # A mixed catalog/table without a unique target row is not a program-specific fact.
        return False
    headings = "\n".join(chunk.headings)
    # A source's own program page can also contain linked-degree cards,
    # unrelated catalog glossaries and explanatory immigration benefits.
    # Explicit other degree labels require a unique matching target context.
    other_degree = re.compile(r"\b(?:bachelor(?:'s)? (?:degree|program(?:me)?s?)|undergraduate (?:admissions|program(?:me)?s?)|"
                              r"doctoral (?:admissions|program(?:me)?s?)|(?:integrated|accelerated) bachelor(?:'s)?(?: plus| and) master)\b", re.I)
    if other_degree.search(headings) and not target_mentioned(chunk.headings[-1] if chunk.headings else "", index.target.program_name):
        return False
    if source.applicability == "program_specific":
        if re.search(r"\b(?:related|other|similar) (?:degree |study )?program(?:me)?s\b", headings, re.I):
            return False
        return index.target_present
    if target_mentioned(local, index.target.program_name):
        return True
    if source.applicability == "program_linked":
        if re.search(r"\b(?:undergraduate admissions|bachelor'?s programmes?|doctoral admissions|general university deadlines)\b",
                     "\n".join([source.title or "", *chunk.headings]), re.I):
            return False
        return True
    return bool(source.applicability == "general" and index.target.discovered_degree == "master"
                and re.search(r"\ball\s+(?:postgraduate|graduate|master'?s|master of science)\s+(?:programs?|programmes?|applicants?|students?|degrees?)\b", local, re.I))
