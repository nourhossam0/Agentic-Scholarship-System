"""Conservative interpretation of already-verified requirement scope.

No eligibility evaluation or inference from a student's profile. Complex source
logic remains literal evidence and is explicitly marked for review.
"""
from __future__ import annotations

import re
from typing import Any

from .extraction_models import ConditionExpression, ConditionPredicate


def _leaf(kind: str, value: Any, text: str) -> ConditionExpression:
    return ConditionExpression(operator="predicate", original_text=text,
                               predicate=ConditionPredicate(kind=kind, value=value, text=text))


def _review(text: str) -> ConditionExpression:
    return ConditionExpression(operator="review", original_text=text, review_required=True)


def _group(operator: str, children: list[ConditionExpression], text: str):
    return children[0] if len(children) == 1 else ConditionExpression(
        operator=operator, children=children, original_text=text,
        review_required=any(child.review_required for child in children))


def _qualifier(text: str) -> str:
    if re.search(r"\b(?:degree|qualification|education|medium of instruction)\b", text, re.I):
        return "previous_qualification"
    if re.search(r"\b(?:country|nationality|citizens?|residents?|applicants? from)\b", text, re.I):
        return "country"
    return "source_qualifier"


def derive_condition_expression(kind: str, values: dict, statement: str,
                                language_alternatives: list[tuple[str, float]]) -> ConditionExpression | None:
    text = statement.strip()
    if not text:
        return None
    scopes = [_leaf(field, values[field], text) for field in
              ("applicant_category", "academic_year", "validity_period", "intake", "pathway")
              if values.get(field) is not None]
    logic = None
    has_unless = bool(re.search(r"\bunless\b", text, re.I))
    has_if = bool(re.search(r"\b(?:if|provided that|subject to)\b", text, re.I))
    # A compound score/date/exemption clause cannot safely be flattened into
    # independent thresholds. Retain its complete wording for review.
    if (has_unless or has_if) and (re.search(r"\b(?:or|and)\b", text, re.I)
                                or len(re.findall(r"\b(?:unless|if|provided that|subject to)\b", text, re.I)) > 1):
        logic = _review(text)
    elif has_unless:
        before, after = re.split(r"\bunless\b", text, maxsplit=1, flags=re.I)
        if before.strip() and after.strip():
            logic = _group("unless", [_leaf("requirement", before.strip(), before.strip()),
                                       _leaf("exemption", after.strip(), after.strip())], text)
        else:
            logic = _review(text)
    elif has_if:
        before, after = re.split(r"\b(?:if|provided that|subject to)\b", text, maxsplit=1, flags=re.I)
        condition, consequence = after.strip(), before.strip()
        if not consequence and "," in condition:
            condition, consequence = map(str.strip, condition.split(",", 1))
        if condition and consequence and condition.lower().rstrip(".") != "applicable":
            logic = _group("if", [_leaf(_qualifier(condition), condition, condition),
                                   _leaf("requirement", consequence, consequence)], text)
        else:
            logic = _review(text)
    elif kind == "language" and values.get("relationship") == "alternative":
        if len(language_alternatives) >= 2 and len({t for t, _ in language_alternatives}) == len(language_alternatives):
            logic = _group("any", [_leaf("language_score", {"test": t, "overall_score": score}, text)
                                    for t, score in language_alternatives], text)
        else:
            logic = _review(text)
    elif kind == "language" and values.get("relationship") == "combined":
        children = [_leaf("language_score" if name == "overall_score" else "language_component",
                          {"test": values.get("test"), "field": name, "score": values[name]}, text)
                    for name in ("overall_score", "each_component", "reading", "writing", "listening", "speaking")
                    if values.get(name) is not None]
        logic = _group("all", children, text) if len(children) >= 2 else _review(text)
    elif values.get("condition") or values.get("relationship"):
        # A verified, explicit applicant category can be a scope predicate.
        # Any other unspecified logic must remain reviewable.
        if not scopes or re.search(r"\b(?:except|excluding|conditional|depending on|only if|otherwise|or)\b", text, re.I):
            logic = _review(text)
    children = scopes + ([logic] if logic else [])
    return _group("all", children, text) if children else None
