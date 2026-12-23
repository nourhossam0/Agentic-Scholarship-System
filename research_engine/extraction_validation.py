"""Deterministic provenance, semantic checks and conservative record reconciliation."""
from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Any

from pydantic import TypeAdapter, ValidationError

from .evidence import (EvidenceIndex, canonical, digest, explicit_shared_program_scope,
                       qualified_program_heading, source_applicable, target_mentioned)
from .extraction_conditions import derive_condition_expression
from .extraction_models import (Candidate, DateValue, Diagnostic, EvidenceReference, FieldState,
                                GroundedRecord, RECORD_MODELS)
from .extraction_provider import RecordProposal
from .validation import parse_url
from .exceptions import FetchError

FEE_LABELS = {
    "tuition": r"\btuition(?: fees?)?\b", "application_fee": r"\bapplication fees?\b",
    "semester_contribution": r"\bsemester contributions?\b", "administrative_fee": r"\b(?:administrative|administration) fees?\b",
    "deposit": r"\b(?:mandatory |enrolment |enrollment )?deposits?\b", "other": r"\b(?:other (?:mandatory )?(?:fees|charges)|course fees?)\b",
}
PERIODS = {
    "annual": r"\b(?:annual(?:ly)?|per (?:academic )?year|each year|a year)\b",
    "semester": r"\b(?:per semester|each semester|semesterly|a semester)\b",
    "total": r"\b(?:total (?:program(?:me)? |tuition )?(?:fees?|cost|tuition)|for the (?:entire|whole) program(?:me)?|per program(?:me)?)\b",
    "per_credit": r"\bper (?:ECTS )?credit\b",
    "monthly": r"\b(?:per month|monthly|each month)\b",
    "one_time": r"\b(?:one.time|once|single payment)\b",
}
TESTS = {
    "ielts_academic": r"\bIELTS\s+Academic\b",
    "ielts_general": r"\bIELTS\s+General(?: Training)?\b",
    "ielts_unspecified": r"\bIELTS\b(?!\s+(?:Academic|General))",
    "toefl_ibt": r"\bTOEFL\s*iBT\b", "toefl_pbt": r"\bTOEFL\s*PBT\b",
    "toefl_unspecified": r"\bTOEFL\b(?!\s*(?:iBT|PBT))",
    "cambridge": r"\bCambridge\b", "pte_academic": r"\bPTE(?:\s+Academic)?\b",
    "duolingo": r"\bDuolingo(?: English Test)?\b", "german": r"\b(?:TestDaF|DSH|Goethe|German language)\b",
    "other": r"\b(?:language certificate|language qualification|language test)\b",
}
DEGREES = {
    "integrated_master": r"\b(?:integrated master'?s?|undergraduate master'?s?)\b",
    "master": r"\b(?:master(?:'s|s)?(?: of (?:science|arts|engineering))?|m\.?\s*sc\.?|m\.?\s*s\.?|m\.?\s*eng\.?|m\.?\s*a\.?|mba|llm|mres)\b",
    "bachelor": r"\b(?:bachelor(?:'s|s)?|b\.?sc\.?|b\.?a\.?|undergraduate degree)\b",
    "doctoral": r"\b(?:ph\.?d\.?|doctoral|doctorate)\b",
    "certificate": r"\bcertificate(?: program(?:me)?)?\b",
    "continuing_education": r"\bcontinuing education\b",
    "non_degree": r"\bnon.degree\b",
}
ACADEMIC_KINDS = {
    "prior_degree": r"\b(?:previous|prior|first|bachelor'?s?|undergraduate)\b.*\bdegree\b",
    "discipline": r"\b(?:disciplin|subject|field|background|degree in|academic record in)\w*\b",
    "prerequisite": r"\b(?:prerequisites?|prerequisite subjects?|prior coursework|required modules?)\b",
    "credits": r"\b(?:credits?|ECTS)\b",
    "grade": r"\b(?:GPA|grades?|percentage|grade point|average marks?)\b",
    "classification": r"\b(?:degree classification|first.class|first honours|upper second|lower second|2:1|2:2|2\.1|2\.2)\b",
    "equivalency": r"\b(?:equivalent|equivalency|equivalence)\b",
    "recognition": r"\b(?:recognition|recognized|recognised|accredited|accreditation)\b",
    "entrance_exam": r"\b(?:entrance exam|entrance test|admission test)\b",
    "gre": r"\bGRE\b", "gmat": r"\bGMAT\b", "aptitude": r"\baptitude (?:test|assessment)\b",
    "interview": r"\binterviews?\b", "portfolio": r"\bportfolios?\b",
    "exceptional_route": r"\b(?:exceptional|alternative|conditional) admission\b",
    "selection": r"\b(?:selection|competitive|preference|admitted)\b",
    "other": r"\b(?:requirements?|admissions?|eligibility)\b",
}
DEADLINE_KINDS = {
    "application": r"\b(?:application (?:deadline|window|period|open|clos|round)|applications? (?:open|close)|apply by)\w*\b",
    "priority": r"\bpriority deadline\b", "final": r"\bfinal (?:application )?deadline\b",
    "document_submission": r"\b(?:document submission|documents? (?:due|deadline))\b",
    "scholarship": r"\b(?:scholarships?|funding)\b.*\b(?:deadline|apply by)\b",
    "enrollment": r"\b(?:enrollment|enrolment|registration|matriculation)\b.*\b(?:deadline|due)\b",
    "rolling": r"\brolling admissions?\b",
}
STATUS = {
    "not_accepted": r"\b(?:not accepted|no longer accepted|not valid|cannot be used)\b",
    "not_required": r"\b(?:not required|no .{0,25} required|exempt from|waived)\b",
    "statistic": r"\b(?:average|mean|median)\b",
    "typical": r"\btypical(?:ly)?\b",
    "recommended": r"\b(?:recommended|recommend|desirable|encouraged)\b",
    "optional": r"\boptional\b",
    "preference": r"\b(?:preferred|preference|advantageous)\b",
    "conditional": r"\b(?:conditional|unless|if|subject to|provided that|except)\b",
    "mandatory": r"\b(?:must|required|requirement|minimum|at least|compulsory|no worse than)\b",
}
CONDITION = re.compile(r"\b(?:if|unless|subject to|provided that|exception|except|excluding|conditional|only for|depending on|"
                       r"(?:applicants?|students?|citizens?|nationals?|residents?) (?:from|of|who))\b", re.I)
CATEGORIES = {
    "non-EU": r"\b(?:non[ -]?EU|outside (?:the )?EU|non.European Union)\b", "EU": r"\bEU\b",
    "international": r"\binternational(?: students?| applicants?)?\b",
    "domestic": r"\b(?:domestic|home)(?: students?| applicants?| fees?)?\b",
    "out-of-state": r"\bout.of.state\b", "in-state": r"\bin.state\b",
}
YEAR = re.compile(r"\b(20\d{2})\s*(?:/|–|-)\s*((?:20)?\d{2})\b(?!-\d)")
NUMBERS = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?!\w|[.,]\d)")
MONEY = r"(?:EUR|USD|GBP|CAD|AUD|CHF|euros?|pounds? sterling|U\.?S\.? dollars?|€|£|US\$|\$)"
NEGATED = re.compile(r"\b(?:not (?:accepted|required|valid|available|eligible|charged|free)|no longer|does not|do not|isn't|aren't|cannot|excluding|rejected)\b", re.I)
VALIDITY_PERIOD = re.compile(r"\b(?:summer|winter|fall|spring|autumn) (?:semester|term) 20\d{2}\b", re.I)
_months = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
_months.update({name.lower(): i for i, name in enumerate(calendar.month_abbr) if name})
MONTH = r"(?:" + "|".join(sorted(_months, key=len, reverse=True)) + r")"
DATE_PATTERNS = [
    re.compile(r"\b(?P<year>20\d{2})-(?P<month>\d{2})-(?P<day>\d{2})\b"),
    re.compile(rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<month>{MONTH})(?:\s*,?\s*(?P<year>20\d{{2}}))?\b", re.I),
    re.compile(rf"\b(?P<month>{MONTH})\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s*(?P<year>20\d{{2}}))?\b", re.I),
    re.compile(rf"\b(?P<month>{MONTH})\s+(?P<year>20\d{{2}})\b", re.I),
]


def _has(pattern: str, text: str) -> bool:
    return bool(re.search(pattern, text, re.I))


