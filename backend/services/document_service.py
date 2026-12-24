"""Private files of one student: upload, replace, view, delete, and values read from them.

A file proves only that it exists. Values are read by fixed rules on this server, nothing is sent to a language model,
and a value reaches the profile only when the student confirms it. Every function takes the authenticated student_id.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from mcp_server import untrusted
from mcp_server.db import get_connection
from mcp_server.errors import InvalidInput, NotFound
from mcp_server.readiness import DOCUMENT_TYPES, PROGRAM_SPECIFIC

from . import student_service

MAX_BYTES, MAX_FILES, MAX_PAGES = 5_000_000, 40, 20
MEDIA = {".pdf": "application/pdf", ".txt": "text/plain", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_COLUMNS = "document_id, program_id, document_type, file_name, media_type, size_bytes, status, extracted, note, created_at, updated_at"
_LEVEL = r"\b(A1|A2|B1|B2|C1|C2)\b"


def _check(file_name: str, content: bytes) -> tuple[str, str]:
    name = re.sub(r"[^\w .()-]", "_", (file_name or "").replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[-120:]
    media = MEDIA.get("." + name.rsplit(".", 1)[-1].lower()) if "." in name else None
    if media is None:
        raise InvalidInput("Upload a PDF, TXT, PNG or JPG file.", field="file")
    if not content:
        raise InvalidInput("The file is empty.", field="file")
    if len(content) > MAX_BYTES:
        raise InvalidInput("The file is larger than 5 MB.", field="file")
    looks_right = {"application/pdf": content[:1024].find(b"%PDF-") >= 0, "image/png": content.startswith(b"\x89PNG\r\n\x1a\n"),
                   "image/jpeg": content.startswith(b"\xff\xd8\xff"), "text/plain": b"\x00" not in content}[media]
    if not looks_right:
        raise InvalidInput("The content of the file does not match its type.", field="file")
    return name, media


def _text(content: bytes, media: str) -> str:
    if media == "text/plain":
        return content.decode("utf-8", errors="replace")
    if media != "application/pdf":
        return ""   # pictures are stored, but we have no text recognition
    import pymupdf
    with pymupdf.open(stream=content, filetype="pdf") as pdf:
        if pdf.needs_pass:
            return ""
        return "\n".join(page.get_text() for page, _ in zip(pdf, range(MAX_PAGES)))


def _around(text: str, m: re.Match) -> str:
    return " ".join(text[max(0, m.start() - 40):m.end() + 40].split())


def read_values(document_type: str, text: str) -> dict[str, dict]:
    """{profile field: {value, excerpt}} for values stated in a clear pattern. Anything unclear is left out."""
    found: dict[str, dict] = {}

    def take(field: str, m: re.Match | None, value: Any = None) -> None:
        if m and field not in found:
            found[field] = {"value": value if value is not None else m[1].replace(",", "."), "excerpt": _around(text, m)}

    if document_type in ("transcript", "degree_certificate"):
        gpa = re.search(r"\b(?:cumulative |overall |final )?(?:C?GPA|grade point average)\b[^\d\n]{0,25}(\d{1,3}(?:[.,]\d{1,3})?)\s*(?:/|out of|of)\s*(\d{1,3}(?:[.,]\d{1,2})?)", text, re.I)
        take("gpa", gpa)
        take("gpa_scale", gpa, gpa and gpa[2].replace(",", "."))
        degree = re.search(r"\b(Bachelor of (?:Science|Arts|Engineering|Technology)|B\.?Sc\.?|B\.?Eng\.?)(?: \(?Hons\)?)?\s+(?:in|of)\s+([A-Z][A-Za-z&]+(?: (?:and |& )?[A-Z][A-Za-z&]+){0,4})", text)
        take("bachelor_degree", degree, degree and f"{degree[1]} in {degree[2]}")
        take("bachelor_field", degree, degree and degree[2])
        take("graduation_year", re.search(r"\b(?:graduat\w+|conferred|awarded|date of award)\b[^\n]{0,40}?\b((?:19|20)\d{2})\b", text, re.I))
    if document_type == "language_certificate":
        if re.search(r"\bIELTS\b", text):
            take("ielts_score", re.search(r"\boverall(?: band)?(?: score)?\b[^\d\n]{0,15}(\d(?:[.,][05])?)(?![\d.,])", text, re.I))
            parts = {name: re.search(rf"\b{name}\b[^\d\n]{{0,15}}(\d(?:[.,][05])?)(?![\d.,])", text, re.I) for name in ("listening", "reading", "writing", "speaking")}
            if all(parts.values()):   # the lowest part is known only when all four were read
                low = min(parts.values(), key=lambda m: float(m[1].replace(",", ".")))
                take("ielts_lowest", low)
        elif re.search(r"\bTOEFL\b", text):
            take("toefl_score", re.search(r"\btotal(?: score)?\b[^\d\n]{0,15}(\d{2,3})(?!\d)", text, re.I))
        elif german := re.search(r"\b(?:Goethe|telc Deutsch|TestDaF|ÖSD|German|Deutsch)\b", text):
            take("german_level", re.compile(_LEVEL).search(text, german.start()))
        elif re.search(r"\bEnglish\b", text):
            take("english_level", re.search(_LEVEL, text))
    return found


def _public(row: dict) -> dict:
    return {**row, "type_name": DOCUMENT_TYPES[row["document_type"]], "created_at": row["created_at"].isoformat(), "updated_at": row["updated_at"].isoformat()}


def listing(student_id: int) -> dict:
    with get_connection() as conn:
        rows = conn.execute(f"SELECT {_COLUMNS} FROM student_documents WHERE student_id = %s ORDER BY updated_at DESC", (student_id,)).fetchall()
    return {"documents": [_public(r) for r in rows], "types": DOCUMENT_TYPES, "program_specific": sorted(PROGRAM_SPECIFIC)}


def save(student_id: int, *, document_type: str, file_name: str, content: bytes, program_id: int | None = None, replaces: int | None = None) -> dict:
    """Store a new file, or replace the file of an existing document. The old confirmation never covers a new file."""
    if document_type not in DOCUMENT_TYPES:
        raise InvalidInput("Unknown document type.", field="document_type", allowed=sorted(DOCUMENT_TYPES))
    name, media = _check(file_name, content)
    try:
        text = _text(content, media)
    except Exception:   # damaged file
        text = ""
    note, extracted, reasons = None, {}, untrusted.find(text)
    if reasons:
        status, note = "quarantined", "The file contains instructions aimed at the assistant. Nothing in it is used."
    elif len(text.strip()) < 20:
        status, note = "unreadable", "We could not read text in this file, for example because it is a scan. Check it yourself."
    else:
        extracted = read_values(document_type, text)
        status = "read" if extracted else "uploaded"
    values = {"student": student_id, "program": program_id, "type": document_type, "name": name, "media": media, "size": len(content),
              "sha": hashlib.sha256(content).hexdigest(), "content": content, "status": status, "extracted": json.dumps(extracted), "note": note, "id": replaces}
    with get_connection() as conn:
        if program_id is not None and conn.execute("SELECT 1 FROM programs WHERE program_id = %s", (program_id,)).fetchone() is None:
            raise NotFound(f"Program {program_id} does not exist.", program_id=program_id)
        if replaces is None:
            conn.execute("SELECT 1 FROM students WHERE student_id = %s FOR UPDATE", (student_id,))   # parallel uploads cannot pass the limit
            if conn.execute("SELECT count(*) AS n FROM student_documents WHERE student_id = %s", (student_id,)).fetchone()["n"] >= MAX_FILES:
                raise InvalidInput(f"You can keep {MAX_FILES} files. Delete one first.", field="file")
            row = conn.execute(f"""INSERT INTO student_documents (student_id, program_id, document_type, file_name, media_type, size_bytes, sha256, content, status, extracted, note)
                VALUES (%(student)s, %(program)s, %(type)s, %(name)s, %(media)s, %(size)s, %(sha)s, %(content)s, %(status)s, %(extracted)s, %(note)s)
                RETURNING {_COLUMNS}""", values).fetchone()
        else:
            row = conn.execute(f"""UPDATE student_documents SET document_type = %(type)s, program_id = %(program)s, file_name = %(name)s, media_type = %(media)s,
                size_bytes = %(size)s, sha256 = %(sha)s, content = %(content)s, status = %(status)s, extracted = %(extracted)s, note = %(note)s, updated_at = now()
                WHERE document_id = %(id)s AND student_id = %(student)s RETURNING {_COLUMNS}""", values).fetchone()
    if row is None:
        raise NotFound("Document not found.")
    return _public(row)


def _own(conn, student_id: int, document_id: int, columns: str = _COLUMNS) -> dict:
    # The same error for a missing file and for the file of another student.
    row = conn.execute(f"SELECT {columns} FROM student_documents WHERE document_id = %s AND student_id = %s", (document_id, student_id)).fetchone()
    if row is None:
        raise NotFound("Document not found.")
    return row


def content(student_id: int, document_id: int) -> dict:
    with get_connection() as conn:
        return dict(_own(conn, student_id, document_id, "file_name, media_type, content"))


def confirm(student_id: int, document_id: int, fields: list[str]) -> dict:
    """The student looked at the file. The chosen values, and no others, are saved to the profile."""
    with get_connection() as conn:
        row = _own(conn, student_id, document_id)
    if row["status"] == "quarantined":
        raise InvalidInput("This file was set aside. Upload a clean copy.", field="document_id")
    if unknown := set(fields) - set(row["extracted"]):
        raise InvalidInput(f"These values were not read from the file: {sorted(unknown)}", field="fields")
    if fields:
        result = student_service.update_profile(student_id, {f: row["extracted"][f]["value"] for f in fields})
        if result["action"] == "not_saved_invalid_fields":
            return {"saved": False, "invalid_fields": result["invalid_fields"], "document": _public(row)}
    with get_connection() as conn:   # only the file the student looked at, not one that replaced it meanwhile
        row = conn.execute(f"UPDATE student_documents SET status = 'confirmed', updated_at = now() WHERE document_id = %s AND student_id = %s AND updated_at = %s RETURNING {_COLUMNS}",
                           (document_id, student_id, row["updated_at"])).fetchone()
    if row is None:
        raise NotFound("The file changed. Open it again.")
    return {"saved": True, "invalid_fields": [], "document": _public(row)}


def delete(student_id: int, document_id: int) -> None:
    with get_connection() as conn:
        _own(conn, student_id, document_id, "document_id")
        conn.execute("DELETE FROM student_documents WHERE document_id = %s AND student_id = %s", (document_id, student_id))
