"""Offline discovery and evidence graph tests."""
import socket
from datetime import datetime, timezone
from unittest.mock import Mock

import httpx
import pytest

from research_engine import (ContentResult, ExtractedLink, ResearchLimits, classify_link,
                             clean_html, research_university)
from research_engine import research

ROOT = "https://example.org/"
CAT = ROOT + "catalog?level=master#programs"
BIO = ROOT + "bio"
MATH = ROOT + "math"
NEXT = ROOT + "catalog?page=2"


@pytest.fixture
def site(monkeypatch):
    pages = {
        ROOT: '<nav><a href="/catalog?level=master#programs">Degree catalog</a></nav>'
              '<a href="/news">News</a><a href="https://elsewhere.org/fees">Fees</a>',
        CAT: '<main><h1>Degrees</h1><article><header><p>Master of Science</p>'
             '<h2>Biology</h2></header><footer><a href="/bio">Read more</a></footer></article>'
             '<a href="/bad">Biology BSc</a><a href="/phd">PhD Computing</a>'
             '<a href="/unknown">Other course</a><a href="/bio">Biology MSc</a>'
             '<a rel="next" href="/catalog?page=2">Next</a></main>',
        NEXT: '<h1>Catalog</h1><a href="/math">Mathematics MSc</a>'
              '<a rel="prev" href="/catalog?level=master#programs">Previous</a>',
        BIO: '<h1>Biology MSc</h1><p>Cell research.</p>'
             '<a href="/fees#international">Tuition</a><a href="/english">IELTS</a>',
        MATH: '<h1>Math MSc</h1><a href="/fees#home">Fees</a>'
              '<a href="/apply.pdf">Required documents</a>',
        ROOT + "fees#international": "International students 2026: EUR 500 per semester.",
        ROOT + "english": None,
        ROOT + "apply.pdf": "Transcript required for winter intake.",
    }
    calls = []

    def retrieve(url, *, mode, browser):
        calls.append((url, mode))
        data = pages[url.replace("fees#home", "fees#international")]
        result = ContentResult(requested_url=url, final_url=url, retrieved_at=datetime.now(timezone.utc),
                               method="http", category="html", content_type="text/html",
                               status_code=200 if data else 403, retrieval_success=bool(data))
        if not data:
            result.error = "access_denied"
        elif url.endswith(".pdf"):
            result.content, result.category = data, "pdf"
        else:
            cleaned = clean_html(data.encode(), url)
            result.content, result.links = cleaned.markdown, cleaned.links
        result.completeness = "complete" if data else "unknown"
        return result

    monkeypatch.setattr(research, "retrieve_content", retrieve)
    return pages, calls


def test_graph(site):
    result = research_university("Example", ROOT, limits=ResearchLimits(max_depth=4))
    urls = [url for url, _ in site[1]]
    assert result.catalogs == [CAT, NEXT]
    assert {p.url for p in result.programs} == {BIO, MATH}
    assert urls.count(BIO) == 1 and urls.count(CAT) == 1
    assert all(mode == "http" for _, mode in site[1])
    assert ROOT + "fees#home" not in urls
    assert result.shared_sources == [ROOT + "fees"]
    assert "2026: EUR 500 per semester" in result.sources[ROOT + "fees"].content
    bio, math = result.programs
    assert bio.name == "Biology MSc" and bio.degree == "master"
    assert "Cell research" in result.sources[bio.page].content
    assert all(any(ref.scope == "shared" for ref in p.evidence) for p in (bio, math))
    assert result.failed_urls == {ROOT + "english": "access_denied"}
    assert result.status == "partial" and "language" in bio.gaps
    assert not any(ref.source.endswith(".pdf") for ref in bio.evidence)
    assert any(ref.source.endswith(".pdf") for ref in math.evidence)
    assert result.statistics["pages"] == len(urls)
    assert result.model_dump_json()


@pytest.mark.parametrize("label,topic", [
    ("IELTS and TOEFL", "language"), ("Tuition fees", "tuition"),
    ("Scholarships", "funding"), ("Application deadlines", "deadlines"),
    ("GPA", "prerequisites"), ("Curriculum", "curriculum"),
    ("Application documents", "documents"), ("How to apply", "application"),
    ("Admission requirements", "admissions")])
