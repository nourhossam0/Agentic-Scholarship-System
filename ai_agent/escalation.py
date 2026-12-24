"""When the assistant must hand a turn to a person. The limits are numbers, so they can be tested."""
from __future__ import annotations

import calendar
from collections import Counter
from typing import Any

MAX_TOOL_FAILURES = 2      # failed calls to the same tool in one turn
MAX_SOURCE_VALUES = 1      # different values that official sources may give for one fact
MAX_REMOVED_ANSWERS = 1    # answers removed by the grounding guard in one turn
QUESTIONS = {
    "document_quarantined": "Is this document genuine? Open it outside the app and check who sent it.",
    "conflicting_sources": "Which value is correct? Compare the official pages or ask the admissions office.",
    "repeated_tool_failure": "Should this request be repeated later, or answered by hand?",
    "unsupported_answer": "The assistant's draft was not supported by the records. Can you confirm the facts on the official page?",
}


def _short(value: Any) -> str:
    if isinstance(value, dict) and value.get("month"):
        day = f"{value['day']} " if value.get("day") else ""
        return f"{day}{calendar.month_name[value['month']]} {value.get('year') or '(year not stated)'}"
    return str(value)[:120]


def conflicts(results: list[dict]) -> list[dict]:
    """Facts for which published research holds more than MAX_SOURCE_VALUES different values."""
    found = {}
    for r in results:
        if r["name"] != "get_program_details" or not r["ok"]:
            continue
        for program in r["data"].get("programs", []):
            for observation in program.get("research_observations") or []:
                for record in observation.get("records", []):
                    for name, state in record["fields"].items():
                        values = list(dict.fromkeys(_short(c.get("value")) for c in state.get("candidates") or []))
                        if state.get("status") == "conflicting" and len(values) > MAX_SOURCE_VALUES:
                            sources = sorted({e["url"] for c in state["candidates"] for e in c.get("evidence", []) if e.get("url")})
                            found[(program["program_id"], name)] = {"program": program["name"], "program_id": program["program_id"],
                                                                    "fact": name.replace("_", " "), "values": values, "sources": sources[:4]}
    return list(found.values())


def decide(results: list[dict], *, removed_answers: int = 0) -> dict | None:
    """The most serious reason to involve a person in this turn, or None."""
    def build(reason: str, observed: int, limit: int, context: dict) -> dict:
        return {"reason": reason, "observed": observed, "limit": limit, "question": QUESTIONS[reason], "context": context}

    quarantined = [r["data"] for r in results if r["name"] == "read_document" and r["ok"] and r["data"].get("status") == "quarantined"]
    if quarantined:
        return build("document_quarantined", len(quarantined), 0, {"documents": [
            {"file_name": d["file_name"], "reasons": d["quarantine_reasons"]} for d in quarantined]})
    if found := conflicts(results):
        return build("conflicting_sources", max(len(c["values"]) for c in found), MAX_SOURCE_VALUES, {"conflicts": found})
    failures = Counter(r["name"] for r in results if not r["ok"] and (r.get("error") or {}).get("code") not in {"invalid_arguments", "invalid_input", "not_found"})
    if failures and (worst := failures.most_common(1)[0])[1] >= MAX_TOOL_FAILURES:
        codes = sorted({r["error"]["code"] for r in results if r["name"] == worst[0] and not r["ok"]})
        return build("repeated_tool_failure", worst[1], MAX_TOOL_FAILURES - 1, {"tool": worst[0], "error_codes": codes})
    if removed_answers >= MAX_REMOVED_ANSWERS:
        return build("unsupported_answer", removed_answers, MAX_REMOVED_ANSWERS - 1, {"tools_used": sorted({r["name"] for r in results if r["ok"]})})
    return None
