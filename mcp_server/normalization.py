"""Normalization of user-supplied values to the conventions found in the database.

Observed in the data (2026-12-20): universities.country uses ISO codes (US, DE, GB);
programs.degree_level is 'Master' or 'MASTER'; programs.language is 'English', 'en',
'de, en', 'German, English' or 'de'. Functions return None when a value cannot be mapped
with confidence — callers report that instead of guessing.
"""
from __future__ import annotations

import re

# Models often type a non-breaking hyphen or a curly apostrophe. They look the same but do not match "-" and "'".
_LOOKALIKES = str.maketrans({**dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63\uff0d", "-"), **dict.fromkeys("\u2018\u2019\u02bc\uff07", "'"),
                             **dict.fromkeys("\u00a0\u2007\u2009\u202f", " "), **dict.fromkeys("\u00ad\u200b\u2060\ufeff", None)})


def plain_characters(text: str) -> str:
    """The same text with ordinary hyphens, apostrophes and spaces, and without invisible characters."""
    return text.translate(_LOOKALIKES)


_COUNTRIES = {
    "DE": {"germany", "deutschland", "de", "deu"},
    "US": {"usa", "us", "u.s.", "u.s.a.", "united states", "united states of america", "america"},
    "GB": {"uk", "u.k.", "gb", "gbr", "united kingdom", "great britain", "britain", "england", "scotland", "wales"},
    "CA": {"canada", "ca"}, "IE": {"ireland", "ie"}, "NL": {"netherlands", "holland", "nl"},
    "FR": {"france", "fr"}, "IT": {"italy", "it"}, "ES": {"spain", "es"}, "SE": {"sweden", "se"},
    "CH": {"switzerland", "ch"}, "AU": {"australia", "au"}, "EG": {"egypt", "eg"},
}
_COUNTRY_LOOKUP = {alias: code for code, aliases in _COUNTRIES.items() for alias in aliases}


def normalize_country(value: str) -> str | None:
    key = re.sub(r"\s+", " ", value.strip().lower())
    if key in _COUNTRY_LOOKUP:
        return _COUNTRY_LOOKUP[key]
    return None


_DEGREES = [
    ("PhD", r"^(phd|ph\.d\.?|doctorate|doctoral|dphil)$"),
    ("MBA", r"^(mba|m\.b\.a\.?)$"),
    ("Master", r"^(master|masters|master's|msc|m\.sc\.?|ms|m\.s\.?|meng|m\.eng\.?|ma|m\.a\.?|mres|mphil|postgraduate)$"),
    ("Bachelor", r"^(bachelor|bachelors|bachelor's|bsc|b\.sc\.?|bs|b\.s\.?|beng|b\.eng\.?|ba|b\.a\.?|undergraduate)$"),
]


def normalize_degree_level(value: str) -> str | None:
    key = value.strip().lower()
    for canonical, pattern in _DEGREES:
        if re.match(pattern, key):
            return canonical
    return None


def degree_from_title(title: str) -> str | None:
    """'BSc Computer Science' -> 'Bachelor'. Only the leading token is inspected."""
    first = re.split(r"[\s(,]", title.strip(), maxsplit=1)[0]
    if normalize_degree_level(first):
        return normalize_degree_level(first)
    low = title.lower()
    if low.startswith("bachelor"):
        return "Bachelor"
    if low.startswith("master"):
        return "Master"
    return None


_LANGUAGES = {"en": "english", "de": "german", "fr": "french", "es": "spanish", "it": "italian",
              "nl": "dutch", "ar": "arabic", "zh": "chinese"}
_LANGUAGE_LOOKUP = {**{c: c for c in _LANGUAGES}, **{n: c for c, n in _LANGUAGES.items()}}


def normalize_language(value: str) -> str | None:
    return _LANGUAGE_LOOKUP.get(value.strip().lower())


def language_regex(code: str) -> str:
    """POSIX regex matching the code or its English name as a whole token in programs.language."""
    return rf"(^|[^a-z])({code}|{_LANGUAGES[code]})([^a-z]|$)"


def languages_in(value: str | None) -> list[str]:
    """'de, en' / 'German, English' -> ['de', 'en']; unknown tokens are dropped."""
    if not value:
        return []
    out = []
    for token in re.split(r"[,/;]|\band\b", value.lower()):
        code = normalize_language(token)
        if code and code not in out:
            out.append(code)
    return out


_SYMBOLS = {"€": "EUR", "£": "GBP", "$": "USD", "us$": "USD"}


def normalize_currency(value: str) -> str | None:
    v = value.strip()
    if v.lower() in _SYMBOLS:
        return _SYMBOLS[v.lower()]
    if re.fullmatch(r"[A-Za-z]{3}", v):
        return v.upper()
    return None


_CEFR = {"a1", "a2", "b1", "b2", "c1", "c2"}


def normalize_english_level(value: str) -> str | None:
    v = value.strip().lower()
    if v in _CEFR:
        return v.upper()
    if v in {"native", "native speaker", "mother tongue"}:
        return "Native"
    return None