def test_topics(label, topic):
    link = ExtractedLink(text=label, href="/x.pdf", absolute_url=ROOT + "x.pdf",
                         source_url=ROOT, region="main", is_pdf=True)
    hint = classify_link(link)
    assert hint.kind == "support" and topic in hint.topics and hint.pdf


def test_depth(site):
    result = research_university("Example", ROOT, limits=ResearchLimits(max_depth=1))
    assert result.visited_urls == [ROOT, CAT] and "depth limit" in result.warnings


def test_page_limit(site):
    result = research_university("Example", ROOT, limits=ResearchLimits(max_pages=1))
    assert result.visited_urls == [ROOT] and "page limit" in result.warnings


def test_program_limit(site):
    result = research_university("Example", CAT, limits=ResearchLimits(max_programs=1))
    assert len(result.programs) == 1 and "program limit" in result.warnings
    assert MATH not in result.visited_urls


def test_time_limit(site, monkeypatch):
    monkeypatch.setattr(research, "monotonic", lambda: len(site[1]) * 2)
    result = research_university("Example", ROOT, limits=ResearchLimits(total_timeout=1))
    assert result.visited_urls == [ROOT] and "time limit" in result.warnings


def test_empty_url(site):
    result = research_university("Example")
    assert result.error == "official_url_required" and not site[1]


def test_known_unknown_and_browser(site):
    site[0][ROOT + "unspecified"] = "<h1>Geology</h1>"
    result = research_university("Example", ROOT, program_urls=[ROOT + "unspecified"],
                                 approved_browser_urls={CAT})
    assert result.programs[0].degree == "unknown"
    assert [url for url, mode in site[1] if mode == "browser"] == [CAT]


def test_direct(site):
    result = research_university("Example", MATH)
    assert result.programs[0].url == MATH and result.programs[0].degree == "master"


@pytest.mark.parametrize("status,code", [(302, "robots_unavailable"), (403, "access_denied")])
def test_restricted(monkeypatch, status, code):
    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=[(0,0,0,"",("93.184.216.34",443))]))
    requests = []

    def handle(self, request):
        requests.append(request.headers["host"])
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(status, headers={"Location": "https://elsewhere.org/"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    result = research_university("Example", ROOT, approved_browser_urls={ROOT})
    assert requests == ["example.org", "example.org"]
    assert result.failed_urls == {ROOT: code}
    assert result.status == "failed"
    if status == 302:
        assert result.sources[ROOT].cause == "not_approved"


def test_admissions_to_catalog(site):
    pages, _ = site
    pages[ROOT] = '<a href="/admissions">Master’s admissions</a>'
    pages[ROOT + "admissions"] = '<h1>Admissions</h1><a href="/catalog?level=master#programs">Master’s programs</a>'
    result = research_university("Example", ROOT)
    assert CAT in result.catalogs and result.programs[0].url == BIO


def test_general_policies_are_not_program_requirements(site):
    pages, _ = site
    pages[ROOT] = '<a href="/bio">Biology MSc</a><a href="/general">General scholarships</a>'
    pages[ROOT + "general"] = "Research grant for doctoral applicants."
    result = research_university("Example", ROOT)
    assert ROOT + "general" in result.shared_sources
    assert all(ref.source != ROOT + "general" for ref in result.programs[0].evidence)
    assert "funding" in result.programs[0].gaps


def test_conflicting_page_degree(site):
    pages, _ = site
    pages[BIO] = "<h1>Biology BSc</h1>"
    result = research_university("Example", CAT)
    assert all(program.url != BIO for program in result.programs)
    assert any("Excluded bachelor" in warning for warning in result.warnings)


def test_robots_refusal(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=[
        (0, 0, 0, "", ("93.184.216.34", 443))]))
    request = Mock(return_value=httpx.Response(200, content=b"User-agent: *\nDisallow: /"))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", request)
    result = research_university("Example", ROOT)
    assert result.failed_urls == {ROOT: "robots_denied"}
    assert request.call_count == 1
