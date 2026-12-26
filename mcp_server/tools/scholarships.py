"""scholarship_search and scholarship_match: source-backed scholarships and per-condition matching.

A condition is met or not met only when the student's profile and the published rule can be compared
directly. Everything else is "unknown" and is returned with the official wording for a person to judge.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..countries import country_code, country_name
from ..db import get_connection
from ..errors import InvalidInput, NotFound
from ..normalization import degree_from_title, normalize_country, normalize_degree_level
from .eligibility import _student_from_profile

ConditionStatus = Literal["met", "not_met", "unknown"]
Verdict = Literal["not_eligible", "check_needed", "listed_conditions_met"]
NOTES = ["Meeting the listed conditions does not guarantee an award.",
         "Confirm the conditions and dates on the official page before applying."]
_COLUMNS = """s.scholarship_id, s.name, s.provider, s.coverage, s.amount, s.currency, s.amount_period, s.study_countries, s.study_levels,
    s.cycle, s.cycle_status, s.opens_on, s.application_deadline, s.deadline_note, s.note, s.eligibility, s.conditions, s.evidence,
    s.verification_status, s.confirmed_by, s.confirmed_on, s.last_verified_at, s.source_url, s.application_url"""


class ScholarshipSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    study_country: str | None = Field(None, description="Where the student wants to study, e.g. 'Germany', 'UK'.")
    nationality: str | None = Field(None, description="The student's nationality. Hides scholarships closed to it.")
    degree_level: str | None = Field(None, description="e.g. 'Master', 'PhD'.")
    query: str | None = Field(None, max_length=80, description="Part of the scholarship or provider name, e.g. 'Chevening'.")
    include_closed: bool = Field(False, description="Also return scholarships whose current cycle is closed.")
    limit: int = Field(10, ge=1, le=30)


class ScholarshipMatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: int | None = Field(None, gt=0, description="Use a stored student profile")
    profile: dict[str, Any] | None = Field(None, description="Or pass profile fields inline (same names as profile_extraction)")
    scholarship_ids: list[int] | None = Field(None, min_length=1, max_length=10, description="Only these scholarships. Omit to check all.")
    study_country: str | None = Field(None, description="Where the student wants to study, e.g. 'Germany', 'UK'.")
    program_id: int | None = Field(None, gt=0, description="Only scholarships that can be used for this program.")
    include_closed: bool = Field(False, description="Also match scholarships whose current cycle is closed.")
    limit: int = Field(5, ge=1, le=20)

    @model_validator(mode="after")
    def _one_source(self):
        if (self.student_id is None) == (self.profile is None):
            raise ValueError("provide exactly one of student_id or profile")
        return self


class Scholarship(BaseModel):
    scholarship_id: int
    name: str
    provider: str | None
    study_countries: list[str]
    study_levels: list[str]
    coverage: str | None
    amount: float | None
    currency: str | None
    amount_period: str | None
    cycle: str | None
    application_state: Literal["closed", "not_open_yet", "deadline_ahead", "rolling", "check_source"]
    opens_on: date | None
    application_deadline: date | None
    deadline_note: str | None
    note: str | None
    condition_labels: list[str]
    human_confirmed: bool
    source_checked_on: date | None
    official_url: str | None


class ConditionResult(BaseModel):
    condition: str
    status: ConditionStatus
    student_value: Any = None
    explanation: str
    excerpt: str | None
    official_url: str | None


class ScholarshipMatch(Scholarship):
    verdict: Verdict
    conditions: list[ConditionResult]


class SearchResult(BaseModel):
    total_matches: int
    scholarships: list[Scholarship]
    closed_hidden: int
    applied_filters: dict[str, Any]
    notes: list[str]


class MatchResult(BaseModel):
    student_id: int | None
    total_checked: int
    matches: list[ScholarshipMatch]
    not_eligible: list[dict[str, Any]]
    closed_hidden: int
    missing_information: list[str]
    applied_filters: dict[str, Any]
    notes: list[str]


def application_state(row: dict, today: date) -> str:
    deadline, opens = row["application_deadline"], row["opens_on"]
    if row["cycle_status"] == "closed" or (deadline and deadline < today):
        return "closed"
    if opens and opens > today:
        return "not_open_yet"
    if row["cycle_status"] == "upcoming":
        return "not_open_yet"
    if deadline:
        return "deadline_ahead"
    return "rolling" if row["cycle_status"] == "rolling" else "check_source"


_ORDER = {"deadline_ahead": 0, "rolling": 1, "not_open_yet": 2, "check_source": 3, "closed": 4}


def _public(row: dict, today: date) -> dict:
    conditions = row["conditions"] or []
    checked = row["last_verified_at"]
    return {k: row[k] for k in Scholarship.model_fields if k in row} | {
        "amount": float(row["amount"]) if row["amount"] is not None else None,
        "application_state": application_state(row, today), "condition_labels": [c["label"] for c in conditions],
        "human_confirmed": row["verification_status"] == "human_confirmed",
        "source_checked_on": checked.date() if checked else None, "official_url": row["application_url"] or row["source_url"]}


def _country(value: str | None, field: str) -> str | None:
    if value is None or not value.strip():
        return None
    code = normalize_country(value) or country_code(value)
    if code is None:
        raise InvalidInput(f"{field} '{value}' is not a recognised country.", field=field)
    return code


def _rows(country: str | None, today: date, *, level: str | None = None, query: str | None = None, ids: list[int] | None = None) -> list[dict]:
    where, args = [], []
    if country:  # an empty list means that the source does not restrict the country of study
        where.append("(%s = ANY(s.study_countries) OR s.study_countries = '{}')")
        args.append(country)
    if level:
        where.append("(%s = ANY(s.study_levels) OR s.study_levels = '{}')")
        args.append(level)
    if query:
        where.append("(s.name ILIKE %s OR s.provider ILIKE %s)")
        pattern = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        args += [pattern, pattern]
    if ids:
        where.append("s.scholarship_id = ANY(%s)")
        args.append(ids)
    with get_connection() as conn:
        rows = conn.execute(f"SELECT {_COLUMNS} FROM scholarships s" + (" WHERE " + " AND ".join(where) if where else ""), args).fetchall()
    return sorted(rows, key=lambda r: (_ORDER[application_state(r, today)], r["application_deadline"] or date.max, r["name"]))


def for_program(conn, program_id: int) -> list[dict]:
    """Scholarships of this program or its university, then the general ones for its country and level.

    A scholarship of another university is never returned, also when that university is not in the catalogue."""
    return conn.execute("""SELECT s.scholarship_id, s.name, (s.scope = 'university') AS own_university
        FROM scholarships s, programs p JOIN universities u USING (university_id)
        WHERE p.program_id = %s AND (s.program_id = p.program_id
            OR s.program_id IS NULL AND s.university_id = p.university_id
            OR s.scope = 'general' AND (u.country = ANY(s.study_countries) OR s.study_countries = '{}'))
          AND (s.study_levels = '{}' OR p.degree_level IS NULL OR lower(p.degree_level) = ANY(SELECT lower(l) FROM unnest(s.study_levels) l))
        ORDER BY own_university DESC, s.name""", (program_id,)).fetchall()


def _split_closed(rows: list[dict], include_closed: bool, today: date) -> tuple[list[dict], int]:
    if include_closed:
        return rows, 0
    kept = [r for r in rows if application_state(r, today) != "closed"]
    return kept, len(rows) - len(kept)


def search_scholarships(params: ScholarshipSearchInput) -> SearchResult:
    today = date.today()
    country, nationality = _country(params.study_country, "study_country"), _country(params.nationality, "nationality")
    level = None
    if params.degree_level:
        level = normalize_degree_level(params.degree_level)
        if level is None:
            raise InvalidInput(f"degree_level '{params.degree_level}' is not recognised.", field="degree_level")
    rows = _rows(country, today, level=level, query=params.query)
    if nationality:
        rows = [r for r in rows if all(_evaluate(c, {"nationality": nationality}).status != "not_met"
                                       for c in r["conditions"] if c["kind"] in _NATIONALITY)]
    everything = rows
    rows, closed = _split_closed(rows, params.include_closed, today)
    only_closed = bool(params.query and closed and not rows)
    if only_closed:   # a scholarship asked for by name: "closed" is the answer, hiding it leaves nothing to answer from
        rows, closed = everything, 0
    filters = {"study_country": country, "nationality": nationality, "degree_level": level, "query": params.query}
    notes = list(NOTES)
    if only_closed:
        notes.insert(0, "The current cycle of every scholarship found is closed. No application is possible now.")
    if closed:
        notes.insert(0, f"{closed} matching scholarship(s) are hidden because the current cycle is closed.")
    return SearchResult(total_matches=len(rows), scholarships=[Scholarship(**_public(r, today)) for r in rows[:params.limit]],
                        closed_hidden=closed, applied_filters={k: v for k, v in filters.items() if v}, notes=notes)


_NATIONALITY = {"nationality", "not_nationality", "nationality_or_residence", "nationality_examples"}


def _evaluate(c: dict, s: dict) -> ConditionResult:
    def result(status: ConditionStatus, why: str, value: Any = None) -> ConditionResult:
        return ConditionResult(condition=c["label"], status=status, student_value=value, explanation=why,
                               excerpt=c.get("excerpt"), official_url=c.get("source_url"))

    kind = c["kind"]
    if kind in _NATIONALITY:
        raw = s.get("nationality")
        code = country_code(raw)
        if code is None:
            return result("unknown", f"The nationality '{raw}' was not recognised." if raw else "Your nationality is not recorded.", raw)
        name = country_name(code)
        if kind == "not_nationality":
            return result("not_met", f"{name} nationals cannot apply.", code) if code in c["none_of"] else \
                result("met", f"The recorded nationality is {name}. A second nationality could change this.", code)
        if code in c["any_of"]:
            return result("met", f"{name} is on the published list.", code)
        if kind == "nationality":
            return result("not_met", f"{name} is not on the published list of eligible countries.", code)
        return result("unknown", f"{name} is not named, but the page allows other routes or gives only examples.", code)
    if kind == "completed_bachelor":
        degree, year = s.get("bachelor_degree"), s.get("graduation_year")
        if not degree:
            return result("unknown", "Your Bachelor's degree is not recorded.")
        if degree_from_title(degree) not in (None, "Bachelor", "Master"):
            return result("unknown", "The recorded degree does not look like a Bachelor's.", degree)
        if year is None or year > date.today().year:
            return result("unknown", "Completion of the degree is not confirmed by a past graduation year.", degree)
        return result("met", f"Bachelor's degree recorded, graduated {year}.", degree)
    if kind == "english":
        scores = {"IELTS": (s.get("ielts_score"), c.get("ielts")), "TOEFL iBT": (s.get("toefl_score"), c.get("toefl"))}
        compared = {n: (float(v), m) for n, (v, m) in scores.items() if v is not None and m is not None}
        value = {n: v for n, (v, _) in compared.items()} or None
        need = " or ".join(f"{n} {m:g}" for n, (_, m) in scores.items() if m is not None)
        if any(v >= m for v, m in compared.values()):
            return result("met", f"A recorded score reaches the minimum ({need}).", value)
        extra = f" {c['other_tests']}." if c.get("other_tests") else ""
        return result("not_met", f"The recorded score is below the minimum ({need}).{extra}", value) if compared else \
            result("unknown", f"No IELTS or TOEFL score is recorded. The minimum is {need}.{extra}")
    return result("unknown", "This needs your own check against the official wording.")


def _verdict(results: list[ConditionResult]) -> Verdict:
    statuses = {r.status for r in results}
    return "not_eligible" if "not_met" in statuses else "check_needed" if "unknown" in statuses or not results else "listed_conditions_met"


def _conditions(row: dict) -> list[dict]:
    if row["conditions"]:
        return row["conditions"]
    return [{"kind": "manual", "label": "Provider's eligibility text", "excerpt": (row["eligibility"] or "")[:400] or None,
             "source_url": row["source_url"]}]


def match_scholarships(params: ScholarshipMatchInput) -> MatchResult:
    today, notes = date.today(), list(NOTES)
    if params.student_id is not None:
        with get_connection() as conn:
            student = conn.execute("""SELECT nationality, bachelor_degree, graduation_year, ielts_score, toefl_score, preferred_countries
                                      FROM students WHERE student_id = %s""", (params.student_id,)).fetchone()
        if student is None:
            raise NotFound(f"Student {params.student_id} does not exist.", student_id=params.student_id)
    else:
        student, ignored = _student_from_profile(params.profile or {})
        notes += ignored
    country = _country(params.study_country, "study_country")
    usable = None
    if params.program_id is not None:
        with get_connection() as conn:
            if conn.execute("SELECT 1 FROM programs WHERE program_id = %s", (params.program_id,)).fetchone() is None:
                raise NotFound(f"Program {params.program_id} does not exist.", program_id=params.program_id)
            usable = [r["scholarship_id"] for r in for_program(conn, params.program_id)]
    rows = _rows(country, today, ids=params.scholarship_ids)
    if usable is not None:
        rows = sorted((r for r in rows if r["scholarship_id"] in usable), key=lambda r: usable.index(r["scholarship_id"]))
    if params.scholarship_ids and (absent := sorted(set(params.scholarship_ids) - {r["scholarship_id"] for r in rows})):
        raise NotFound(f"Scholarship(s) {absent} do not exist for this request.", scholarship_ids=absent)
    # A scholarship that the student named is always assessed, even when its cycle is closed.
    rows, closed = _split_closed(rows, params.include_closed or bool(params.scholarship_ids), today)
    preferred = set(student.get("preferred_countries") or [])
    checked = []
    for position, row in enumerate(rows):
        results = [_evaluate(c, student) for c in _conditions(row)]
        met = sum(r.status == "met" for r in results)
        near = bool(preferred & set(row["study_countries"])) if not country else False
        checked.append(((not near, -met, position), ScholarshipMatch(**_public(row, today), verdict=_verdict(results), conditions=results)))
    matches = [m for _, m in sorted(checked, key=lambda x: x[0])]
    rejected = [m for m in matches if m.verdict == "not_eligible"]
    if params.scholarship_ids:
        shown = matches
    else:
        shown = [m for m in matches if m.verdict != "not_eligible"]
    missing = [label for label, value in (("nationality", student.get("nationality")), ("bachelor_degree", student.get("bachelor_degree")),
                                          ("graduation_year", student.get("graduation_year")),
                                          ("ielts_score or toefl_score", student.get("ielts_score") or student.get("toefl_score"))) if not value]
    if closed:
        notes.insert(0, f"{closed} scholarship(s) were not checked because the current cycle is closed.")
    return MatchResult(
        student_id=params.student_id, total_checked=len(matches), matches=shown[:params.limit],
        not_eligible=[{"scholarship_id": m.scholarship_id, "name": m.name,
                       "reasons": [f"{r.condition}: {r.explanation}" for r in m.conditions if r.status == "not_met"]} for m in rejected],
        closed_hidden=closed, missing_information=missing, applied_filters={"study_country": country} if country else {}, notes=notes)
