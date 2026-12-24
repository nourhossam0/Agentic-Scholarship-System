"""Compare one student with the verified requirements of one program.

This is the only place where a requirement is judged. The program page, the eligibility tool and the assistant all use it.
Rules: a missing value never counts against the student, an uploaded file only proves that the file exists, and a grade is
compared only on the same scale.
"""
from __future__ import annotations

import re
from datetime import date

from .costs import groups_for
from .countries import country_code
from .errors import NotFound
from .normalization import degree_from_title

DOCUMENT_TYPES = {
    "transcript": "academic transcript", "degree_certificate": "degree certificate", "cv": "CV", "language_certificate": "language certificate",
    "recommendation_letter": "recommendation letter", "motivation_letter": "motivation letter or statement of purpose", "passport": "passport or ID",
    "test_report": "test report (GRE, GMAT or similar)", "portfolio": "portfolio", "essay": "essay", "module_descriptions": "module descriptions",
    "work_certificate": "proof of work experience", "translation": "certified translation", "thesis": "thesis or thesis summary",
    "research_proposal": "research proposal", "country_document": "country-specific certificate (APS, VPD)", "other": "other document",
}
# Written for one program: a file saved for another program does not count.
PROGRAM_SPECIFIC = {"motivation_letter", "essay", "research_proposal"}
CEFR = ["A1", "A2", "B1", "B2", "C1", "C2"]
SATISFIED, NOT_SATISFIED = "satisfied", "not_satisfied"
STATUS_TEXT = {
    "satisfied": "Satisfied", "not_satisfied": "Not satisfied", "missing_document": "Document missing", "missing_information": "Add this to your profile",
    "uploaded": "Uploaded, not verified", "needs_review": "Needs a manual check", "conditional": "Applies only in some cases",
    "optional": "Optional", "not_applicable": "Does not apply to you",
}
PROGRAM_STATUS_TEXT = {
    "unresolved": "We could not confirm this program on an official page.", "closed": "This program takes no new students.",
    "duplicate": "This record is a duplicate of another program.", "wrong_level": "This record is not a master's program of its own.",
}
GAP_TEXT = {
    "partial": "The official page we read lists only some of the requirements.", "not_published": "The official page we read does not state the requirements.",
    "inaccessible": "The official page refuses automatic reading or did not open.", "extraction_failed": "We could not read the requirements on the official page.",
    "not_checked": "We have not checked the requirements.",
}
# Search shows only programs that we confirmed. A program without any review (a new import) stays visible.
VISIBLE = "(review.program_id IS NULL OR review.status = 'active')"
# The next official deadline of a reviewed program. The older catalogue date is used only for programs without a review.
DEADLINE_JOIN = """LEFT JOIN LATERAL (
    SELECT min(d.day) FILTER (WHERE d.day >= current_date) AS day FROM (
        SELECT CASE WHEN x.closes_on IS NOT NULL THEN x.closes_on
                    WHEN x.repeats_on >= to_char(current_date, 'MM-DD') THEN to_date(to_char(current_date, 'YYYY-') || x.repeats_on, 'YYYY-MM-DD')
                    ELSE to_date((extract(year FROM current_date)::int + 1) || '-' || x.repeats_on, 'YYYY-MM-DD') END AS day
        FROM program_deadlines x WHERE x.program_id = p.program_id AND x.applicant_group = ANY(%(groups)s)) d) due ON true"""
DEADLINE = "CASE WHEN review.program_id IS NULL THEN p.application_deadline ELSE due.day END"
_SAME_FIELD = [
    {"computer science", "informatics", "computing", "informatik", "cs", "computer sciences", "computer and information science"},
    {"software engineering", "software development"},
    {"computer engineering", "computer science and engineering", "computer systems engineering", "technical computer science"},
    {"information systems", "business informatics", "business information systems", "wirtschaftsinformatik"},
    {"information technology", "it"}, {"data science", "data analytics", "data analysis"},
    {"mathematics", "maths", "math", "applied mathematics"}, {"mechanical engineering", "mechatronics"},
    {"electrical engineering", "electronic engineering", "electronics", "electrical and electronic engineering"},
]


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^a-zäöüß0-9 ]", " ", text.lower().replace("&", " and ")).split())


