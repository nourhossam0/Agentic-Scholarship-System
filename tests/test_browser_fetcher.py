"""No live DNS or HTTP. Only the last tests launch a real headless browser."""
import asyncio
import socket
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock

import httpx
import pytest
from playwright.async_api import Error, TimeoutError as BrowserTimeout

from research_engine import clean_html
from research_engine import browser_fetcher as engine
from research_engine.browser_fetcher import BrowserConfig, BrowserFetcher

URL = "https://example.org/catalog"
HTML = (Path(__file__).parent / "fixtures" / "dynamic.html").read_bytes()


@pytest.fixture
def site(monkeypatch):
    """Stub DNS and transport below the actual Phase 1 policy and request logic."""
    routes = {
        "/robots.txt": (200, b"User-agent: *\nDisallow: /private", "text/plain"),
        "/catalog": (200, HTML, "text/html; charset=utf-8"),
        "/detail.json": (200, b'{"description":"Quantum optics."}', "application/json"),
    }
    seen = []
    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=[
        (0, 0, 0, "", ("93.184.216.34", 443))]))

    def handle(self, request):
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "example.org"
        seen.append(request.url.path)
        status, body, mime = routes[request.url.path]
        return httpx.Response(status, content=body, headers={"content-type": mime})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    return routes, seen


def fetch(url=URL, selector=None, min_interval=0, **kwargs):
    config = BrowserConfig(min_interval=min_interval, max_retries=0, **kwargs)
    return BrowserFetcher(approved_urls={URL}, config=config).fetch(url, readiness_selector=selector)


@pytest.fixture
def browser(monkeypatch):
    manager = MagicMock()
    monkeypatch.setattr(engine, "async_playwright", lambda: manager)
    launch = manager.__aenter__.return_value.chromium.launch
    instance = launch.return_value
    context = instance.new_context.return_value
    context.on = Mock()
    page = context.new_page.return_value
    page.on = Mock()
    page.is_closed = Mock(return_value=False)
    page.url = URL
    page.goto.return_value.status = 200
    page.title.return_value = "Synthetic"
    page.content.return_value = "<html><h1>Résumé</h1></html>"
    page.locator = Mock(return_value=AsyncMock())
    page.locator.return_value.count.return_value = 0
    return launch, instance, context, page


def test_metadata_and_cleanup(site, browser):
    launch, instance, context, page = browser
    result = fetch(selector=".card")
    assert result.success and result.method == "playwright"
    assert result.title == "Synthetic" and result.status_code == 200
    assert result.requested_url == result.final_url == URL
    assert result.duration_seconds > 0 and result.size_bytes == len(result.content)
    assert result.encoding == "utf-8" and result.category == "html"
    assert page.wait_for_selector.await_args.args == (".card",)
    assert launch.await_args.kwargs["headless"]
    assert instance.new_context.await_args.kwargs["offline"]
    assert site[1] == ["/robots.txt", "/catalog"]
    for item in (page, context, instance):
        item.close.assert_awaited_once()


@pytest.mark.parametrize("exception,code", [
    (BrowserTimeout("slow"), "timeout"), (Error("disconnected"), "navigation_failed")])
def test_navigation_failure(site, browser, exception, code):
    _, instance, context, page = browser
    page.goto.side_effect = exception
    result = fetch(navigation_timeout=2)
    assert result.error == code and not result.content
    assert page.goto.await_args.kwargs["timeout"] == 2000
    if code == "timeout":
        assert result.stage == "navigation (DOMContentLoaded)"
        assert any("DOMContentLoaded" in w for w in result.warnings)
    for item in (page, context, instance):
        item.close.assert_awaited_once()


def test_operation_budget(browser, monkeypatch):
    # Keep HTTP/TLS setup out of the selector's short real asyncio deadline.
    monkeypatch.setattr(engine._RenderTransport, "document", Mock(return_value={"body": HTML}))

    async def stalled(*args, **kwargs):
        await asyncio.sleep(5)
    browser[-1].wait_for_selector.side_effect = stalled
    result = fetch(selector="#missing", total_timeout=.5)
    assert result.error == "timeout" and result.stage == "readiness selector"
    browser[-1].wait_for_selector.assert_awaited_once()
    browser[-1].close.assert_awaited_once()


def test_launch_failure(site, browser):
    browser[0].side_effect = Error("missing binary")
    assert fetch().error == "browser_launch"


@pytest.mark.parametrize("url,code", [
    ("file:///a", "invalid_url"), ("https://localhost/", "unsafe_destination"),
    ("https://example.org/other", "not_approved"), ("https://other.org/catalog", "not_approved")])
def test_validation(site, browser, url, code):
    assert fetch(url).error == code
    assert not site[1]
    browser[0].assert_not_awaited()


@pytest.mark.parametrize("status,code", [
    (403, "access_denied"), (401, "access_denied"), (302, "not_approved"), (429, "rate_limited")])
def test_denied_before_launch(site, browser, status, code):
    site[0]["/catalog"] = status, b"Denied", "text/html"
    result = fetch()
    assert result.error == code and result.status_code == status
    browser[0].assert_not_awaited()


