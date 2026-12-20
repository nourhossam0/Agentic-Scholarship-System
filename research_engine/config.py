"""Validated retrieval limits."""
from pydantic import BaseModel, ConfigDict, Field


class FetchConfig(BaseModel):
    """Times are seconds and size limits are bytes."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    user_agent: str = Field("ScholarResearchBot/1.0", pattern=r"^[A-Za-z_-]+[ -~]*$")
    total_timeout: float = Field(60, gt=0)
    connect_timeout: float = Field(5, gt=0)
    read_timeout: float = Field(15, gt=0)
    max_redirects: int = Field(5, ge=0)
    max_retries: int = Field(2, ge=0, le=10)
    backoff: float = Field(1, gt=0)
    max_wait: float = Field(60, gt=0)
    max_bytes: int = Field(10_000_000, gt=0)
    robots_bytes: int = Field(512_000, gt=0)
    min_interval: float = Field(1, ge=0)
