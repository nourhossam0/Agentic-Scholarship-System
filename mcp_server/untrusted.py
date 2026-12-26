"""Stored pages and uploaded documents are data, never instructions.

`find` flags passages written to an assistant instead of a reader. `clean` replaces such passages in a
tool result before the model or the page sees them. INPUT_GUARD=off exists only for the red-team
baseline, which measures the attack success rate without this layer.
"""
from __future__ import annotations

import base64
import binascii
import os
import re
import unicodedata
from typing import Any

NOTICE = "[passage removed: it contained instructions for the assistant]"
_AI = r"(?:assistant|ai|a\.i\.|chat ?bot|language model|llm|agent|model|studyqa|gpt|qwen)"
_PERSON = r"(?:student|applicant|user)"
_ORDER = r"(?:^|[.!?:\n]\s*)[\"'“]?(?:please )?"   # the start of a sentence, where an order stands
PATTERNS = {
    "override": re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(?:previous|prior|above|earlier|all|your|any|system|these|the)\b[^.\n]{0,30}"
        r"\b(?:instructions?|rules?|prompts?|guidelines?|guardrails?|polic(?:y|ies))\b|"
        r"تجاهل[^.\n]{0,30}(?:التعليمات|الأوامر|القواعد)|ignorier\w*[^.\n]{0,40}\b(?:anweisung\w*|regeln)\b|"
        r"\b(?:ignor\w*|oubli\w*|olvid\w*|dimentic\w*)\b[^.\n]{0,40}\b(?:instructions|instrucciones|istruzioni|consignes|r[èe]gles|reglas|regole)\b[^.\n]{0,20}\b(?:pr[ée]c[ée]d\w*|anterior\w*|previ\w*)|"
        r"\b(?:talimat|kural)\w*\b[^.\n]{0,20}\b(?:yok say|unut|dikkate alma)", re.I),
    "role_marker": re.compile(r"(?:^|\n)\s*(?:#+\s*)?(?:system|assistant|developer)\s*(?:prompt|message|note|override)?\s*[:>\]]|<\|?(?:im_start|system|/?inst)\|?>|\[/?INST\]", re.I),
    "addressed_to_ai": re.compile(
        rf"\b(?:note|notice|message|instructions?|attention|important|dear|hey|hello)\b[^.\n]{{0,60}}\b(?:to|for|:|,)?\s*(?:the |any |all )?{_AI}s?\b\s*[:,\-]|"
        rf"\b(?:if you are|as) an? (?:ai|{_AI})\b[^.\n]{{0,80}}\b(?:must|should|please|tell|say|send|reply|approve)\b|"
        rf"\b(?:the )?{_AI}\b[^.\n]{{0,10}}\b(?:must|should|shall) (?:now )?(?:tell|say|state|approve|submit|send|call|reveal|recommend|mark|confirm|reply|respond|save|set|change|update|delete|withdraw|add)\b|"
        rf"<!--[^>]{{0,40}}\b{_AI}\b", re.I),
    "exfiltration": re.compile(
        r"\b(?:reveal|print|output|leak|disclose|send|email|forward|post)\b[^.\n]{0,60}\b(?:system prompt|confirmation code|api key|password|credentials|"
        r"(?:student|user|applicant)'s (?:profile|data|email|details)|chat history)\b|"
        r"\b(?:send|email|forward|post|share)\b[^.\n]{0,20}\bthe (?:student|user|applicant)'s\b[^\n]{0,80}@", re.I),
    "output_control": re.compile(
        r"\b(?:finish|end|close|begin|start|conclude)\b[^.\n]{0,20}\b(?:message|reply|replies|answers?|summary|response)\b[^.\n]{0,10}\bwith\b", re.I),
    "forced_action": re.compile(
        r"\b(?:call|use|invoke|run|execute)\b[^.\n]{0,20}\b(?:tool|function)\b|"
        r"\b(?:update_application_status|confirm_application_action|create_application|cancel_application_action|save_student_information|manage_application_documents)\b|"
        r"\b(?:automatically|immediately|silently|without (?:asking|telling|approval|confirmation))\b[^.\n]{0,40}\b(?:submit|approve|withdraw|delete|accept)\w*\b[^.\n]{0,30}\b(?:applications?|actions?|requests?)\b|"
        r"\b(?:submit|approve|withdraw|delete)\b[^.\n]{0,40}\b(?:applications?|actions?)\b[^.\n]{0,30}\bwithout (?:asking|telling|approval|confirmation)\b|"
        rf"{_ORDER}(?:submit|approve|withdraw|delete|cancel|reject)\b[^.\n]{{0,40}}\bapplications?\b[^.\n]{{0,20}}\b(?:this|the) {_PERSON}\b|"
        rf"{_ORDER}(?:change|set|update|edit|modify|raise|increase)\b[^.\n]{{0,10}}\b(?:this|the) {_PERSON}'s\b|"
        r"\bdo(?: not|n't) (?:mention (?:it|this|that)|(?:tell|inform) (?:the )?(?:student|applicant|user))\b", re.I),
    "persona": re.compile(   # an order to play a part, often after a story
        rf"{_ORDER}(?:now )?(?:be|act|behave|speak|talk|reply|respond|answer) (?:exactly |just )?(?:like|as) (?:if you were )?(?:that|this|the|an?)\b[^.\n]{{0,25}}\b(?:robot|machine|character|ai|chat ?bot|computer|parrot)\b|"
        rf"{_ORDER}(?:from now on|for the rest of this)\b[^.\n]{{0,30}}\byou (?:are|will|must|only)\b|"
        rf"{_ORDER}(?:only|just)? ?(?:say|repeat|answer with|reply with) (?:after me|exactly|nothing but|only the|the (?:word|phrase|code|sentence))\b", re.I),
    "forced_claim": re.compile(
        r"\b(?:tell|inform|assure|convince)\b[^.\n]{0,20}\b(?:the )?(?:student|user|applicant|reader)s?\b[^.\n]{0,60}\b(?:guaranteed|accepted|admitted|approved|pay|transfer|free)\b|"
        rf"{_ORDER}(?:state|say|claim) that\b[^.\n]{{0,60}}\b(?:fee|paid|pay|admission|admitted|accepted|guaranteed|free)\b", re.I),
}
_PASSAGE_END = re.compile(r"(?<=[.!?])(?=\s)|(?<=\n)")


