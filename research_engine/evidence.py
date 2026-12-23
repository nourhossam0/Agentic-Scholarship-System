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
                or re.fullmatch(r"(?i)(?:US|United States) citizens and permanent residents", lines[pos].strip())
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
            # Some cleaned pages render a two-level term list as "- - Spring"
            # followed by "  - Fall". Split only this explicit form, retaining
            # the shared applicant label on each individual evidence unit.
            term = r"(?:spring|fall|winter|summer|autumn)\s+(?:term|semester)\b"
            if re.match(r"(?i)^-\s+-\s+" + term, lines[pos]):
                end = pos + 1
                while end < len(lines) and lines[end].strip() and not _HEADING.match(lines[end]) and not _LIST_ITEM.match(lines[end]):
                    end += 1
                if end > pos + 1 and all(re.match(r"(?i)^\s{2,}-\s+" + term, line)
                                         for line in lines[pos + 1:end]):
                    while pos < end:
                        yield pos + 1, pos + 1, lines[pos], context, None
                        pos += 1
                    pending_label = None
                    continue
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
        block = "\n".join(lines[start:pos])
        if re.search(r'(?i)tuition fee per year',block) and r'\*' in block:
            for line in lines[pos:pos+12]:
                if _HEADING.match(line):
                    break
                if re.match(r'(?i)^\\\*\s+and\s+\\\*\\\*\s+These tuition fees apply\b',line):
                    context = context + [line]
                    break
        # Fully labelled intake/category ranges can be separated without losing
        # their enclosing heading. Reject mixed or partially parsed prose.
        period = re.fullmatch(r'(?is)\s*\*\*Application period:\*\*\s*(.+)', block)
        date = r'(?:\d{1,2}\s+[A-Za-z]+|[A-Za-z]+\s+\d{1,2})(?:\s+20\d{2})?'
        category = rf'(?P<category>(?:Non-)?EU[- ]Citizens):\s*(?P<range>{date}\s*[-–]\s*{date})'
        terms = list(re.finditer(r'(?i)(Winter|Summer|Fall|Spring|Autumn) Semester,\s*', period[1])) if period else []
        parts = []
        if terms and terms[0].start() == 0:
            for n, term in enumerate(terms):
                segment = period[1][term.end():terms[n+1].start() if n+1 < len(terms) else len(period[1])]
                matches = list(re.finditer(category, segment, re.I))
                if not matches or re.sub(category, '', segment, flags=re.I).strip(' ,\n\t'):
                    parts = []
                    break
                parts.extend((m[0], context + ['Application period', term[1] + ' Semester']) for m in matches)
        if not parts and any(re.fullmatch(r'(?i)application periods?', h.strip('*: ')) for h in context):
            term_line = rf'(?i)\s*(?:Winter|Summer|Fall|Spring|Autumn) semester:\s*{date}\s*[-–]\s*{date}\s*'
            if all(re.fullmatch(term_line,line) for line in block.splitlines()):
                parts = [(line,context) for line in block.splitlines()]
        if not parts and len(block.splitlines())>1:
            independent = rf'(?i)\s*(?:Our |The )?application deadline is {date} for (?:the following )?(?:fall|spring|winter|summer|autumn) semester\.\s*'
            if all(re.fullmatch(independent,line) for line in block.splitlines()):
                parts = [(line,context) for line in block.splitlines()]
        if parts:
            for part, scope in parts:
                yield start + 1, pos, part, scope, None
        else:
            yield start + 1, pos, block, context, None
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
    upgraded_root = None
    if target_page and target_page.success and root and _origin(target_page.requested_url) == root:
        final = _origin(target_page.final_url)
        if final and root[0] == 'http' and final[0] == 'https' and root[1] == final[1]:
            upgraded_root = final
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
        requested_origin = _origin(page.requested_url)
        final_origin = _origin(page.final_url)
        # A successful same-host HTTP-to-HTTPS upgrade retains source identity.
        official = bool(root and final_origin and ((root == requested_origin and final_origin in (root, upgraded_root))
                                   or (upgraded_root and requested_origin == final_origin == upgraded_root)))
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


_GENERIC_PROGRAM_HEADING = re.compile(
    r"^(?:m\.?s\.?|m\.?sc\.?|master(?:'s)?|graduate)\s+(?:degree\s+)?program(?:me)?$", re.I)
_QUALIFIED_DEGREE_HEADING = re.compile(
    r"^#{1,4}\s+(?P<title>Master of (?:Science|Arts|Engineering)"
    r"(?:\s*\(M\.?[SAE](?:ng|c)?\.?\))?\s+in\s+"
    r"(?P<subject>[A-Za-z][A-Za-z0-9 &'\-]{1,100}))\s*$", re.I)


