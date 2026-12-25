"""Build MCP_Tools_Documentation.pdf.

Parameters come from the live tool schemas; example outputs come from real tool calls made
inside a database transaction that is rolled back (nothing is committed).

Usage:  python scripts/build_mcp_docs.py
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402
from mcp import Client  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.enums import TA_CENTER  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import cm  # noqa: E402
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer,  # noqa: E402
                                Table, TableStyle)

from mcp_server import db  # noqa: E402
from mcp_server.config import get_settings  # noqa: E402
from mcp_server.server import mcp  # noqa: E402

OUT = ROOT / "MCP_Tools_Documentation.pdf"

INFO = {
    "application_readiness": {
        "purpose": "Compare the student with the verified admission requirements of programs: academic rules, language, documents and "
                   "extra steps, each with a status, an explanation and the official source. Without program_ids it ranks programs by open requirements.",
        "rules": ["Missing data never counts against the student; it is reported as missing.",
                  "An uploaded file proves only that it exists. The content of a file is never returned.",
                  "Grades are compared only on the same scale.",
                  "Only programs with a complete official list are ranked.",
                  "program_ids 1-5 ids; limit 1-50; unknown parameters are rejected."],
        "tables": "students, student_documents (metadata), programs, universities, program_reviews, program_requirements, program_deadlines (read)",
    },
    "program_search": {
        "purpose": "Find Master's programs matching filters. Returns each program with its university, tuition, "
                   "languages and deadline, plus the filters that were applied and notes on data limits.",
        "rules": ["country must be a known country name or ISO code (normalized to DE / US / GB ...).",
                  "degree_level and language are normalized (MSc -> Master, en/English -> en).",
                  "max_tuition requires tuition_currency; tuition is compared only within that currency.",
                  "deadline_after must not be later than deadline_before.",
                  "study_mode is not stored: giving it returns error code unsupported_filter.",
                  "limit 1-100, offset >= 0; unknown parameters are rejected.",
                  "All values are passed to SQL as bound parameters."],
        "tables": "programs (read), universities (read)",
    },
    "profile_extraction": {
        "purpose": "Validate and normalize structured student-profile fields (deterministic rules, no AI). Partial "
                   "profiles are accepted; missing and invalid fields are reported separately. Optionally creates a "
                   "student or updates one, writing only supplied valid fields.",
        "rules": ["Each field is validated independently; one bad value does not reject the others.",
                  "email format; gpa >= 0 and <= gpa_scale (stored scale used if only gpa is given); gpa_scale 0-100.",
                  "ielts_score 0-9 in 0.5 steps; toefl_score integer 0-120; graduation_year 1950 to current year + 6.",
                  "english_level CEFR A1-C2 or Native; countries/currency normalized to ISO codes.",
                  "save=true with student_id updates only valid supplied fields; omitted or null fields keep stored values.",
                  "A stored value is cleared only when named in clear_fields (name and email cannot be cleared).",
                  "save=true without student_id creates a student and needs name and email; duplicate email -> conflict.",
                  "If any supplied field is invalid, nothing is saved (action = not_saved_invalid_fields)."],
        "tables": "students (read; insert/update when save=true)",
    },
    "eligibility": {
        "purpose": "Compare one student (stored or inline profile) with one program, criterion by criterion, and give "
                   "an overall verdict: eligible, not_eligible or needs_review.",
        "rules": ["Exactly one of student_id or profile is required.",
                  "Criteria: prior_degree, academic_background, gpa, english_language, german_language (if relevant), "
                  "plus budget and deadline (informational, do not affect the verdict).",
                  "Only explicitly stated IELTS/TOEFL minimum scores are compared automatically (met / not_met).",
                  "Free-text rules (grades, background, German) give needs_review with the evidence text.",
                  "Missing student data gives needs_review, never not_eligible.",
                  "Overall: not_eligible if any blocking criterion is not_met; else needs_review if any needs review; else eligible."],
        "tables": "programs (read), universities (read), students (read)",
    },
    "program_comparison": {
        "purpose": "Compare 2-10 programs side by side: advantages, disadvantages and values marked 'not recorded'. "
                   "A ranking is produced only when explicit preferences are supplied, and every point is explained.",
        "rules": ["program_ids: 2-10 unique positive ids; all must exist.",
                  "Tuition is compared only between programs with the same currency.",
                  "Without preferences: ranking = null, no program is called better.",
                  "Preference keys: prefer_lower_tuition, max_tuition + tuition_currency, preferred_countries, "
                  "preferred_language, prefer_shorter_duration, prefer_later_deadline, weights.",
                  "Unknown data earns no points; ties are reported."],
        "tables": "programs (read), universities (read), students (read, when student_id is given)",
    },
    "create_application": {
        "purpose": "Create a draft application for a student and a program, with optional documents to track and an "
                   "optional deadline that a person confirmed on the official page. Does not contact any university.",
        "rules": ["Student and program must exist; one application per student and program (else conflict).",
                  "Document types are trimmed and de-duplicated case-insensitively.",
                  "verified_deadline, deadline_source_url (http/https) and deadline_verified_by must be given together."],
        "tables": "students, programs (read); applications, application_documents, application_status_history (insert)",
    },
    "get_application_status": {
        "purpose": "Show one application: status, allowed next statuses (and which need confirmation), deadline with "
                   "its verification state, documents, full status history and pending confirmations.",
        "rules": ["The application must belong to student_id; otherwise not_found (ids cannot be probed)."],
        "tables": "applications, programs, universities, application_status_history, application_documents, pending_actions (read)",
    },
    "update_application_status": {
        "purpose": "Change an application's status along the allowed transitions; every change is written to the history. "
                   "Changes to submitted, withdrawn, rejected or enrolled are only PREPARED and need confirmation.",
        "rules": ["Allowed: draft->in_preparation|withdrawn; in_preparation->draft|ready_to_submit|withdrawn; "
                  "ready_to_submit->in_preparation|submitted|withdrawn; submitted->under_review|interview|admitted|"
                  "waitlisted|rejected|withdrawn; under_review->interview|admitted|waitlisted|rejected|withdrawn; "
                  "interview->under_review|admitted|waitlisted|rejected|withdrawn; waitlisted->admitted|rejected|withdrawn; "
                  "admitted->enrolled|withdrawn. rejected, withdrawn and enrolled are final.",
                  "Sensitive targets (submitted, withdrawn, rejected, enrolled) create a pending action with a hashed 6-digit "
                  "code valid for CONFIRMATION_TTL_MINUTES; the application is not changed.",
                  "The code is returned only when CONFIRMATION_CODE_DELIVERY=response.",
                  "Warnings list documents that are not yet submitted when moving to ready_to_submit or submitted."],
        "tables": "applications (read/update), application_status_history (insert), application_documents (read), pending_actions (insert)",
    },
    "confirm_application_action": {
        "purpose": "Execute a prepared sensitive status change after the student explicitly approved it.",
        "rules": ["action_id must belong to student_id (authorization check).",
                  "confirmation_code: exactly 6 digits, compared in constant time against the stored hash.",
                  "Single use; expired actions are marked expired; after MAX_CONFIRMATION_ATTEMPTS wrong codes the action is cancelled.",
                  "Refused (and cancelled) if the application status changed since preparation.",
                  "The history row stores the action_id."],
        "tables": "pending_actions (read/update), applications (update), application_status_history (insert)",
    },
    "cancel_application_action": {
        "purpose": "Cancel a prepared sensitive status change the student did not approve.",
        "rules": ["action_id must belong to student_id and still be pending."],
        "tables": "pending_actions (read/update)",
    },
    "manage_application_documents": {
        "purpose": "List or update tracked documents of an application. It records state only: the server never "
                   "receives, opens or verifies files itself.",
        "rules": ["operation: list | add_required | mark_submitted | mark_verified | mark_rejected | waive.",
                  "document_type required except for list; matched case-insensitively.",
                  "mark_submitted requires file_reference; mark_verified requires verified_by and a submitted document.",
                  "Allowed: submitted from required/rejected/submitted; verified from submitted; rejected from "
                  "submitted/verified; waived from required/rejected. Documents are never deleted.",
                  "Database checks prevent 'submitted' without file reference and 'verified' without a verifier."],
        "tables": "applications (read/update document arrays), application_documents (read/insert/update)",
    },
    "get_application_deadlines": {
        "purpose": "List deadlines for a student's applications, each labelled verified, estimated or missing, with days remaining.",
        "rules": ["verified = deadline recorded on the application with source URL and verifier.",
                  "estimated = deadline from the programs table (imported from StudyQA, not confirmed).",
                  "missing = no deadline anywhere.",
                  "within_days keeps deadlines in the next N days (missing deadlines are still listed).",
                  "Closed applications (rejected/withdrawn/enrolled) are excluded unless include_closed=true."],
        "tables": "students, applications, programs, universities (read)",
    },
}


def shrink(obj, depth=0):
    """Keep examples short: first item of long lists, trimmed strings."""
    if isinstance(obj, list):
        items = [shrink(x, depth + 1) for x in obj[:1 if depth else 2]]
        if len(obj) > len(items):
            items.append(f"... {len(obj) - len(items)} more")
        return items
    if isinstance(obj, dict):
        return {k: shrink(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, str) and len(obj) > 110:
        return obj[:107] + "..."
    return obj


async def collect(conn) -> tuple[list, dict]:
    sid = conn.execute("INSERT INTO students (name, email, bachelor_degree, bachelor_field, ielts_score, gpa, gpa_scale) "
                       "VALUES ('Example Student', 'example@example.test', 'BSc Computer Science', 'Computer Science', 7.0, 3.4, 4) "
                       "RETURNING student_id").fetchone()["student_id"]
    pid = conn.execute("SELECT program_id FROM programs WHERE requirements ILIKE '%IELTS%' AND application_deadline IS NOT NULL "
                       "ORDER BY program_id LIMIT 1").fetchone()["program_id"]
    cmp_ids = [r["program_id"] for r in conn.execute(
        "SELECT program_id FROM programs WHERE tuition_currency = 'EUR' AND tuition_amount IS NOT NULL ORDER BY tuition_amount LIMIT 2")]
    examples = {}
    async with Client(mcp) as c:
        tools = (await c.list_tools()).tools

        async def call(name, args):
            r = await c.call_tool(name, args)
            out = r.structured_content if not r.is_error else {"error": json.loads(r.content[0].text.partition(": ")[2])}
            examples[name] = (args, shrink(out))
            return r.structured_content

        await call("program_search", {"country": "Germany", "language": "English", "max_tuition": 1500,
                                      "tuition_currency": "EUR", "limit": 2})
        await call("profile_extraction", {"name": " Mona  Adel ", "email": "Mona@Example.test", "gpa": "3,6", "gpa_scale": 4,
                                          "ielts_score": 6.3, "preferred_countries": ["Germany", "uk"]})
        await call("eligibility", {"program_id": pid, "student_id": sid})
        await call("program_comparison", {"program_ids": cmp_ids, "preferences": {"prefer_lower_tuition": True,
                                                                                  "preferred_countries": ["Germany"]}})
        app = await call("create_application", {"student_id": sid, "program_id": pid, "required_documents": ["CV", "Transcript"]})
        aid = app["application_id"]
        await call("manage_application_documents", {"application_id": aid, "student_id": sid, "operation": "mark_submitted",
                                                    "document_type": "CV", "file_reference": "https://drive.example/cv.pdf"})
        await c.call_tool("update_application_status", {"application_id": aid, "student_id": sid, "new_status": "in_preparation"})
        prep = await call("update_application_status", {"application_id": aid, "student_id": sid, "new_status": "withdrawn",
                                                        "note": "student chose another university"})
        await call("cancel_application_action", {"action_id": prep["action_id"], "student_id": sid})
        prep2 = (await c.call_tool("update_application_status", {"application_id": aid, "student_id": sid,
                                                                 "new_status": "withdrawn"})).structured_content
        await call("confirm_application_action", {"action_id": prep2["action_id"], "student_id": sid,
                                                  "confirmation_code": prep2["confirmation_code"]})
        await call("get_application_status", {"application_id": aid, "student_id": sid})
        await call("get_application_deadlines", {"student_id": sid, "include_closed": True})
    return tools, examples


def diagram() -> Drawing:
    w, h = 17 * cm, 4.2 * cm
    d = Drawing(w, h)
    boxes = [("MCP Client", "mcp_client.py / LLM agent"), ("MCP Server", "server.py (stdio, MCPServer)"),
             ("Python Tools", "mcp_server/tools/*.py"), ("PostgreSQL", "admissions_agent")]
    bw, bh, gap = 3.0 * cm, 2.2 * cm, (w - 4 * 3.0 * cm) / 3
    y = (h - bh) / 2
    fills = [colors.HexColor("#E8F0FE"), colors.HexColor("#E6F4EA"), colors.HexColor("#FEF7E0"), colors.HexColor("#FCE8E6")]
    for i, (title, sub) in enumerate(boxes):
        x = i * (bw + gap)
        d.add(Rect(x, y, bw, bh, rx=6, ry=6, fillColor=fills[i], strokeColor=colors.HexColor("#5F6368"), strokeWidth=1))
        d.add(String(x + bw / 2, y + bh / 2 + 4, title, fontName="Helvetica-Bold", fontSize=10, textAnchor="middle"))
        d.add(String(x + bw / 2, y + bh / 2 - 10, sub, fontName="Helvetica", fontSize=6.5, textAnchor="middle"))
        if i < 3:
            x1, x2, ym = x + bw + 3, x + bw + gap - 3, y + bh / 2
            d.add(Line(x1, ym, x2 - 5, ym, strokeColor=colors.black, strokeWidth=1.2))
            d.add(Polygon([x2, ym, x2 - 6, ym + 3.5, x2 - 6, ym - 3.5], fillColor=colors.black, strokeColor=colors.black))
            top, bottom = [("JSON-RPC", "over stdio"), ("validated", "Pydantic input"), ("psycopg 3", "bound params")][i]
            d.add(String((x1 + x2) / 2, ym + 6, top, fontName="Helvetica", fontSize=6, textAnchor="middle"))
            d.add(String((x1 + x2) / 2, ym - 10, bottom, fontName="Helvetica", fontSize=6, textAnchor="middle"))
    return d


def type_of(s: dict) -> str:
    if "anyOf" in s:
        parts = [type_of(x) for x in s["anyOf"] if x.get("type") != "null"]
        return " | ".join(parts) + (" | null" if any(x.get("type") == "null" for x in s["anyOf"]) else "")
    if "$ref" in s:
        return "object (" + s["$ref"].rsplit("/", 1)[-1] + ")"
    if "enum" in s:
        return "enum: " + ", ".join(map(str, s["enum"]))
    if s.get("type") == "array":
        return f"array of {type_of(s.get('items', {}))}"
    return s.get("type", "any") + (f" ({s['format']})" if "format" in s else "")


def constraints(s: dict) -> str:
    keys = {"minimum": ">=", "exclusiveMinimum": ">", "maximum": "<=", "minItems": "min items", "maxItems": "max items",
            "minLength": "min length", "maxLength": "max length", "pattern": "pattern"}
    src = s if "anyOf" not in s else next((x for x in s["anyOf"] if x.get("type") != "null"), s)
    return ", ".join(f"{v} {src[k]}" for k, v in keys.items() if k in src)


def build() -> None:
    conn = psycopg.connect(get_settings().database_url, row_factory=dict_row)
    conn.execute("SELECT 1")
    db.set_connection_factory(lambda: conn)
    try:
        tools, examples = asyncio.run(collect(conn))
    finally:
        db.set_connection_factory(None)
        conn.rollback()
        conn.close()

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, leading=9.5)
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=17, spaceAfter=8)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=13, spaceBefore=4, spaceAfter=4, textColor=colors.HexColor("#1A73E8"))
    h3 = ParagraphStyle("h3", parent=ss["Heading3"], fontSize=10, spaceBefore=6, spaceAfter=2)
    code = ParagraphStyle("c", fontName="Courier", fontSize=6.6, leading=7.8, backColor=colors.HexColor("#F6F8FA"),
                          borderPadding=4, leftIndent=2)
    esc = lambda t: (str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))  # noqa: E731

    story = [Paragraph("Master Admission System", ParagraphStyle("t", parent=h1, fontSize=24, alignment=TA_CENTER)),
             Paragraph("MCP Tools Documentation", ParagraphStyle("st", parent=h2, alignment=TA_CENTER, fontSize=15)),
             Paragraph(f"Version 1.0.0 &middot; generated {date.today().isoformat()} &middot; MCP Python SDK 2.x, stdio transport",
                       ParagraphStyle("m", parent=small, alignment=TA_CENTER)),
             Spacer(1, 14), Paragraph("1. Architecture", h2), diagram(), Spacer(1, 6),
             Paragraph("The client starts the server as a subprocess and exchanges MCP JSON-RPC messages over stdin/stdout. "
                       "<b>server.py</b> only registers tools: each tool's input schema is generated from the same Pydantic model "
                       "the business logic validates with. The business logic in <b>mcp_server/tools/</b> runs parameterized SQL "
                       "through psycopg 3 on the database named by <b>DATABASE_URL</b>; writes run in transactions.", body),
             Spacer(1, 6), Paragraph("2. Conventions", h2)]
    for t in ["Successful calls return a JSON object (MCP structuredContent).",
              "Failures return an MCP error result whose text is <i>Error executing tool &lt;name&gt;: {json}</i> with "
              "<b>code</b>, <b>message</b>, <b>details</b>. Codes: invalid_input, not_found, conflict, transition_not_allowed, "
              "authorization_failed, unsupported_filter, database_unavailable, internal_error. Schema violations "
              "(e.g. limit=0) are reported by the SDK with the Pydantic message.",
              "Connection errors never include the connection string or the driver's message.",
              "Missing data is returned as null or 'not recorded' and is never estimated, except deadlines explicitly labelled 'estimated'.",
              "Data source: programs/universities imported from StudyQA (an aggregator). Requirements and deadlines must be "
              "confirmed on official university pages.",
              "Sensitive status changes (submitted, withdrawn, rejected, enrolled) need prepare -> explicit student approval -> "
              "confirm with a one-time code. Nothing is ever sent to a university."]:
        story.append(Paragraph("&bull; " + t, body))
    story.append(Spacer(1, 6))
    story.append(Paragraph("3. Database tables", h2))
    tbl = [["Table", "Origin", "Used for"],
           ["universities, programs", "existing", "program data (read only)"],
           ["students", "existing + nullable columns gpa_scale, ielts_score, toefl_score, desired_degree, updated_at", "student profiles"],
           ["applications", "existing + status CHECK, deadline_source_url / _verified_at / _verified_by", "applications"],
           ["application_status_history", "migration 001", "every status change"],
           ["application_documents", "migration 001", "document tracking"],
           ["pending_actions", "migration 001", "prepared sensitive actions (hashed codes)"],
           ["schema_migrations", "db/migrate.py", "applied migration versions"]]
    story.append(Table([[Paragraph(esc(c), small) for c in r] for r in tbl], colWidths=[4 * cm, 8 * cm, 5 * cm],
                       style=TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EAED")),
                                         ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")])))
    story.append(PageBreak())
    story.append(Paragraph("4. Tools", h1))

    for n, t in enumerate(tools, 1):
        info = INFO.get(t.name) or {"purpose": " ".join((t.description or "").split()), "rules": ["Unknown parameters are rejected."], "tables": "see the tool module in mcp_server/tools"}
        props = t.input_schema.get("properties", {})
        req = set(t.input_schema.get("required", []))
        part = [Paragraph(f"4.{n} {t.name}", h2), Paragraph("<b>Purpose.</b> " + esc(info["purpose"]), body),
                Paragraph("<b>Tables accessed.</b> " + esc(info["tables"]), body), Paragraph("Parameters", h3)]
        rows = [["Name", "Type", "Required", "Description / constraints"]]
        for pname, s in props.items():
            desc = s.get("description") or ""
            cons = constraints(s)
            default = "" if pname in req else f" Default: {json.dumps(s.get('default'))}."
            text = desc.rstrip(".") + "." if desc else ""
            rows.append([pname, type_of(s), "yes" if pname in req else "no", (text + (f" [{cons}]" if cons else "") + default).strip()])
        story.extend(part)
        story.append(Table([[Paragraph(esc(c), small) for c in r] for r in rows],
                           colWidths=[3.4 * cm, 3.6 * cm, 1.5 * cm, 8.5 * cm], repeatRows=1,
                           style=TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EAED")),
                                             ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")])))
        nested = t.input_schema.get("$defs", {})
        for dname, dschema in nested.items():
            story.append(Paragraph(f"Nested object {esc(dname)}: " + esc(", ".join(
                f"{k} ({type_of(v)})" for k, v in dschema.get("properties", {}).items())), small))
        story.append(Paragraph("Validation rules", h3))
        story.extend(Paragraph("&bull; " + esc(r), body) for r in info["rules"])
        if t.name in examples:
            args, out = examples[t.name]
            story.append(KeepTogether([Paragraph("Example input", h3),
                                       Preformatted(json.dumps(args, indent=2, ensure_ascii=False), code)]))
            story.append(Paragraph("Example output (real call, lists shortened)", h3))
            story.append(Preformatted(json.dumps(out, indent=1, ensure_ascii=False), code, maxLineLength=120))
        story.append(Spacer(1, 10))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(2 * cm, 1.2 * cm, "Master Admission System - MCP Tools Documentation")
        canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                      title="Master Admission System - MCP Tools Documentation", author="Master Admission System").build(
        story, onFirstPage=footer, onLaterPages=footer)
    print(f"wrote {OUT} ({len(tools)} tools, {len(examples)} examples)")


if __name__ == "__main__":
    build()
