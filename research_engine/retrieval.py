"""One synchronous entry point for a single known source."""
from datetime import datetime
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, Field, JsonValue, computed_field

from .browser_fetcher import BrowserFetcher
from .content_models import ExtractedLink
from .html_cleaner import clean_html
from .http_fetcher import HttpFetcher
from .pdf_extractor import PDFConfig, PDFPage, extract_pdf

Mode = Literal["http", "auto", "browser"]


class ContentResult(BaseModel):
    requested_url: str
    final_url: str | None
    title: str | None = None
    status_code: int | None
    content_type: str | None
    category: str | None
    method: Literal["http", "playwright"]
    retrieved_at: datetime
    duration_seconds: float = 0
    retrieval_success: bool
    completeness: Literal["unknown", "missing", "partial", "complete"] = "unknown"
    content: str = ""
    links: list[ExtractedLink] = Field(default_factory=list)
    pages: list[PDFPage] = Field(default_factory=list)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    cause: str | None = None

    @computed_field
    @property
    def success(self) -> bool:
        return self.retrieval_success and not self.error and bool(self.content.strip())

    @computed_field
    @property
    def link_count(self) -> int:
        return len(self.links)


def retrieve_content(url: str, *, mode: Mode = "http",
                     browser: BrowserFetcher | None = None,
                     http: HttpFetcher | None = None,
                     pdf_config: PDFConfig | None = None,
                     readiness_selector: str | None = None) -> ContentResult:
    """Supply a reusable browser with a trusted allowlist for either rendering mode."""
    start = perf_counter()
    if mode not in ("http", "auto", "browser"):
        raise ValueError("Unknown retrieval mode")
    if browser and http and http is not browser.http:
        raise ValueError("Use browser.http for shared request pacing")
    client = browser.http if browser else http or HttpFetcher()
    raw = client.fetch(url)
    result = ContentResult(
        requested_url=url, final_url=raw.final_url, status_code=raw.status_code,
        method=raw.method, content_type=raw.content_type, category=raw.category,
        retrieved_at=raw.retrieved_at, retrieval_success=raw.success,
        error=raw.error, cause=raw.cause,
        metadata={"redirects": raw.redirects, "retry_count": raw.retry_count,
                  "http_bytes": raw.size_bytes})
    try:
        if not raw.success:
            return result
        if raw.category == "pdf":
            pdf = extract_pdf(raw, config=pdf_config)
            result.title = pdf.metadata.get("title")
            result.content, result.pages, result.links = pdf.text, pdf.pages, pdf.links
            result.warnings, result.error = pdf.warnings, pdf.error
            result.metadata.update(document=pdf.metadata, page_count=pdf.page_count,
                                   may_need_ocr=pdf.may_need_ocr, truncated=pdf.truncated,
                                   extractor="pymupdf")
            result.completeness = ("missing" if not pdf.text else
                                   "partial" if pdf.warnings or pdf.error else "complete")
            return result

        page = clean_html(raw)
        if page.access_restricted:
            result.title = page.title
            result.error = "access_denied"
            result.warnings.append("Possible access restriction in HTML. Rendering stopped.")
            return result
        shell = page.dynamic_shell and page.error == "no_static_content"
        if mode == "browser" or (mode == "auto" and shell):
            target = raw.navigation_url or raw.final_url or url
            if not browser or target not in browser.approved_urls:
                result.warnings.append("Rendering requires explicit approval of the final URL.")
                if mode == "browser":
                    result.error = "not_approved"
                    return result
            else:
                rendered = browser.fetch(target, readiness_selector=readiness_selector)
                result.method = rendered.method
                result.final_url = rendered.final_url or target
                result.retrieved_at = rendered.retrieved_at
                result.status_code = rendered.status_code
                result.retrieval_success = rendered.success
                result.warnings.extend(rendered.warnings)
                result.metadata.update(rendered_bytes=rendered.size_bytes,
                                       browser_stage=rendered.stage,
                                       browser_requests=rendered.requests)
                if not rendered.success:
                    result.error, result.cause = rendered.error, rendered.cause
                    return result
                result.content_type = rendered.content_type
                page = clean_html(rendered)
                if page.access_restricted:
                    result.error = "access_denied"
                    return result
                result.title = rendered.title
        result.title = result.title or page.title
        result.links, result.content, result.error = page.links, page.markdown, page.error
        result.warnings.extend(page.warnings)
        result.metadata.update(extractor=page.method, language=page.language,
                               encoding=page.encoding, base_url=page.base_url, json_ld=page.json_ld)
        result.completeness = ("missing" if not page.markdown else
                               "partial" if result.warnings else "complete")
        return result
    finally:
        result.duration_seconds = perf_counter() - start