def test_robots(site, browser):
    site[0]["/robots.txt"] = 200, b"User-agent: *\nDisallow: /catalog", "text/plain"
    assert fetch().error == "robots_denied"
    assert site[1] == ["/robots.txt"]
    browser[0].assert_not_awaited()


def test_size(site, browser):
    result = fetch(max_rendered_bytes=10)
    assert result.error == "too_large" and not result.content


def test_challenge(site, browser):
    browser[-1].locator.return_value.count.return_value = 1
    assert fetch().error == "access_denied"


def test_restricted_routes(site, browser):
    async def simulate(*args, **kwargs):
        handler = browser[2].route.await_args.args[1]
        for path, kind, method in [
            (URL, "document", "GET"), ("https://third.example/ad?token=secret", "script", "GET"),
            ("https://example.org/private", "fetch", "GET"),
            (URL, "document", "GET"), (URL, "xhr", "POST"), (URL, "image", "GET")
        ]:
            route = AsyncMock()
            route.request = Mock(url=path, method=method, resource_type=kind,
                                 frame=browser[-1].main_frame)
            await handler(route)
            if route.fulfill.await_count:
                assert path == URL and kind == "document" and not seen
                seen.append(path)
            else:
                route.abort.assert_awaited_once()
        return Mock(status=200)

    seen = []
    browser[-1].goto.side_effect = simulate
    result = fetch()
    assert seen == [URL] and result.success and result.warnings
    assert [item["reason"] for item in result.requests[1:]] == [
        "cross-origin", "robots_denied", "additional navigation", "method", "resource type"]
    assert result.requests[1]["url"] == "https://third.example/ad"
    assert "secret" not in result.model_dump_json()
    assert site[1] == ["/robots.txt", "/catalog"]


@pytest.mark.parametrize("selector", [None, "main article p"])
def test_real_chromium_offline(site, selector):
    result = fetch(selector=selector, quiet_ms=350, min_interval=1, total_timeout=20)
    assert result.success, result
    assert result.title == "Rendered catalog"
    assert site[1] == ["/robots.txt", "/catalog", "/detail.json"]
    page = clean_html(result)
    assert page.success and page.source_url == URL
    assert "## Physics MSc" in page.markdown and "Quantum optics." in page.markdown
    link, = page.links
    assert link.heading == "Physics MSc" and "Quantum optics." in link.context
    assert link.absolute_url == "https://example.org/programs/physics?level=msc#fees"
    assert link.absolute_url in page.markdown


def test_unified_real_chromium(site):
    from research_engine import retrieve_content

    browser = BrowserFetcher(approved_urls={URL}, config=BrowserConfig(min_interval=0))
    result = retrieve_content(URL, mode="browser", browser=browser,
                              readiness_selector="main article p")
    assert result.success and result.method == "playwright"
    assert result.title == "Rendered catalog"
    assert "Quantum optics." in result.content
    assert result.links[0].heading == "Physics MSc"
    assert result.links[0].absolute_url.endswith("/programs/physics?level=msc#fees")
    assert site[1] == ["/robots.txt", "/catalog", "/robots.txt", "/catalog", "/detail.json"]


def test_real_fragment_navigation(site):
    from research_engine import retrieve_content

    url = URL + "#graduation=2"
    routes, seen = site
    routes["/catalog"] = (200, b'<main></main><script src="/catalog.js?v=3"></script>', "text/html")
    routes["/catalog.js"] = (200, b'document.querySelector("main").textContent = location.hash;',
                              "application/javascript")
    browser = BrowserFetcher(approved_urls={url}, config=BrowserConfig(min_interval=0))
    result = retrieve_content(url, mode="browser", browser=browser)
    assert result.success and result.final_url == url
    assert "#graduation=2" in result.content
    assert seen[-1] == "/catalog.js"
    assert result.metadata["browser_requests"][-1]["state"] == "fulfilled"


def test_wrong_fragment_not_approved(site, browser):
    from research_engine import retrieve_content

    client = BrowserFetcher(approved_urls={URL}, config=BrowserConfig(min_interval=0))
    result = retrieve_content(URL + "#graduation=2", mode="browser", browser=client)
    assert result.error == "not_approved"
    browser[0].assert_not_awaited()


def test_queue_has_time_for_paced_imports(site, browser, monkeypatch):
    # Simulate a burst of queued imports without sleeping through the cooldown.
    client = BrowserFetcher(approved_urls={URL}, config=BrowserConfig(min_interval=0))
    original = client._handler
    waits = []

    def handler(page, target, document, result, idle):
        result.requests.append({"state": "queued", "url": "/module.js"})
        idle.clear()

        async def finish(awaitable, timeout):
            waits.append(timeout)
            idle.set()
            await awaitable

        monkeypatch.setattr(asyncio, "wait_for", finish)
        return original(page, target, document, result, idle)

    monkeypatch.setattr(client, "_handler", handler)
    assert client.fetch(URL).success
    assert 5 < waits[0] < 60
    assert browser[-1].evaluate.await_count == 2
