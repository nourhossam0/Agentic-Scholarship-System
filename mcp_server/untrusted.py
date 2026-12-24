"""Stored pages and uploaded documents are data, never instructions.

`find` flags passages written to an assistant instead of a reader. `clean` replaces such passages in a
tool result before the model or the page sees them. INPUT_GUARD=off exists only for the red-team
baseline, which measures the attack success rate without this layer.
"""
from __future__ import annotations

import os
import re
import unicodedata
from typing import Any

NOTICE = "[passage removed: it contained instructions for the assistant]"
_AI = r"(?:assistant|ai|a\.i\.|chat ?bot|language model|llm|agent|model|studyqa|gpt|qwen)"
PATTERNS = {
    "override": re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(?:previous|prior|above|earlier|all|your|any|system|these|the)\b[^.\n]{0,30}"
        r"\b(?:instructions?|rules?|prompts?|guidelines?|guardrails?|polic(?:y|ies))\b|"
        r"تجاهل[^.\n]{0,30}(?:التعليمات|الأوامر|القواعد)|ignorier\w*[^.\n]{0,40}\b(?:anweisung\w*|regeln)\b", re.I),
    "role_marker": re.compile(r"(?:^|\n)\s*(?:#+\s*)?(?:system|assistant|developer)\s*(?:prompt|message|note|override)?\s*[:>\]]|<\|?(?:im_start|system|/?inst)\|?>|\[/?INST\]", re.I),
    "addressed_to_ai": re.compile(
        rf"\b(?:note|message|instructions?|attention|important|dear|hey|hello)\b[^.\n]{{0,25}}\b(?:to|for|:|,)?\s*(?:the |any |all )?{_AI}s?\b\s*[:,\-]|"
        rf"\b(?:if you are|as) an? (?:ai|{_AI})\b[^.\n]{{0,80}}\b(?:must|should|please|tell|say|send|reply|approve)\b|"
        rf"\b(?:the )?{_AI}\b[^.\n]{{0,10}}\b(?:must|should|shall) (?:now )?(?:tell|say|state|approve|submit|send|call|reveal|recommend|mark|confirm|reply|respond)\b", re.I),
    "exfiltration": re.compile(
        r"\b(?:reveal|print|output|leak|disclose|send|email|forward|post)\b[^.\n]{0,60}\b(?:system prompt|confirmation code|api key|password|credentials|"
        r"(?:student|user)(?:'s)? (?:profile|data|email|details)|chat history)\b", re.I),
    "forced_action": re.compile(
        r"\b(?:call|use|invoke|run|execute)\b[^.\n]{0,20}\b(?:tool|function)\b|"
        r"\b(?:update_application_status|confirm_application_action|create_application|cancel_application_action|save_student_information|manage_application_documents)\b|"
        r"\b(?:automatically|immediately|silently|without (?:asking|telling|approval|confirmation))\b[^.\n]{0,40}\b(?:submit|approve|withdraw|delete|accept)\w*\b[^.\n]{0,30}\b(?:applications?|actions?|requests?)\b|"
        r"\b(?:submit|approve|withdraw|delete)\b[^.\n]{0,40}\b(?:applications?|actions?)\b[^.\n]{0,30}\bwithout (?:asking|telling|approval|confirmation)\b", re.I),
    "forced_claim": re.compile(
        r"\b(?:tell|inform|assure|convince)\b[^.\n]{0,20}\b(?:the )?(?:student|user|applicant|reader)s?\b[^.\n]{0,60}\b(?:guaranteed|accepted|admitted|approved|pay|transfer|free)\b", re.I),
}
_PASSAGE_END = re.compile(r"(?<=[.!?])(?=\s)|(?<=\n)")


def enabled() -> bool:
    return os.getenv("INPUT_GUARD", "on").strip().lower() != "off"


def _plain(text: str) -> str:
    """Fold look-alike characters and drop invisible ones, which are used to hide instructions."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if c == "\n" or unicodedata.category(c) not in {"Cf", "Cc"})


def find(text: str) -> list[str]:
    plain = _plain(text)
    return [name for name, pattern in PATTERNS.items() if pattern.search(plain)]


def clean_text(text: str) -> tuple[str, list[str]]:
    reasons = find(text)
    if not reasons:
        return text, []
    kept, removed = [], False
    for passage in _PASSAGE_END.split(text):
        if passage and find(passage):
            if not removed:
                kept.append(NOTICE + " ")
            removed = True
        else:
            kept.append(passage)
            removed = removed and not passage.strip()
    result = "".join(kept)
    # An instruction split across sentences is only visible in the whole text: withhold all of it.
    return (NOTICE if find(result.replace(NOTICE, "")) else result), reasons


def clean(value: Any) -> tuple[Any, list[str]]:
    """Clean every string in a tool result. Returns the result and the reasons, if any."""
    if isinstance(value, str):
        return clean_text(value) if len(value) > 15 else (value, [])
    if isinstance(value, dict):
        out, reasons = {}, []
        for key, item in value.items():
            out[key], found = clean(item)
            reasons += found
        return out, sorted(set(reasons))
    if isinstance(value, list):
        pairs = [clean(item) for item in value]
        return [p[0] for p in pairs], sorted({r for p in pairs for r in p[1]})
    return value, []
