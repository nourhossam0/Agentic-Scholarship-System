"""Versioned, offline admissions extraction contracts.

Each populated field has a provenance entry. Unknown fields have no value;
conflicting fields retain their competing candidates without selecting one.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, JsonValue, model_validator

InformationStatus = Literal["supported", "unknown", "conflicting", "conditional",
                            "not_applicable", "unsupported", "invalid", "needs_review"]
ProcessingStatus = Literal["researched", "partial", "not_researched", "retrieval_failed",
                           "omitted", "extraction_failed"]
Authority = Literal["program_page", "faculty_policy", "university_policy", "tuition_schedule",
                    "regulation", "official_support", "third_party", "unknown"]
Applicability = Literal["program_specific", "program_linked", "general", "unverified", "unrelated"]
DegreeLevel = Literal["master", "integrated_master", "bachelor", "doctoral", "certificate",
                      "continuing_education", "non_degree", "unknown"]
RequirementStatus = Literal["mandatory", "recommended", "optional", "conditional",
                            "statistic", "typical", "preference", "not_required", "not_accepted"]
Unit = Literal["years", "months", "semesters", "weeks", "days"]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0, le=10000)]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
URL = HttpUrl


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)


class DateValue(Contract):
    year: int | None = Field(None, ge=1900, le=2200)
    month: int | None = Field(None, ge=1, le=12)
    day: int | None = Field(None, ge=1, le=31)
    precision: Literal["exact", "partial", "recurring", "unknown"] = "partial"

    @model_validator(mode="after")
    def components(self):
        if self.day is not None:
            if self.month is None:
                raise ValueError("day requires month")
            date(self.year or 2000, self.month, self.day)
        if self.precision == "exact" and None in (self.year, self.month, self.day):
            raise ValueError("exact date requires year, month and day")
        if self.precision == "recurring" and self.year is not None:
            raise ValueError("recurring date must not invent a year")
        if self.precision == "unknown" and any(v is not None for v in (self.year, self.month, self.day)):
            raise ValueError("unknown date cannot have components")
        if self.precision != "unknown" and self.year is None and self.month is None:
            raise ValueError("date requires at least a year or month")
        if self.precision == "partial" and None not in (self.year, self.month, self.day):
            raise ValueError("complete date must be exact")
        return self


class SourceInfo(Contract):
    source_id: str
    research_key: str
    requested_url: str
    final_url: str | None
    title: str | None
    source_type: str | None
    retrieved_at: datetime
    content_hash: str
    authority: Authority
    applicability: Applicability
    program_url: str
    topics: list[str] = Field(default_factory=list)
    processing: ProcessingStatus
    completeness: str
    error: str | None = None


class ChunkInfo(Contract):
    chunk_id: str
    source_id: str
    headings: list[str] = Field(default_factory=list)
    table_header: str | None = None
    page_number: int | None = None
    start_line: int
    end_line: int
    topics: list[str] = Field(default_factory=list)
    duplicate_of: str | None = None


class EvidenceChunk(ChunkInfo):
    text: str


class EvidenceReference(Contract):
    source_id: str
    chunk_id: str
    excerpt: Text
    quoted_excerpt: Text | None = None
    headings: list[str] = Field(default_factory=list)
    table_header: str | None = None
    page_number: int | None = None
    applicant_category: str | None = None
    validity_period: str | None = None


class Candidate(Contract):
    value: JsonValue
    original: str
    normalization: str = "literal"
    evidence: list[EvidenceReference] = Field(min_length=1)
    rejected_reason: str | None = None
    extraction_methods: list[Literal["deterministic", "llm"]] = Field(default_factory=list)


class FieldState(Contract):
    status: InformationStatus = "unknown"
    candidates: list[Candidate] = Field(default_factory=list)
    reason: str | None = None

    @model_validator(mode="after")
    def evidence_required(self):
        if self.status in {"supported", "conditional", "not_applicable", "conflicting"} and not self.candidates:
            raise ValueError("evidence is required for a factual status")
        if self.status == "conflicting" and len(self.candidates) < 2:
            raise ValueError("a conflict requires competing candidates")
        return self


class GroundedRecord(Contract):
    """Typed values paired with a granular, explicit status map."""
    provenance: dict[str, FieldState] = Field(default_factory=dict)

    @model_validator(mode="after")
    def grounded(self):
        fields = set(type(self).model_fields) - {"provenance"}
        if set(self.provenance) - fields:
            raise ValueError("provenance contains unknown field")
        serialized = self.model_dump(mode="json", exclude={"provenance"})
        for name in fields:
            state = self.provenance.setdefault(name, FieldState())
            value = serialized[name]
            accepted = [c.value for c in state.candidates if c.rejected_reason is None]
            if value is not None and (state.status not in {"supported", "conditional", "not_applicable"}
                                      or value not in accepted):
                raise ValueError(f"{name}: populated field requires supported provenance")
            if state.status == "conflicting" and value is not None:
                raise ValueError("conflicting value must remain unset")
            if state.status in {"supported", "conditional"} and value is None:
                raise ValueError(f"{name}: supported field requires a value")
        return self


class UniversityIdentity(GroundedRecord):
    name: Text | None = None
    alternative_names: list[Text] | None = None
    country: Text | None = None
    city: Text | None = None
    campus: Text | None = None
    website: URL | None = None
    admissions_website: URL | None = None


class ProgramIdentity(GroundedRecord):
    name: Text | None = None
    degree_level: DegreeLevel | None = None
    degree_designation: Text | None = None
    field: Text | None = None
    specializations: list[Text] | None = None
    department: Text | None = None
    description: Text | None = None
    url: URL | None = None
    campus: Text | None = None
    teaching_languages: list[Text] | None = None


class StudyOption(GroundedRecord):
    campus: Text | None = None
    study_mode: Literal["on_campus", "online", "hybrid", "distance"] | None = None
    attendance: Literal["full_time", "part_time"] | None = None
    duration: Positive | None = None
    duration_unit: Unit | None = None
    duration_months: Positive | None = None
    credits: Positive | None = None
    credit_type: Text | None = None
    intake: Text | None = None
    academic_year: Text | None = None


class ConditionPredicate(Contract):
    kind: Literal["applicant_category", "academic_year", "validity_period", "intake", "pathway",
                  "country", "previous_qualification", "language_score", "language_component",
                  "requirement", "exemption", "source_qualifier"]
    value: JsonValue
    text: Text


class ConditionExpression(Contract):
    """Source-backed interpretation only; this is not an eligibility rule engine."""
    operator: Literal["predicate", "all", "any", "unless", "if", "review"]
    original_text: Text
    predicate: ConditionPredicate | None = None
    children: list["ConditionExpression"] = Field(default_factory=list, max_length=12)
    review_required: bool = False

    @model_validator(mode="after")
    def shape(self):
        if self.operator == "predicate" and (self.predicate is None or self.children):
            raise ValueError("predicate requires one leaf")
        if self.operator != "predicate" and self.predicate is not None:
            raise ValueError("only a leaf can contain a predicate")
        if self.operator in {"all", "any"} and len(self.children) < 2:
            raise ValueError("logical groups require multiple children")
        if self.operator in {"if", "unless"} and len(self.children) != 2:
            raise ValueError("conditional operator requires two children")
        if self.operator == "review" and (self.children or not self.review_required):
            raise ValueError("uninterpreted source text requires review")
        return self


class ScopedRecord(GroundedRecord):
    applicant_category: Text | None = None
    academic_year: Text | None = None
    validity_period: Text | None = None
    intake: Text | None = None
    condition: Text | None = None
    pathway: Text | None = None
    condition_expression: ConditionExpression | None = None


class FinancialRecord(ScopedRecord):
    fee_type: Literal["tuition", "application_fee", "semester_contribution", "administrative_fee",
                      "deposit", "other"] | None = None
    amount: NonNegative | None = None
    minimum_amount: NonNegative | None = None
    maximum_amount: NonNegative | None = None
    currency: Currency | None = None
    period: Literal["annual", "semester", "total", "per_credit", "monthly", "one_time"] | None = None
    residency: Text | None = None
    study_mode: Text | None = None
    exemption: Text | None = None
    waiver: Text | None = None
    notes: Text | None = None

    @model_validator(mode="after")
    def range_order(self):
        if self.minimum_amount is not None and self.maximum_amount is not None and self.minimum_amount > self.maximum_amount:
            raise ValueError("fee range is reversed")
        return self


class RequirementRecord(ScopedRecord):
    requirement_status: RequirementStatus | None = None
    requirement: Text | None = None
    relationship: Literal["alternative", "combined"] | None = None
    alternative_group: Text | None = None


class AcademicRequirement(RequirementRecord):
    kind: Literal["prior_degree", "discipline", "prerequisite", "credits", "grade", "classification",
                  "equivalency", "recognition", "entrance_exam", "gre", "gmat", "aptitude",
                  "interview", "portfolio", "exceptional_route", "selection", "other"] | None = None
    previous_degree: Text | None = None
    disciplines: list[Text] | None = None
    subjects: list[Text] | None = None
    credits: Positive | None = None
    credit_type: Text | None = None
    grade: NonNegative | None = None
    grading_scale: Text | None = None
    grading_direction: Literal["lower_is_better", "higher_is_better"] | None = None
    degree_classification: Text | None = None
    qualification_country: Text | None = None
    equivalency: Text | None = None
    recognition: Text | None = None
    exam: Text | None = None
    exam_score: NonNegative | None = None


LanguageTest = Literal["ielts_academic", "ielts_unspecified", "ielts_general", "toefl_ibt", "toefl_pbt", "toefl_unspecified", "cambridge", "pte_academic",
                       "duolingo", "german", "other"]


class LanguageRequirement(RequirementRecord):
    test: LanguageTest | None = None
    qualification: Text | None = None
    overall_score: NonNegative | None = None
    reading: NonNegative | None = None
    writing: NonNegative | None = None
    listening: NonNegative | None = None
    speaking: NonNegative | None = None
    each_component: NonNegative | None = None
    validity_duration: Positive | None = None
    validity_unit: Unit | None = None
    exemption: Text | None = None
    medium_of_instruction: Text | None = None
    preparation: Text | None = None


class ProfessionalRequirement(RequirementRecord):
    experience: NonNegative | None = None
    experience_unit: Unit | None = None
    experience_months: NonNegative | None = None
    professional_field: Text | None = None
    internship: Text | None = None
    qualification: Text | None = None
    license: Text | None = None


class DocumentRequirement(RequirementRecord):
    document: Text | None = None
    count: Count | None = None
    format: Text | None = None
    issuing_authority: Text | None = None
    certification: Text | None = None
    translation: Text | None = None
    submission_method: Text | None = None
    submission_stage: Literal["application", "after_admission", "enrollment"] | None = None
    deadline: DateValue | None = None
    exemption: Text | None = None


class DeadlineRecord(ScopedRecord):
    kind: Literal["application", "priority", "final", "document_submission", "scholarship", "enrollment",
                  "rolling"] | None = None
    semester: Text | None = None
    opening_date: DateValue | None = None
    closing_date: DateValue | None = None
    round: Text | None = None
    visa_applicability: Text | None = None
    timezone: Text | None = None
    rolling: bool | None = None
    original_text: Text | None = None


class ApplicationProcedure(ScopedRecord):
    portal_url: URL | None = None
    platform: Text | None = None
    direct_application: bool | None = None
    steps: list[Text] | None = None
    preliminary_evaluation: Text | None = None
    interview: Text | None = None
    examination: Text | None = None
    enrollment_conditions: Text | None = None
    instructions: Text | None = None


RECORD_MODELS: dict[str, type[GroundedRecord]] = {
    "university": UniversityIdentity, "program": ProgramIdentity, "study": StudyOption,
    "fee": FinancialRecord, "academic": AcademicRequirement, "language": LanguageRequirement,
    "professional": ProfessionalRequirement, "document": DocumentRequirement,
    "deadline": DeadlineRecord, "procedure": ApplicationProcedure,
}


class ExtractionLimits(Contract):
    context_tokens: int = Field(8192, ge=1024, le=131072)
    max_input_tokens: int = Field(6000, ge=256)
    output_tokens: int = Field(1536, ge=128)
    max_evidence_chars: int = Field(9000, ge=100)
    max_chunks: int = Field(12, ge=1)
    max_chunk_chars: int = Field(2400, ge=100, le=4000)
    max_calls: int = Field(5, ge=1, le=50)
    max_retries: int = Field(1, ge=0, le=5)
    call_timeout: float = Field(120, gt=0, le=3600)
    total_timeout: float = Field(300, gt=0, le=7200)

    @model_validator(mode="after")
    def context_budget(self):
        if self.output_tokens + 256 >= self.context_tokens:
            raise ValueError("context must reserve space for evidence and instructions")
        return self


class Diagnostic(Contract):
    code: str
    message: str
    batch: str | None = None
    extraction_method: Literal["deterministic", "llm"] | None = None
    record_kind: str | None = None
    field: str | None = None
    proposed: JsonValue | None = None
    evidence: list[EvidenceReference] = Field(default_factory=list)


class BatchMetrics(Contract):
    topic: str
    considered: int = 0
    included: list[str] = Field(default_factory=list)
    omitted: list[str] = Field(default_factory=list)
    omitted_topics: list[str] = Field(default_factory=list)
    estimated_input_tokens: int = 0
    evidence_chars: int = 0
    status: Literal["complete", "partial", "failed", "omitted"] = "omitted"
    attempts: int = 0


class ExtractionMetrics(Contract):
    model: str | None = None
    calls: int = 0
    retries: int = 0
    deterministic_seconds: float = 0
    deterministic_proposals: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    inference_seconds: float = 0
    duration_seconds: float = 0
    evidence_considered: int = 0
    evidence_included: int = 0
    evidence_omitted: int = 0
    duplicate_chunks: int = 0
    batches: list[BatchMetrics] = Field(default_factory=list)


class Target(Contract):
    university: str
    university_url: str | None
    program_name: str | None
    program_url: str | None
    discovered_degree: str
    research_source_key: str | None


class ExtractionResult(Contract):
    schema_version: Literal["1.0"] = "1.0"
    extracted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    target: Target
    university: UniversityIdentity = Field(default_factory=UniversityIdentity)
    program: ProgramIdentity = Field(default_factory=ProgramIdentity)
    study_options: list[StudyOption] = Field(default_factory=list)
    financial: list[FinancialRecord] = Field(default_factory=list)
    academic: list[AcademicRequirement] = Field(default_factory=list)
    language: list[LanguageRequirement] = Field(default_factory=list)
    professional: list[ProfessionalRequirement] = Field(default_factory=list)
    documents: list[DocumentRequirement] = Field(default_factory=list)
    deadlines: list[DeadlineRecord] = Field(default_factory=list)
    application: list[ApplicationProcedure] = Field(default_factory=list)
    sources: list[SourceInfo] = Field(default_factory=list)
    evidence_chunks: list[ChunkInfo] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    research_status: str
    research_gaps: list[str] = Field(default_factory=list)
    extraction_status: Literal["complete", "partial", "failed", "not_researched"] = "not_researched"
    metrics: ExtractionMetrics = Field(default_factory=ExtractionMetrics)
    limits: ExtractionLimits

    def records(self):
        yield "university", self.university
        yield "program", self.program
        for kind, records in (("study", self.study_options), ("fee", self.financial),
                              ("academic", self.academic), ("language", self.language),
                              ("professional", self.professional), ("document", self.documents),
                              ("deadline", self.deadlines), ("procedure", self.application)):
            for record in records:
                yield kind, record
