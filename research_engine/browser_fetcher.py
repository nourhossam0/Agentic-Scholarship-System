"""Development-only rendering of explicitly approved public documents."""
import asyncio
import logging
import time
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from typing import Literal

import httpx
from playwright.async_api import Error, TimeoutError as BrowserTimeout, async_playwright
from pydantic import Field

from .config import FetchConfig
from .exceptions import FetchError
from .http_fetcher import HttpFetcher, REDIRECTS, remaining
from .models import FetchResult
from .robots import policy_interval
from .validation import parse_url

log = logging.getLogger(__name__)


class BrowserConfig(FetchConfig):
    navigation_timeout: float = Field(20, gt=0)
    max_rendered_bytes: int = Field(10_000_000, gt=0)
    max_resources: int = Field(32, ge=0, le=200)
    quiet_ms: int = Field(350, ge=50, le=3000)


class BrowserResult(FetchResult):
    method: Literal["playwright"] = "playwright"
    title: str | None = None
    stage: str = "document"
    requests: list[dict[str, str]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def same_origin(first, second):
    return first.scheme == second.scheme and first.netloc == second.netloc


class _RenderTransport(HttpFetcher):
    """Serve intercepted requests via the existing pinned, paced HTTP transport."""

    def _redirect(self, url, response):
        target = super()._redirect(url, response)
        if not same_origin(url, target):
            raise FetchError("not_approved")
        return target

    def document(self, url, result, deadline):
        self._deadline = deadline
        self.policy = self._read_policy(url, result)
        self.interval = self._check(url)
        self._defer(url, self.interval)
        response, body = self._request(url, result, False, self.interval)
        if response.status_code in REDIRECTS:
            result.warnings.append("Redirect stopped. Review and approve the destination separately.")
            raise FetchError("not_approved")
        if result.content_type not in ("text/html", "application/xhtml+xml") or not body.strip():
            raise FetchError("unsupported_content")
        return self._payload(response, body)

    def _check(self, url):
        try:
            delay, allowed = policy_interval(self.policy, self.config.user_agent, url.raw_path)
        except (ValueError, OverflowError, ZeroDivisionError) as exc:
            raise FetchError("robots_unavailable") from exc
        if not allowed:
            raise FetchError("robots_denied")
        return max(delay, self.config.min_interval)

    def resource(self, url):
        self._check(url)
        # Resource statuses must never overwrite the main document status.
        metrics = FetchResult(requested_url=str(url), retrieved_at=datetime.now(timezone.utc))
        response, body = self._request(url, metrics, False, self.interval)
        if response.status_code != 200:
            raise FetchError("http_error")
        return self._payload(response, body)

    @staticmethod
    def _payload(response, body):
        if "attachment" in response.headers.get("content-disposition", "").lower():
            raise FetchError("unsupported_content")
        headers = {key: value for key, value in response.headers.items()
                   if key in ("content-type", "content-security-policy", "x-content-type-options",
                              "referrer-policy", "permissions-policy")}
        return {"status": 200, "headers": headers, "body": body}


# Wait for a short DOM quiet period, capped even on continuously updating pages.
_STABLE = """quiet => new Promise(resolve => {
    let timer;
    const done = () => { observer.disconnect(); clearTimeout(timer); resolve(); };
    const reset = () => { clearTimeout(timer); timer = setTimeout(done, quiet); };
    const observer = new MutationObserver(reset);
    observer.observe(document, {subtree:true, childList:true, characterData:true});
    reset();
    setTimeout(done, quiet * 4);
})"""


class BrowserFetcher:
    """Sequential, synchronous facade. Approval is an exact URL allowlist."""

    def __init__(self, *, approved_urls: set[str], config: BrowserConfig | None = None):
        self.config = config or BrowserConfig()
        self.approved_urls = frozenset(approved_urls)
        self._transport = _RenderTransport(self.config)
        # HTTP preflight and rendering must honor the same origin cooldowns.
        self.http = HttpFetcher(self.config)
        self.http._next_request = self._transport._next_request

    def fetch(self, url: str, *, readiness_selector: str | None = None) -> BrowserResult:
        start = time.monotonic()
        deadline = min(self.http.session_deadline, start + self.config.total_timeout)
        result = BrowserResult(requested_url=url, retrieved_at=datetime.now(timezone.utc))
        try:
            target = parse_url(url)
            if url not in self.approved_urls:
                raise FetchError("not_approved")
            result.final_url = url
            document = self._transport.document(target, result, deadline)
            remaining(deadline)
            html = asyncio.run(self._render(target, document, result, deadline, readiness_selector))
            remaining(deadline)
            if len(html) > self.config.max_rendered_bytes:
                raise FetchError("too_large")
            result.content = html
            result.size_bytes = len(html)
            result.encoding = "utf-8"
            result.category = "html"
            result.stage = "complete"
        except FetchError as exc:
            result.error, result.cause = exc.code, exc.cause
        except (TimeoutError, BrowserTimeout):
            result.error = "timeout"
        except (Error, OSError):
            result.error = "browser_error"
        if result.error == "timeout":
            pending = [r["url"] for r in result.requests if r["state"] in ("queued", "loading")]
            message = f"Browser timeout during {result.stage} ({len(pending)} pending requests)."
            self._warn(result, message)
            log.warning("%s Pending examples %s", message, pending[:3])
        result.duration_seconds = time.monotonic() - start
        result.retrieved_at = datetime.now(timezone.utc)
        return result

    async def _render(self, target, document, result, deadline, selector):
        cfg = self.config
        result.stage = "launch"
        async with AsyncExitStack() as stack, asyncio.timeout(remaining(deadline)):
            try:
                pw = await stack.enter_async_context(async_playwright())
                browser = await pw.chromium.launch(headless=True, chromium_sandbox=True,
                                                   timeout=remaining(deadline) * 1000)
            except BrowserTimeout:
                raise
            except (Error, OSError) as exc:
                raise FetchError("browser_launch") from exc
            stack.push_async_callback(browser.close)
            context = await browser.new_context(
                offline=True, service_workers="block", accept_downloads=False,
                user_agent=cfg.user_agent, ignore_https_errors=False)
            stack.push_async_callback(context.close)
            page = await context.new_page()
            stack.push_async_callback(page.close)
            context.on("page", lambda popup: asyncio.create_task(popup.close()))
            page.on("download", lambda item: asyncio.create_task(item.cancel()))
            page.on("pageerror", lambda _: self._warn(result, "Page script error."))
            await context.route_web_socket("**/*", lambda socket: socket.close())
            idle = asyncio.Event()
            idle.set()
            await context.route("**/*", self._handler(page, target, document, result, idle))
            result.stage = "navigation (DOMContentLoaded)"
            try:
                response = await page.goto(result.requested_url, wait_until="domcontentloaded",
                                           timeout=1000 * min(cfg.navigation_timeout, remaining(deadline)))
            except BrowserTimeout:
                raise
            except Error as exc:
                raise FetchError("navigation_failed") from exc
            if not response:
                raise FetchError("navigation_failed")
            result.status_code = response.status
            if response.status in (401, 403, 407, 451):
                raise FetchError("access_denied")
            if response.status != 200:
                raise FetchError("http_error")
            if selector:
                result.stage = "readiness selector"
                await page.wait_for_selector(selector, state="attached", timeout=remaining(deadline) * 1000)
            else:
                result.stage = "page load"
                await page.wait_for_load_state("load", timeout=remaining(deadline) * 1000)
                result.stage = "DOM stabilization"
                await page.evaluate(_STABLE, cfg.quiet_ms)
                # Serialized, paced imports can queue well beyond one quiet window.
                # Recheck after each batch because scripts can start another import.
                settle_until = deadline - max(2, 4 * cfg.quiet_ms / 1000 + 1)
                while not idle.is_set():
                    result.stage = "pending resources"
                    grace = settle_until - time.monotonic()
                    # A lone long-poll should not consume the entire budget.
                    if not any(r["state"] == "queued" for r in result.requests):
                        grace = min(grace, 5)
                    try:
                        await asyncio.wait_for(idle.wait(), grace)
                    except TimeoutError:
                        self._warn(result, "Pending resources may leave the DOM incomplete.")
                        break
                    result.stage = "DOM stabilization"
                    await page.evaluate(_STABLE, cfg.quiet_ms)
            result.stage = "snapshot"
            result.title = await page.title()
            result.final_url = page.url
            if not same_origin(target, parse_url(page.url)):
                raise FetchError("not_approved")
            if await page.locator('input[type=password], #challenge-form, [data-sitekey]').count():
                raise FetchError("access_denied")
            return (await page.content()).encode("utf-8")

    @staticmethod
    def _warn(result, message):
        if message not in result.warnings:
            result.warnings.append(message)

    def _handler(self, page, target, document, result, idle):
        served = False
        count = pending = 0
        lock = asyncio.Lock()

        async def handle(route):
            nonlocal served, count, pending
            tracked = False
            request = route.request
            entry = {"method": request.method, "type": request.resource_type,
                     "url": "<invalid>", "state": "queued"}
            if len(result.requests) < 128:
                result.requests.append(entry)
            reason = "validation"
            try:
                url = parse_url(request.url)
                entry["url"] = str(url.copy_with(query=None))[:240]
                if url.query:
                    entry["query_keys"] = ",".join(url.params.keys())[:120]
                if request.method != "GET":
                    reason = "method"
                elif not same_origin(target, url):
                    reason = "cross-origin"
                elif request.resource_type == "document":
                    reason = "additional navigation" if (
                        served or url != target or request.frame != page.main_frame) else ""
                elif not served:
                    reason = "before document"
                elif request.resource_type not in ("script", "stylesheet", "xhr", "fetch"):
                    reason = "resource type"
                elif count >= self.config.max_resources:
                    reason = "resource limit"
                else:
                    reason = ""
                if reason:
                    raise FetchError("not_approved")
                if request.resource_type == "document":
                    served = True
                    payload = document
                else:
                    count += 1
                    tracked = True
                    pending += 1
                    idle.clear()
                    async with lock:
                        if page.is_closed():
                            return
                        entry["state"] = "loading"
                        payload = await asyncio.to_thread(self._transport.resource, url)
                await route.fulfill(**payload)
                entry["state"] = "fulfilled"
            except FetchError as exc:
                reason = reason or exc.code
                entry.update(state="blocked", reason=reason, error=exc.code)
                self._warn(result, f"Request blocked or unavailable ({reason}).")
                log.info("Blocked %s %s %s (%s)", request.method, request.resource_type,
                         entry["url"], reason)
                await route.abort()
            finally:
                if tracked:
                    pending -= 1
                    if not pending:
                        idle.set()
        return handle
