"""eligibility: compare a student's data with what the database says about a program.

programs.requirements is free text. Only explicitly stated IELTS / TOEFL minimum scores are
evaluated as pass/fail; everything else that cannot be read reliably becomes needs_review.
Missing student data never produces not_eligible on its own.
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..costs import read_costs, tuition_text, yearly
from ..db import get_connection
from ..errors import InvalidInput, NotFound
from ..normalization import degree_from_title, languages_in
from .. import readiness
from .profile_extraction import PROFILE_FIELDS, StudentProfileInput, extract_profile

Status = Literal["met", "not_met", "needs_review", "not_specified"]
Overall = Literal["eligible", "not_eligible", "needs_review"]

_IELTS = re.compile(r"\bIELTS\b[^0-9\n]{0,40}?(\d(?:[.,]\d)?)(?!\d)", re.I)
_TOEFL = re.compile(r"\bTOEFL\b[^0-9\n]{0,40}?(\d{2,3})(?!\d)", re.I)
_GPA = re.compile(r"\bGPA\b|grade point|minimum grade|overall grade|\bfirst[- ]class\b|\b2[:.]1\b|upper second", re.I)
_BACHELOR = re.compile(r"bachelor|undergraduate degree|first degree|\bBSc\b|\bB\.Sc\b", re.I)
_GERMAN = re.compile(r"\bTestDaF\b|\bDSH\b|\bGoethe\b|German (language )?(proficiency|skills|certificate)", re.I)


class EligibilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    program_id: int = Field(..., gt=0)
    student_id: int | None = Field(None, gt=0, description="Use a stored student profile")
    profile: dict[str, Any] | None = Field(None, description="Or pass profile fields inline (same names as profile_extraction)")

    @model_validator(mode="after")
    def _one_source(self):
        if (self.student_id is None) == (self.profile is None):
            raise ValueError("provide exactly one of student_id or profile")
        return self


class Criterion(BaseModel):
    criterion: str
    status: Status
    affects_eligibility: bool
    requirement: str | None = Field(description="What the database states (with evidence text when parsed)")
    student_value: Any = None
    explanation: str


class EligibilityResult(BaseModel):
    program: dict[str, Any]
    student_id: int | None
    overall: Overall
    criteria: list[Criterion]
    missing_information: list[str]
    caveats: list[str]
    research_observations: list[dict] = Field(default_factory=list)
    availability_evidence: dict | None = None
    readiness: dict | None = Field(None, description="Documents, missing information and next steps, from the verified requirements")


def _evidence(text: str, m: re.Match) -> str:
    start = text.rfind("\n", 0, m.start()) + 1
    end = text.find("\n", m.end())
    return text[start:end if end != -1 else None].strip()[:200]


def _parse_score(rx: re.Pattern, text: str, lo: float, hi: float) -> tuple[float, str] | None:
    for m in rx.finditer(text):
        val = float(m.group(1).replace(",", "."))
        if lo <= val <= hi:
            return val, _evidence(text, m)
    return None


def _student_from_profile(raw: dict) -> tuple[dict, list[str]]:
    unknown = set(raw) - set(PROFILE_FIELDS)
    if unknown:
        raise InvalidInput(f"Unknown profile fields: {sorted(unknown)}", allowed=PROFILE_FIELDS)
    res = extract_profile(StudentProfileInput(**raw, save=False))
    notes = [f"profile field '{i.field}' ignored: {i.reason}" for i in res.invalid_fields]
    student = {k: (Decimal(str(v)) if k in {"gpa", "gpa_scale", "ielts_score", "max_budget"} and v is not None else v)
               for k, v in res.profile.items()}
    return student, notes


def check_eligibility(params: EligibilityInput) -> EligibilityResult:
    with get_connection() as conn:
        prog = conn.execute(
            """SELECT p.program_id, p.name, p.field, p.degree_level, p.language, p.requirements, p.tuition_amount,
                      p.tuition_currency, p.application_deadline, p.program_url, p.source_url,
                      u.name AS university, u.country
               FROM programs p JOIN universities u USING (university_id) WHERE p.program_id = %s""",
            (params.program_id,)).fetchone()
        if prog is None:
            raise NotFound(f"Program {params.program_id} does not exist.", program_id=params.program_id)
        prog = dict(prog) | {"costs": read_costs(conn, [params.program_id]).get(params.program_id)}
        caveats: list[str] = []
        if params.student_id is not None:
            student = conn.execute(f"SELECT {', '.join(PROFILE_FIELDS)} FROM students WHERE student_id = %s",
                                   (params.student_id,)).fetchone()
            if student is None:
                raise NotFound(f"Student {params.student_id} does not exist.", student_id=params.student_id)
        else:
            student, notes = _student_from_profile(params.profile or {})
            caveats.extend(notes)
        from ..research_observations import read_observations
        ready = readiness.evaluate(conn, params.program_id, dict(student), params.student_id)
        if ready:   # an unverified older fee or requirement text must not decide anything
            prog |= {"review_status": ready["program_status"]} | ({} if prog["costs"] else {"tuition_amount": None})
            prog["application_deadline"] = next((date.fromisoformat(d["closes_on"]) for d in ready["deadlines"] if d["open"]), None)
        observations = read_observations(conn, [params.program_id]).get(params.program_id, [])
        from research_engine.program_availability import read_availability
        availability = read_availability(conn,[params.program_id]).get(params.program_id)
    result = _structured(prog, dict(student), params.student_id, caveats, ready) if ready else _evaluate(prog, dict(student), params.student_id, caveats)
    result.research_observations = observations
    if availability:
        result.availability_evidence = availability
        result.overall = 'needs_review'
        result.caveats.append('An official programme closure notice was retrieved; check availability before applying.')
    if observations and not (ready and ready["complete"]):
        result.caveats.append('Automated structured research may contain additional conditional requirements; review before making an eligibility decision.')
        if result.overall == 'eligible':
            result.overall = 'needs_review'
    return result


_CRITERION = {"degree": "prior_degree", "field": "academic_background", "excluded_field": "academic_background", "gpa": "gpa", "ielts": "english_language",
              "toefl": "english_language", "english_level": "english_language", "english_proof": "english_language", "german_level": "german_language"}
_PROFILE_FIELD = {"degree": "bachelor_degree", "field": "bachelor_field", "excluded_field": "bachelor_field", "ielts": "ielts_score or toefl_score",
                  "toefl": "ielts_score or toefl_score", "english_proof": "ielts_score or toefl_score"}


def _structured(prog: dict, s: dict, student_id: int | None, caveats: list[str], ready: dict) -> EligibilityResult:
    """The verdict from the verified requirements. Documents are reported in `readiness`: an upload never changes eligibility."""
    to_status = {"satisfied": "met", "not_satisfied": "not_met", "optional": "not_specified", "not_applicable": "not_specified"}
    values = {"gpa": {"gpa": _f(s.get("gpa")), "gpa_scale": _f(s.get("gpa_scale"))}, "degree": s.get("bachelor_degree"), "field": s.get("bachelor_field"),
              "ielts": _f(s.get("ielts_score")), "toefl": s.get("toefl_score"), "english_level": s.get("english_level"), "german_level": s.get("german_level")}
    criteria, missing = [], set()
    for i in ready["items"]:
        if i["category"] not in ("academic", "language"):
            continue
        criteria.append(Criterion(criterion=_CRITERION.get(i["kind"], "other_requirement"), status=to_status.get(i["status"], "needs_review"),
                                  affects_eligibility=i["status"] not in ("optional", "conditional", "not_applicable"), requirement=i["requirement"],
                                  student_value=values.get(i["kind"]), explanation=i["explanation"]))
        if i["status"] == "missing_information":
            missing.add(_PROFILE_FIELD.get(i["kind"], "gpa_scale" if i["kind"] == "gpa" and s.get("gpa") is not None else i["kind"]))
    if not criteria:
        criteria.append(Criterion(criterion="official_requirements", status="needs_review", affects_eligibility=True, requirement=None,
                                  explanation="We have no verified requirements for this program, so it cannot be judged."))
    criteria.append(_budget(prog, s))
    due = next((d for d in ready["deadlines"] if d["open"]), None)
    criteria.append(Criterion(criterion="deadline", affects_eligibility=False, status="met" if due else "not_specified", requirement=due and due["closes_on"],
                              explanation=("The official page gives this deadline" + ("." if due["year_stated"] else " without a year; this is its next date."))
                              if due else "We have no current official deadline. Check the official page."))
    summary = ready["summary"]
    return EligibilityResult(
        program={"program_id": prog["program_id"], "name": prog["name"], "university": prog["university"], "country": prog["country"],
                 "degree_level": prog["degree_level"], "program_url": ready["official_url"] or prog["program_url"]},
        student_id=student_id, overall=summary["overall"], criteria=criteria, missing_information=sorted(missing), caveats=caveats + ready["notes"],
        readiness={k: summary[k] for k in ("academic", "language", "documents", "additional", "missing_documents", "to_verify", "outstanding")}
        | {"requirements_status": ready["requirements_status"], "next_steps": [x["label"] for x in summary["next_steps"]]})


def _evaluate(prog: dict, s: dict, student_id: int | None, caveats: list[str]) -> EligibilityResult:
    req = prog["requirements"] or ""
    criteria: list[Criterion] = []
    missing: list[str] = []
    level = (prog["degree_level"] or "").strip().lower()

    # 1. Prior degree --------------------------------------------------------------
    if level in {"master", "mba"}:
        if not s.get("bachelor_degree"):
            missing.append("bachelor_degree")
            criteria.append(Criterion(criterion="prior_degree", status="needs_review", affects_eligibility=True,
                                      requirement="A Master's program requires a completed Bachelor's degree",
                                      explanation="The student's Bachelor's degree is not recorded."))
        else:
            deg_level = degree_from_title(s["bachelor_degree"])
            gy = s.get("graduation_year")
            if deg_level not in (None, "Bachelor") and deg_level != "Master":
                status, why = "needs_review", f"The recorded degree looks like a {deg_level}, not a Bachelor's."
            elif gy is not None and gy > date.today().year:
                status, why = "needs_review", f"Graduation is expected in {gy}; admission may be conditional."
            elif gy is None:
                status, why = "met", "Bachelor's degree recorded (graduation year unknown)."
            else:
                status, why = "met", f"Bachelor's degree recorded, graduated {gy}."
            criteria.append(Criterion(criterion="prior_degree", status=status, affects_eligibility=True,
                                      requirement="A Master's program requires a completed Bachelor's degree",
                                      student_value=s["bachelor_degree"], explanation=why))
    else:
        criteria.append(Criterion(criterion="prior_degree", status="needs_review", affects_eligibility=True,
                                  requirement=f"Program level: {prog['degree_level'] or 'not recorded'}",
                                  student_value=s.get("bachelor_degree"),
                                  explanation="Prior-degree rules are only evaluated for Master's programs."))

    # 2. Academic background ---------------------------------------------------------
    bm = _BACHELOR.search(req)
    field = s.get("bachelor_field")
    if not field:
        missing.append("bachelor_field")
        criteria.append(Criterion(criterion="academic_background", status="needs_review", affects_eligibility=True,
                                  requirement=_evidence(req, bm) if bm else (prog["field"] or None),
                                  explanation="The student's Bachelor's field is not recorded."))
    else:
        named = re.search(re.escape(field), req, re.I) or re.search(re.escape(field), prog["field"] or "", re.I)
        criteria.append(Criterion(
            criterion="academic_background", status="met" if named else "needs_review", affects_eligibility=True,
            requirement=_evidence(req, bm) if bm else (f"Program field: {prog['field']}" if prog["field"] else None),
            student_value=field,
            explanation=(f"'{field}' is named in the program's requirements/field." if named else
                         "The stored text does not name the student's field; a person must judge whether it is accepted.")))

    # 3. GPA / grades ------------------------------------------------------------------
    gm = _GPA.search(req)
    if gm:
        if s.get("gpa") is None:
            missing.append("gpa")
        elif s.get("gpa_scale") is None:
            missing.append("gpa_scale")
        criteria.append(Criterion(
            criterion="gpa", status="needs_review", affects_eligibility=True, requirement=_evidence(req, gm),
            student_value={"gpa": _f(s.get("gpa")), "gpa_scale": _f(s.get("gpa_scale"))},
            explanation="The grade requirement is free text and grading scales differ by country; it cannot be compared automatically."))
    else:
        criteria.append(Criterion(criterion="gpa", status="not_specified", affects_eligibility=True, requirement=None,
                                  student_value={"gpa": _f(s.get("gpa")), "gpa_scale": _f(s.get("gpa_scale"))},
                                  explanation="No grade requirement is recorded for this program (check the official page)."))

    # 4. Language of instruction ------------------------------------------------------
    langs = languages_in(prog["language"])
    ielts_req = _parse_score(_IELTS, req, 4.0, 9.0)
    toefl_req = _parse_score(_TOEFL, req, 30, 120)
    mentions_english = bool(re.search(r"\bIELTS\b|\bTOEFL\b|English", req, re.I))
    if "en" in langs or mentions_english:
        criteria.append(_english(s, ielts_req, toefl_req, mentions_english, missing))
    if "de" in langs or _GERMAN.search(req):
        gm2 = _GERMAN.search(req)
        criteria.append(Criterion(criterion="german_language", status="needs_review", affects_eligibility=True,
                                  requirement=_evidence(req, gm2) if gm2 else f"Language of instruction: {prog['language']}",
                                  explanation="German proficiency is not stored in student profiles."))
    if not langs and not mentions_english:
        criteria.append(Criterion(criterion="language", status="needs_review", affects_eligibility=True,
                                  requirement=None, explanation="Language of instruction is not recorded."))

    # 5. Non-eligibility information -----------------------------------------------------
    criteria.append(_budget(prog, s))
    dl = prog["application_deadline"]
    criteria.append(Criterion(
        criterion="deadline", affects_eligibility=False, requirement=dl.isoformat() if dl else None,
        status="not_specified" if dl is None else ("not_met" if dl < date.today() else "met"),
        explanation=("No deadline recorded." if dl is None else
                     ("The recorded deadline has passed." if dl < date.today() else "The recorded deadline has not passed.")
                     + " Deadlines come from an aggregator and must be confirmed on the official site.")))

    blocking = [c for c in criteria if c.affects_eligibility]
    overall: Overall = ("not_eligible" if any(c.status == "not_met" for c in blocking) else
                        "needs_review" if any(c.status == "needs_review" for c in blocking) else "eligible")
    caveats.append("Evaluated only against requirements stored in the database (source: "
                   f"{(prog['source_url'] or 'unknown').split('/')[2] if prog['source_url'] else 'unknown'}). "
                   "Confirm all requirements on the university's official page.")
    if req:
        caveats.append("The full requirements text may contain further conditions that were not machine-evaluated.")
    else:
        caveats.append("No requirements text is stored for this program.")
    return EligibilityResult(
        program={"program_id": prog["program_id"], "name": prog["name"], "university": prog["university"],
                 "country": prog["country"], "degree_level": prog["degree_level"], "program_url": prog["program_url"]},
        student_id=student_id, overall=overall, criteria=criteria, missing_information=sorted(set(missing)), caveats=caveats)


def _english(s, ielts_req, toefl_req, mentions_english, missing) -> Criterion:
    reqs = []
    if ielts_req:
        reqs.append(f"IELTS >= {ielts_req[0]} ({ielts_req[1]})")
    if toefl_req:
        reqs.append(f"TOEFL iBT >= {int(toefl_req[0])} ({toefl_req[1]})")
    requirement = "; ".join(reqs) or ("English proficiency is required (no minimum score stated)" if mentions_english
                                      else "Program is taught in English")
    ielts, toefl = s.get("ielts_score"), s.get("toefl_score")
    student_value = {"ielts_score": _f(ielts), "toefl_score": toefl, "english_level": s.get("english_level")}
    checks = []
    if ielts_req and ielts is not None:
        checks.append(("IELTS", float(ielts) >= ielts_req[0], float(ielts), ielts_req[0]))
    if toefl_req and toefl is not None:
        checks.append(("TOEFL", toefl >= toefl_req[0], toefl, toefl_req[0]))
    if any(ok for _, ok, _, _ in checks):
        t = next(c for c in checks if c[1])
        return Criterion(criterion="english_language", status="met", affects_eligibility=True, requirement=requirement,
                         student_value=student_value, explanation=f"{t[0]} {t[2]} meets the stated minimum {t[3]}.")
    if checks:
        detail = ", ".join(f"{n} {v} < {m}" for n, _, v, m in checks)
        return Criterion(criterion="english_language", status="not_met", affects_eligibility=True, requirement=requirement,
                         student_value=student_value,
                         explanation=f"Below the stated minimum ({detail}). Other accepted tests listed in the text were not evaluated.")
    if ielts is None and toefl is None:
        missing.append("ielts_score or toefl_score")
        why = "No IELTS or TOEFL score is recorded for the student."
    else:
        why = "The student's test does not match a minimum score stated in the requirements."
    return Criterion(criterion="english_language", status="needs_review", affects_eligibility=True,
                     requirement=requirement, student_value=student_value, explanation=why)


def _budget(prog, s) -> Criterion:
    amt, cur = prog["tuition_amount"], prog["tuition_currency"]
    budget, bcur = s.get("max_budget"), s.get("preferred_currency")
    req = f"{float(amt)} {cur} (period not recorded)" if amt is not None else None
    period = " (tuition period is not recorded)."
    if costs := prog.get("costs"):
        fee = yearly(costs, s.get("nationality"))
        req, period = tuition_text(prog, costs, s.get("nationality")), ", compared with the official tuition of one year. Living costs are not included."
        amt, cur = (Decimal(str(fee[0])), fee[1]) if fee else (None, None)
        if fee is None:
            return Criterion(criterion="budget", status="needs_review", affects_eligibility=False, requirement=req,
                             student_value=_f(budget), explanation="The fee cannot be compared with a yearly budget.")
    if amt is None:
        return Criterion(criterion="budget", status="not_specified", affects_eligibility=False, requirement=None,
                         student_value=_f(budget), explanation="Tuition is not recorded for this program.")
    if budget is None or bcur is None:
        return Criterion(criterion="budget", status="needs_review", affects_eligibility=False, requirement=req,
                         student_value=_f(budget), explanation="The student's budget or currency is not recorded.")
    if bcur != cur:
        return Criterion(criterion="budget", status="needs_review", affects_eligibility=False, requirement=req,
                         student_value=f"{float(budget)} {bcur}",
                         explanation="Different currencies; no exchange rates are stored, so they are not compared.")
    ok = Decimal(str(budget)) >= amt
    return Criterion(criterion="budget", status="met" if ok else "not_met", affects_eligibility=False, requirement=req,
                     student_value=f"{float(budget)} {bcur}",
                     explanation=("Within budget" if ok else "Above budget") + period)


def _f(v):
    return float(v) if v is not None else None
