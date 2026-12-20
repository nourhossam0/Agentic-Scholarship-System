"""Retrieval metadata independent of the application database."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ErrorCode = Literal[
    "invalid_url", "unsafe_destination", "dns_failure", "connection_failure",
    "timeout", "http_error", "access_denied", "robots_denied", "robots_unavailable",
    "too_many_redirects", "unsupported_content", "too_large", "retry_limit",
    "rate_limited", "browser_launch", "navigation_failed", "browser_error", "not_approved",
]


class FetchResult(BaseModel):
    """Only successful results carry downloaded bytes."""

    requested_url: str
    final_url: str | None = None
    navigation_url: str | None = None
    status_code: int | None = None
    content_type: str | None = None
    category: Literal["html", "pdf", "unsupported"] | None = None
    content: bytes = Field(default=b"", repr=False)
    encoding: str | None = None
    retrieved_at: datetime
    duration_seconds: float = 0
    size_bytes: int = 0
    method: Literal["http"] = "http"
    retry_count: int = 0
    redirects: list[str] = Field(default_factory=list)
    error: ErrorCode | None = None
    cause: ErrorCode | None = None

    @property
    def success(self) -> bool:
        """Whether a supported body was downloaded."""
        return self.error is None and bool(self.content)