def same_field(student: str, subject: str) -> bool:
    """True when the names mean the same subject, or the student's field contains the accepted subject as whole words."""
    a, b = _words(student), _words(subject)
    if not a or not b:
        return False
    names = {b} | next((group for group in _SAME_FIELD if b in group), set())
    return any(re.search(rf"\b{re.escape(n)}\b", a) for n in names)


def _level(value) -> int | None:
    text = str(value or "").strip().upper()
    return len(CEFR) if text == "NATIVE" else CEFR.index(text) if text in CEFR else None


def _num(value) -> float | None:
    return float(value) if value is not None else None


def _files(r: dict, documents: list[dict], program_id: int) -> list[dict]:
    found = []
    for d in documents:
        if d["document_type"] != r["document_type"] or d["status"] == "quarantined":
            continue
        if d["program_id"] not in (None, program_id):
            continue
        found.append(d)
    return found


def _judge(r: dict, s: dict, documents: list[dict], program_id: int) -> tuple[str, str]:
    """Status and explanation of one requirement that applies to the student."""
    kind = r["kind"]
    if kind == "document":
        label, need = DOCUMENT_TYPES.get(r["document_type"], r["document_type"]), r["quantity"]
        files = _files(r, documents, program_id)
        if len(files) < need:
            blocked = any(d["document_type"] == r["document_type"] and d["status"] == "quarantined" for d in documents)
            count = f"{len(files)} of {need} available. " if need > 1 else ""
            return "missing_document", count + ("The uploaded file was set aside because it contains instructions for the assistant."
                                                if blocked else f"Upload your {label}.")
        confirmed = [d for d in files if d["status"] == "confirmed"]
        note = " Check that it is written for this program." if r["document_type"] in PROGRAM_SPECIFIC and any(d["program_id"] is None for d in files) else ""
        if len(confirmed) >= need:
            return SATISFIED, f"Available and checked by you.{note}"
        return "uploaded", f"Available ({', '.join(d['file_name'] for d in files[:3])}). Its content has not been verified.{note}"
    if kind == "degree":
        if not s.get("bachelor_degree"):
            return "missing_information", "Your bachelor's degree is not in your profile."
        level, year = degree_from_title(s["bachelor_degree"]), s.get("graduation_year")
        if level not in (None, "Bachelor", "Master"):
            return "needs_review", f"The recorded degree looks like a {level}, not a bachelor's degree."
        if year and year > date.today().year:
            return "needs_review", f"You expect to graduate in {year}. Ask whether you may apply before that."
        return SATISFIED, f"Your profile lists {s['bachelor_degree']}."
    if kind in ("field", "excluded_field"):
        field = s.get("bachelor_field")
        if not field:
            return "missing_information", "Your field of study is not in your profile."
        match = next((x for x in r["subjects"] if same_field(field, x)), None)
        if kind == "excluded_field":
            return (NOT_SATISFIED, f"This program does not accept graduates of {match}.") if match else (SATISFIED, f"{field} is not an excluded subject.")
        if match:
            return SATISFIED, f"{field} matches the accepted subject {match}."
        return "needs_review", f"The official text does not name {field}. The university decides whether it is related enough."
    if kind == "gpa":
        gpa, scale = _num(s.get("gpa")), _num(s.get("gpa_scale"))
        if gpa is None:
            return "missing_information", "Your GPA is not in your profile."
        if r["min_value"] is None or r["scale"] is None:
            return "needs_review", "The official grade rule cannot be compared with your GPA automatically."
        if scale is None:
            return "missing_information", "The scale of your GPA is not in your profile."
        if scale != _num(r["scale"]):
            return "needs_review", f"Your GPA uses a scale of {scale:g}, the program uses {_num(r['scale']):g}. We do not convert grades."
        low = _num(r["min_value"])
        return (SATISFIED, f"Your GPA {gpa:g} meets the minimum of {low:g}.") if gpa >= low else \
            (NOT_SATISFIED, f"Your GPA {gpa:g} is below the minimum of {low:g}.")
    if kind == "ielts":
        score, lowest = _num(s.get("ielts_score")), _num(s.get("ielts_lowest"))
        if score is None:
            return "missing_information", "No IELTS score in your profile."
        if score < _num(r["min_value"]):
            return NOT_SATISFIED, f"Your IELTS {score:g} is below the minimum of {_num(r['min_value']):g}."
        part = _num(r["min_component"])
        if part is not None and lowest is None:
            return "needs_review", f"Your overall score is high enough. Add your lowest IELTS part score: each part needs at least {part:g}."
        if part is not None and lowest < part:
            return NOT_SATISFIED, f"Your lowest IELTS part score {lowest:g} is below the minimum of {part:g}."
        return SATISFIED, f"Your IELTS {score:g} meets the minimum of {_num(r['min_value']):g}."
    if kind == "toefl":
        score = _num(s.get("toefl_score"))
        if score is None:
            return "missing_information", "No TOEFL score in your profile."
        if r["scale"] is not None and _num(r["scale"]) != 120:
            return "needs_review", "The minimum uses the new TOEFL scale (1 to 6). Your profile holds the 0 to 120 scale."
        if score < _num(r["min_value"]):
            return NOT_SATISFIED, f"Your TOEFL {score:g} is below the minimum of {_num(r['min_value']):g}."
        if r["min_component"] is not None:
            return "needs_review", f"Your total is high enough. Each part also needs at least {_num(r['min_component']):g}, and your profile holds only the total."
        return SATISFIED, f"Your TOEFL {score:g} meets the minimum of {_num(r['min_value']):g}."
    if kind in ("english_level", "german_level"):
        name, mine = ("English", s.get("english_level")) if kind == "english_level" else ("German", s.get("german_level"))
        have, need = _level(mine), _level(r["level"])
        if have is None:
            return "missing_information", f"Your {name} level is not in your profile."
        if have >= need:
            return SATISFIED, f"Your profile says {name} {mine}. The university will ask for a certificate."
        return NOT_SATISFIED, f"Your profile says {name} {mine}, the minimum is {r['level']}."
    if kind == "english_proof":
        tests = [f"{n} {_num(s.get(k)):g}" for n, k in (("IELTS", "ielts_score"), ("TOEFL", "toefl_score")) if s.get(k) is not None]
        if not tests:
            return "missing_information", "No English test score in your profile."
        return "needs_review", f"Your profile lists {', '.join(tests)}. The page does not state a minimum score, so ask the university."
    if kind in ("credits", "subject"):
        if not any(d["document_type"] == "transcript" and d["status"] != "quarantined" for d in documents):
            return "needs_review", "Compare this with your transcript. We cannot count credits for you."
        return "needs_review", "Your transcript is available, but credits must be counted by you or the university."
    if kind == "experience":
        have = any(d["document_type"] in ("work_certificate", "cv") and d["status"] != "quarantined" for d in documents)
        return "needs_review", "Check this against your " + ("uploaded CV or work certificate." if have else "own work experience. Your profile does not store it.")
    if kind == "test":
        have = any(d["document_type"] == "test_report" and d["status"] != "quarantined" for d in documents)
        return ("needs_review", "A test report is uploaded. Compare its scores with the minimum.") if have else ("missing_document", "Upload your test report.")
    return "needs_review", "This step is part of the application. We cannot check it for you."