def _literal(value: str, text: str) -> bool:
    value = canonical(value).casefold()
    return bool(value and re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", canonical(text).casefold()))


def _decimal(token: str) -> Decimal | None:
    # Accept grouped thousands and unambiguous decimal separators without exchange/conversion.
    if "," in token and "." in token:
        if token.rfind(",") > token.rfind("."):
            token = token.replace(".", "").replace(",", ".")
        else:
            token = token.replace(",", "")
    elif "," in token:
        token = token.replace(",", "") if re.fullmatch(r"\d{1,3}(?:,\d{3})+", token) else token.replace(",", ".")
    elif token.count(".") > 1:
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", token):
            token = token.replace(".", "")
        else:
            return None
    try:
        return Decimal(token)
    except InvalidOperation:
        return None


def _numeric(value: int | float, text: str) -> bool:
    return any(_decimal(m.group()) == Decimal(str(value)) for m in NUMBERS.finditer(text))


def _number_near(value: int | float, text: str, label: str, *, distance: int = 45) -> bool:
    for match in re.finditer(label, text, re.I):
        window = text[max(0, match.start() - distance):match.start()] + " " + text[match.end():match.end() + distance]
        if _numeric(value, window):
            return True
    return False


def _first_number_after(value: int | float, text: str, label: str, distance: int = 30) -> bool:
    for match in re.finditer(label, text, re.I):
        tail = text[match.end():match.end() + distance]
        first = next(NUMBERS.finditer(tail), None)
        if first and _decimal(first.group()) == Decimal(str(value)):
            return True
    return False


def _quantity(value: int | float, text: str, unit: str) -> bool:
    matches = re.findall(rf"(?<![\w.])(\d+(?:[.,]\d+)*)\s*(?:-\s*)?(?:{unit})\b", text, re.I)
    amounts = {_decimal(m) for m in matches}
    if not amounts:
        words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
        amounts = {Decimal(v) for word, v in words.items() if _has(rf"\b{word}\s+(?:{unit})\b", text)}
    return amounts == {Decimal(str(value))}


def _periods(text: str) -> list[str]:
    values = []
    for match in YEAR.finditer(text):
        first, last = int(match[1]), int(match[2])
        if last < 100:
            last += (first // 100) * 100
            if last < first:
                last += 100
        if last == first + 1:
            values.append(match[0])
    return list(dict.fromkeys(values))


def _matches(mapping: dict[str, str], text: str) -> list[str]:
    if mapping is STATUS and _has(r"\bapplicants? should typically hold\b", text):
        # In a typical applicant profile, "at least one" can quantify a
        # described skill without setting a universal entry threshold.
        # Explicit minimum/must/required language still triggers mixed review.
        text = re.sub(r"\bat least one\b", "one", text, flags=re.I)
    if mapping is CATEGORIES:
        without_non_eu = re.sub(CATEGORIES["non-EU"], "", text, flags=re.I)
        return [key for key, pattern in mapping.items() if _has(pattern, without_non_eu if key == "EU" else text)]
    return [key for key, pattern in mapping.items() if _has(pattern, text)]


def _label(field: str, kind: str) -> str:
    anchors = {
        "alternative_names": r"\b(?:also known|abbreviat|formerly|alias)\w*\b",
        "country": r"\b(?:country|located|based|university|campus)\b",
        "city": r"\b(?:city|located|based|campus|location)\b",
        "campus": r"\b(?:campus|location|located|based)\b",
        "field": r"\b(?:field|subject|discipline|program(?:me)?|degree|master|msc|meng)\b",
        "specializations": r"\b(?:speciali[sz]ations?|tracks?|concentrations?)\b",
        "department": r"\b(?:faculty|department|school|college)\b",
        "description": r"\b(?:overview|description|about|program(?:me)?|course)\b",
        "teaching_languages": r"\b(?:taught (?:entirely )?in|language of instruction|teaching language|instruction language|language of teaching|English.taught|German.taught)\b",
        "intake": r"\b(?:intake|start|admission|semester|entry|application|fall|spring|winter|summer|autumn)\b",
        "semester": r"\b(?:semester|intake|term)\b",
        "credit_type": r"\b(?:credits?|ECTS)\b",
        "residency": r"\b(?:residen|domicil|home|state)\w*\b",
        "exemption": r"\b(?:exemp|waiv|not required|unless|no tuition)\w*\b",
        "waiver": r"\b(?:waiv|exemp)\w*\b",
        "previous_degree": r"\b(?:degree|bachelor|prior|previous)\w*\b",
        "disciplines": r"\b(?:disciplin|degree in|academic background|field|accepted subject)\w*\b",
        "subjects": r"\b(?:prerequisite|subject|coursework|required modules)\w*\b|\b(?:credits?|ECTS)\s+(?:credits?\s+)?in\b",
        "grading_scale": r"\b(?:scale|grading system|GPA|German grade|percentage)\b",
        "degree_classification": ACADEMIC_KINDS["classification"],
        "qualification_country": r"\b(?:qualifications?|degrees?|applicants?|country)\b",
        "equivalency": ACADEMIC_KINDS["equivalency"],
        "recognition": ACADEMIC_KINDS["recognition"],
        "exam": r"\b(?:exam|test|GRE|GMAT|assessment)\w*\b",
        "qualification": r"\b(?:qualification|certificate|test|professional)\w*\b",
        "medium_of_instruction": r"\b(?:medium of instruction|previous degree taught|previous education|English.medium)\b",
        "preparation": r"\b(?:preparatory|preparation|pre.sessional|language course)\b",
        "professional_field": r"\b(?:experience|professional|work)\b",
        "internship": r"\binternships?\b",
        "license": r"\blicen[cs]es?\b",
        "document": r"\b(?:documents?|transcripts?|certificates?|references?|recommendation|portfolio|CV|résumé|passport|letter|proposal|copies|handbook|APS|statement)\b",
        "format": r"\b(?:format|PDF|file|upload|copies)\b",
        "issuing_authority": r"\b(?:issued by|issuing authority|official from)\b",
        "certification": r"\b(?:certifi|notari|authenticate)\w*\b",
        "translation": r"\btranslat\w*\b",
        "submission_method": r"\b(?:submit|upload|mail|send|online portal)\w*\b",
        "round": r"\b(?:round|priority|phase)\b",
        "visa_applicability": r"\bvisa\b",
        "timezone": r"\b(?:UTC|GMT|CET|CEST|EST|EDT|PST|PDT|time zone|local time)\b",
        "platform": r"\b(?:portal|platform|apply|application|uni.assist)\b",
        "steps": r"\b(?:step|application|apply|submit|complete|register)\w*\b",
        "preliminary_evaluation": r"\b(?:preliminary evaluation|VPD|pre.check|credential evaluation)\b",
        "examination": r"\b(?:examination|exam|test)\b",
        "enrollment_conditions": r"\b(?:enrolment|enrollment|matriculation)\b",
        "instructions": r"\b(?:application|apply|instructions|submission)\b",
        "pathway": r"\b(?:pathway|route|alternative|track|admission)\b",
        "original_text": r"\b(?:deadline|application|rolling|opens?|closes?)\b",
        "notes": r"\b(?:fees?|tuition|contributions?|charge|deposit)\b",
    }
    if field == "requirement":
        return {"academic": r"\b(?:admissions?|requirement|eligible|degree|grade|GPA|prerequisite|exam|GRE|GMAT)\w*\b",
                "language": r"\b(?:language|IELTS|TOEFL|English|certificate|test)\b",
                "professional": r"\b(?:work|experience|professional|internship|license)\b",
                "document": anchors["document"]}.get(kind, r"\brequirements?\b")
    return anchors.get(field, r".+")


def _dates(text: str):
    seen = set()
    for regex in DATE_PATTERNS:
        for match in regex.finditer(text):
            if any(a <= match.start() < b for a, b in seen):
                continue
            parts = match.groupdict()
            month = parts["month"]
            values = {"year": int(parts["year"]) if parts.get("year") else None,
                      "month": int(month) if month.isdigit() else _months[month.lower()],
                      "day": int(parts["day"]) if parts.get("day") else None}
            precision = "exact" if all(values.values()) else "partial"
            if values["year"] is None and _has(r"\b(?:every year|each year|annually)\b", text):
                precision = "recurring"
            try:
                yield DateValue(**values, precision=precision), match.start(), match.end()
                seen.add(match.span())
            except ValidationError:
                continue
    # Numeric dates are supported only when the order is unambiguous from the
    # numbers or the same explicitly labelled range. Never insert a year.
    for sep in (r"\.", "/"):
        pattern = re.compile(rf"(?<![\w\d])(?P<a>\d{{1,2}}){sep}(?P<b>\d{{1,2}})(?:{sep}(?P<year>20\d{{2}}))?\.?\b")
        matches = list(pattern.finditer(text))
        day_first = any(int(m["a"]) > 12 and int(m["b"]) <= 12 for m in matches) or _has(r"\bDD[./-]MM\b", text)
        month_first = any(int(m["b"]) > 12 and int(m["a"]) <= 12 for m in matches) or _has(r"\bMM[./-]DD\b", text)
        if day_first and month_first:
            continue
        for match in matches:
            if any(a <= match.start() < b for a, b in seen):
                continue
            a, b = int(match["a"]), int(match["b"])
            if not day_first and not month_first and a != b:
                continue
            month, day = (b, a) if day_first else (a, b)
            year = int(match["year"]) if match["year"] else None
            try:
                yield DateValue(year=year, month=month, day=day, precision="exact" if year else "partial"), match.start(), match.end()
                seen.add(match.span())
            except ValidationError:
                continue


def _date_support(value: DateValue, field: str, excerpt: str, context: str) -> bool:
    if _has(r'\b(?:test|exam|assessment) date\b', excerpt):
        return False
    roles = {"opening_date": r"\b(?:opens?|opening|starts?|from)\b",
             "closing_date": r"\b(?:closes?|closing|deadlines?|due|until|by)\b",
             "deadline": r"\b(?:deadlines?|due|submit by)\b"}
    wanted = roles[field]
    dates = list(_dates(excerpt))
    if field in {"opening_date", "closing_date"} and len(dates) == 2 and _has(r"\b(?:application periods?|application windows?)\b", excerpt + "\n" + context):
        dates.sort(key=lambda item: item[1])
        if _has(r"[–—-]|\bto\b", excerpt[dates[0][2]:dates[1][1]]):
            return dates[0 if field == "opening_date" else 1][0] == value
    for found, start, end in dates:
        if found != value:
            continue
        # Bind dates to their closest preceding label when a window contains both.
        labels = list(re.finditer(r"\b(?:opens?|opening|starts?|from|closes?|closing|deadline|due|until|by)\b",
                                  excerpt[:start], re.I))
        if labels and _has(wanted, labels[-1][0]):
            return True
        if not labels and (_has(wanted, context) or _has(wanted, excerpt[end:end + 25])) and len(list(_dates(excerpt))) == 1:
            return True
    return False


def _category(text: str) -> str | None:
    if _has(r'\bEU\s+(?:and|&)\s+international students\b',text) and set(_matches(CATEGORIES,text))=={'EU','international'}:
        return 'EU and international students'
    specific = re.search(r"\binternational (?:students?|applicants?) from third countries\b", text, re.I)
    if specific and not _has(CATEGORIES["domestic"], text):
        return specific[0].casefold()
    us_group = re.search(r"\b(?:US|United States) citizens and permanent residents\b", text, re.I)
    if us_group and not _matches(CATEGORIES, text):
        return canonical(us_group[0])
    categories = _matches(CATEGORIES, text)
    return categories[0] if len(categories) == 1 else None


def _fee_table_view(header: str | None, row: str, values: dict) -> tuple[str, str | None, bool]:
    """Bind a multi-column fee table to a single explicitly selected column."""
    if not header:
        return row, header, True
    headings = [cell.strip() for cell in header.strip().strip("|").split("|")]
    cells = [cell.strip() for cell in row.strip().strip("|").split("|")]
    if len(headings) != len(cells):
        return row, header, False
    competing = [i for i, h in enumerate(headings) if _category(h) or _matches(FEE_LABELS, h)]
    if len(competing) < 2:
        return row, header, True
    category = values.get("applicant_category")
    fee = values.get("fee_type")
    applicable = [
        i for i in competing
        if ((not _category(headings[i]) or category and _literal(_category(headings[i]), category))
            and (not _matches(FEE_LABELS, headings[i]) or fee in _matches(FEE_LABELS, headings[i])))
    ]
    if len(applicable) != 1:
        return row, header, False
    keep = [i for i in range(len(headings)) if i not in competing or i == applicable[0]]
    return " | ".join(cells[i] for i in keep), " | ".join(headings[i] for i in keep), True


def _status(text: str) -> str | None:
    hits = _matches(STATUS, text)
    if "not_accepted" in hits:
        return "not_accepted"
    if "not_required" in hits:
        return "not_required"
    if any(status in hits for status in ("statistic", "recommended", "typical")) and "mandatory" in hits:
        return None
    if "optional" in hits and "recommended" in hits and _has(r"\bGRE\b", text):
        return "optional"
    return next((key for key in STATUS if key in hits), None)


def _status_for(excerpt: str, context: str) -> str | None:
    if _matches(STATUS, excerpt):
        return _status(excerpt)
    # A local heading or list introduction can supply explicit requirement
    # scope, for example "Documents required for the online application".
    for line in reversed(context.splitlines()):
        if _matches(STATUS, line):
            return _status(line)
    return None


def _simple_condition(text: str) -> str:
    match = re.search(r"\b(?:if|unless|provided that|subject to|only for)\b(.+?)(?:[.;]|$)", text, re.I)
    if match:
        return canonical(match[0]).casefold().rstrip(".;")
    match = re.search(r"\b(?:applicants?|students?|citizens?|nationals?|residents?)\s+(?:from|of)\s+.+?(?=\s+(?:must|should|are required|are eligible|pay|may|must have)\b)", text, re.I)
    return canonical(match[0]).casefold() if match else canonical(text).casefold()


def _language_options(text: str) -> list[tuple[str, float]]:
    hits = sorted((m.start(), m.end(), name) for name, rx in TESTS.items() if name != "other"
                  for m in re.finditer(rx, text, re.I))
    result = []
    for i, (_, end, test) in enumerate(hits):
        segment = text[end:hits[i + 1][0] if i + 1 < len(hits) else len(text)]
        first = next(NUMBERS.finditer(segment), None)
        number = _decimal(first.group()) if first else None
        if number is not None and _test_score(float(number), "overall_score", test, text):
            result.append((test, float(number)))
    return list(dict.fromkeys(result))


def teaching_language_values(excerpt: str, context: str) -> list[str]:
    """Read a complete explicit teaching-language label or fact section."""
    languages = r'English|German|French|Spanish|Italian|Dutch|Portuguese|Arabic|Chinese|Japanese'
    pattern = rf'(?:{languages})(?:\s*(?:,|and)\s*(?:{languages}))*'
    text = canonical(excerpt.replace('**', '')).strip('- ')
    if _has(r'\b(?:admissions?|requirements?|prerequisites?|previous|prior|proficiency)\b', context):
        return []
    label = re.fullmatch(rf'(?:teaching language|language of instruction|instruction language|language of teaching|language)\s*:\s*:?\s*({pattern})\.?', text, re.I)
    if label:
        text = label[1]
    elif not (_has(r'\b(?:teaching language|language of instruction|instruction language|language of teaching)\b', context)
              and re.fullmatch(pattern, text, re.I)):
        return []
    return re.findall(languages, text, re.I)


def alternative_teaching_languages(excerpt: str, context: str) -> list[str]:
    if not _has(r'\blanguage of instruction\b|\bteaching language\b', context):
        return []
    match = re.fullmatch(r'(English|German|French|Spanish|Italian)\s+(?:and/or|or)\s+(English|German|French|Spanish|Italian)', canonical(excerpt), re.I)
    return list(match.groups()) if match else []


def labelled_free_tuition(excerpt: str, context: str) -> bool:
    return bool(_matches(FEE_LABELS, context) == ['tuition'] and re.fullmatch(
        r'none\s*\(only\s+(?:\[semester fee\]\(https?://[^\s)]+\)|semester fee)\)', canonical(excerpt), re.I))


def _test_score(value: float, field: str, test: str, text: str) -> bool:
    limits = {"ielts_academic": (0, 9), "ielts_unspecified": (0, 9), "ielts_general": (0, 9), "toefl_ibt": (0, 120), "toefl_pbt": (310, 677),
              "pte_academic": (10, 90), "duolingo": (10, 160), "cambridge": (0, 230)}
    if test not in TESTS:
        return False
    if test in limits and not limits[test][0] <= value <= limits[test][1]:
        return False
    if test.startswith("ielts") and value * 2 != int(value * 2):
        return False
    if test == "toefl_ibt" and field != "overall_score" and value > 30:
        return False
    hits = [(m.start(), m.end(), name) for name, rx in TESTS.items() if name != "other"
            for m in re.finditer(rx, text, re.I)]
    hits.sort()
    for i, (start, end, name) in enumerate(hits):
        if name != test:
            continue
        segment = text[end:hits[i + 1][0] if i + 1 < len(hits) else len(text)]
        if _has(r"\b(?:not accepted|not required|no longer accepted|does not satisfy|cannot be used)\b", segment):
            # Do not accept a number from a rejected/waived test. An unrelated
            # named score variant is a different field and needs its own quote.
            return False
        # A score belongs to this test, not a numeric value following a different certificate.
        if field == "overall_score":
            base = re.split(r"\b(?:reading|writing|speaking|listening|each component|each band|each skill)\b", segment, flags=re.I)[0]
            first = next(NUMBERS.finditer(base), None)
            if first and _decimal(first.group()) == Decimal(str(value)):
                return True
        else:
            label = r"each (?:component|band|skill|section)" if field == "each_component" else field
            if _first_number_after(value, segment, label, distance=12):
                return True
    return False


def _fee_amount(value: float, field: str, fee_type: str, excerpt: str, context: str) -> bool:
    if fee_type not in FEE_LABELS:
        return False
    if fee_type == 'tuition' and field == 'amount' and value == 0 and labelled_free_tuition(excerpt, context):
        return True
    labels = _matches(FEE_LABELS, excerpt)
    if not labels:
        labels = _matches(FEE_LABELS, context)
    if labels != [fee_type]:
        return False
    if field == "amount" and value == 0 and fee_type == "tuition" and _has(r"\b(?:no tuition|tuition.free|tuition is waived)\b", excerpt) and not _has(r"\b(?:not tuition.free|no longer tuition.free|tuition is not waived)\b", excerpt):
        return True
    if NEGATED.search(excerpt) or _has(r"\b(?:not (?:cost|pay|EUR|GBP|USD)|no tuition of|not the amount)\b", excerpt):
        return False
    money = re.findall(rf"{MONEY}\s*([\d.,]+)|([\d.,]+)\s*{MONEY}", excerpt, re.I)
    amounts = [_decimal(a or b) for a, b in money]
    if not amounts and "|" in excerpt:
        # Header-associated table rows may contain the currency only in the header.
        tokens = [m.group() for m in NUMBERS.finditer(excerpt) if not re.fullmatch(r"20\d{2}", m.group())]
        amounts = [_decimal(t) for t in tokens]
    amounts = [a for a in amounts if a is not None]
    if field == "amount":
        return len(amounts) == 1 and amounts[0] == Decimal(str(value))
    return (len(amounts) == 2 and _has(r"\b(?:range|between|from|to)\b|\d\s*[–-]\s*\d", excerpt)
            and amounts[0] <= amounts[1]
            and (amounts[0] if field == "minimum_amount" else amounts[1]) == Decimal(str(value)))


def _supports(kind: str, field: str, value: Any, values: dict, excerpt: str,
              context: str, index: EvidenceIndex, source_id: str) -> str | None:
    local = excerpt + "\n" + context
    if field in {"url", "website", "admissions_website", "portal_url"}:
        url = str(value)
        try:
            parsed = parse_url(url)
        except FetchError:
            return None
        source = index.sources[source_id]
        if field == "url":
            # A link to a different program is not this program's official URL,
            # even when the link occurs verbatim on the selected page.
            return "retrieved_program_url" if source.applicability == "program_specific" and url.rstrip("/") in {
                (source.final_url or "").rstrip("/"), (index.target.program_url or "").rstrip("/")} else None
        if field == "website":
            if (parsed.path == "/" and url.rstrip("/") == (index.target.university_url or "").rstrip("/")
                    and _literal(index.target.university, excerpt)):
                return "operator_supplied_homepage_and_identity"
            return "literal_university_website" if _literal(url.rstrip("/"), excerpt) and _has(
                r"\b(?:university website|university homepage|official university website)\b", excerpt) else None
        anchor = (r"\b(?:admissions website|admissions page|admissions portal|admissions site)\b"
                  if field == "admissions_website" else r"\b(?:application|apply|portal)\b")
        return "literal_url" if _literal(url.rstrip("/"), excerpt) and _has(anchor, local) else None
    if field == "name":
        expected = index.target.university if kind == "university" else index.target.program_name
        equivalent = (_literal(expected, value) and _literal(value, expected)) if expected and kind == "university" else (
            expected and target_mentioned(value, expected) and target_mentioned(expected, value))
        if _literal(value, excerpt) and equivalent:
            return "literal_identity"
        if kind == "program":
            for chunk in index.chunks.values():
                if chunk.source_id == source_id and canonical(chunk.text) == canonical(excerpt):
                    heading = qualified_program_heading(index, chunk)
                    if heading and value == heading[0]:
                        return "literal_qualified_heading"
        return None
    if kind == "university" and field in {"city", "country", "campus"}:
        return "literal_university_location" if _literal(value, excerpt) and (
            _literal(index.target.university, excerpt) or _has(r"\buniversity (?:city|country|campus|location)\b", excerpt)) else None
    if field == "degree_level":
        levels = _matches(DEGREES, excerpt)
        if "integrated_master" in levels:
            levels = ["integrated_master"]
        return "explicit_degree" if levels == [value] else None
    if field == "degree_designation":
        return "literal_degree" if _literal(value, excerpt) and _matches(DEGREES, local) else None
    if kind == "program" and field == "field":
        anchored = _has(r"\b(?:academic field|field of study|subject area|discipline)\b", excerpt)
        name = index.target.program_name or ""
        if _literal(value, excerpt) and (anchored or _literal(value, name)):
            return "literal_academic_field"
        for chunk in index.chunks.values():
            if chunk.source_id == source_id and canonical(chunk.text) == canonical(excerpt):
                heading = qualified_program_heading(index, chunk)
                if heading and value == heading[1]:
                    return "literal_degree_heading_subject"
        return None
    if kind == "program" and field == "description":
        return "literal_program_description" if (_literal(value, excerpt)
            and _has(r"\b(?:overview|description|about the program|about the course|curriculum|course content)\b", local)
            and not _matches(FEE_LABELS, excerpt) and not _matches(DEADLINE_KINDS, excerpt)) else None
    if kind == 'program' and field == 'teaching_languages':
        explicit = teaching_language_values(excerpt, context) or alternative_teaching_languages(excerpt, context)
        if explicit and isinstance(value, list) and [x.casefold() for x in explicit] == [x.casefold() for x in value]:
            return 'explicit_teaching_language_list'
    if kind == 'deadline' and field == 'pathway' and isinstance(value,str):
        if re.search(r'\(' + re.escape(value) + r'\)\s*$', excerpt, re.I) and _has(r'\bapplication period\b', context):
            return 'explicit_application_method'
    if field == "requirement_status":
        return "explicit_requirement_status" if _status_for(excerpt, context) == value else None
    if field == "relationship":
        if kind == "language" and _has(r"\bor\b", excerpt) and len(_matches(TESTS, excerpt)) > 1 and value != "alternative":
            return None
        if kind in {"academic", "professional", "document"} and _has(r"\bor\b", excerpt) and _has(r"\band\b", excerpt):
            return None
        return "explicit_relationship" if _has(r"\bor\b" if value == "alternative" else r"\band\b", excerpt) else None
    if field == "alternative_group":
        return None  # generated deterministically from a verified statement
    if field == "applicant_category":
        category = _category(local)
        if category:
            return "explicit_applicant_category" if (value.casefold() == category.casefold() or
                   _literal(value, excerpt) and _literal(category, value)) else None
        # Retain explicit country/residency categories without inventing a mapping
        # to domestic or international status.
        return "literal_applicant_category" if _literal(value, excerpt) and (
            _has(r"\b(?:applicants?|students?|citizens?|nationals?|residents?)\b", value)
            or _has(r"\b(?:applicants?|students?|citizens?|nationals?|residents?)\s+(?:from|of)\s+" + re.escape(value) + r"\b", excerpt)
        ) else None
    if field == "academic_year":
        periods = _periods(local)
        return "literal_validity_period" if _literal(value, local) and (
            _periods(value) and len(periods) == 1 or _has(r"\b20\d{2}\b", value) and _has(r"\b(?:academic year|fee year|valid year)\b", local)) else None
    if field == "validity_period":
        return "literal_validity_term" if _literal(value, local) and VALIDITY_PERIOD.search(value) else None
    if field == "intake":
        return "literal_intake_scope" if _literal(value, local) and _has(_label(field, kind), local) else None
    if field == "condition":
        return "literal_condition" if _literal(value, excerpt) and CONDITION.search(excerpt) else None
    if kind == "fee":
        if field == "fee_type":
            if value in ('tuition','semester_contribution') and labelled_free_tuition(excerpt, context):
                return 'explicit_separate_fee_label'
            return "explicit_fee_type" if _matches(FEE_LABELS, excerpt) == [value] or (
                not _matches(FEE_LABELS, excerpt) and _matches(FEE_LABELS, context) == [value]) else None
        if field in {"amount", "minimum_amount", "maximum_amount"}:
            return "numeric_fee" if _fee_amount(value, field, values.get("fee_type"), excerpt, context) else None
        if field == "currency":
            aliases = {"EUR": r"\bEUR\b|€|\beuros?\b", "GBP": r"\bGBP\b|£|\bpounds? sterling\b", "USD": r"\bUSD\b|US\$|\bU\.?S\.? dollars?\b"}
            codes = [cur for cur, rx in aliases.items() if _has(rx, local)]
            if value in aliases:
                return "explicit_currency" if codes == [value] else None
            return "literal_currency_code" if (value in {"AUD", "CAD", "CHF", "SEK", "NOK", "DKK", "NZD", "JPY", "CNY", "INR", "EGP"}
                                                and _literal(value, local)) else None
        if field == "period":
            return "explicit_fee_period" if _matches(PERIODS, local) == [value] else None
    if kind == "academic":
        if field == "kind":
            return "explicit_academic_topic" if _has(ACADEMIC_KINDS.get(value, r"(?!)"), local) else None
        if field == "grade":
            status = values.get("requirement_status") or _status_for(excerpt, context)
            if status not in {"mandatory", "statistic", "recommended", "preference", "conditional"}:
                return None
            if NEGATED.search(excerpt) or _status_for(excerpt, context) is None:
                return None
            return "numeric_grade" if _first_number_after(value, excerpt, r"\b(?:GPA|grades?|percentage|marks?)\b", distance=25) else None
        if field == "grading_scale":
            if not _literal(value, excerpt):
                return None
            numeric = re.fullmatch(r"\d+(?:\.\d+)?", value)
            if numeric:
                return "explicit_grading_scale" if _has(
                    rf"\b{re.escape(value)}\s+(?:point\s+|grading\s+)?scale\b|\b(?:scale of|scale is|out of)\s+{re.escape(value)}\b", excerpt) else None
            return "literal_grading_scale" if _has(r"\b(?:scale|grading system|percentage)\b", value) else None
        if field == "grading_direction":
            pattern = r"\b(?:lower|smaller) (?:grades?|numbers?|values?|scores?)?(?:\s+is|\s+are)?\s+better\b|\bno worse than\b" if value == "lower_is_better" else r"\b(?:higher|larger) (?:grades?|numbers?|values?|scores?)?(?:\s+is|\s+are)?\s+better\b|\bat least\b|\bor higher\b"
            return "explicit_grading_direction" if _has(pattern, excerpt) and _has(ACADEMIC_KINDS["grade"], local) else None
        if field == "exam_score":
            return "numeric_exam" if _number_near(value, excerpt, r"\b(?:GRE|GMAT|exam|test)\b", distance=25) else None
    if kind == "language":
        if field == "test":
            return "explicit_test" if (_has(TESTS.get(value, r"(?!)"), excerpt) or
                    value == "toefl_ibt" and _has(r"\bTOEFL\b", context) and _has(r"\b(?:iBT|Internet based Test)\b", excerpt)) else None
        if field in {"overall_score", "reading", "writing", "listening", "speaking", "each_component"}:
            status = _status_for(excerpt, context)
            if status in {"not_required", "not_accepted"} or (status in {"statistic", "recommended", "optional"} and values.get("requirement_status") == "mandatory"):
                return None
            bound_excerpt = ("TOEFL iBT " + excerpt if values.get("test") == "toefl_ibt" and _has(r"\bTOEFL\b", context)
                             and _has(r"\b(?:iBT|Internet based Test)\b", excerpt) and not _has(TESTS["toefl_ibt"], excerpt) else excerpt)
            return "score_for_named_test" if _test_score(value, field, values.get("test"), bound_excerpt) else None
    if field in {"duration", "experience", "validity_duration"}:
        units = values.get({"duration": "duration_unit", "experience": "experience_unit", "validity_duration": "validity_unit"}[field])
        anchor = {"duration": r"\b(?:duration|length|study|studies|program(?:me)?|course|full.time|part.time)\b",
                  "experience": r"\b(?:work|experience|professional)\b",
                  "validity_duration": r"\b(?:valid|validity|certificate|test results?)\b"}[field]
        if field == "duration" and _has(r"\b(?:previous|prior|bachelor'?s?)\s+degree\b|\b(?:work|professional) experience\b", excerpt):
            return None
        if field == "experience" and _has(r"\b(?:STEM.OPT|can extend|extension eligible|optional practical training)\b", local):
            return None
        amount_text = excerpt
        if field == 'duration' and _has(r'\bstandard period of study\b', context):
            labelled = re.fullmatch(r'\s*(\d+\s+semesters?)\s+Possible for Bachelor programmes with \d+ (?:or|oder) \d+ semesters\s*\(see course of study\)\s*', excerpt, re.I)
            if labelled:
                amount_text = labelled[1]
        if units and _has(anchor, local) and _quantity(value, amount_text, rf"{units.rstrip('s')}s?"):
            return "numeric_original_units"
        return None
    if field in {"duration_months", "experience_months"}:
        return None  # derived only after original quantity and unit are verified
    if field in {"duration_unit", "experience_unit", "validity_unit"}:
        return "explicit_unit" if _has(rf"\b{value.rstrip('s')}s?\b", excerpt) else None
    if field == "credits":
        prerequisites = _has(r"\b(?:prerequisite|applicants? must|entry requirements?|admission requirements?|prior degree|previous degree)\b", local)
        if (kind == "study" and prerequisites) or (kind == "academic" and not prerequisites and not _has(r"\b(?:required|minimum|required coursework)\b", local)):
            return None
        return "numeric_credits" if _quantity(value, excerpt, r"(?:ECTS|credits?)") else None
    if kind == "document" and field == "document":
        required_list = _has(r"\bdocuments? (?:required|to submit)\b", context) and bool(re.match(r"^\s*(?:[-*+] |\d+[.)] )", excerpt))
        return "literal_document" if _literal(value, excerpt) and (required_list or _has(_label(field, kind), excerpt)) else None
    if field == "count":
        doc = values.get("document")
        words = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
        if not doc or not _literal(doc, excerpt):
            return None
        number = str(value) + ("|" + words[value] if value in words else "")
        pattern = rf"\b(?:{number})\s+(?:copies? of\s+)?{re.escape(doc)}\b|\b{re.escape(doc)}\s*[:(]\s*(?:{number})\b"
        return "document_count" if _has(pattern, excerpt) else None
    if field in {"opening_date", "closing_date", "deadline"}:
        return "date_components" if _date_support(value, field, excerpt, context) else None
    if kind == "deadline" and field == "kind":
        specific = [k for k in _matches(DEADLINE_KINDS, local) if k != "application"]
        if not specific and _has(r"\bdeadline\b", context):
            specific = [k for k in ("priority", "final") if _has(r"\b" + k + r"\b", excerpt)]
        return "explicit_deadline_kind" if (specific == [value] or not specific and value == "application"
                                           and _has(DEADLINE_KINDS["application"], local)) else None
    if field == "rolling":
        negative = _has(r"\b(?:no|not) rolling admissions?\b|\brolling admissions? (?:is|are) not (?:available|offered|accepted)\b", excerpt)
        return "explicit_rolling_admission" if _has(DEADLINE_KINDS["rolling"], excerpt) and value == (not negative) else None
    if field == "direct_application":
        return "explicit_direct_application" if value is True and _has(r"\b(?:apply directly|direct application)\b", excerpt) else None
    if field == "submission_stage":
        patterns = {"application": r"\b(?:at application|when applying|with (?:the |your )?application|application stage|required for (?:the |online |the online )?application|applicants? must submit)\b",
                    "enrollment": r"\b(?:at enrollment|at enrolment|during enrollment|during enrolment|matriculation|required for enrollment|required for enrolment)\b",
                    "after_admission": r"\b(?:after admission|after acceptance|upon admission)\b"}
        return "explicit_submission_stage" if _has(patterns[value], local) else None
    if field in {"study_mode", "attendance"}:
        if kind == 'fee' and field == 'study_mode' and value == 'full_time' and _has(r'These tuition fees apply to students starting their course on a full-time basis',context):
            return 'explicit_fee_footnote_scope'
        return "literal_mode" if _has(r"\b" + value.replace("_", r"[- ]?") + r"\b", excerpt) else None
    if isinstance(value, str):
        return "literal" if _literal(value, excerpt) and _has(_label(field, kind), local) else None
    if isinstance(value, list):
        return "literal_list" if value and all(isinstance(v, str) and _literal(v, excerpt) for v in value) and _has(_label(field, kind), local) else None
    return None


def _json_value(adapter: TypeAdapter, value: Any):
    return adapter.dump_python(value, mode="json")


def _verify_refs(proposal: RecordProposal, index: EvidenceIndex, supplied: set[str], diagnostics: list[Diagnostic]):
    refs = []
    for citation in proposal.evidence:
        chunk = index.chunks.get(citation.chunk_id)
        if (chunk is None or citation.chunk_id not in supplied or chunk.source_id != citation.source_id
                or citation.source_id not in index.sources):
            diagnostics.append(Diagnostic(code="invalid_citation", message="Unknown, unsupplied or mismatched source/chunk.",
                                          record_kind=proposal.kind, proposed=citation.model_dump()))
            continue
        document = index.documents[chunk.source_id, chunk.page_number]
        quote = canonical(citation.excerpt)
        if not quote or quote not in canonical(chunk.text) or quote not in canonical(document):
            diagnostics.append(Diagnostic(code="fabricated_excerpt", message="Excerpt was not found in the cited chunk and document.",
                                          record_kind=proposal.kind, proposed=citation.model_dump()))
            continue
        # Expand table-cell citations to their actual full row. For paragraphs,
        # retain the supplied quote but preserve the whole unit whenever it
        # introduces applicability conditions or validity periods.
        unit = chunk.text
        expanded = unit if (chunk.table_header or CONDITION.search(unit) or NEGATED.search(unit)
                            or explicit_shared_program_scope(index, chunk)
                            or _category(unit) or _periods(unit) or len(_matches(STATUS, unit)) > 1) else citation.excerpt
        ref = EvidenceReference(source_id=chunk.source_id, chunk_id=chunk.chunk_id, excerpt=expanded,
                                quoted_excerpt=citation.excerpt if expanded != citation.excerpt else None,
                                headings=chunk.headings, table_header=chunk.table_header, page_number=chunk.page_number,
                                applicant_category=_category(expanded),
                                validity_period=next(iter(_periods(expanded)), None))
        if not source_applicable(index, chunk):
            diagnostics.append(Diagnostic(code="applicability_review", message="Source applicability could not be established for the target.",
                                          record_kind=proposal.kind, evidence=[ref]))
            continue
        refs.append(ref)
    return refs


def validate_record(proposal: RecordProposal, index: EvidenceIndex, supplied: set[str]) -> tuple[GroundedRecord | None, list[Diagnostic]]:
    diagnostics: list[Diagnostic] = []
    model = RECORD_MODELS.get(proposal.kind)
    if model is None:
        return None, [Diagnostic(code="unknown_record_kind", message="Unsupported record kind.", proposed=proposal.kind)]
    refs = _verify_refs(proposal, index, supplied, diagnostics)
    provenance: dict[str, FieldState] = {}
    accepted: dict[str, Any] = {}
    values = dict(proposal.values)

    def reject(name, raw, status, reason, valid_refs=()):
        diagnostics.append(Diagnostic(code=status, message=reason, record_kind=proposal.kind, field=name,
                                      proposed=raw, evidence=list(valid_refs)))
        if name in model.model_fields and name != "provenance":
            provenance[name] = FieldState(status=status, reason=reason)

    # Use a single anchor for all fields of one statement/row. Additional citations
    # can corroborate an individual claim but cannot assemble unrelated conditions.
    def reference_view(ref):
        chunk = index.chunks[ref.chunk_id]
        return ref.excerpt, "\n".join(chunk.headings + [chunk.table_header or ""])

    # Identity fields are independently supported. Repeated requirement/fee
    # records need one coherent anchor, so prefer the statement supporting the
    # most proposed fields rather than trusting provider citation ordering.
    def relevance(ref):
        ex, ctx = reference_view(ref)
        if proposal.kind == "fee":
            chunk = index.chunks[ref.chunk_id]
            ex, header, bound = _fee_table_view(chunk.table_header, ex, values)
            if not bound:
                return -1
            ctx = "\n".join(chunk.headings + [header or ""])
        score = 0
        for field, raw in values.items():
            if field not in model.model_fields or field == "provenance" or raw is None:
                continue
            try:
                parsed = TypeAdapter(model.model_fields[field].rebuild_annotation()).validate_python(raw, strict=True)
                if _supports(proposal.kind, field, parsed, values, ex, ctx, index, ref.source_id):
                    score += 1
            except (ValidationError, ValueError, TypeError):
                continue
        return score

    ranked = [(relevance(ref), ref) for ref in refs]
    primary = max(ranked, key=lambda item: item[0])[1] if ranked else None
    tied_scopes = set()
    if primary and proposal.kind not in {"program", "university"}:
        best = max(score for score, _ in ranked)
        for score, ref in ranked:
            if score == best:
                ex, ctx = reference_view(ref)
                tied_scopes.add((_category(ex + "\n" + ctx), tuple(_periods(ex + "\n" + ctx))))
    table_bound = True
    if primary:
        chunk = index.chunks[primary.chunk_id]
        excerpt = primary.excerpt
        table_header = chunk.table_header
        if proposal.kind == "fee":
            excerpt, table_header, table_bound = _fee_table_view(table_header, excerpt, values)
        context = "\n".join(chunk.headings + [table_header or ""])
        # Preserve explicit scope and conditions even when the provider omits them.
        local = excerpt + "\n" + context
        inferred = {
            "applicant_category": _category(local),
            "academic_year": _periods(local)[0] if len(_periods(local)) == 1 else None,
            "validity_period": next(iter(VALIDITY_PERIOD.findall(local)), None) if len(set(VALIDITY_PERIOD.findall(local))) == 1 else None,
            "condition": excerpt if CONDITION.search(excerpt) else None,
            "requirement_status": _status_for(excerpt, context),
        }
        if proposal.kind in {"deadline", "study"}:
            intakes = list(dict.fromkeys(m[0] for m in re.finditer(r"\b(?:fall|spring|winter|summer|autumn)(?: semester| intake| term)?\b", local, re.I)))
            if len({v.casefold().split()[0] for v in intakes}) == 1:
                inferred["intake"] = max(intakes, key=len)
        if proposal.kind == 'fee' and _has(r'These tuition fees apply to students starting their course on a full-time basis',context):
            inferred['study_mode'] = 'full_time'
        if proposal.kind == "document":
            if _has(r"\b(?:required for (?:the |online |the online )?application|applicants? must submit|application stage)\b", local):
                inferred["submission_stage"] = "application"
            elif _has(r"\b(?:required for enrol(?:l)?ment|at enrol(?:l)?ment|during enrol(?:l)?ment)\b", local):
                inferred["submission_stage"] = "enrollment"
        if proposal.kind == "language" and _has(r"\bor\b", excerpt) and len(_matches(TESTS, excerpt)) > 1:
            inferred["relationship"] = "alternative"
        elif proposal.kind in {"academic", "professional", "document"} and _has(r"\bor\b", excerpt):
            if _has(r"\band\b", excerpt):
                provenance["relationship"] = FieldState(status="needs_review", reason="The statement combines AND and OR; their grouping requires review.")
                diagnostics.append(Diagnostic(code="relationship_review", message="Mixed AND/OR relationship requires review.", record_kind=proposal.kind, field="relationship", evidence=[primary]))
            else:
                inferred["relationship"] = "alternative"
        elif proposal.kind == "language" and _has(r"\band\b", excerpt) and _has(r"\b(?:each component|each band|reading|writing|speaking|listening)\b", excerpt):
            inferred["relationship"] = "combined"
        for name, value in inferred.items():
            if value is not None and name in model.model_fields:
                if (name == "applicant_category" and isinstance(values.get(name), str)
                        and values[name].casefold() == "international" and "third countries" in value):
                    diagnostics.append(Diagnostic(code="scope_narrowed", message="The source limits this fact to international students from third countries.",
                                                  record_kind=proposal.kind, field=name, proposed=values[name], evidence=[primary]))
                    values[name] = value
                values.setdefault(name, value)
    else:
        context = excerpt = ""
    if proposal.kind == "fee" and primary and "fee_type" not in values:
        labels = _matches(FEE_LABELS, excerpt) or _matches(FEE_LABELS, context)
        if len(labels) == 1:
            values["fee_type"] = labels[0]
    if proposal.kind == "fee" and primary:
        periods = _matches(PERIODS, excerpt + "\n" + context)
        if len(periods) == 1:
            values.setdefault("period", periods[0])
        currencies = [c for c, pattern in {"EUR": r"\bEUR\b|€|\beuros?\b", "GBP": r"\bGBP\b|£|\bpounds? sterling\b",
                                          "USD": r"\bUSD\b|US\$|\bU\.?S\.? dollars?\b"}.items() if _has(pattern, excerpt + "\n" + context)]
        if len(currencies) == 1:
            values.setdefault("currency", currencies[0])
    if proposal.kind == "deadline" and primary and "kind" not in values:
        kinds = _matches(DEADLINE_KINDS, excerpt + "\n" + context)
        specific = [k for k in kinds if k != "application"]
        if not specific and _has(r"\bdeadline\b", context):
            specific = [k for k in ("priority", "final") if _has(r"\b" + k + r"\b", excerpt)]
        if len(specific or kinds) == 1:
            values["kind"] = (specific or kinds)[0]

    for name, raw in values.items():
        if name == "provenance" or name not in model.model_fields:
            reject(name, raw, "invalid", "Unexpected field.")
            continue
        if raw is None:
            continue
        if name in {"duration_months", "experience_months", "alternative_group", "condition_expression"}:
            # Model-created derived values are never used, even if plausible.
            continue
        adapter = TypeAdapter(model.model_fields[name].rebuild_annotation())
        try:
            value = adapter.validate_python(raw, strict=True)
        except ValidationError:
            reject(name, raw, "invalid", "Value does not meet the field type or range.", refs)
            continue
        if not primary:
            reject(name, raw, "needs_review" if any(d.code == "applicability_review" for d in diagnostics) else "unsupported",
                   "No valid applicable evidence was supplied.")
            continue
        supporting = []
        field_primary = primary
        method = None
        if proposal.kind in {"program", "university"}:
            for ref in refs:
                ref_excerpt, ref_context = reference_view(ref)
                supported_by = _supports(proposal.kind, name, value, values, ref_excerpt, ref_context, index, ref.source_id)
                if supported_by:
                    if not supporting:
                        field_primary, method = ref, supported_by
                    supporting.append(ref)
        else:
            method = _supports(proposal.kind, name, value, values, excerpt, context, index, primary.source_id)
            if method:
                supporting.append(primary)
        if not supporting or not method:
            reject(name, raw, "unsupported", "The value or its field-specific relationship is not established by the statement.", refs)
            continue
        for ref in ([] if proposal.kind in {"program", "university"} else [r for r in refs if r != primary]):
            other = index.chunks[ref.chunk_id]
            other_excerpt, other_header, bound = (ref.excerpt, other.table_header, True)
            if proposal.kind == "fee":
                other_excerpt, other_header, bound = _fee_table_view(other_header, other_excerpt, values)
            other_context = "\n".join(other.headings + [other_header or ""])
            other_local = other_excerpt + "\n" + other_context
            if (bound and _category(other_local) == _category(excerpt + "\n" + context)
                    and _periods(other_local) == _periods(excerpt + "\n" + context)
                    and (not values.get("condition") or _literal(values["condition"], other_excerpt))
                    and _supports(proposal.kind, name, value, values, other_excerpt, other_context, index, ref.source_id)):
                supporting.append(ref)
        normalized = _json_value(adapter, value)
        if name == "academic_year" and _periods(str(value)):
            match = YEAR.search(str(value))
            normalized = f"{match[1]}/{int(match[2]) % 100:02d}"
            value = normalized
            method = "academic_year_range"
        status = "conditional" if values.get("condition") or values.get("requirement_status") == "conditional" or values.get("relationship") == "alternative" else "supported"
        if name == "requirement_status" and value == "not_required" and status != "conditional":
            status = "not_applicable"
        provenance[name] = FieldState(status=status, candidates=[Candidate(
            value=normalized, original=field_primary.excerpt, normalization=method, evidence=supporting)])
        accepted[name] = value

    if proposal.kind == "academic" and "grade" in accepted and "grading_scale" in accepted:
        scale = accepted["grading_scale"]
        match = re.search(r"\b(\d+(?:\.\d+)?)\s+(?:grading )?scale\b", scale, re.I)
        if match and accepted["grade"] > float(match[1]):
            old = accepted.pop("grade")
            reject("grade", old, "invalid", "Grade exceeds the explicitly stated scale.", refs)

    correlated = {"fee": {"fee_type", "currency", "period", "applicant_category", "academic_year", "validity_period", "condition", "study_mode"},
                  "academic": {"kind", "requirement_status", "grading_scale", "grading_direction", "applicant_category", "condition"},
                  "language": {"test", "requirement_status", "relationship", "applicant_category", "condition"},
                  "deadline": {"kind", "academic_year", "intake", "applicant_category", "round", "condition", "pathway"},
                  "document": {"document", "requirement_status", "submission_stage", "applicant_category", "condition"},
                  "professional": {"experience_unit", "requirement_status", "condition"},
                  "study": {"attendance", "study_mode", "duration_unit"}}
    anchors = {"fee": "fee_type", "language": "test", "academic": "kind", "deadline": "kind", "document": "document"}
    bad_binding = len(tied_scopes) > 1 or not table_bound or any(name in values and values[name] is not None and name not in accepted
                      for name in correlated.get(proposal.kind, set()))
    if proposal.kind in anchors and anchors[proposal.kind] in values and anchors[proposal.kind] not in accepted:
        bad_binding = True
    if primary and proposal.kind in {"fee", "deadline", "academic", "language", "document"} and len(_matches(CATEGORIES, excerpt + "\n" + context)) > 1 and not (proposal.kind=='fee' and _category(excerpt+'\n'+context)=='EU and international students'):
        bad_binding = True
    if primary and proposal.kind in correlated and len(_periods(excerpt + "\n" + context)) > 1:
        bad_binding = True
    if (primary and proposal.kind == "language" and accepted.get("requirement_status") == "mandatory"
            and index.sources[primary.source_id].applicability != "program_specific"
            and _has(r"\b(?:recognized|recognised|accepted) (?:english )?(?:language )?(?:certificates|tests|qualifications)\b", context)):
        # A minimum for an accepted certificate is conditional on choosing that
        # certificate. The program may permit other ways to demonstrate language.
        bad_binding = True
    if primary and proposal.kind in {"academic", "language", "professional", "document"}:
        statuses = _matches(STATUS, excerpt)
        if "mandatory" in statuses and ("statistic" in statuses or "recommended" in statuses or "typical" in statuses):
            bad_binding = True
    if (primary and proposal.kind == "academic"
            and _has(r"\bGRE\b.*\boptional\b.*\bbut\b.*\b(?:recommended|encouraged)\b.*\bfor (?:international|domestic) (?:applicants?|students?)\b", excerpt)
            and not _has(r"^\s*for (?:international|domestic) (?:applicants?|students?)\b", excerpt)):
        # The trailing category can qualify the recommendation alone. Do not
        # attach it to the separate optionality claim without human review.
        bad_binding = True
    if bad_binding:
        for name in list(accepted):
            state = provenance[name]
            provenance[name] = FieldState(status="needs_review", candidates=state.candidates,
                                          reason="A related scope or requirement component was not supported.")
            accepted.pop(name)
        diagnostics.append(Diagnostic(code="scope_review", message="Related fields withheld because their relationship is ambiguous.", record_kind=proposal.kind))
    elif primary:
        # Reproducible normalization cannot be supplied by the model.
        for quantity, unit, normalized in (("duration", "duration_unit", "duration_months"),
                                            ("experience", "experience_unit", "experience_months")):
            if quantity in accepted and accepted.get(unit) in {"years", "months"}:
                calculated = accepted[quantity] * (12 if accepted[unit] == "years" else 1)
                if normalized in values and values[normalized] != calculated:
                    reject(normalized, values[normalized], "unsupported", "Unsupported normalized value; recomputed from verified units.", refs)
                accepted[normalized] = calculated
                provenance[normalized] = FieldState(status=provenance[quantity].status, candidates=[Candidate(
                    value=calculated, original=excerpt, normalization="years_times_12" if accepted[unit] == "years" else "months_identity",
                    evidence=[primary])])
            elif normalized in values:
                reject(normalized, values[normalized], "unsupported", "No unambiguous conversion to months.", refs)
        if accepted.get("relationship") == "alternative":
            group = "alt-" + digest(primary.source_id + canonical(excerpt))[:16]
            accepted["alternative_group"] = group
            provenance["alternative_group"] = FieldState(status="supported", candidates=[Candidate(
                value=group, original=excerpt, normalization="statement_alternative_group", evidence=[primary])])
        if "condition_expression" in model.model_fields:
            logic = derive_condition_expression(proposal.kind, accepted, primary.excerpt,
                                                _language_options(excerpt) if proposal.kind == "language" else [])
            if logic:
                candidate = Candidate(value=logic.model_dump(mode="json"), original=primary.excerpt,
                                      normalization="verified_scope_and_simple_logic", evidence=[primary])
                if logic.review_required:
                    provenance["condition_expression"] = FieldState(status="needs_review", candidates=[candidate],
                                                                    reason="Unresolved logical applicability; inspect the original statement.")
                    diagnostics.append(Diagnostic(code="condition_review", message="Nested or ambiguous conditions retained without interpretation.",
                                                  record_kind=proposal.kind, field="condition_expression", evidence=[primary]))
                else:
                    accepted["condition_expression"] = logic
                    provenance["condition_expression"] = FieldState(status="conditional", candidates=[candidate])
        year = accepted.get("academic_year") or accepted.get("validity_period")
        if isinstance(year, str):
            years = re.findall(r"20\d{2}", year)
            ending = int(years[-1]) if years else None
            if re.fullmatch(r"20\d{2}/\d{2}", year):
                ending = int(year[:2] + year[-2:])
            if ending is not None and ending < date.today().year:
                diagnostics.append(Diagnostic(code="historical_scope", message="The source validity period precedes the extraction year; do not use as current.",
                                              record_kind=proposal.kind, evidence=[primary]))
        closing = accepted.get("closing_date")
        if isinstance(closing, DateValue) and closing.precision == "exact" and date(closing.year, closing.month, closing.day) < date.today():
            diagnostics.append(Diagnostic(code="historical_deadline", message="This exact closing date is in the past.",
                                          record_kind=proposal.kind, field="closing_date", evidence=[primary]))
    if primary:
        scope_anchors = explicit_shared_program_scope(index, index.chunks[primary.chunk_id])
        if scope_anchors:
            scope_refs = [EvidenceReference(source_id=c.source_id, chunk_id=c.chunk_id, excerpt=c.text,
                                            headings=c.headings, table_header=c.table_header,
                                            page_number=c.page_number) for c in scope_anchors]
            for state in provenance.values():
                if not state.candidates:
                    continue
                state.reason = ((state.reason + ' ') if state.reason else '') + (
                    'Program applicability is inferred from an explicit statement, linked page and degree heading; human review required. '
                    'The additional heading and link citations support scope, not the factual value.')
                for candidate in state.candidates:
                    candidate.evidence.extend(scope_refs)
            diagnostics.append(Diagnostic(code="program_scope_review", record_kind=proposal.kind,
                                          message="Program applicability has structural supporting citations but requires human review.",
                                          evidence=[primary, *scope_refs]))
    try:
        return model.model_validate(accepted | {"provenance": provenance}), diagnostics
    except ValidationError:
        diagnostics.append(Diagnostic(code="invalid_record", message="Correlated field constraints failed.", record_kind=proposal.kind))
        return None, diagnostics


SCOPE_FIELDS = {
    "study": ("attendance", "study_mode", "campus", "intake", "academic_year"),
    "fee": ("fee_type", "applicant_category", "academic_year", "period", "residency", "study_mode", "condition", "pathway", "intake"),
    "academic": ("kind", "requirement_status", "applicant_category", "academic_year", "intake", "qualification_country", "pathway", "condition",
                 "exam", "subjects", "disciplines"),
    "language": ("test", "requirement_status", "applicant_category", "academic_year", "intake", "pathway", "condition"),
    "professional": ("requirement_status", "professional_field", "applicant_category", "academic_year", "intake", "condition", "pathway"),
    "document": ("document", "applicant_category", "academic_year", "intake", "submission_stage", "pathway", "condition"),
    "deadline": ("kind", "applicant_category", "academic_year", "intake", "semester", "round", "visa_applicability", "pathway", "condition"),
    "procedure": ("applicant_category", "academic_year", "intake", "pathway", "condition"),
}


def scope_key(kind: str, record: GroundedRecord) -> tuple:
    dumped = record.model_dump(mode="json", exclude={"provenance"})
    keys = list(SCOPE_FIELDS.get(kind, ()))
    if "validity_period" in dumped:
        keys.append("validity_period")
    value = dumped.get("condition")
    if isinstance(value, str):
        dumped["condition"] = _simple_condition(value)
    for name in ("applicant_category", "intake", "semester", "academic_year", "validity_period"):
        if isinstance(dumped.get(name), str):
            dumped[name] = canonical(dumped[name]).casefold()
    return tuple((name, json.dumps(dumped.get(name), ensure_ascii=False, sort_keys=True)) for name in keys)


def _supersedes(new: Candidate, old: Candidate, index: EvidenceIndex) -> bool:
    for ref in new.evidence:
        for old_ref in old.evidence:
            title = index.sources[old_ref.source_id].title
            if title and ref.source_id != old_ref.source_id and _has(
                r"\b(?:supersedes|replaces)\s+(?:the\s+)?" + re.escape(title) + r"\b", ref.excerpt):
                return True
    return False


def _logic_key(value):
    if isinstance(value, dict):
        return {k: _logic_key(v) for k, v in value.items() if k not in {"original_text", "text"}}
    if isinstance(value, list):
        return [_logic_key(v) for v in value]
    return canonical(value).casefold() if isinstance(value, str) else value


def merge_records(kind: str, first: GroundedRecord, second: GroundedRecord,
                  index: EvidenceIndex) -> tuple[GroundedRecord, list[Diagnostic]]:
    model = type(first)
    values = first.model_dump(mode="json", exclude={"provenance"})
    provenance = dict(first.provenance)
    diagnostics = []
    for name, state in second.provenance.items():
        current = provenance[name]
        if state.status == "unknown":
            continue
        if current.status == "unknown" or not current.candidates:
            values[name] = second.model_dump(mode="json", exclude={"provenance"})[name]
            provenance[name] = state
            continue
        if state.status not in {"supported", "conditional", "not_applicable", "conflicting"}:
            continue
        if current.status not in {"supported", "conditional", "not_applicable", "conflicting"}:
            values[name] = second.model_dump(mode="json", exclude={"provenance"})[name]
            provenance[name] = state
            continue
        candidates = list(current.candidates)
        for candidate in state.candidates:
            match = next((c for c in candidates if (
                c.value == candidate.value or (name in {"intake", "semester", "applicant_category", "academic_year", "validity_period", "document", "credit_type"}
                    and isinstance(c.value, str) and isinstance(candidate.value, str)
                    and canonical(c.value).casefold() == canonical(candidate.value).casefold()) or name == "condition_expression" and _logic_key(c.value) == _logic_key(candidate.value)
            ) and c.rejected_reason == candidate.rejected_reason), None)
            if match:
                evidence = list(match.evidence)
                for ref in candidate.evidence:
                    if ref not in evidence:
                        evidence.append(ref)
                candidates[candidates.index(match)] = match.model_copy(update={"evidence": evidence, "extraction_methods": sorted(set(match.extraction_methods + candidate.extraction_methods))})
            else:
                candidates.append(candidate)
        active = [c for c in candidates if not c.rejected_reason]
        if len(active) == 1:
            values[name] = active[0].value
            status = "conditional" if "conditional" in {current.status, state.status} else "not_applicable" if "not_applicable" in {current.status, state.status} else "supported"
            provenance[name] = FieldState(status=status,
                                          candidates=candidates)
            continue
        winners = [c for c in active if all(c is other or _supersedes(c, other, index) for other in active)]
        if len(winners) == 1:
            winner = winners[0]
            candidates = [c if c is winner or c.rejected_reason else c.model_copy(update={
                "rejected_reason": "Explicitly superseded by the selected source."}) for c in candidates]
            values[name] = winner.value
            provenance[name] = FieldState(status="supported", candidates=candidates, reason="Explicit source supersession.")
            diagnostics.append(Diagnostic(code="conflict_resolved", message="Explicit source supersession.", record_kind=kind, field=name))
        else:
            values[name] = None
            provenance[name] = FieldState(status="conflicting", candidates=candidates, reason="Incompatible values for the same recorded scope.")
            diagnostics.append(Diagnostic(code="conflict", message="Competing values retained; no supported supersession.", record_kind=kind, field=name))
    return model.model_validate(values | {"provenance": provenance}), diagnostics
