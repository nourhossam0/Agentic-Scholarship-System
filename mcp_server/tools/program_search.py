"""program_search: filter programs joined with their university.

Schema used (verified): programs(program_id, university_id, name, field, degree_level, language,
duration_months, tuition_amount, tuition_currency, application_deadline, requirements, description,
program_url, source_url, last_verified_at), universities(university_id, name, country, city, website).
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..costs import AMOUNT, CURRENCY, JOIN, groups_for, read_costs, tuition_text
from ..countries import country_by_name, country_code
from ..db import get_connection
from ..errors import InvalidInput, UnsupportedFilter
from ..readiness import DEADLINE, DEADLINE_JOIN, VISIBLE
from ..normalization import (language_regex, languages_in, normalize_country, normalize_currency,
                             normalize_degree_level, normalize_language)


class ProgramSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: str | None = Field(None, description="Country name or ISO code, e.g. 'Germany', 'DE', 'UK'.")
    countries: list[str] | None = Field(None, description="Several countries at once, e.g. ['Germany', 'UK']. Do not combine with country.")
    university: str | None = Field(None, description="Part of the university name (case-insensitive).")
    field: str | None = Field(None, description="Academic field, matched against the program field and name, e.g. 'data science'.")
    degree_level: str | None = Field(None, description="e.g. 'Master', 'MSc', 'PhD'.")
    max_tuition: float | None = Field(None, gt=0, description="Upper limit for the tuition of one year, in tuition_currency.")
    tuition_currency: str | None = Field(None, description="ISO 4217 code (EUR, USD, GBP). Required with max_tuition.")
    include_unknown_tuition: bool = Field(False, description="With max_tuition: also return programs whose tuition is not recorded.")
    nationality: str | None = Field(None, description="Nationality, because fees can depend on it. Leave empty to use the saved profile.")
    student_id: int | None = Field(None, gt=0, description="Use the nationality of this stored student profile.")
    language: str | None = Field(None, description="Language of instruction: 'English', 'en', 'German', 'de', ...")
    study_mode: str | None = Field(None, description="Not stored in the database; giving it returns an unsupported_filter error.")
    deadline_after: date | None = Field(None, description="Only deadlines on or after this date (YYYY-MM-DD).")
    deadline_before: date | None = Field(None, description="Only deadlines on or before this date (YYYY-MM-DD).")
    include_unknown_deadline: bool = Field(False, description="With a deadline filter: also return programs without a recorded deadline.")
    sort_by: Literal["name", "tuition", "deadline", "university"] = "name"
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0)

    @field_validator("country", "university", "field", "degree_level", "tuition_currency", "nationality", "language", "study_mode")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    @model_validator(mode="after")
    def _check(self):
        if self.country and self.countries:
            raise ValueError("give either country or countries, not both")
        if self.max_tuition is not None and not self.tuition_currency:
            raise ValueError("tuition_currency is required with max_tuition (the database has no exchange rates)")
        if self.deadline_after and self.deadline_before and self.deadline_after > self.deadline_before:
            raise ValueError("deadline_after must be on or before deadline_before")
        return self


class UniversityInfo(BaseModel):
    university_id: int
    name: str
    country: str | None
    city: str | None
    website: str | None


class ProgramSummary(BaseModel):
    program_id: int
    name: str
    field: str | None
    degree_level: str | None
    languages: list[str] = Field(description="ISO 639-1 codes parsed from the stored language text")
    language_raw: str | None
    duration_months: float | None
    tuition_amount: float | None
    tuition_currency: str | None
    tuition_period: Literal["not_recorded"] = "not_recorded"
    tuition_text: str = Field(description="What to tell the student about the fee")
    costs: list[dict] = Field(default_factory=list, description="Official fee per group of applicants")
    application_deadline: date | None
    current_name: str | None = Field(None, description="The name the university uses now, when it changed")
    requirements_status: str | None = Field(None, description="How much of the official admission requirements we have")
    program_url: str | None
    source_url: str | None
    last_verified_at: str | None
    university: UniversityInfo
    research_available: bool = False
    availability_status: str | None = None


class ProgramSearchResult(BaseModel):
    total_matches: int
    returned: int
    offset: int
    programs: list[ProgramSummary]
    applied_filters: dict
    notes: list[str]
    covered_countries: list[str] | None = Field(None, description="Only when no requested country has any program: the countries that do.")


def _iso(value: str) -> str | None:
    return country_code(value) if re.fullmatch(r"[A-Za-z]{2}", value.strip()) else None


def _num(v: Decimal | None) -> float | None:
    return float(v) if v is not None else None


def _contains(value: str) -> str:
    # User-provided subjects and university names are literal substrings, including LIKE metacharacters.
    return "%" + value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def search_programs(params: ProgramSearchInput) -> ProgramSearchResult:
    if params.study_mode:
        raise UnsupportedFilter("study_mode cannot be filtered: the programs table has no study-mode column.",
                                filter="study_mode")
    where: list[str] = [VISIBLE]
    nationality = params.nationality
    if nationality is None and params.student_id is not None:
        with get_connection() as conn:
            row = conn.execute("SELECT nationality FROM students WHERE student_id = %s", (params.student_id,)).fetchone()
        nationality = row["nationality"] if row else None
    args: dict = {"groups": groups_for(nationality)}
    applied: dict = {}
    notes: list[str] = []

    if params.country:
        code = normalize_country(params.country) or country_by_name(params.country) or _iso(params.country)
        if not code:
            raise InvalidInput(f"Unknown country '{params.country}'. Use a country name or ISO code.", field="country")
        where.append("u.country = %(country)s")
        args["country"] = applied["country"] = code
    if params.countries:
        codes = []
        for name in params.countries:
            code = normalize_country(name) or country_by_name(name) or _iso(name)
            if not code:
                raise InvalidInput(f"Unknown country '{name}'. Use a country name or ISO code.", field="countries")
            if code not in codes:
                codes.append(code)
        where.append("u.country = ANY(%(countries)s)")
        args["countries"] = applied["countries"] = codes
    if params.university:
        where.append("u.name ILIKE %(university)s ESCAPE '!'")
        args["university"] = _contains(params.university)
        applied["university_contains"] = params.university
    if params.field:
        where.append("(p.field ILIKE %(field)s ESCAPE '!' OR p.name ILIKE %(field)s ESCAPE '!' OR review.current_name ILIKE %(field)s ESCAPE '!')")
        args["field"] = _contains(params.field)
        applied["field_contains"] = params.field
        notes.append("Field is matched against programs.field and the program name, because programs.field is empty for many programs.")
    if params.degree_level:
        level = normalize_degree_level(params.degree_level)
        if not level:
            raise InvalidInput(f"Unknown degree level '{params.degree_level}'.", field="degree_level")
        where.append("lower(p.degree_level) = lower(%(level)s)")
        args["level"] = applied["degree_level"] = level
    if params.language:
        code = normalize_language(params.language)
        if not code:
            raise InvalidInput(f"Unknown language '{params.language}'.", field="language")
        where.append("p.language ~* %(lang_re)s")
        args["lang_re"] = language_regex(code)
        applied["language"] = code
    if params.max_tuition is not None:
        cur = normalize_currency(params.tuition_currency or "")
        if not cur:
            raise InvalidInput(f"Invalid currency '{params.tuition_currency}'.", field="tuition_currency")
        cond = f"({CURRENCY} = %(cur)s AND {AMOUNT} <= %(max_tuition)s)"
        if params.include_unknown_tuition:
            cond = f"({cond} OR {AMOUNT} IS NULL)"
        where.append(cond)
        args.update(cur=cur, max_tuition=params.max_tuition)
        applied.update(max_tuition=params.max_tuition, tuition_currency=cur, include_unknown_tuition=params.include_unknown_tuition)
        notes.append("Tuition is compared only within the same currency, per year. Fees per credit, quarter or whole program are not "
                     "converted. Programs without a verified fee are left out.")
    elif params.tuition_currency:
        cur = normalize_currency(params.tuition_currency)
        if not cur:
            raise InvalidInput(f"Invalid currency '{params.tuition_currency}'.", field="tuition_currency")
        where.append(f"{CURRENCY} = %(cur)s")
        args["cur"] = applied["tuition_currency"] = cur
    if params.deadline_after or params.deadline_before:
        parts = []
        if params.deadline_after:
            parts.append(f"{DEADLINE} >= %(dl_after)s")
            args["dl_after"] = params.deadline_after
            applied["deadline_after"] = params.deadline_after.isoformat()
        if params.deadline_before:
            parts.append(f"{DEADLINE} <= %(dl_before)s")
            args["dl_before"] = params.deadline_before
            applied["deadline_before"] = params.deadline_before.isoformat()
        cond = "(" + " AND ".join(parts) + ")"
        if params.include_unknown_deadline:
            cond = f"({cond} OR {DEADLINE} IS NULL)"
        where.append(cond)
        applied["include_unknown_deadline"] = params.include_unknown_deadline

    order = {"name": "p.name", "tuition": f"{AMOUNT} NULLS LAST, p.name",
             "deadline": f"{DEADLINE} NULLS LAST, p.name", "university": "u.name, p.name"}[params.sort_by]
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    sql = f"""
        SELECT p.program_id, p.name, p.field, p.degree_level, p.language, p.duration_months, p.tuition_amount,
               p.tuition_currency, {DEADLINE} AS application_deadline, coalesce(review.official_url, p.program_url) AS program_url, p.source_url,
               review.status AS review_status, review.current_name, review.requirements_status, p.last_verified_at,
               u.university_id, u.name AS university_name, u.country, u.city, u.website,
               cost.groups AS cost_groups, count(*) OVER () AS total_matches
        FROM programs p JOIN universities u ON u.university_id = p.university_id {JOIN} {DEADLINE_JOIN}
        {where_sql}
        ORDER BY {order}
        LIMIT %(limit)s OFFSET %(offset)s"""
    args.update(limit=params.limit, offset=params.offset)
    with get_connection() as conn:
        rows = conn.execute(sql, args).fetchall()
        total = rows[0]["total_matches"] if rows else conn.execute(
            f"SELECT count(*) AS n FROM programs p JOIN universities u ON u.university_id = p.university_id {JOIN} {DEADLINE_JOIN} {where_sql}",
            args).fetchone()["n"]
        covered = None
        if total == 0 and (asked := set(applied.get("countries") or [applied.get("country")]) - {None}):
            have = [r["country"] for r in conn.execute(
                "SELECT DISTINCT u.country FROM universities u JOIN programs p USING (university_id) WHERE u.country IS NOT NULL ORDER BY 1")]
            covered = have if not asked & set(have) else None
        from ..research_observations import available_programs
        researched = available_programs(conn, [r['program_id'] for r in rows])
        from research_engine.program_availability import read_availability
        availability = read_availability(conn,[r['program_id'] for r in rows])
        costs = read_costs(conn, [r["program_id"] for r in rows])
    by_tuition = params.max_tuition is not None or params.sort_by == "tuition"
    if by_tuition and country_code(nationality) is None and any((r["cost_groups"] or 0) > 1 for r in rows):
        notes.append("Some fees depend on nationality. Without it, the highest fee was used. Tell me your nationality for an exact result.")
    if researched:
        notes.append('Structured research is available through program details; filters use legacy catalogue values.')
    if not rows:
        notes.append("No programs match these filters." if total == 0 else "No programs on this page; reduce offset.")
    return ProgramSearchResult(
        covered_countries=covered, total_matches=total, returned=len(rows), offset=params.offset, applied_filters=applied, notes=notes,
        programs=[ProgramSummary(
            program_id=r["program_id"], name=r["name"], field=r["field"], degree_level=r["degree_level"],
            languages=languages_in(r["language"]), language_raw=r["language"], duration_months=_num(r["duration_months"]),
            tuition_amount=None if r["program_id"] in costs or r["review_status"] else _num(r["tuition_amount"]),
            tuition_currency=None if r["program_id"] in costs or r["review_status"] else r["tuition_currency"],
            tuition_text=tuition_text(r, costs.get(r["program_id"]), nationality), costs=costs.get(r["program_id"], []),
            current_name=r["current_name"], requirements_status=r["requirements_status"],
            application_deadline=r["application_deadline"], program_url=r["program_url"], source_url=r["source_url"],
            last_verified_at=r["last_verified_at"].isoformat() if r["last_verified_at"] else None,
            research_available=r['program_id'] in researched,
            availability_status=availability.get(r['program_id'],{}).get('status'),
            university=UniversityInfo(university_id=r["university_id"], name=r["university_name"], country=r["country"],
                                      city=r["city"], website=r["website"]))
            for r in rows])
