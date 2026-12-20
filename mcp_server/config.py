"""Settings from environment variables (.env is loaded if present). No secrets in code."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    database_url: str | None
    connect_timeout_s: int
    # How long a prepared sensitive action can be confirmed.
    confirmation_ttl_minutes: int
    # Where the one-time confirmation code goes. "response": returned by the tool (local
    # development only — whoever reads the tool output can confirm). "none": never returned;
    # deliver it to the student through your own UI/email channel via the pending_actions table.
    confirmation_code_delivery: str
    max_confirmation_attempts: int


def get_settings() -> Settings:
    delivery = os.getenv("CONFIRMATION_CODE_DELIVERY", "response").strip().lower()
    if delivery not in {"response", "none"}:
        raise RuntimeError("CONFIRMATION_CODE_DELIVERY must be 'response' or 'none'")
    return Settings(
        database_url=os.getenv("DATABASE_URL") or None,
        connect_timeout_s=int(os.getenv("DB_CONNECT_TIMEOUT_SECONDS", "5")),
        confirmation_ttl_minutes=int(os.getenv("CONFIRMATION_TTL_MINUTES", "15")),
        confirmation_code_delivery=delivery,
        max_confirmation_attempts=int(os.getenv("MAX_CONFIRMATION_ATTEMPTS", "5")),
    )