# The best result decides when several tests are accepted. A part score that is unknown is more useful to report than a failed alternative.
_BEST = [SATISFIED, "uploaded", "needs_review", NOT_SATISFIED, "missing_information", "missing_document"]


def _applies(r: dict, nationality: str | None) -> str:
    group = r["applicant_group"]
    if group != "all":
        if country_code(nationality) is None:
            return "conditional"
        if group not in groups_for(nationality):
            return "not_applicable"
    return {"optional": "optional", "conditional": "conditional"}.get(r["applies"], "mandatory")


def _action(status: str, r: dict) -> dict | None:
    if status == "missing_document":
        kind = r["document_type"] or "test_report"
        return {"type": "upload", "document_type": kind, "label": f"Upload your {DOCUMENT_TYPES[kind]}"}
    if status == "missing_information":
        field = {"degree": "bachelor_degree", "field": "bachelor_field", "excluded_field": "bachelor_field", "gpa": "gpa", "ielts": "ielts_score",
                 "toefl": "toefl_score", "english_level": "english_level", "german_level": "german_level", "english_proof": "ielts_score"}.get(r["kind"], "gpa")
        label = {"ielts": "Add your English test score", "toefl": "Add your English test score", "english_proof": "Add your English test score",
                 "gpa": "Add your GPA and its scale", "degree": "Add your bachelor's degree", "field": "Add your field of study",
                 "excluded_field": "Add your field of study", "english_level": "Add your English level", "german_level": "Add your German level"}.get(r["kind"], "Complete your profile")
        return {"type": "profile", "field": field, "label": label}
    if status == "needs_review" and r["kind"] == "ielts":
        return {"type": "profile", "field": "ielts_lowest", "label": "Add your lowest IELTS part score"}
    return None


