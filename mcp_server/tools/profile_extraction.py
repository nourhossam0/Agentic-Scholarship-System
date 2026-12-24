"""profile_extraction: validate and normalize structured student data; optionally save it.

Not an LLM: it takes structured fields, checks each one independently and reports which are
missing and which are invalid. Saving updates only fields that were supplied and valid;
a value is cleared only when its name is listed in clear_fields.

Table: students(student_id, name, email, nationality, bachelor_degree, bachelor_field,
university_name, gpa, gpa_scale, graduation_year, english_level, ielts_score, toefl_score, ielts_lowest, german_level,
preferred_countries text[], preferred_fields text[], desired_degree, max_budget,
preferred_currency, updated_at).
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import psycopg
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..db import get_connection
from ..errors import Conflict, InvalidInput, NotFound
from ..normalization import (degree_from_title, normalize_country, normalize_currency, normalize_degree_level,
                             normalize_english_level, normalize_language)

PROFILE_FIELDS = ["name", "email", "nationality", "bachelor_degree", "bachelor_field", "university_name", "gpa",
                  "gpa_scale", "graduation_year", "english_level", "ielts_score", "toefl_score",
                  "preferred_countries", "preferred_fields", "desired_degree", "max_budget", "preferred_currency",
                  "age", "preferred_language", "ielts_lowest", "german_level"]
CLEARABLE = set(PROFILE_FIELDS) - {"name", "email"}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_ADJECTIVES = {"egyptian": "EG", "german": "DE", "american": "US", "british": "GB", "canadian": "CA", "irish": "IE",
               "french": "FR", "italian": "IT", "spanish": "ES", "dutch": "NL"}

Scalar = str | int | float | None


class StudentProfileInput(BaseModel):
    """Raw structured fields. Types are deliberately loose so that a bad value is reported per
    field (invalid_fields) instead of rejecting the whole profile."""
    model_config = ConfigDict(extra="forbid")
    student_id: int | None = Field(None, gt=0, description="Existing student to update. Omit to only extract (or create with save=true).")
    save: bool = Field(False, description="Persist valid fields. False = extract/validate only, no database write.")
    clear_fields: list[str] = Field(default_factory=list, description="Fields to set to NULL explicitly (never name/email).")
    name: Scalar = Field(None, description="Full name")
    email: Scalar = None
    nationality: Scalar = Field(None, description="Country name, ISO code or nationality adjective")
    bachelor_degree: Scalar = Field(None, description="Degree title, e.g. 'BSc Computer Engineering'")
    bachelor_field: Scalar = None
    university_name: Scalar = Field(None, description="University of the bachelor's degree")
    gpa: Scalar = None
    gpa_scale: Scalar = Field(None, description="Maximum of the GPA scale, e.g. 4 or 5 or 100")
    graduation_year: Scalar = None
    english_level: Scalar = Field(None, description="CEFR level A1-C2 or 'Native'")
    ielts_score: Scalar = Field(None, description="0-9 in steps of 0.5")
    toefl_score: Scalar = Field(None, description="TOEFL iBT 0-120")
    ielts_lowest: Scalar = Field(None, description="Lowest of the four IELTS part scores, 0-9 in steps of 0.5")
    german_level: Scalar = Field(None, description="CEFR level A1-C2 or 'Native'")
    preferred_countries: list[Scalar] | None = None
    preferred_fields: list[Scalar] | None = None
    desired_degree: Scalar = Field(None, description="e.g. 'Master'")
    max_budget: Scalar = Field(None, description="Maximum tuition the student can pay")
    preferred_currency: Scalar = Field(None, description="ISO 4217, e.g. EUR")
    age: Scalar = Field(None, description="Age in years (14-100)")
    preferred_language: Scalar = Field(None, description="Preferred language of instruction, e.g. English")

    @model_validator(mode="after")
    def _check(self):
        bad = [f for f in self.clear_fields if f not in CLEARABLE]
        if bad:
            raise ValueError(f"clear_fields contains fields that cannot be cleared: {bad}. Allowed: {sorted(CLEARABLE)}")
        overlap = [f for f in self.clear_fields if getattr(self, f) is not None]
        if overlap:
            raise ValueError(f"fields both supplied and listed in clear_fields: {overlap}")
        return self


class InvalidField(BaseModel):
    field: str
    value: Any
    reason: str


class ProfileExtractionResult(BaseModel):
    student_id: int | None
    action: Literal["extracted_only", "created", "updated", "not_saved_invalid_fields"]
    profile: dict[str, Any] = Field(description="Normalized valid values supplied in this call")
    stored_profile: dict[str, Any] | None = Field(None, description="Full row after saving (or current row when updating without changes)")
    missing_fields: list[str] = Field(description="Profile fields with no value (neither supplied nor stored)")
    invalid_fields: list[InvalidField]
    cleared_fields: list[str]
    derived: dict[str, Any] = Field(description="Values derived from supplied data, not stored")
    warnings: list[str]


def _text(v: Scalar) -> str:
    if not isinstance(v, str):
        raise ValueError("must be text")
    s = re.sub(r"\s+", " ", v).strip()
    if not s:
        raise ValueError("is empty")
    return s


def _decimal(v: Scalar) -> Decimal:
    if isinstance(v, bool) or v is None:
        raise ValueError("must be a number")
    try:
        d = Decimal(str(v).strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError("must be a number") from None
    if not d.is_finite():
        raise ValueError("must be a finite number")
    return d


def _validate_field(name: str, v: Any, warnings: list[str]) -> Any:
    if name in {"name", "bachelor_degree", "bachelor_field", "university_name"}:
        return _text(v)
    if name == "email":
        s = _text(v).lower()
        if not _EMAIL.match(s):
            raise ValueError("is not a valid email address")
        return s
    if name == "nationality":
        s = _text(v)
        code = normalize_country(s) or _ADJECTIVES.get(s.lower())
        if code:
            return code
        if re.fullmatch(r"[A-Za-z]{2}", s):
            return s.upper()
        warnings.append(f"nationality '{s}' was not recognised as a country; stored as given")
        return s
    if name == "gpa":
        d = _decimal(v)
        if d < 0:
            raise ValueError("cannot be negative")
        return d
    if name == "gpa_scale":
        d = _decimal(v)
        if not (0 < d <= 100):
            raise ValueError("must be greater than 0 and at most 100")
        return d
    if name == "graduation_year":
        d = _decimal(v)
        if d != d.to_integral_value():
            raise ValueError("must be a whole year")
        y = int(d)
        if not (1950 <= y <= date.today().year + 6):
            raise ValueError(f"must be between 1950 and {date.today().year + 6}")
        return y
    if name in {"english_level", "german_level"}:
        lvl = normalize_english_level(_text(v))
        if not lvl:
            raise ValueError("must be a CEFR level (A1-C2) or 'Native'")
        return lvl
    if name in {"ielts_score", "ielts_lowest"}:
        d = _decimal(v)
        if not (0 <= d <= 9) or (d * 2) != (d * 2).to_integral_value():
            raise ValueError("must be between 0 and 9 in steps of 0.5")
        return d
    if name == "toefl_score":
        d = _decimal(v)
        if d != d.to_integral_value() or not (0 <= d <= 120):
            raise ValueError("must be a whole number between 0 and 120 (TOEFL iBT)")
        return int(d)
    if name == "preferred_countries":
        out, bad = [], []
        for item in v:
            code = normalize_country(item) if isinstance(item, str) else None
            if code is None and isinstance(item, str) and re.fullmatch(r"[A-Za-z]{2}", item.strip()):
                code = item.strip().upper()
            if not code:
                bad.append(item)
            elif code not in out:
                out.append(code)
        if bad:
            raise ValueError(f"unrecognised countries {bad}; use names or ISO codes")
        if not out:
            raise ValueError("is empty")
        return out
    if name == "preferred_fields":
        out = []
        for item in v:
            t = _text(item)
            if t.lower() not in [o.lower() for o in out]:
                out.append(t)
        if not out:
            raise ValueError("is empty")
        return out
    if name == "desired_degree":
        lvl = normalize_degree_level(_text(v))
        if not lvl:
            raise ValueError("unrecognised degree level (e.g. Master, MSc, PhD)")
        return lvl
    if name == "max_budget":
        d = _decimal(v)
        if d <= 0:
            raise ValueError("must be greater than 0")
        return d
    if name == "age":
        d = _decimal(v)
        if d != d.to_integral_value() or not (14 <= d <= 100):
            raise ValueError("must be a whole number between 14 and 100")
        return int(d)
    if name == "preferred_language":
        code = normalize_language(_text(v))
        if not code:
            raise ValueError("unrecognised language (e.g. English, German)")
        return {"en": "English", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "nl": "Dutch",
                "ar": "Arabic", "zh": "Chinese"}[code]
    if name == "preferred_currency":
        c = normalize_currency(_text(v))
        if not c:
            raise ValueError("must be an ISO 4217 code such as EUR, USD or GBP")
        return c
    raise ValueError("unknown field")


def _jsonable(row: dict | None) -> dict | None:
    if row is None:
        return None
    out = {}
    for k, v in row.items():
        out[k] = float(v) if isinstance(v, Decimal) else (v.isoformat() if hasattr(v, "isoformat") else v)
    return out


def _load_student(conn, student_id: int) -> dict | None:
    return conn.execute(f"SELECT student_id, {', '.join(PROFILE_FIELDS)}, updated_at FROM students WHERE student_id = %s",
                        (student_id,)).fetchone()


def extract_profile(params: StudentProfileInput) -> ProfileExtractionResult:
    warnings: list[str] = []
    valid: dict[str, Any] = {}
    invalid: list[InvalidField] = []
    for f in PROFILE_FIELDS:
        raw = getattr(params, f)
        if raw is None:
            continue
        try:
            valid[f] = _validate_field(f, raw, warnings)
        except ValueError as exc:
            invalid.append(InvalidField(field=f, value=raw, reason=str(exc)))

    derived: dict[str, Any] = {}
    if "bachelor_degree" in valid:
        derived["bachelor_degree_level"] = degree_from_title(valid["bachelor_degree"])
        if derived["bachelor_degree_level"] not in (None, "Bachelor"):
            warnings.append(f"bachelor_degree '{valid['bachelor_degree']}' looks like a {derived['bachelor_degree_level']} title")

    def finish(action, student_id=None, stored=None, cleared=()):
        base = {**(stored or {}), **valid}
        missing = [f for f in PROFILE_FIELDS if base.get(f) in (None, []) and f not in {i.field for i in invalid}]
        if "gpa" in base and base.get("gpa") is not None and base.get("gpa_scale") is None:
            warnings.append("gpa has no gpa_scale; GPA cannot be compared with program requirements until the scale is known")
        return ProfileExtractionResult(student_id=student_id, action=action, profile=_jsonable(valid),
                                       stored_profile=_jsonable(stored), missing_fields=missing, invalid_fields=invalid,
                                       cleared_fields=list(cleared), derived=derived, warnings=warnings)

    if not params.save:
        if params.student_id is None:
            _check_gpa(valid, None, invalid)
            return finish("extracted_only")
        with get_connection() as conn:
            current = _load_student(conn, params.student_id)
        if current is None:
            raise NotFound(f"Student {params.student_id} does not exist.", student_id=params.student_id)
        _check_gpa(valid, current, invalid)
        return finish("extracted_only", params.student_id, current)

    with get_connection() as conn:
        current = _load_student(conn, params.student_id) if params.student_id else None
        if params.student_id and current is None:
            raise NotFound(f"Student {params.student_id} does not exist.", student_id=params.student_id)
        _check_gpa(valid, current, invalid)
        _check_ielts(valid, current, invalid)
        if invalid:
            return finish("not_saved_invalid_fields", params.student_id, current)

        if current is None:  # create
            for req in ("name", "email"):
                if req not in valid:
                    raise InvalidInput(f"'{req}' is required to create a student profile.", field=req)
            cols = list(valid)
            try:
                with conn.transaction():
                    row = conn.execute(
                        f"INSERT INTO students ({', '.join(cols)}, updated_at) VALUES ({', '.join(['%s'] * len(cols))}, now()) "
                        "RETURNING student_id", [valid[c] for c in cols]).fetchone()
            except psycopg.errors.UniqueViolation:
                raise Conflict("A student with this email already exists.", field="email") from None
            stored = _load_student(conn, row["student_id"])
            return finish("created", row["student_id"], stored)

        sets = [f"{c} = %s" for c in valid] + [f"{c} = NULL" for c in params.clear_fields]
        if not sets:
            return finish("updated", params.student_id, current)
        try:
            with conn.transaction():
                conn.execute(f"UPDATE students SET {', '.join(sets)}, updated_at = now() WHERE student_id = %s",
                             [*valid.values(), params.student_id])
        except psycopg.errors.UniqueViolation:
            raise Conflict("Another student already uses this email.", field="email") from None
        except psycopg.errors.CheckViolation as exc:
            raise InvalidInput("The combined profile violates a database rule (e.g. gpa above gpa_scale).",
                               constraint=exc.diag.constraint_name) from None
        stored = _load_student(conn, params.student_id)
        return finish("updated", params.student_id, stored, params.clear_fields)


def _check_ielts(valid: dict, current: dict | None, invalid: list[InvalidField]) -> None:
    overall = valid.get("ielts_score", (current or {}).get("ielts_score"))
    if valid.get("ielts_lowest") is not None and overall is not None and valid["ielts_lowest"] > overall:
        invalid.append(InvalidField(field="ielts_lowest", value=float(valid.pop("ielts_lowest")), reason=f"cannot be above the overall score {overall}"))


def _check_gpa(valid: dict, current: dict | None, invalid: list[InvalidField]) -> None:
    """GPA must not exceed its scale, using the stored scale when only the GPA is supplied."""
    if "gpa" not in valid:
        return
    scale = valid.get("gpa_scale", (current or {}).get("gpa_scale"))
    if scale is not None and valid["gpa"] > scale:
        invalid.append(InvalidField(field="gpa", value=float(valid.pop("gpa")), reason=f"exceeds gpa_scale {scale}"))
