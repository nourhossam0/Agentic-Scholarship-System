"""Sequential, origin-scoped discovery for one supplied university."""
import heapq
import re
from collections import defaultdict
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .browser_fetcher import BrowserFetcher
from .discovery import CATALOG, GENERIC, TOPICS, ClassifiedLink, Degree, classify_link, degree
from .exceptions import FetchError
from .retrieval import ContentResult, retrieve_content
from .validation import parse_url


class ResearchLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    max_programs: int = Field(3, ge=1, le=100)
    max_pages: int = Field(12, ge=1, le=500)
    max_depth: int = Field(3, ge=0, le=10)
    total_timeout: float = Field(180, gt=0, le=3600)


class Evidence(BaseModel):
    source: str  # key into ResearchResult.sources
    linked_from: str
    label: str
    context: str
    topics: list[str]
    scope: Literal["program-linked", "shared"] = "program-linked"


class ProgramEvidence(BaseModel):
    university: str
    university_url: str
    name: str | None
    url: str
    degree: Degree
    discovered_from: str
    page: str
    evidence: list[Evidence] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class ResearchResult(BaseModel):
    university: str
    university_url: str | None
    limits: ResearchLimits
    status: Literal["complete", "partial", "failed", "needs_url"] = "complete"
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    catalogs: list[str] = Field(default_factory=list)
    programs: list[ProgramEvidence] = Field(default_factory=list)
    links: list[ClassifiedLink] = Field(default_factory=list)
    sources: dict[str, ContentResult] = Field(default_factory=dict)
    shared_sources: list[str] = Field(default_factory=list)
    visited_urls: list[str] = Field(default_factory=list)
    failed_urls: dict[str, str] = Field(default_factory=dict)
    statistics: dict[str, int] = Field(default_factory=dict)
    duration_seconds: float = 0


def _identity(page):
    heading = re.search(r"^# (.+)$", page.content, re.M)
    name = heading[1].strip() if heading else page.title
    level = degree(f"{page.title or ''} {name or ''}")
    if level == "unknown" and heading:
        level = degree(page.content[:heading.start()].strip()[-80:])
    return name, level