def assess(program_id: int, requirements: list[dict], student: dict, documents: list[dict]) -> list[dict]:
    """One item per requirement; accepted alternatives become one item."""
    groups: dict[str, list[dict]] = {}
    for r in requirements:
        groups.setdefault(f"any:{r['any_of']}" if r["any_of"] else f"one:{r['requirement_id']}", []).append(r)
    items = []
    for rows in groups.values():
        judged = []
        for r in rows:
            applies = _applies(r, student.get("nationality"))
            if applies == "mandatory":
                status, why = _judge(r, student, documents, program_id)
            elif applies == "not_applicable":
                status, why = "not_applicable", "This rule is for another group of applicants."
            else:
                status = applies
                have = r["kind"] == "document" and len(_files(r, documents, program_id)) >= r["quantity"]
                why = (r["condition"] or "Depends on your nationality, which is not in your profile.") if applies == "conditional" else \
                    "Not required, but it may help your application."
                why += " You have already uploaded it." if have else ""
            judged.append((status, why, r))
        order = [*_BEST, "conditional", "optional", "not_applicable"]
        status, why, best = min(judged, key=lambda j: order.index(j[0]))
        if len(rows) > 1 and status == "missing_information":
            why = "Add one of these to your profile: " + ", ".join(dict.fromkeys(
                {"ielts": "IELTS score", "toefl": "TOEFL score", "english_level": "English level", "german_level": "German level"}.get(r["kind"], r["summary"]) for r in rows)) + "."
        items.append({
            "requirement_id": best["requirement_id"], "category": best["category"], "kind": best["kind"], "status": status, "status_text": STATUS_TEXT[status],
            "requirement": " or ".join(dict.fromkeys(r["summary"] for r in rows)), "explanation": why, "document_type": best["document_type"],
            "quantity": best["quantity"], "action": _action(status, best), "source_url": best["source_url"], "excerpt": best["excerpt"],
            "checked_on": best["checked_on"].isoformat() if hasattr(best["checked_on"], "isoformat") else best["checked_on"]})
    return items


def summarize(items: list[dict]) -> dict:
    """Counts of requirements that apply. Academic fit and complete documents are separate questions."""
    def count(categories: set[str], good: set[str]) -> dict:
        mine = [i for i in items if i["category"] in categories and i["status"] not in ("optional", "conditional", "not_applicable")]
        return {"required": len(mine), "done": sum(i["status"] in good for i in mine)}
    fit = [i for i in items if i["category"] in ("academic", "language") and i["status"] not in ("optional", "conditional", "not_applicable")]
    if any(i["status"] == NOT_SATISFIED for i in fit):
        overall = "not_eligible"
    elif fit and all(i["status"] == SATISFIED for i in fit):
        overall = "eligible"
    else:
        overall = "needs_review"
    pending = [i for i in items if i["status"] in ("missing_document", "missing_information", NOT_SATISFIED, "needs_review", "uploaded")]
    steps = {i["action"]["label"]: i["action"] for i in pending if i["action"]}
    return {
        "overall": overall,
        "academic": count({"academic"}, {SATISFIED}), "language": count({"language"}, {SATISFIED}),
        "documents": count({"document"}, {SATISFIED, "uploaded"}), "additional": count({"additional"}, {SATISFIED}),
        "not_satisfied": [i["requirement"] for i in pending if i["status"] == NOT_SATISFIED],
        "missing_documents": [DOCUMENT_TYPES[i["document_type"]] if i["document_type"] else i["requirement"] for i in pending if i["status"] == "missing_document"],
        "missing_information": [i["requirement"] for i in pending if i["status"] == "missing_information"],
        "to_verify": [i["requirement"] for i in pending if i["status"] in ("needs_review", "uploaded")],
        "outstanding": sum(i["status"] in ("missing_document", "missing_information", NOT_SATISFIED) for i in items),
        "next_steps": list(steps.values())[:6],
    }


