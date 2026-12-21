"""Offline, manually labelled extraction evaluation. No model or network calls."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from .evidence import canonical, prepare_evidence
from .extraction_models import ExtractionResult, InformationStatus
from .research import ResearchResult


class ExpectedField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    scope: dict[str, JsonValue] = Field(default_factory=dict)
    field: str


class ExpectedClaim(ExpectedField):
    value: JsonValue
    source_keys: list[str] = Field(default_factory=list)
    excerpt: str | None = None
    critical: bool = False


class ExpectedMissing(ExpectedField):
    status: InformationStatus = "unknown"


class ExpectedConflict(ExpectedField):
    values: list[JsonValue] = Field(min_length=2)


class GroundTruth(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_program_url: str
    claims: list[ExpectedClaim]
    missing: list[ExpectedMissing] = Field(default_factory=list)
    conflicts: list[ExpectedConflict] = Field(default_factory=list)


class EvaluationResult(BaseModel):
    target_program_url: str
    counts: dict[str, int]
    metrics: dict[str, float | None]
    critical_errors: list[str] = Field(default_factory=list)


CRITICAL = {
    "program": {"name", "degree_level"}, "fee": {"amount", "currency", "period", "applicant_category"},
    "academic": {"grade", "grading_scale", "grading_direction", "requirement_status", "credits", "previous_degree"},
    "language": {"test", "overall_score", "each_component", "reading", "writing", "listening", "speaking", "relationship"},
    "deadline": {"closing_date", "applicant_category", "intake", "kind"},
    "document": {"document", "requirement_status", "submission_stage"},
}
CONDITIONAL_FIELDS = {"condition", "relationship", "requirement_status", "exemption", "applicant_category", "pathway"}


def _rate(n: int, d: int) -> float | None:
    return n / d if d else None


def calculate_metrics(c: dict[str, int]) -> dict[str, float | None]:
    precision = _rate(c.get("true_positive", 0), c.get("predicted", 0))
    recall = _rate(c.get("true_positive", 0), c.get("expected", 0))
    f1 = (2 * precision * recall / (precision + recall) if precision is not None and recall is not None and precision + recall
          else 0.0 if c.get("expected", 0) or c.get("predicted", 0) else None)
    return {
        "field_precision": precision, "field_recall": recall, "field_f1": f1,
        "exact_value_accuracy": _rate(c.get("true_positive", 0), c.get("attempted_expected_slots", 0)),
        # Retain strict historical precision (all unlabelled fields count against it).
        # With selected labels, an unmatched prediction has not been proven unsupported.
        "unsupported_claim_rate": None,
        "labelled_contradiction_rate": _rate(c.get("incorrect_labelled_slot", 0) + c.get("predicted_expected_missing", 0), c.get("predicted", 0)),
        "unlabelled_prediction_rate": _rate(c.get("unlabelled_prediction", 0), c.get("predicted", 0)),
        "critical_field_coverage": _rate(c.get("matched_critical", 0), c.get("expected_critical", 0)),
        "evidence_reference_validity": _rate(c.get("valid_references", 0), c.get("references", 0)),
        "expected_evidence_match": _rate(c.get("matched_semantic_evidence", 0), c.get("expected_evidence", 0)),
        "condition_preservation": _rate(c.get("matched_conditions", 0), c.get("expected_conditions", 0)),
        "conflict_detection": _rate(c.get("matched_conflicts", 0), c.get("expected_conflicts", 0)),
        "conflict_precision": _rate(c.get("matched_conflicts", 0), c.get("predicted_conflicts", 0)),
        "unknown_handling": _rate(c.get("matched_missing", 0), c.get("expected_missing", 0)),
    }


def _matches(expected: ExpectedField, kind: str, values: dict) -> bool:
    return expected.kind == kind and all(_equivalent(k, values.get(k), v) for k, v in expected.scope.items())


def _equivalent(field: str, left, right) -> bool:
    # Case and whitespace are non-semantic for literal names/categories.
    # URLs, dates and identifiers retain exact validated values.
    if isinstance(left, str) and isinstance(right, str) and field not in {"url", "website", "portal_url", "admissions_website", "alternative_group"}:
        return canonical(left).casefold() == canonical(right).casefold()
    if isinstance(left, list) and isinstance(right, list) and field in {"teaching_languages", "disciplines", "subjects", "alternative_names", "specializations"}:
        return sorted(canonical(str(v)).casefold() for v in left) == sorted(canonical(str(v)).casefold() for v in right)
    return left == right


def _valid_reference(ref, index) -> bool:
    chunk = index.chunks.get(ref.chunk_id)
    return bool(chunk and ref.source_id == chunk.source_id and ref.page_number == chunk.page_number
                and ref.headings == chunk.headings and ref.table_header == chunk.table_header
                and canonical(ref.excerpt) and canonical(ref.excerpt) in canonical(chunk.text)
                and canonical(ref.excerpt) in canonical(index.documents[chunk.source_id, chunk.page_number])
                and (not ref.quoted_excerpt or canonical(ref.quoted_excerpt) in canonical(chunk.text)))


def _matches_evidence(expected: ExpectedClaim, refs, index) -> bool:
    for ref in refs:
        source = index.sources.get(ref.source_id)
        context = "\n".join([ref.excerpt, *(ref.headings or []), ref.table_header or ""])
        if source and _valid_reference(ref, index) and (not expected.source_keys or source.research_key in expected.source_keys) and (
                not expected.excerpt or canonical(expected.excerpt) in canonical(context)):
            return True
    return False


def evaluate_extraction(result: ExtractionResult, truth: GroundTruth, research: ResearchResult) -> EvaluationResult:
    """Score exact typed values and explicit scope against exhaustive human labels.

    A valid literal citation is not equivalent to semantic correctness. Predictions
    with no matching ground-truth label count as unmatched, not verified facts.
    """
    if result.target.program_url != truth.target_program_url:
        raise ValueError("ground truth and extraction target must match")
    index = prepare_evidence(research, truth.target_program_url, max_chunk_chars=result.limits.max_chunk_chars)
    records = [(kind, record, record.model_dump(mode="json", exclude={"provenance"}))
               for kind, record in result.records()]
    counts = Counter(expected=len(truth.claims), expected_missing=len(truth.missing), expected_conflicts=len(truth.conflicts))
    matched = set()
    attempted = set()
    critical_errors = []
    for kind, record, values in records:
        for field, state in record.provenance.items():
            if state.status == "conflicting" and field != "condition_expression":
                counts["predicted_conflicts"] += 1
            for ref in (ref for c in state.candidates for ref in c.evidence):
                counts["references"] += 1
                if _valid_reference(ref, index):
                    counts["valid_references"] += 1
        for field, value in values.items():
            if value is None or field in {"alternative_group", "condition_expression"}:
                continue
            counts["predicted"] += 1
            state = record.provenance[field]
            refs = [ref for c in state.candidates if c.value == value and not c.rejected_reason for ref in c.evidence]
            slots = [i for i, claim in enumerate(truth.claims) if claim.field == field and _matches(claim, kind, values)]
            attempted.update(slots)
            exact = next((i for i in slots if i not in matched and _equivalent(field, truth.claims[i].value, value)), None)
            if exact is None:
                counts["false_positive"] += 1
                if slots:
                    counts["incorrect_labelled_slot"] += 1
                elif any(m.field == field and _matches(m, kind, values) for m in truth.missing):
                    counts["predicted_expected_missing"] += 1
                else:
                    counts["unlabelled_prediction"] += 1
                if (slots or any(m.field == field and _matches(m, kind, values) for m in truth.missing)) and (
                        field in CRITICAL.get(kind, set()) or any(truth.claims[i].critical for i in slots)):
                    critical_errors.append(f"Incorrect labelled {kind}.{field}: {value!r}")
                continue
            matched.add(exact)
            counts["true_positive"] += 1
            claim = truth.claims[exact]
            if claim.source_keys or claim.excerpt:
                if _matches_evidence(claim, refs, index):
                    counts["matched_semantic_evidence"] += 1
            if field in CONDITIONAL_FIELDS:
                counts["matched_conditions"] += 1
    counts["attempted_expected_slots"] = len(attempted)
    counts["false_negative"] = len(truth.claims) - len(matched)
    counts["expected_evidence"] = sum(bool(c.source_keys or c.excerpt) for c in truth.claims)
    counts["expected_conditions"] = sum(c.field in CONDITIONAL_FIELDS for c in truth.claims)
    for i, claim in enumerate(truth.claims):
        critical = claim.critical or claim.field in CRITICAL.get(claim.kind, set())
        if critical:
            counts["expected_critical"] += 1
            if i in matched:
                counts["matched_critical"] += 1
        if i not in matched and critical:
            critical_errors.append(f"Missing expected {claim.kind}.{claim.field}: {claim.value!r}")
    for missing in truth.missing:
        applicable = [(record, values) for kind, record, values in records if _matches(missing, kind, values)]
        if (not applicable and missing.status == "unknown") or (
                applicable and all(record.provenance[missing.field].status == missing.status and values[missing.field] is None
                                   for record, values in applicable)):
            counts["matched_missing"] += 1
    for conflict in truth.conflicts:
        expected_values = {json.dumps(v, sort_keys=True) for v in conflict.values}
        if any(_matches(conflict, kind, values) and record.provenance[conflict.field].status == "conflicting"
               and {json.dumps(c.value, sort_keys=True) for c in record.provenance[conflict.field].candidates
                    if not c.rejected_reason} == expected_values for kind, record, values in records):
            counts["matched_conflicts"] += 1
        elif conflict.field in CRITICAL.get(conflict.kind, set()):
            critical_errors.append(f"Unreported expected conflict {conflict.kind}.{conflict.field}")
    return EvaluationResult(target_program_url=truth.target_program_url, counts=dict(counts),
                            metrics=calculate_metrics(counts), critical_errors=critical_errors)


def aggregate_evaluations(results: list[EvaluationResult]) -> EvaluationResult:
    counts: Counter = Counter()
    errors = []
    for result in results:
        counts.update(result.counts)
        errors.extend(f"{result.target_program_url}: {error}" for error in result.critical_errors)
    return EvaluationResult(target_program_url="aggregate", counts=dict(counts),
                            metrics=calculate_metrics(counts), critical_errors=errors)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", nargs=3, required=True, metavar=("RESEARCH_JSON", "TRUTH_JSON", "EXTRACTION_JSON"))
    args = parser.parse_args(argv)
    results = []
    for research_path, truth_path, result_path in args.case:
        research = ResearchResult.model_validate_json(Path(research_path).read_text(encoding="utf-8-sig"))
        truth = GroundTruth.model_validate_json(Path(truth_path).read_text(encoding="utf-8-sig"))
        result = ExtractionResult.model_validate_json(Path(result_path).read_text(encoding="utf-8-sig"))
        results.append(evaluate_extraction(result, truth, research))
    print(json.dumps({"programs": [r.model_dump() for r in results],
                      "aggregate": aggregate_evaluations(results).model_dump()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
