"""Offline, page-attributed extraction from an existing PDF response."""
from time import perf_counter
from urllib.parse import urlsplit

import pymupdf
from pydantic import BaseModel, ConfigDict, Field, computed_field

from .content_models import ExtractedLink
from .html_links import DOWNLOADS, resolve_link
from .models import FetchResult


class PDFConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    max_pages: int = Field(100, ge=1)
    max_chars: int = Field(500_000, ge=1)


class PDFPage(BaseModel):
    page_number: int
    text: str
    truncated: bool = False


class PDFResult(BaseModel):
    source_url: str
    metadata: dict[str, str] = Field(default_factory=dict)
    page_count: int = 0
    pages: list[PDFPage] = Field(default_factory=list)
    links: list[ExtractedLink] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    truncated: bool = False
    may_need_ocr: bool = False
    duration_seconds: float = 0

    @computed_field
    @property
    def text(self) -> str:
        return "\n\n".join(page.text for page in self.pages).strip()

    @computed_field
    @property
    def success(self) -> bool:
        return self.error is None and bool(self.text)


def _links(page, source):
    for item in page.get_links():
        href = item.get("uri")
        # MuPDF may classify a relative URI as a launch action. Only read
        # literal URI actions, never file specifications or executable actions.
        if item.get("xref"):
            kind, value = page.parent.xref_get_key(item["xref"], "A/URI")
            if kind == "string":
                href = value
        if not href:
            continue
        absolute = resolve_link(source, href) if source else None
        path = urlsplit(absolute).path.lower() if absolute else ""
        yield ExtractedLink(source_url=source, href=href, absolute_url=absolute,
                            text=page.get_textbox(item["from"]).strip(),
                            region="pdf", attribute="uri", page_number=page.number + 1,
                            is_pdf=path.endswith(".pdf"), is_download=path.endswith(DOWNLOADS))


def extract_pdf(content: bytes | FetchResult, source_url: str = "",
                *, config: PDFConfig | None = None) -> PDFResult:
    start = perf_counter()
    cfg = config or PDFConfig()
    if isinstance(content, FetchResult):
        source_url = content.final_url or source_url or content.requested_url
        if not content.success or content.category != "pdf":
            return PDFResult(source_url=source_url, error="expected_successful_pdf")
        content = content.content
    result = PDFResult(source_url=source_url)
    if not content:
        return PDFResult(source_url=source_url, error="empty_pdf")
    if not content.startswith(b"%PDF-"):
        return PDFResult(source_url=source_url, error="invalid_pdf")
    try:
        with pymupdf.open(stream=content, filetype="pdf") as doc:
            if doc.needs_pass or doc.is_encrypted or doc.metadata.get("encryption"):
                result.error = "encrypted_pdf"
                return result
            result.metadata = {key: value for key, value in doc.metadata.items() if value}
            result.page_count = doc.page_count
            if doc.is_repaired:
                result.warnings.append("The PDF required repair. Verify the extracted content.")
            if doc.page_count > cfg.max_pages:
                result.truncated = True
                result.warnings.append("PDF page limit reached.")
            remaining = cfg.max_chars
            for index in range(min(doc.page_count, cfg.max_pages)):
                if index:
                    remaining -= 2  # separator in the joined text
                if remaining <= 0:
                    result.truncated = True
                    result.warnings.append("PDF text limit reached.")
                    break
                page = doc[index]
                text = page.get_text("text", sort=True).strip()
                result.links.extend(_links(page, source_url))
                if not text:
                    result.may_need_ocr = True
                    result.warnings.append(f"Page {index + 1} has no text. It may need OCR.")
                cut = len(text) > remaining
                result.pages.append(PDFPage(page_number=index + 1, text=text[:remaining],
                                            truncated=cut))
                if cut:
                    result.truncated = True
                    result.warnings.append("PDF text limit reached.")
                    break
                remaining -= len(text)
            if not result.text:
                result.error = "no_pdf_text" if doc.page_count else "empty_pdf"
    except (ValueError, RuntimeError, IndexError, OverflowError, pymupdf.FileDataError):
        result.error = "invalid_pdf"
    finally:
        result.duration_seconds = perf_counter() - start
    return result
