"""Static fixtures only. The example catalog contains invented test data."""
import socket
from datetime import datetime, timezone
from pathlib import Path

import pytest

from research_engine import FetchResult, clean_html

URL = "https://example.org/list"
BASE = "https://example.org/study/"
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected network access")
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)


@pytest.fixture
def catalog():
    return clean_html((FIXTURES / "catalog.html").read_bytes(), URL)


def test_metadata(catalog):
    assert catalog.success and catalog.title == "Example catalog"
    assert catalog.json_ld == [{"@type": "Course", "name": "Computing"}]
    assert catalog.language == "en" and catalog.base_url == BASE
    assert catalog.link_count == 7
    assert catalog.cleaned_size_bytes == len(catalog.markdown.encode())
    assert catalog.original_size_bytes == (FIXTURES / "catalog.html").stat().st_size
    assert catalog.duration_seconds > 0


def test_regions_duplicates(catalog):
    first, last = [link for link in catalog.links if link.href == "funding"]
    assert (first.text, first.region) == ("Funding", "navigation")
    assert (last.text, last.region) == ("Grants", "footer")
    assert first.absolute_url == last.absolute_url == BASE + "funding"
    assert all(word not in catalog.markdown for word in ("Funding", "Grants", "Site menu"))
    assert "# Graduate degrees" in catalog.markdown


@pytest.mark.parametrize("title,description,href", [
    ("Computing MSc", "Study distributed systems.", "computing?lang=en#overview"),
    ("History MA", "Explore medieval archives.", "history"),
    ("Physics MSc", "Quantum optics.", "physics"),
])
def test_card(catalog, title, description, href):
    section = catalog.markdown.split("## " + title)[1].split("## ")[0]
    assert section.index(description) < section.index(BASE + href)
    link = next(item for item in catalog.links if item.href == href)
    assert link.heading == title and description in link.context
    assert link.absolute_url == BASE + href and link.region == "main"


def test_paging(catalog):
    page = next(link for link in catalog.links if link.is_pagination)
    assert page.absolute_url == BASE + "?page=2#results"
    assert "[Next](" + page.absolute_url + ")" in catalog.markdown
    assert "Degree\n- MSc\n- MA" in catalog.markdown


def test_document(catalog):
    pdf = catalog.links[-1]
    assert pdf.is_download and pdf.is_pdf and pdf.title == "Rules"
    assert pdf.absolute_url == "https://example.org/rules.PDF?v=3#p2"


def test_hidden_associations(catalog):
    assert """| Applicant | Tuition | Period |
| --- | --- | --- |
| International | €6,000 | per semester |
| Domestic | £750 | per year |""" in catalog.markdown
    assert "IELTS Academic\n:   7 overall, writing 6.5" in catalog.markdown
    assert "TOEFL iBT\n:   95 overall, reading 22" in catalog.markdown
    assert "- Autumn intake: apply online by 15 May" in catalog.markdown
    assert "- Spring intake: mail by 1 December" in catalog.markdown
    assert "1. Transcript\n2. Diploma" in catalog.markdown


def test_merged(catalog):
    result = clean_html(b'<table><tr><th rowspan="2">Fees</th><td>Fall</td></tr>'
                        b'<tr><td>Spring</td></tr></table>', URL)
    assert "(rowspan=2) Fees | Fall" in result.markdown
    assert "Row: Spring" in result.markdown and result.warnings


def test_fallback():
    result = clean_html(b'<style>bad</style><script>bad</script><svg>bad</svg>'
                        b'<div class="cookie-banner">bad</div><h2>Eligibility</h2>'
                        b'<p>Degree</p><p>Interview</p>', URL)
    assert result.markdown == "## Eligibility\n\nDegree\n\nInterview"


@pytest.mark.parametrize("href", ["javascript:alert(1)", "data:text/plain,x", "file:///a",
                                  "mailto:a@example.org", "tel:123", "https://bad:8080"])
def test_unsupported(href):
    result = clean_html(f'<a href="{href}">Label</a>'.encode(), URL)
    assert result.links[0].href == href and result.links[0].absolute_url is None
    assert result.markdown == "Label"


def test_bad_base():
    result = clean_html(b'<base href="javascript:x"><h2>Documents</h2>'
                        b'<p>Upload <a href="#files" aria-label="Forms"></a></p>', URL)
    link = result.links[0]
    assert result.warnings and link.absolute_url == URL + "#files"
    assert link.heading == "Documents" and link.accessible_label == "Forms"
    assert link.source_url == URL and "Upload" in link.context


def test_absolute():
    target = "https://other.org/a?b=1&c=2#section"
    result = clean_html(f'<a href="{target}" download>Forms</a>'.encode(), URL)
    assert result.links[0].absolute_url == target and result.links[0].is_download


@pytest.mark.parametrize("body", [b"", b"   ", b"<script>load()</script>"])
def test_empty(body):
    assert not clean_html(body, URL).success


def test_malformed():
    result = clean_html(b'<h1>Course</h1><p>Deadline <b>June', URL)
    assert result.success and "Deadline **June**" in result.markdown


def test_dynamic():
    result = clean_html(b'<button onclick="evil()">Load more</button>'
                        b'<script type="application/ld+json">{bad}</script>', URL)
    assert not result.links and not result.json_ld and "evil" not in result.markdown
    assert any("JavaScript" in w for w in result.warnings)


def test_fetch():
    fetched = FetchResult(requested_url=URL, final_url=BASE, retrieved_at=datetime.now(timezone.utc),
                          category="html", content=b'<a href="a">A</a>')
    assert clean_html(fetched).links[0].absolute_url == BASE + "a"
    fetched.category = "pdf"
    assert not clean_html(fetched).success


def test_invalid_source():
    assert clean_html(b"<p>x", "file:///x").error == "invalid_source_url"


def test_sibling_headings():
    result = clean_html(b'<main><header><h2>Applying</h2></header><p><a href="/a">Steps</a></p>'
                        b'<div><span class="box__title">Forms</span></div>'
                        b'<p><a href="/b">Documents</a></p></main>', URL)
    assert [link.heading for link in result.links] == ["Applying", "Forms"]


def test_context_limit():
    result = clean_html(b'<p>' + b'x' * 10000 + b'<a href="/a">Note</a></p>', URL)
    assert len(result.links[0].context) <= 320
    assert 'x' * 10000 in result.markdown


def test_empty_card_overlay():
    result = clean_html(b'<main><div class="card"><a href="/bio"></a>'
                        b'<h2>Biology MSc</h2><p>Cell research</p></div></main>', URL)
    assert "[Biology MSc](https://example.org/bio)" in result.markdown
    assert result.links[0].heading == "Biology MSc"
    assert "Cell research" in result.links[0].context


def test_adjacent_values():
    result = clean_html(b'<span>IELTS</span><span>6.5 overall</span>', URL)
    assert result.markdown == "IELTS 6.5 overall"


def test_static_button_without_destination():
    result = clean_html(b'<main><button>View programs</button></main>', URL)
    assert result.warnings and not result.links
