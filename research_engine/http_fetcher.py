"""Synchronous, bounded retrieval of public HTML and PDF resources."""
import logging
import ssl
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit


import httpx

from .config import FetchConfig
from .exceptions import FetchError
from .models import ErrorCode, FetchResult
from .robots import policy_interval
from .validation import parse_url, resolve

log = logging.getLogger(__name__)
TEMPORARY = {408, 429, 500, 502, 503, 504}
REDIRECTS = {301, 302, 303, 307, 308}


def retry_delay(header: str | None, default: float) -> float:
    """Honor both HTTP dates and delay seconds."""
    if header:
        try:
            delay = (float(header) if header.isdecimal() else
                     parsedate_to_datetime(header).timestamp() - time.time())
            return max(default, delay)
        except (ValueError, OverflowError, OSError, TypeError):
            log.warning("Invalid Retry-After")
    return default


def redirect_target(target: httpx.URL, response: httpx.Response) -> httpx.URL:
    location = response.headers.get("location")
    if not location:
        raise FetchError("http_error")
    try:
        if "@" in urlsplit(location).netloc or "\\" in location:
            raise FetchError("invalid_url")
        return parse_url(str(target.join(location)))
    except (ValueError, httpx.InvalidURL) as exc:
        raise FetchError("invalid_url") from exc


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise FetchError("timeout")
    return seconds


def read_body(response: httpx.Response, limit: int, deadline: float) -> bytes:
    """Bound actual bytes independently of the declared length."""
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise FetchError("unsupported_content")
    length = response.headers.get("content-length")
    if length and length.isdecimal() and float(length) > limit:
        raise FetchError("too_large")
    data = bytearray()
    for block in response.iter_bytes():
        remaining(deadline)
        if len(data) + len(block) > limit:
            raise FetchError("too_large")
        data.extend(block)
    remaining(deadline)
    return bytes(data)


def classify(result: FetchResult, body: bytes, response: httpx.Response) -> None:
    """Check signatures for PDFs and ambiguous MIME types."""
    mime = result.content_type
    generic = mime in (None, "application/octet-stream")
    if body.startswith(b"%PDF-") and (generic or mime == "application/pdf"):
        result.category = "pdf"
    elif body.strip() and not body.startswith(b"%PDF-") and (
        mime in ("text/html", "application/xhtml+xml")
        or (generic and body[:512].lstrip().lower().startswith((b"<!doctype html", b"<html")))
    ):
        result.category = "html"
        result.encoding = response.charset_encoding
    else:
        result.category = "unsupported"
        raise FetchError("unsupported_content")
    result.content = body
    result.size_bytes = len(body)


