"""Offline tests exercising the real URL and streaming paths."""
import socket
from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest

from research_engine import FetchConfig, HttpFetcher

URL = "https://example.org/course.pdf"
HTML = b"<html>Course</html>"
IP = "93.184.216.34"


def reply(status=200, body=HTML, mime="Text/HTML; charset=utf-8", **headers):
    return httpx.Response(status, content=body, headers={"Content-Type": mime, **headers})


@pytest.fixture
def network(monkeypatch):
    def dns(host, port, **kwargs):
        return [(0, 0, 0, "", (host if host not in ("example.org", "other.org") else IP, port))]

    monkeypatch.setattr(socket, "getaddrinfo", dns)
    requests = []
    queue = []
    closed = []
    sleep = Mock()
    monkeypatch.setattr("research_engine.http_fetcher.time.sleep", sleep)

    class Transport:
        def __init__(self, trust_env):
            assert trust_env is False

        def __enter__(self):
            return self

        def __exit__(self, *args):
            closed.append(True)

        def handle_request(self, request):
            requests.append(request)
            assert request.url.host in (IP, "1.1.1.1")
            assert request.headers["host"] in ("example.org", "other.org")
            assert request.extensions["sni_hostname"] == request.headers["host"]
            if request.url.path == "/robots.txt" and not getattr(run, "policy", None):
                return reply(404)
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    monkeypatch.setattr(httpx, "HTTPTransport", Transport)

    def run(*items, url=URL, retries=0, **options):
        queue.extend(items)
        result = HttpFetcher(FetchConfig(min_interval=options.pop("min_interval", 0), max_retries=retries,
                                         **options)).fetch(url)
        assert len(closed) == len(requests)
        assert not queue
        return result

    run.requests = requests
    run.sleep = sleep
    return run


def test_metadata(network):
    result = network(reply())
    assert result.success and result.category == "html"
    assert result.content == HTML and result.size_bytes == len(HTML)
    assert result.encoding == "utf-8" and result.content_type == "text/html"
    assert result.status_code == 200 and result.retry_count == 0
    assert result.requested_url == result.final_url == URL
    assert result.retrieved_at.utcoffset() == timedelta(0)
    assert result.duration_seconds >= 0 and result.method == "http"


@pytest.mark.parametrize("mime", ["application/pdf", "application/octet-stream"])
def test_pdf(network, mime):
    result = network(reply(body=b"%PDF-1.7", mime=mime), url="http://example.org/")
    assert result.success and result.category == "pdf" and result.content == b"%PDF-1.7"


def test_redirect(network):
    result = network(reply(302, location="/next"), reply())
    assert result.success and result.redirects == ["https://example.org/next"]
    assert result.final_url == result.redirects[0]
    assert len(network.requests) == 4


def test_redirect_limit(network):
    assert network(reply(301, location="/"), max_redirects=0).error == "too_many_redirects"


@pytest.mark.parametrize("item,code", [
    (httpx.ReadTimeout("timeout"), "timeout"),
    (httpx.ConnectError("failed"), "connection_failure"),
    (reply(429), "rate_limited"),
    (reply(mime="image/png"), "unsupported_content"),
    (reply(mime="application/pdf"), "unsupported_content"),
])
def test_errors(network, item, code):
    result = network(item)
    assert not result.success and result.error == code and not result.content


@pytest.mark.parametrize("status,code", [(403, "access_denied"), (404, "http_error")])
def test_permanent(network, status, code):
    assert network(reply(status), retries=2).error == code


def test_retry(network):
    result = network(reply(429, **{"Retry-After": "4"}), httpx.ConnectError("x"),
                     reply(), retries=2)
    assert result.success and result.retry_count == 2
    assert network.sleep.call_args_list[0].args[0] == pytest.approx(4, abs=.1)


def test_exhausted(network):
    result = network(reply(503), reply(503), retries=1)
    assert result.error == "retry_limit" and result.cause == "http_error"


