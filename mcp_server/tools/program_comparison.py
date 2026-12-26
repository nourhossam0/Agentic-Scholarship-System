"""program_comparison: side-by-side comparison of 2-10 programs from the database.

Advantages/disadvantages are stated per criterion with the reason. Ranking happens only when
explicit preferences are given; each point awarded is explained. Unknown values are shown as
"not recorded" and never score.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..costs import AMOUNT, CURRENCY, JOIN, groups_for, read_costs, tuition_text
from ..db import get_connection
from ..errors import InvalidInput, NotFound
from ..normalization import languages_in, normalize_country, normalize_currency, normalize_language
from ..readiness import DEADLINE, DEADLINE_JOIN
from .eligibility import EligibilityInput, check_eligibility

NR = "not recorded"


class ComparisonPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prefer_lower_tuition: bool = Field(False, description="Rank cheaper tuition higher (same currency only)")
    max_tuition: float | None = Field(None, gt=0, description="Budget limit, with tuition_currency")
    tuition_currency: str | None = None
    preferred_countries: list[str] = Field(default_factory=list)
    preferred_language: str | None = None
    prefer_shorter_duration: bool = False
    prefer_later_deadline: bool = Field(False, description="More time to prepare the application")
    weights: dict[str, float] = Field(default_factory=dict,
                                      description="Optional weights per criterion: tuition, budget, country, language, duration, deadline, eligibility (default 1)")

    @field_validator("weights")
    @classmethod
    def _w(cls, v):
        allowed = {"tuition", "budget", "country", "language", "duration", "deadline", "eligibility"}
        bad = set(v) - allowed
        if bad:
            raise ValueError(f"unknown weight keys {sorted(bad)}; allowed {sorted(allowed)}")
        if any(w < 0 for w in v.values()):
            raise ValueError("weights must be >= 0")
        return v


class ComparisonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    program_ids: list[int] = Field(..., min_length=2, max_length=10)
    student_id: int | None = Field(None, gt=0, description="Adds an eligibility result per program")
    preferences: ComparisonPreferences | None = None

    @field_validator("program_ids")
    @classmethod
    def _unique(cls, v):
        if len(set(v)) != len(v):
            raise ValueError("program_ids contains duplicates")
        if any(i <= 0 for i in v):
            raise ValueError("program_ids must be positive")
        return v


class ProgramColumn(BaseModel):
    program_id: int
    name: str
    university: str
    country: str | None
    field: str
    degree_level: str
    languages: list[str] | str
    duration_months: float | str
    tuition: str
    tuition_amount: float | None
    tuition_currency: str | None
    application_deadline: str
    eligibility: str | None = None
    advantages: list[str]
    disadvantages: list[str]
    unavailable_data: list[str]
    score: float | None = None
    score_breakdown: list[str] = Field(default_factory=list)
    research_observations: list[dict] = Field(default_factory=list)
    availability_evidence: dict | None = None


class ComparisonResult(BaseModel):
    programs: list[ProgramColumn]
    ranking: list[int] | None = Field(description="program_ids best-first; null when no preferences were given")
    ranking_criteria: list[str]
    notes: list[str]


def compare_programs(params: ComparisonInput) -> ComparisonResult:
    with get_connection() as conn:
        student = conn.execute("SELECT nationality FROM students WHERE student_id = %s", (params.student_id,)).fetchone() if params.student_id else None
        nationality = student["nationality"] if student else None
        rows = conn.execute(
            f"""SELECT p.program_id, p.name, p.field, p.degree_level, p.language, p.duration_months, {AMOUNT} AS tuition_amount,
                      {CURRENCY} AS tuition_currency, cost.groups AS cost_groups, {DEADLINE} AS application_deadline, review.status AS review_status, u.name AS university, u.country
               FROM programs p JOIN universities u USING (university_id) {JOIN} {DEADLINE_JOIN} WHERE p.program_id = ANY(%(ids)s)""",
            {"ids": params.program_ids, "groups": groups_for(nationality)}).fetchall()
        costs = read_costs(conn, params.program_ids)
        from ..research_observations import read_observations
        observations = read_observations(conn, params.program_ids)
        from research_engine.program_availability import read_availability
        availability = read_availability(conn,params.program_ids)
    found = {r["program_id"]: r for r in rows}
    missing_ids = [i for i in params.program_ids if i not in found]
    if missing_ids:
        raise NotFound(f"Programs not found: {missing_ids}", program_ids=missing_ids)
    progs = [found[i] for i in params.program_ids]
    for r in rows:
        r["tuition_text"] = tuition_text(r, costs.get(r["program_id"]), nationality)
    notes: list[str] = ["Tuition is compared per year. A fee or deadline that we could not verify on an official page is shown as missing."]
    inactive = {r["program_id"] for r in rows if r["review_status"] not in (None, "active")}

    elig: dict[int, str] = {}
    if params.student_id:
        for p in progs:
            elig[p["program_id"]] = check_eligibility(EligibilityInput(program_id=p["program_id"], student_id=params.student_id)).overall

    cols = {p["program_id"]: _column(p, elig.get(p["program_id"])) for p in progs}
    for pid, column in cols.items():
        column.research_observations = observations.get(pid, [])
        column.availability_evidence = availability.get(pid)
        if pid in inactive:
            column.disadvantages.append('We could not confirm that this program is open. Check the official page.')
        if column.availability_evidence:
            column.disadvantages.append('Official closure notice; check availability before applying.')
    if observations:
        notes.append('Structured research is shown separately; rankings use legacy catalogue values and require review of conditional facts.')
    _relative(progs, cols, notes)

    pref = params.preferences
    criteria_used: list[str] = []
    ranking = None
    if pref and _has_prefs(pref, params.student_id):
        criteria_used = _score(progs, cols, pref, bool(params.student_id), notes)
        ranking = sorted((pid for pid in cols if pid not in availability and pid not in inactive), key=lambda pid: (-(cols[pid].score or 0), params.program_ids.index(pid)))
        if availability:
            notes.append('Programs with an official closure notice are omitted from the ranking.')
        if inactive:
            notes.append('Programs that we could not confirm as open are omitted from the ranking.')
        by_score: dict[float, list[int]] = {}
        for pid in ranking:
            by_score.setdefault(cols[pid].score or 0.0, []).append(pid)
        for score, pids in by_score.items():
            if len(pids) > 1:
                notes.append(f"Programs {pids} are tied at score {score:g}; their order in 'ranking' is only the input order.")
    else:
        notes.append("No ranking: no explicit preferences were supplied, so no program is called better overall.")
    return ComparisonResult(programs=list(cols.values()), ranking=ranking, ranking_criteria=criteria_used, notes=notes)


def _column(p, eligibility) -> ProgramColumn:
    unavailable = [k for k, v in {"field": p["field"], "language": p["language"], "duration": p["duration_months"],
                                  "tuition": p["tuition_amount"], "application_deadline": p["application_deadline"],
                                  "degree_level": p["degree_level"]}.items() if v is None]
    return ProgramColumn(
        program_id=p["program_id"], name=p["name"], university=p["university"], country=p["country"],
        field=p["field"] or NR, degree_level=p["degree_level"] or NR,
        languages=languages_in(p["language"]) or NR,
        duration_months=float(p["duration_months"]) if p["duration_months"] is not None else NR,
        tuition=p["tuition_text"],
        tuition_amount=float(p["tuition_amount"]) if p["tuition_amount"] is not None else None,
        tuition_currency=p["tuition_currency"],
        application_deadline=p["application_deadline"].isoformat() if p["application_deadline"] else NR,
        eligibility=eligibility, advantages=[], disadvantages=[], unavailable_data=unavailable)


def _relative(progs, cols, notes) -> None:
    unknown = [p["program_id"] for p in progs if p["tuition_amount"] is None]
    if unknown and len(unknown) < len(progs):
        notes.append(f"Tuition is not recorded for program(s) {', '.join(map(str, unknown))}, so nobody can say which program is cheaper than them.")
    """Facts relative to the other programs, never across currencies."""
    by_cur: dict[str, list] = {}
    for p in progs:
        if p["tuition_amount"] is not None:
            by_cur.setdefault(p["tuition_currency"], []).append(p)
    for cur, group in by_cur.items():
        if len(group) < 2:
            continue
        lo = min(group, key=lambda p: p["tuition_amount"])
        hi = max(group, key=lambda p: p["tuition_amount"])
        if lo["tuition_amount"] != hi["tuition_amount"]:
            cols[lo["program_id"]].advantages.append(f"Lowest tuition among compared {cur} programs")
            cols[hi["program_id"]].disadvantages.append(f"Highest tuition among compared {cur} programs")
    if len(by_cur) > 1:
        notes.append(f"Tuition in different currencies ({', '.join(sorted(by_cur))}) is not compared: no exchange rates are stored.")
    durations = [p for p in progs if p["duration_months"] is not None]
    if len(durations) >= 2:
        short = min(durations, key=lambda p: p["duration_months"])
        long_ = max(durations, key=lambda p: p["duration_months"])
        if short["duration_months"] != long_["duration_months"]:
            cols[short["program_id"]].advantages.append(f"Shortest duration ({float(short['duration_months']):g} months)")
            cols[long_["program_id"]].disadvantages.append(f"Longest duration ({float(long_['duration_months']):g} months)")
    today = date.today()
    for p in progs:
        c = cols[p["program_id"]]
        dl = p["application_deadline"]
        if dl and dl < today:
            c.disadvantages.append(f"Recorded deadline {dl.isoformat()} has passed")
        for k in c.unavailable_data:
            c.disadvantages.append(f"{k.replace('_', ' ')} not recorded")
        if c.eligibility == "not_eligible":
            c.disadvantages.append("Student does not meet at least one stated requirement")
        elif c.eligibility == "eligible":
            c.advantages.append("Student meets all requirements that could be evaluated")


def _has_prefs(p: ComparisonPreferences, has_student: bool) -> bool:
    return any([p.prefer_lower_tuition, p.max_tuition, p.preferred_countries, p.preferred_language,
                p.prefer_shorter_duration, p.prefer_later_deadline, has_student and p.weights.get("eligibility")])


def _score(progs, cols, pref: ComparisonPreferences, has_student: bool, notes) -> list[str]:
    w = lambda k: pref.weights.get(k, 1.0)  # noqa: E731
    used: list[str] = []
    for c in cols.values():
        c.score = 0.0

    def award(pid, crit, pts, why):
        cols[pid].score += pts
        cols[pid].score_breakdown.append(f"+{pts:g} {crit}: {why}")

    if pref.prefer_lower_tuition:
        used.append(f"tuition: lower is better, same currency only (weight {w('tuition'):g})")
        for cur in {p["tuition_currency"] for p in progs if p["tuition_amount"] is not None}:
            group = sorted([p for p in progs if p["tuition_currency"] == cur and p["tuition_amount"] is not None],
                           key=lambda p: p["tuition_amount"])
            for rank, p in enumerate(group):
                if len(group) > 1:
                    pts = w("tuition") * (len(group) - 1 - rank) / (len(group) - 1)
                    if pts:
                        award(p["program_id"], "tuition", round(pts, 2), f"rank {rank + 1} of {len(group)} {cur} programs")
    if pref.max_tuition is not None:
        cur = normalize_currency(pref.tuition_currency or "")
        if not cur:
            raise InvalidInput("preferences.tuition_currency is required with max_tuition", field="preferences.tuition_currency")
        used.append(f"budget: tuition <= {pref.max_tuition:g} {cur} (weight {w('budget'):g})")
        for p in progs:
            if p["tuition_amount"] is not None and p["tuition_currency"] == cur and p["tuition_amount"] <= pref.max_tuition:
                award(p["program_id"], "budget", w("budget"), "within budget")
            elif p["tuition_amount"] is not None and p["tuition_currency"] != cur:
                cols[p["program_id"]].score_breakdown.append(f"+0 budget: tuition in {p['tuition_currency']}, not comparable with {cur}")
    if pref.preferred_countries:
        codes = []
        for name in pref.preferred_countries:
            code = normalize_country(name)
            if not code:
                raise InvalidInput(f"Unknown country '{name}' in preferences", field="preferences.preferred_countries")
            codes.append(code)
        used.append(f"country in {codes} (weight {w('country'):g})")
        for p in progs:
            if p["country"] in codes:
                award(p["program_id"], "country", w("country"), f"in preferred country {p['country']}")
    if pref.preferred_language:
        code = normalize_language(pref.preferred_language)
        if not code:
            raise InvalidInput(f"Unknown language '{pref.preferred_language}'", field="preferences.preferred_language")
        used.append(f"taught in {code} (weight {w('language'):g})")
        for p in progs:
            if code in languages_in(p["language"]):
                award(p["program_id"], "language", w("language"), f"taught in {code}")
    if pref.prefer_shorter_duration:
        used.append(f"duration: shorter is better (weight {w('duration'):g})")
        _rank_award(progs, "duration_months", award, w("duration"), "duration", reverse=False)
    if pref.prefer_later_deadline:
        used.append(f"deadline: later is better (weight {w('deadline'):g})")
        _rank_award(progs, "application_deadline", award, w("deadline"), "deadline", reverse=True)
    if has_student:
        used.append(f"eligibility: eligible > needs_review > not_eligible (weight {w('eligibility'):g})")
        for p in progs:
            e = cols[p["program_id"]].eligibility
            pts = {"eligible": 1.0, "needs_review": 0.5}.get(e or "", 0.0) * w("eligibility")
            if pts:
                award(p["program_id"], "eligibility", pts, e)
    notes.append("Scores count only the criteria listed in ranking_criteria; programs with unrecorded data get no points for that criterion.")
    return used


def _rank_award(progs, key, award, weight, label, reverse: bool) -> None:
    known = sorted([p for p in progs if p[key] is not None], key=lambda p: p[key], reverse=reverse)
    for rank, p in enumerate(known):
        if len(known) > 1:
            pts = weight * (len(known) - 1 - rank) / (len(known) - 1)
            if pts:
                award(p["program_id"], label, round(pts, 2), f"rank {rank + 1} of {len(known)} with a recorded value")
