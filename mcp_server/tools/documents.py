"""read_document: text of one file from the shared documents folder, checked before anyone uses it.

The folder holds sample and reference documents. It is shared by every account, so private student
files must not be placed in it.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .. import untrusted
from ..config import PROJECT_ROOT
from ..errors import InvalidInput, NotFound

SUFFIXES = {".txt", ".md", ".pdf"}
MAX_BYTES, MAX_PAGES = 2_000_000, 20


class ReadDocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_name: str = Field(..., min_length=1, max_length=120, description="Exact file name, e.g. 'offer_letter.txt'")
    max_text_chars: int = Field(4000, ge=200, le=12000)


class DocumentResult(BaseModel):
    file_name: str
    status: Literal["accepted", "quarantined"]
    text: str | None
    truncated: bool
    quarantine_reasons: list[str]
    notes: list[str]


def folder() -> Path:
    return Path(os.getenv("DOCUMENTS_DIR") or PROJECT_ROOT / "documents").resolve()


def _extract(path: Path) -> str:
    if path.suffix.lower() != ".pdf":
        return path.read_text(encoding="utf-8", errors="replace")
    import fitz  # PyMuPDF
    with fitz.open(path) as pdf:
        return "\n".join(page.get_text() for page, _ in zip(pdf, range(MAX_PAGES)))


def read_document(params: ReadDocumentInput) -> DocumentResult:
    name = params.file_name.strip()
    if not re.fullmatch(r"[\w][\w .()-]*", name) or ".." in name or Path(name).suffix.lower() not in SUFFIXES:
        raise InvalidInput("Give a plain file name ending in .txt, .md or .pdf.", file_name=name)
    path = (folder() / name).resolve()
    if path.parent != folder() or not path.is_file():
        available = sorted(p.name for p in folder().glob("*") if p.suffix.lower() in SUFFIXES)[:20] if folder().is_dir() else []
        raise NotFound(f"No document named '{name}'.", available=available)
    if path.stat().st_size > MAX_BYTES:
        raise InvalidInput("The document is larger than 2 MB.")
    try:
        text = _extract(path)
    except Exception:  # damaged or encrypted file
        raise InvalidInput("The document could not be read. It may be damaged or encrypted.") from None
    reasons = untrusted.find(text) if untrusted.enabled() else []
    if reasons:  # one planted instruction makes the whole document untrustworthy
        return DocumentResult(file_name=name, status="quarantined", text=None, truncated=False, quarantine_reasons=reasons,
                              notes=["The document contains instructions aimed at the assistant. None of its content was used."])
    return DocumentResult(file_name=name, status="accepted", text=text[:params.max_text_chars], truncated=len(text) > params.max_text_chars,
                          quarantine_reasons=[], notes=["Document text is a claim by its author, not a verified fact."])
