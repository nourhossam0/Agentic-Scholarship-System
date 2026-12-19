"""Offline content records. All fields derived from HTML remain untrusted."""
from typing import Literal

from pydantic import BaseModel, Field, JsonValue, computed_field


class ExtractedLink(BaseModel):
    source_url: str
    href: str
    absolute_url: str | None
    text: str
    title: str | None = None
    accessible_label: str | None = None
    heading: str | None = None
    context: str = ""
    region: str
    is_pdf: bool = False
    is_download: bool = False
    is_pagination: bool = False
    attribute: str = "href"
    page_number: int | None = None


class CleanResult(BaseModel):
    source_url: str
    title: str | None = None
    markdown: str = ""
    links: list[ExtractedLink] = Field(default_factory=list)
    method: Literal["beautifulsoup-markdownify"] = "beautifulsoup-markdownify"
    encoding: str | None = None
    language: str | None = None
    dynamic_shell: bool = False
    access_restricted: bool = False
    base_url: str | None = None
    json_ld: list[JsonValue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    original_size_bytes: int = 0
    duration_seconds: float = 0

    @computed_field
    @property
    def success(self) -> bool:
        return self.error is None

    @computed_field
    @property
    def cleaned_size_bytes(self) -> int:
        return len(self.markdown.encode("utf-8"))

    @computed_field
    @property
    def link_count(self) -> int:
        return len(self.links)
