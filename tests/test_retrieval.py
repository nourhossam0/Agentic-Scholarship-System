"""PDF and unified retrieval tests use generated documents and simulated HTTP."""
import socket
from unittest.mock import Mock

import httpx
import pymupdf
import pytest

from research_engine import (BrowserConfig, BrowserFetcher, PDFConfig, extract_pdf,
                             retrieve_content)
from research_engine.browser_fetcher import BrowserResult

URL = "https://example.org/study/source"
SHELL = b'<div id="root"></div><script src="/app.js"></script>'


def document(*texts, encrypted=False):
    with pymupdf.open() as doc:
        doc.set_metadata({"title": "Admissions", "author": "Example"})
        for text in texts:
            page = doc.new_page()
            if text:
                page.insert_text((50, 50), text)
                page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(45, 30, 300, 60),
                                  "uri": "../fees.pdf?year=2026#graduate"})
        if encrypted:
            return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256,
                               user_pw="locked", owner_pw="owner")
        return doc.tobytes()


def test_order_and_attribution():
    pdf = extract_pdf(document("Winter: apply by May", "Spring: apply by October"), URL)
    assert pdf.success and pdf.page_count == 2
    assert pdf.metadata["author"] == "Example"
    assert pdf.text == "Winter: apply by May\n\nSpring: apply by October"
    assert [page.page_number for page in pdf.pages] == [1, 2]
    first, second = pdf.links
    assert first.page_number == 1 and second.page_number == 2
    assert second.text == "Spring: apply by October"
    assert first.source_url == URL and first.href == "../fees.pdf?year=2026#graduate"
    assert first.absolute_url == "https://example.org/fees.pdf?year=2026#graduate"


@pytest.mark.parametrize("body,error", [
    (b"", "empty_pdf"), (b"invalid", "invalid_pdf"), (b"%PDF-broken", "invalid_pdf"),
    (document("Restricted", encrypted=True), "encrypted_pdf"),
    (document(""), "no_pdf_text"),
])
def test_pdf_errors(body, error):
    pdf = extract_pdf(body, URL)
    assert not pdf.success and pdf.error == error
    if error == "no_pdf_text":
        assert pdf.may_need_ocr and "OCR" in pdf.warnings[0]


def test_mixed():
    result = extract_pdf(document("", "Apply online"), URL)
    assert result.success and result.may_need_ocr
    assert result.pages[1].page_number == 2 and result.links[0].page_number == 2


def test_limits():
    data = document("Page one", "Page two")
    first = extract_pdf(data, URL, config=PDFConfig(max_pages=1))
    assert first.page_count == 2 and first.text == "Page one" and first.truncated
    assert len(first.links) == 1
    small = extract_pdf(data, URL, config=PDFConfig(max_chars=14))
    assert small.text == "Page one\n\nPage" and small.pages[1].truncated
    assert small.truncated and small.warnings


@pytest.fixture
def site(monkeypatch):
    routes = {"/robots.txt": (404, b"", "text/plain"),
              "/study/source": (200, b"<title>T</title><main><h1>Fees</h1>"
                                     b'<a href="apply">Apply</a></main>', "text/html")}
    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=[
        (0, 0, 0, "", ("93.184.216.34", 443))]))

    def handle(self, request):
        assert request.url.host == "93.184.216.34"
        status, body, mime = routes[request.url.path]
        return httpx.Response(status, content=body, headers={"Content-Type": mime})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    browser = BrowserFetcher(approved_urls={URL}, config=BrowserConfig(min_interval=0, max_retries=0))
    browser.fetch = Mock(side_effect=AssertionError("Unexpected browser fallback"))
    return routes, browser


def test_static(site):
    result = retrieve_content(URL, mode="auto", browser=site[1])
    assert result.success and result.retrieval_success and result.method == "http"
    assert result.title == "T" and result.completeness == "complete"
    assert result.retrieved_at.utcoffset().total_seconds() == 0 and result.duration_seconds > 0
    assert "# Fees" in result.content and result.status_code == 200
    assert result.links[0].absolute_url == "https://example.org/study/apply"
    assert result.model_dump(mode="json")["link_count"] == 1


@pytest.mark.parametrize("mode", ["http", "auto", "browser"])
def test_routed_pdf(site, mode):
    routes, browser = site
    routes["/study/source"] = 200, document("Tuition", "Deadlines"), "application/octet-stream"
    result = retrieve_content(URL, mode=mode, browser=browser, pdf_config=PDFConfig(max_pages=1))
    assert result.success and result.title == "Admissions"
    assert result.method == "http" and result.category == "pdf"
    assert result.pages[0].text == "Tuition" and result.metadata["page_count"] == 2
    assert result.completeness == "partial" and result.links[0].page_number == 1


def test_missing_content(site):
    routes, browser = site
    routes["/study/source"] = 200, document(""), "application/pdf"
    result = retrieve_content(URL, browser=browser)
    assert result.retrieval_success and not result.success
    assert result.error == "no_pdf_text" and result.completeness == "missing"


@pytest.mark.parametrize("status,error", [(403, "access_denied"), (401, "access_denied"),
                                          (429, "rate_limited"), (500, "http_error")])
@pytest.mark.parametrize("mode", ["auto", "browser"])
def test_denied(site, mode, status, error):
    routes, browser = site
    routes["/study/source"] = status, SHELL, "text/html"
    result = retrieve_content(URL, mode=mode, browser=browser)
    assert not result.retrieval_success and result.error == error and result.status_code == status


def test_robots(site):
    routes, browser = site
    routes["/robots.txt"] = 200, b"User-agent: *\nDisallow: /study", "text/plain"
    assert retrieve_content(URL, mode="auto", browser=browser).error == "robots_denied"


@pytest.mark.parametrize("body", [b"<p>Hi</p>", b"<button>Load more</button>",
                                  b"<script src='x'></script>", SHELL + b"<p>Available</p>"])
def test_weak_evidence(site, body):
    routes, browser = site
    routes["/study/source"] = 200, body, "text/html"
    assert retrieve_content(URL, mode="auto", browser=browser).method == "http"


def test_challenge(site):
    routes, browser = site
    routes["/study/source"] = 200, SHELL + b'<form id="challenge-form"></form>', "text/html"
    assert retrieve_content(URL, mode="auto", browser=browser).error == "access_denied"


def test_requires_approval(site):
    routes, browser = site
    browser.approved_urls = frozenset()
    routes["/study/source"] = 200, SHELL, "text/html"
    auto = retrieve_content(URL, mode="auto", browser=browser)
    assert auto.error == "no_static_content" and auto.warnings
    assert retrieve_content(URL, mode="browser", browser=browser).error == "not_approved"


@pytest.mark.parametrize("mode", ["browser", "auto"])
def test_approved_browser(site, mode):
    routes, browser = site
    if mode == "auto":
        routes["/study/source"] = 200, SHELL, "text/html"
    raw = browser.http.fetch(URL)
    browser.fetch = Mock(return_value=BrowserResult(
        requested_url=URL, final_url=URL + "#result", retrieved_at=raw.retrieved_at,
        content=b"<h1>Rendered</h1>", title="Catalog", category="html",
        content_type="text/html", status_code=200))
    result = retrieve_content(URL, mode=mode, browser=browser, readiness_selector="h1")
    browser.fetch.assert_called_once_with(URL, readiness_selector="h1")
    assert result.success and result.content == "# Rendered"
    assert result.method == "playwright" and result.final_url == URL + "#result"