def test_declared_size(network):
    assert network(reply(), max_bytes=3).error == "too_large"


@pytest.mark.parametrize("headers", [{}, {"Content-Length": "1"}])
def test_stream_limit_and_close(network, headers):
    class Stream(httpx.SyncByteStream):
        closed = False

        def __iter__(self):
            yield b"abc"
            yield b"de"
            pytest.fail("read past limit")

        def close(self):
            self.closed = True

    stream = Stream()
    response = httpx.Response(200, stream=stream, headers=headers)
    assert network(response, max_bytes=4).error == "too_large"
    assert stream.closed


@pytest.mark.parametrize("url", ["bad", "https://", "ftp://example.org",
                                 "http://user:password@example.org", "http://example.org:99999"])
def test_invalid(network, url):
    assert network(url=url).error == "invalid_url"


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "10.0.0.1", "169.254.169.254",
                                  "[::1]", "[fc00::1]", "[::ffff:127.0.0.1]", "224.0.0.1"])
def test_unsafe(network, host):
    assert network(url=f"http://{host}/").error == "unsafe_destination"
    assert not network.requests


def test_unsafe_redirect(network):
    assert network(reply(302, location="http://192.168.0.1")).error == "unsafe_destination"
    assert len(network.requests) == 2


def test_dns(network, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", Mock(side_effect=socket.gaierror()))
    assert network().error == "dns_failure"


def test_mixed_answers(network, monkeypatch):
    answers = [(0, 0, 0, "", (ip, 443)) for ip in [IP, "127.0.0.1"]]
    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=answers))
    assert network().error == "unsafe_destination"


@pytest.mark.parametrize("policy,code", [
    (reply(body=b"User-agent: *\nDisallow: /course"), "robots_denied"),
    (reply(503), "robots_unavailable"), (reply(302), "robots_unavailable"),
])
def test_policy(network, policy, code):
    network.policy = True
    assert network(policy).error == code
    assert len(network.requests) == 1


def test_changed_dns(network, monkeypatch):
    answers = [[(0, 0, 0, "", (ip, 443))] for ip in (IP, "10.0.0.1")]
    monkeypatch.setattr(socket, "getaddrinfo", Mock(side_effect=answers))
    assert network().error == "unsafe_destination"
    assert len(network.requests) == 1


def test_invalid_redirect(network):
    assert network(reply(302, location="https://[")).error == "invalid_url"


def test_long_wait(network):
    result = network(reply(429, **{"Retry-After": "600"}), retries=2)
    assert result.error == "rate_limited" and result.retry_count == 0


def test_policy_delay(network):
    network.policy = True
    policy = reply(body=b"User-agent: *\nCrawl-delay: 3")
    assert network(policy, reply()).success
    assert network.sleep.call_args.args[0] == pytest.approx(3, abs=.1)


@pytest.fixture
def multiple_ips(network, monkeypatch):
    answers = [(0, 0, 0, "", (ip, 443)) for ip in (IP, IP, "1.1.1.1", "8.8.8.8")]
    monkeypatch.setattr(socket, "getaddrinfo", Mock(return_value=answers))
    return network


def test_failover(multiple_ips):
    multiple_ips.policy = True
    result = multiple_ips(httpx.ConnectTimeout("slow"), reply(404),
                          httpx.ConnectError("failed"), reply(), retries=1)
    assert result.success and result.retry_count == 2
    assert [r.url.host for r in multiple_ips.requests] == [IP, "1.1.1.1"] * 2


def test_failover_limit(multiple_ips):
    result = multiple_ips(httpx.ConnectTimeout("slow"), httpx.ConnectTimeout("slow"), retries=1)
    assert result.error == "retry_limit" and result.retry_count == 1


def test_no_failover_on_denial(multiple_ips):
    assert multiple_ips(reply(403), retries=2).error == "access_denied"