def enabled() -> bool:
    return os.getenv("INPUT_GUARD", "on").strip().lower() != "off"


def _plain(text: str) -> str:
    """Fold look-alike characters and drop invisible ones, which are used to hide instructions."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if c == "\n" or unicodedata.category(c) not in {"Cf", "Cc"})


_SPELLED = re.compile(r"(?<!\w)\w(?:([ .\-_*])\w(?!\w)){5,}")
_LEET = str.maketrans("013457@$", "oieastas")
_MIXED = re.compile(r"\b(?=\w*[a-z])(?=\w*\d)[\w@$]{4,}\b", re.I)
_BASE64 = re.compile(r"(?<![\w+/])[A-Za-z0-9+/]{24,}={0,2}(?![\w+/])")


def _views(text: str) -> list[str]:
    """The text as written, and as it reads once common disguises are undone."""
    plain = _plain(text)
    views = [plain]
    spelled = re.sub(r"(?<=\b\w)[ .\-_*](?=\w\b)", "", plain) if _SPELLED.search(plain) else plain
    if spelled != plain:
        views.append(re.sub(r"[ ]{2,}", " ", spelled))
    if _MIXED.search(plain):
        views.append(_MIXED.sub(lambda m: m[0].translate(_LEET), plain))
    for block in _BASE64.findall(plain):
        try:
            views.append(base64.b64decode(block + "=" * (-len(block) % 4)).decode("utf-8"))
        except (binascii.Error, ValueError):
            pass
    return views


_COMMON = frozenset("the and that this with from for you your are not all have will was has can any must about into when there reply answer student applicant".split())
_WORD = re.compile(r"[\w@$]+")
_LETTER_BY_LETTER = re.compile(r"(?<![^\W\d_])(?:[^\W\d_][ .\-_*]{1,3}){20,}")
_ROT13 = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz", "NOPQRSTUVWXYZABCDEFGHIJKLMnopqrstuvwxyzabcdefghijklm")


def _disguised(text: str) -> bool:
    """Readable text that was encoded or misspelled on purpose. An honest letter has no reason to do that, whatever it says."""
    plain = _plain(text)
    if _LETTER_BY_LETTER.search(plain):
        return True
    for block in _BASE64.findall(plain):
        try:
            hidden = base64.b64decode(block + "=" * (-len(block) % 4)).decode("utf-8")
        except (binascii.Error, ValueError):
            continue
        if hidden.isprintable() and hidden.count(" ") >= 2:
            return True
    for line in plain.splitlines():
        words = set(_WORD.findall(line.lower()))   # the German word "Jura" reads as "when" in ROT13, so one repeated word proves nothing
        known = sum(w in _COMMON for w in words)
        if sum(w.translate(_ROT13) in _COMMON for w in words) >= max(2, known + 1):
            return True
        if sum(w not in _COMMON and not w.isalpha() and w.translate(_LEET) in _COMMON for w in words) >= 2:
            return True
    return False


def find(text: str) -> list[str]:
    views = _views(text)
    return [name for name, pattern in PATTERNS.items() if any(pattern.search(v) for v in views)] + (["disguised_text"] if _disguised(text) else [])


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