def read_reviews(conn, program_ids: list[int]) -> dict[int, dict]:
    rows = conn.execute("SELECT * FROM program_reviews WHERE program_id = ANY(%s)", (program_ids,)).fetchall()
    return {r["program_id"]: dict(r) | {"checked_on": r["checked_on"].isoformat()} for r in rows}


def read_requirements(conn, program_ids: list[int]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for r in conn.execute("SELECT * FROM program_requirements WHERE program_id = ANY(%s) ORDER BY requirement_id", (program_ids,)).fetchall():
        out.setdefault(r["program_id"], []).append(dict(r))
    return out


def read_documents(conn, student_id: int) -> list[dict]:
    """Metadata only. The file content is never part of an assessment."""
    return [dict(r) for r in conn.execute(
        "SELECT document_id, program_id, document_type, file_name, status FROM student_documents WHERE student_id = %s ORDER BY document_id", (student_id,))]


def _next_date(repeats_on: str) -> date:
    month, day = map(int, repeats_on.split("-"))
    today = date.today()
    this_year = date(today.year, month, min(day, 28) if month == 2 else day)
    return this_year if this_year >= today else this_year.replace(year=today.year + 1)


def read_deadlines(conn, program_ids: list[int], nationality: str | None = None) -> dict[int, list[dict]]:
    """Official deadlines that apply. A deadline without a year on the page is given as its next date and marked so."""
    code, out = country_code(nationality), {}
    for r in conn.execute("SELECT * FROM program_deadlines WHERE program_id = ANY(%s) ORDER BY deadline_id", (program_ids,)).fetchall():
        if code and r["applicant_group"] not in groups_for(nationality):
            continue
        closes = r["closes_on"] or _next_date(r["repeats_on"])
        out.setdefault(r["program_id"], []).append({
            "intake": r["intake"], "applicant_group": r["applicant_group"], "opens_on": r["opens_on"].isoformat() if r["opens_on"] else None,
            "closes_on": closes.isoformat(), "year_stated": r["closes_on"] is not None, "open": closes >= date.today(), "note": r["note"],
            "source_url": r["source_url"], "excerpt": r["excerpt"], "checked_on": r["checked_on"].isoformat()})
    for rows in out.values():
        rows.sort(key=lambda d: (not d["open"], d["closes_on"]))
    return out


def evaluate(conn, program_id: int, student: dict, student_id: int | None) -> dict | None:
    """Everything the page and the assistant say about one student and one program. None when we never reviewed the program."""
    return evaluate_many(conn, [program_id], student, student_id).get(program_id)


def evaluate_many(conn, program_ids: list[int], student: dict, student_id: int | None) -> dict[int, dict]:
    reviews, rules = read_reviews(conn, program_ids), read_requirements(conn, program_ids)
    documents = read_documents(conn, student_id) if student_id else []
    deadlines = read_deadlines(conn, program_ids, student.get("nationality"))
    out = {}
    for pid, review in reviews.items():
        items = assess(pid, rules.get(pid, []), student, documents)
        summary = summarize(items)
        complete = review["requirements_status"] == "verified"
        if summary["overall"] == "eligible" and not complete:
            summary["overall"] = "needs_review"   # rules that we have not read may still exclude the student
        if review["status"] != "active":
            summary["overall"] = "needs_review"
        notes = [] if review["status"] == "active" else [f"{PROGRAM_STATUS_TEXT[review['status']]} {review['reason']}"]
        if not complete:
            notes.append(" ".join(filter(None, (GAP_TEXT[review["requirements_status"]], review["requirements_note"]))))
        out[pid] = {"program_status": review["status"], "requirements_status": review["requirements_status"], "complete": complete, "items": items,
                    "summary": summary, "deadlines": deadlines.get(pid, []), "official_url": review["official_url"], "checked_on": review["checked_on"],
                    "notes": notes + ["This compares your data with the published requirements. It is not a chance of admission."]}
    return out


def student_row(conn, student_id: int) -> dict:
    row = conn.execute("""SELECT nationality, bachelor_degree, bachelor_field, gpa, gpa_scale, graduation_year, english_level, german_level,
                                 ielts_score, ielts_lowest, toefl_score FROM students WHERE student_id = %s""", (student_id,)).fetchone()
    if row is None:
        raise NotFound(f"Student {student_id} does not exist.", student_id=student_id)
    return dict(row)