def research_university(university: str, university_url: str | None = None, *,
                        limits: ResearchLimits | None = None,
                        program_urls: list[str] | None = None,
                        approved_browser_urls: set[str] | None = None,
                        cached_pages: dict[str, ContentResult] | None = None) -> ResearchResult:
    """Collect evidence without interpreting linked policies as eligibility facts."""
    cfg = limits or ResearchLimits()
    result = ResearchResult(university=university, university_url=university_url, limits=cfg)
    if not university_url or not university_url.strip():
        result.status, result.error = "needs_url", "official_url_required"
        return result
    try:
        root = parse_url(university_url)
    except FetchError as exc:
        result.status, result.error = "failed", exc.code
        return result
    start = monotonic()
    deadline = start + cfg.total_timeout
    browser = BrowserFetcher(approved_urls=approved_browser_urls or set())
    browser.http.allowed_origin = (root.scheme, root.netloc)
    browser.http.session_deadline = deadline
    queue = []
    queued = set()
    programs = {}
    aliases = {}
    edges = defaultdict(list)
    stops = set()
    skipped = duplicates = 0

    def key(url):
        nonlocal skipped
        try:
            target = parse_url(url)
        except FetchError:
            skipped += 1
            return None
        if (target.scheme, target.netloc) != browser.http.allowed_origin:
            skipped += 1
            return None
        return url if url in browser.approved_urls else str(target)

    def schedule(priority, url, depth, role, owner="", link=None):
        nonlocal duplicates
        dest = key(url)
        if dest is None:
            return
        token = (dest, role, owner)
        if token in queued:
            duplicates += 1
            return
        if depth > cfg.max_depth:
            stops.add("depth limit")
            return
        queued.add(token)
        heapq.heappush(queue, (priority, len(queued), url, dest, depth, role, owner, link))

    schedule(0, university_url, 0, "entry")
    for url in program_urls or []:
        schedule(1, url, 0, "program")

    while queue:
        if monotonic() >= deadline:
            stops.add("time limit")
            break
        _, _, url, dest, depth, role, owner, via = heapq.heappop(queue)
        if role in ("program", "catalog") and len(programs) >= cfg.max_programs:
            stops.add("program limit")
            continue
        source = aliases.get(dest, dest)
        if source not in result.sources:
            if len(result.sources) >= cfg.max_pages:
                stops.add("page limit")
                continue
            result.visited_urls.append(url)
            mode = "browser" if url in browser.approved_urls else "http"
            page = (cached_pages or {}).get(url)
            if page is None:
                page = retrieve_content(url, mode=mode, browser=browser)
            elif url == university_url and page.success and page.final_url:
                final = parse_url(page.final_url)
                if root.scheme == 'http' and final.scheme == 'https' and root.host == final.host:
                    browser.http.allowed_origin = (final.scheme, final.netloc)
            result.sources[source] = page
            if page.final_url:
                final = key(page.final_url)
                if final and page.success:
                    aliases[final] = source
            if not page.success:
                result.failed_urls[url] = page.error or "unavailable"
            else:
                for raw in page.links:
                    hint = classify_link(raw)
                    if hint.kind != "irrelevant":
                        edges[source].append(hint)
                        result.links.append(hint)
        else:
            duplicates += 1
            page = result.sources[source]

        name, level = _identity(page)
        if role == "entry" and level == "master" and name and not CATALOG.search(name):
            if not re.search(r"admissions?|application|requirements?|fees|scholarships?", name, re.I):
                role = "program"
        if role == "program":
            if level in ("bachelor", "doctoral"):
                result.warnings.append(f"Excluded {level} page {url}")
                continue
            if level == "unknown" and via:
                level = via.degree
            if source in programs:
                continue
            if via and (not name or GENERIC.fullmatch(name)):
                name = via.label
            program = ProgramEvidence(university=university, university_url=university_url,
                                      name=name, url=url, degree=level, page=source,
                                      discovered_from=via.source_url if via else url)
            programs[source] = program
            result.programs.append(program)
            owner = source
        elif role == "support":
            if owner:
                programs[owner].evidence.append(Evidence(
                    source=source, linked_from=via.source_url, label=via.label,
                    context=via.context, topics=via.topics))
            elif source not in result.shared_sources:
                result.shared_sources.append(source)
        if not page.success or page.category == "pdf":
            continue

        hints = edges[source]
        listed = any(h.kind == "program" and h.region in ("main", "body") for h in hints)
        gateway = role == "support" and not owner and bool(
            {"admissions", "application"} & set(via.topics))
        catalog = role == "catalog" or ((role == "entry" or gateway) and (
            CATALOG.search(name or "") or listed))
        if catalog:
            if url not in result.catalogs:
                result.catalogs.append(url)
        for hint in hints:
            if monotonic() >= deadline:
                stops.add("time limit")
                break
            if hint.region in ("navigation", "footer", "header", "aside") and (
                    role != "entry" or listed):
                continue
            target = key(hint.url)
            if not target or aliases.get(target, target) == source:
                continue
            if hint.degree in ("bachelor", "doctoral"):
                continue
            if hint.kind == "program" and (role in ("entry", "catalog") or gateway):
                if hint.degree == "master":
                    schedule(1, hint.url, depth + 1, "program", link=hint)
            elif hint.kind == "catalog" and (role == "entry" or gateway) and not listed:
                schedule(2, hint.url, depth + 1, "catalog", link=hint)
            elif hint.kind == "pagination" and catalog:
                schedule(3, hint.url, depth + 1, "catalog", link=hint)
            elif hint.kind == "support":
                if role == "support" and (not hint.pdf or not set(via.topics) & set(hint.topics)):
                    continue
                priority = 4 + list(TOPICS).index(hint.topics[0]) + depth
                if hint.pdf and "curriculum" in hint.topics:
                    priority = 8
                if not owner:
                    priority += 10
                    if role == "entry" and not catalog and "admissions" in hint.topics:
                        priority = 3
                schedule(priority, hint.url, depth + 1, "support", owner, hint)

    owners = defaultdict(set)
    for program in result.programs:
        for ref in program.evidence:
            owners[ref.source].add(program.page)
    for program in result.programs:
        collected = set()
        for ref in program.evidence:
            if len(owners[ref.source]) > 1 or ref.source in result.shared_sources:
                ref.scope = "shared"
                if ref.source not in result.shared_sources:
                    result.shared_sources.append(ref.source)
            if result.sources[ref.source].success:
                collected.update(ref.topics)
        program.gaps = [topic for topic in TOPICS if topic not in collected]
        if not result.sources[program.page].success:
            program.gaps.append("program page")
    result.duration_seconds = monotonic() - start
    if result.duration_seconds >= cfg.total_timeout:
        stops.add("time limit")
    if not any(p.degree == "master" for p in result.programs):
        result.warnings.append("No individual Master's programs confirmed within scope.")
    result.warnings.extend(sorted(stops))
    if (result.warnings or result.failed_urls or any(p.gaps for p in result.programs)
            or any(p.completeness != "complete" for p in result.sources.values())):
        result.status = "partial"
    if not any(p.success for p in result.sources.values()):
        result.status, result.error = "failed", "no_available_sources"
    result.statistics = dict(pages=len(result.sources), failed=len(result.failed_urls),
                             programs=len(programs), catalogs=len(result.catalogs),
                             relevant_links=len(result.links), duplicates=duplicates,
                             skipped_out_of_scope=skipped)
    return result