@pytest.mark.parametrize("deny", [False, True])
def test_cross_origin(network, deny):
    network.policy = True
    destination = "https://other.org/course"
    policy = reply(body=b"User-agent: *\nDisallow: /course") if deny else reply(404)
    result = network(reply(404), reply(302, location=destination), policy,
                     *([] if deny else [reply()]), min_interval=2)
    assert result.final_url == destination
    assert network.requests[2].headers["host"] == "other.org"
    assert network.sleep.call_count == (1 if deny else 2)
    assert result.error == ("robots_denied" if deny else None)


@pytest.mark.parametrize("path,allowed", [
    ("/core/a.css", True), ("/core/a.css?q", False), ("/en/media/oembed", False),
    ("/tie", True), ("/free", True), ("/second", False), ("/%73econd", False)
])
def test_rules(network, path, allowed):
    network.policy = True
    policy = reply(body=b"""User-agent: *
Disallow: /
User-agent: ScholarResearchBot
Disallow: /core/
Allow: /core/*.css$
Disallow: /*/media/oembed
Disallow: /tie
Allow: /tie
User-agent: scholarresearchbot
Disallow: /second""")
    result = network(policy, *([reply()] if allowed else []), url="https://example.org" + path)
    assert result.error == (None if allowed else "robots_denied")


def test_redirected_policy(network):
    network.policy = True
    result = network(reply(302, location="https://other.org/rules"),
                     reply(body=b"User-agent: *\nDisallow: /course"))
    assert result.error == "robots_denied"


def test_policy_redirect_limit(network):
    network.policy = True
    result = network(reply(302, location="/rules"), max_redirects=0)
    assert result.cause == "too_many_redirects"


def test_policy_redirect_private(network):
    network.policy = True
    assert network(reply(302, location="http://10.0.0.1")).error == "unsafe_destination"


@pytest.mark.parametrize("url", ["https://example.org:80", "http://example.org:8080"])
def test_port(network, url):
    assert network(url=url).error == "invalid_url"
    assert not network.requests


def test_empty(network):
    assert network(reply(body=b"")).error == "unsupported_content"


def test_budget_wait(network):
    result = network(reply(503), retries=2, total_timeout=.5)
    assert result.error == "timeout"
    network.sleep.assert_not_called()


def test_budget_stream(network, monkeypatch):
    now = [0]
    monkeypatch.setattr("research_engine.http_fetcher.time.monotonic", lambda: now[0])

    class Slow(httpx.SyncByteStream):
        def __iter__(self):
            now[0] += 3
            yield HTML

    result = network(httpx.Response(200, stream=Slow()), total_timeout=2)
    assert result.error == "timeout"
    assert network.requests[-1].extensions["timeout"]["read"] == 2


def test_redirect_retry_after(network):
    result = network(reply(302, location="https://other.org/", **{"Retry-After": "7"}),
                     total_timeout=3)
    assert result.cause == "timeout"
    network.sleep.assert_not_called()


def test_request_rate(network):
    network.policy = True
    assert network(reply(body=b"User-agent: *\nRequest-rate: 2/10"), reply()).success
    assert network.sleep.call_args.args[0] == pytest.approx(5, abs=.1)


@pytest.mark.parametrize("location,fragment", [
    ("/next", "#graduation=2"), ("/next#other", "#other"), ("/next#", ""),
])
def test_http_fragment_redirect(network, location, fragment):
    result = network(reply(302, location=location), reply(), url=URL + "#graduation=2")
    assert result.final_url == "https://example.org/next"
    assert result.navigation_url == result.final_url + fragment
    assert all(not request.url.fragment for request in network.requests)


def test_robots_delay_above_the_groups_and_full_address_rules():
    from research_engine.robots import policy_interval
    body = b"Crawl-delay: 10\nUser-agent: *\nDisallow: http://old.example.org/stats\nDisallow: /private\n"
    assert policy_interval(body, "bot", b"/course") == (10.0, True)
    assert policy_interval(body, "bot", b"/private/x") == (10.0, False)
    with pytest.raises(Exception):
        policy_interval(b"Disallow: /course\nUser-agent: *\n", "bot", b"/course")