class HttpFetcher:
    """Reuse sequentially to retain pacing across fetches."""

    def __init__(self, config: FetchConfig | None = None) -> None:
        self.config = config or FetchConfig()
        self._next_request: dict[bytes, float] = {}
        self.session_deadline = float("inf")
        self.allowed_origin: tuple[str, bytes] | None = None

    def fetch(self, url: str) -> FetchResult:
        """Fetch a static resource and report expected failures as data."""
        start = time.monotonic()
        self._deadline = min(self.session_deadline, start + self.config.total_timeout)
        result = FetchResult(requested_url=url, retrieved_at=datetime.now(timezone.utc))
        try:
            target = parse_url(url)
            # Fragments are browser state, never part of the HTTP request.
            fragment = url.partition("#")[2]
            result.navigation_url = url
            while True:
                result.final_url = str(target)
                result.status_code = result.content_type = None
                delay = self._robots(target, result)
                response, body = self._request(target, result, False, delay)
                if response.status_code not in REDIRECTS:
                    classify(result, body, response)
                    break
                if len(result.redirects) >= self.config.max_redirects:
                    raise FetchError("too_many_redirects")
                target = self._redirect(target, response)
                location = response.headers["location"]
                if "#" in location:
                    fragment = location.partition("#")[2]
                result.navigation_url = str(target) + ("#" + fragment if fragment else "")
                result.redirects.append(str(target))
                log.info("Redirect hop %d", len(result.redirects))
        except FetchError as exc:
            result.error, result.cause = exc.code, exc.cause
        result.retrieved_at = datetime.now(timezone.utc)
        result.duration_seconds = time.monotonic() - start
        log.log(logging.INFO if result.success else logging.WARNING,
                "Fetch %s status=%s category=%s duration=%.3fs",
                result.error or "success", result.status_code, result.category,
                result.duration_seconds)
        return result

    def _robots(self, url: httpx.URL, result: FetchResult) -> float:
        """Allow absent policies and fail closed on uncertain retrieval."""
        body = self._read_policy(url, result)
        minimum = self.config.min_interval
        if not body:
            return minimum
        try:
            interval, allowed = policy_interval(body, self.config.user_agent, url.raw_path)
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            raise FetchError("robots_unavailable") from exc
        interval = max(minimum, interval)
        self._defer(url, interval)
        if not allowed:
            raise FetchError("robots_denied")
        return interval

    def _read_policy(self, url: httpx.URL, result: FetchResult) -> bytes:
        """Retrieve the bounded policy separately so a render can reuse it."""
        target = url.copy_with(raw_path=b"/robots.txt")
        minimum = self.config.min_interval
        try:
            for hop in range(self.config.max_redirects + 1):
                response, body = self._request(target, result, True, minimum)
                if response.status_code not in REDIRECTS:
                    break
                if hop == self.config.max_redirects:
                    raise FetchError("too_many_redirects")
                target = self._redirect(target, response)
        except FetchError as exc:
            if exc.code in ("unsafe_destination", "dns_failure", "invalid_url"):
                raise
            raise FetchError("robots_unavailable", exc.cause or exc.code) from exc
        if response.status_code in (404, 410):
            return b""
        return body

    def _redirect(self, url: httpx.URL, response: httpx.Response) -> httpx.URL:
        target = redirect_target(url, response)
        delay = retry_delay(response.headers.get("retry-after"), 0)
        if delay:
            self._defer(url, delay)
            self._defer(target, delay)
        return target

    def _defer(self, url: httpx.URL, delay: float) -> None:
        origin = url.raw_scheme + b"://" + url.netloc
        self._next_request[origin] = max(self._next_request.get(origin, 0),
                                         time.monotonic() + delay)

    def _request(self, url: httpx.URL, result: FetchResult, robots: bool,
                 interval: float) -> tuple[httpx.Response, bytes]:
        """Use a fresh transport per attempt to isolate TLS origins and cookies."""
        cfg = self.config
        origin = url.raw_scheme + b"://" + url.netloc
        remaining(self._deadline)
        if self.allowed_origin and (url.scheme, url.netloc) != self.allowed_origin:
            raise FetchError("not_approved")
        addresses = resolve(url)
        index = 0
        for attempt in range(cfg.max_retries + 1):
            budget = remaining(self._deadline)
            wait = self._next_request.get(origin, 0) - time.monotonic()
            if wait > cfg.max_wait:
                raise FetchError("rate_limited")
            if wait >= budget:
                raise FetchError("timeout")
            if wait > 0:
                time.sleep(wait)
            budget = remaining(self._deadline)
            timeout = httpx.Timeout(min(cfg.read_timeout, budget),
                                    connect=min(cfg.connect_timeout, budget))
            address = addresses[index]
            if attempt:
                result.retry_count += 1
            if not robots:
                result.status_code = result.content_type = None
            log.info("GET attempt %d robots=%s", attempt + 1, robots)
            request = httpx.Request("GET", address, headers={
                "Host": url.netloc.decode(), "User-Agent": cfg.user_agent,
                "Accept-Encoding": "identity",
            }, extensions={"timeout": timeout.as_dict(), "sni_hostname": url.raw_host.decode()})
            delay = cfg.backoff * 2**attempt
            failure: ErrorCode
            self._defer(url, interval)
            try:
                with httpx.HTTPTransport(trust_env=False) as transport:
                    remaining(self._deadline)
                    response = transport.handle_request(request)
                    try:
                        remaining(self._deadline)
                        status = response.status_code
                        if not robots:
                            result.status_code = status
                            mime = response.headers.get("content-type", "")
                            result.content_type = mime.partition(";")[0].strip().lower() or None
                        log.info("Response status=%d", status)
                        if status == 200:
                            return response, read_body(
                                response, cfg.robots_bytes if robots else cfg.max_bytes, self._deadline)
                        if status in REDIRECTS or (robots and status in (404, 410)):
                            return response, b""
                        if status in (401, 403, 407, 451):
                            raise FetchError("access_denied")
                        if status not in TEMPORARY:
                            raise FetchError("http_error")
                        failure = "rate_limited" if status == 429 else "http_error"
                        delay = retry_delay(response.headers.get("retry-after"), delay)
                    finally:
                        response.close()
            except httpx.TimeoutException as exc:
                if isinstance(exc, httpx.ConnectTimeout):
                    index = (index + 1) % len(addresses)
                failure = "timeout"
            except (httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                cause = exc
                while cause is not None:
                    if isinstance(cause, ssl.SSLCertVerificationError):
                        raise FetchError("connection_failure") from exc
                    cause = cause.__cause__
                if isinstance(exc, httpx.ConnectError):
                    index = (index + 1) % len(addresses)
                failure = "connection_failure"
            except httpx.HTTPError as exc:
                raise FetchError("http_error") from exc
            self._defer(url, delay)
            remaining(self._deadline)
            if attempt == cfg.max_retries or delay > cfg.max_wait:
                if attempt and attempt == cfg.max_retries:
                    raise FetchError("retry_limit", failure)
                raise FetchError(failure)
            log.info("Retry after %.2fs due to %s", delay, failure)
        raise AssertionError("Unreachable retry state")
