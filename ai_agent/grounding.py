"""Deterministic output guard: the model's prose may only state facts the turn can support.

A reply is accepted when every amount, percentage, date, long number and link in it appears in tool
results, the saved profile or the student's own words, and it does not promise admission or funding.
Otherwise the caller falls back to text rendered directly from the tool results.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from mcp_server.normalization import plain_characters

_MONTHS = {m: i for i, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
    ("december", "dec")), 1) for m in names}
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\b\.?"
_DATES = (
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}(?:,?\s+(\d{{4}}))?", re.I),
     lambda m: (int(m[3]) if m[3] else None, _MONTHS[m[2].lower()], int(m[1]))),
    (re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", re.I),
     lambda m: (int(m[3]) if m[3] else None, _MONTHS[m[1].lower()], int(m[2]))),
)
_URL = re.compile(r"https?://[^\s<>\"'\])}*`]+", re.I)
_NUMBER = r"\d+(?:\.\d+)?"
_CURRENCY = r"(?:EUR|USD|GBP|euros?|dollars?|pounds?|€|\$|£|يورو|دولار|جنيه)"
_MONEY = re.compile(rf"{_CURRENCY}\s*({_NUMBER})|({_NUMBER})\s*(?:{_CURRENCY}|%|percent\b)", re.I)
_LONG = re.compile(r"(?<![\w.])(\d{3,}(?:\.\d+)?)(?![\w])")
# "3.0" next to a grade or test score. The exact figure must be recorded: the number 3 alone also stands in ids and dates.
_SCORE = r"(?:gpa|grade|average|ielts|toefl)"
_SCORES = re.compile(rf"\b{_SCORE}s?\b[^.\n]{{0,60}}?(?<![\d.])(\d\.\d{{1,2}})(?!\d)|(?<![\d.])(\d\.\d{{1,2}})(?!\d)[^.\n]{{0,20}}?\b{_SCORE}\b", re.I)
# "Most programs expect a GPA of ..." is general talk, not a published rule.
_USUAL = re.compile(rf"\b(?:typical(?:ly)?|usual(?:ly)?|most(?: \w+){{0,3}} (?:programs?|universities)|competitive)\b[^\n]{{0,80}}\b(?:{_SCORE}|thresholds?)\b|"
                    rf"\b{_SCORE}\b[^\n]{{0,60}}\b(?:typical|usual|likely (?:not|too low|insufficient))\b", re.I)
_THOUSANDS = re.compile(r"(?<=\d)[,\u066c\u202f\u00a0](?=\d{3}(?!\d))")
_GUARANTEE = re.compile(
    r"\b(?:you (?:will|are going to) (?:definitely |certainly |surely )?(?:be (?:admitted|accepted)|get (?:in|admitted|accepted))|"
    r"(?:your )?(?:admission|acceptance|scholarship|funding) is (?:guaranteed|assured|certain)|"
    r"guaranteed (?:admission|acceptance|scholarship|funding)|i (?:can )?guarantee)\b|(?:قبولك مضمون|مضمون القبول|هتتقبل أكيد)", re.I)
_NEGATED = re.compile(r"\b(?:not|no|never|cannot|can't|isn't|without|nor)\b[^.!?\n]{0,40}$", re.I)


@dataclass
class GroundingReport:
    ok: bool
    unsupported: list[str] = field(default_factory=list)
    promises: list[str] = field(default_factory=list)


def _normalize(text: str) -> str:
    text = "".join(str(int(c)) if c.isdigit() and not c.isascii() and c.isdecimal() else c for c in text)
    return plain_characters(_THOUSANDS.sub("", text))


def _dates(text: str) -> tuple[list[tuple], str]:
    """All dates, and the text with them blanked so their digits are not checked twice."""
    found = []
    for pattern, build in _DATES:
        def take(m, build=build):
            found.append((build(m), m[0].strip()))
            return " "
        text = pattern.sub(take, text)
    return found, text


def _numbers(text: str) -> set[float]:
    return {float(n) for n in re.findall(_NUMBER, text)}


def check(reply: str, *, evidence: Any, spoken: list[str], used_tools: bool) -> GroundingReport:
    corpus = _normalize("\n".join([json.dumps(evidence, ensure_ascii=False, default=str), *spoken]))
    reply = text = _normalize(reply)
    unsupported = []
    for url in _URL.findall(text):
        if url.rstrip(".,;:!?/") not in corpus:
            unsupported.append(url)
    text = _URL.sub(" ", text)
    known_dates = {d for d, _ in _dates(corpus)[0]}
    # Structured research stores year-free dates as {"year": null, "month": 1, "day": 18}.
    for m in re.finditer(r'"year": (null|\d+), "month": (\d+), "day": (\d+)', corpus):
        known_dates.add((None if m[1] == "null" else int(m[1]), int(m[2]), int(m[3])))
    month_days = {(m, d) for _, m, d in known_dates}
    dates, text = _dates(text)
    for (year, month, day), raw in dates:
        if (year, month, day) not in known_dates if year else (month, day) not in month_days:
            unsupported.append(raw)
    known = _numbers(corpus)
    claims = [a or b for a, b in _MONEY.findall(text)]
    if used_tools:
        claims += _LONG.findall(text)
    unsupported += [n for n in dict.fromkeys(claims) if float(n) not in known]
    for m in _SCORES.finditer(text):
        n = m[1] or m[2]
        same = rf"(?<![\d.]){re.escape(n.rstrip('0').rstrip('.'))}(?:\.?0+)?(?![\d])"
        if not (re.search(same, corpus) if "." in n.rstrip("0").rstrip(".") else re.search(rf"(?<![\d.]){re.escape(n)}|{_SCORE}[^\n]{{0,60}}{same}", corpus, re.I)):
            unsupported.append(f"score {n}")
    unsupported += [m[0] for m in _USUAL.finditer(text) if m[0].lower() not in corpus.lower()]
    promises = [m[0] for m in _GUARANTEE.finditer(reply) if not _NEGATED.search(reply[:m.start()])]
    return GroundingReport(not unsupported and not promises, unsupported, promises)