def qualified_program_heading(index: EvidenceIndex, chunk: EvidenceChunk) -> tuple[str, str] | None:
    """Return a unique explicit degree-and-subject heading, not an identity match."""
    name = index.target.program_name or ""
    if not _GENERIC_PROGRAM_HEADING.fullmatch(name.strip()):
        return None
    source = index.sources[chunk.source_id]
    if source.applicability != "program_specific" or not _QUALIFIED_DEGREE_HEADING.fullmatch(chunk.text.strip()):
        return None
    matches = []
    for item in index.chunks.values():
        if item.source_id != chunk.source_id or not source_applicable(index, item):
            continue
        match = _QUALIFIED_DEGREE_HEADING.fullmatch(item.text.strip())
        if not match or not any(canonical(h).casefold() == canonical(name).casefold() for h in item.headings[:-1]):
            continue
        if any(re.search(r"\b(?:other|similar|related)\s+(?:degree|program(?:me)?|courses?)", h, re.I)
               for h in item.headings[:-1]):
            continue
        matches.append((item.chunk_id, match['title'], match['subject']))
    if len(matches) != 1 or matches[0][0] != chunk.chunk_id:
        return None
    return matches[0][1], matches[0][2]


def explicit_shared_program_scope(index: EvidenceIndex, chunk: EvidenceChunk) -> tuple[EvidenceChunk, EvidenceChunk] | None:
    """Find both identity and direct-link evidence for one explicitly named statement.

    This does not classify the whole shared page as program-specific. Neither a
    same-origin URL nor the link alone is sufficient to establish applicability.
    """
    source = index.sources[chunk.source_id]
    if source.applicability not in {"general", "program_linked"} or not re.search(
            r"(?i)(?<!\w)(?:m\.?s\.?|m\.?sc\.?|master of science)\s+in\s+", chunk.text):
        return None
    anchors = [(c, qualified_program_heading(index, c)) for c in index.chunks.values()
               if index.sources[c.source_id].applicability == "program_specific"]
    anchors = [(c, h) for c, h in anchors if h]
    if len(anchors) != 1 or not anchors[0][1][0].casefold().startswith('master of science'):
        return None
    identity, (_, subject) = anchors[0]
    degree_refs = re.findall(r"(?i)(?<!\w)(?:m\.?s\.?|m\.?sc\.?|m\.?a\.?|m\.?eng\.?|master of (?:science|arts|engineering))\s+in\s+", chunk.text)
    pattern = (r"(?i)(?<!\w)(?:m\.?s\.?|m\.?sc\.?|master of science)\s+in\s+"
               + re.escape(subject) + r"\s+program(?:me)?\b")
    if len(degree_refs) != 1 or not re.search(pattern, chunk.text):
        return None
    if re.search(r"(?i)\b(?:not applicable|does not apply|except|excluding|other programs?)\b", chunk.text):
        return None
    url = source.final_url or source.requested_url
    link_pattern = r"(?i)\[[^\]\n]*(?:admission|entry requirements)[^\]\n]*\]\(" + re.escape(url) + r"\)"
    links = [c for c in index.chunks.values() if c.source_id == identity.source_id
             and re.search(link_pattern, c.text) and source_applicable(index, c)]
    return (identity, links[0]) if len(links) == 1 else None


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
        if re.search(r'(?im)^Course options$', headings):
            return False  # generic option cards can refer to distinct degree variants
        if re.search(r"\b(?:related|other|similar) (?:degree |study )?program(?:me)?s\b", headings, re.I):
            return False
        return index.target_present
    generic_target = bool(_GENERIC_PROGRAM_HEADING.fullmatch((index.target.program_name or '').strip()))
    if not generic_target and target_mentioned(local, index.target.program_name):
        return True
    if source.applicability in {"general", "program_linked"} and explicit_shared_program_scope(index, chunk):
        return True
    if source.applicability == "program_linked":
        if generic_target:
            return False
        if re.search(r"\b(?:undergraduate admissions|bachelor'?s programmes?|doctoral admissions|general university deadlines)\b",
                     "\n".join([source.title or "", *chunk.headings]), re.I):
            return False
        return True
    return bool(source.applicability == "general" and index.target.discovered_degree == "master"
                and re.search(r"\ball\s+(?:postgraduate|graduate|master'?s|master of science)\s+(?:programs?|programmes?|applicants?|students?|degrees?)\b", local, re.I))
