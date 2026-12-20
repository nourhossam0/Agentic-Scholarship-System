"""Conservative, explainable link hints. No network access."""
import re
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, Field

from .content_models import ExtractedLink

Degree = Literal["master", "bachelor", "doctoral", "unknown"]
LEVELS = {
    "master": r"\b(?:masters?|m\.?sc|m\.?a\.?|mba|meng|llm|mres|mfa|mph|med)\b",
    "bachelor": r"\b(?:bachelors?|b\.?sc|b\.?a|beng|bba)\b",
    "doctoral": r"\b(?:doctoral|doctorate|ph\.?d|dphil)\b",
}
TOPICS = {
    "language": r"\b(?:ielts|toefl|english (?:language )?(?:requirements?|proficiency)|language (?:tests?|certificates?|requirements?|proficiency)|proof of english)\b",
    "tuition": r"\b(?:tuition|fees?|costs of study)\b",
    "funding": r"\b(?:scholarships?|funding|financial aid|fellowships?|bursaries|grants?|waivers?)\b",
    "deadlines": r"\b(?:deadlines?|intakes?|application (?:periods?|dates?)|dates and deadlines)\b",
    "documents": r"\b(?:documents?|transcripts?|checklists?|motivation letter|letter of motivation)\b",
    "prerequisites": r"\b(?:gpa|prerequisites?|prior degree|degree prerequisites?|degree requirements?|grade point|academic qualifications?)\b",
    "admissions": r"\b(?:admissions?|entry requirements?|eligibility|aptitude assessment|academic regulations|apply requirements)\b",
    "curriculum": r"\b(?:curricul\w*|syllabus|modules?|course structure|program(?:me)? (?:structure|description|profile|documentation)|study plan)\b",
    "application": r"\b(?:apply|applications?|how to apply|applying)\b",
}
CATALOG = re.compile(r"\b(?:catalog(?:ue)?|program(?:me)?s|degrees|courses|study options|"
                     r"degree finder|course finder|graduate studies|postgraduate study|masters)\b", re.I)
GENERIC = re.compile(r"^(?:read more|learn more|details?|view(?: program)?|more|here|next|apply now)$", re.I)


def words(value):
    return re.sub(r"[-_/+]", " ", unquote(value)).lower()


def degree(value: str) -> Degree:
    normalized = words(value)
    hits = [level for level, pattern in LEVELS.items() if re.search(pattern, normalized)]
    return hits[0] if len(hits) == 1 else "unknown"


class ClassifiedLink(BaseModel):
    source_url: str
    url: str
    label: str
    context: str
    region: str
    kind: Literal["catalog", "program", "pagination", "support", "irrelevant"]
    degree: Degree = "unknown"
    topics: list[str] = Field(default_factory=list)
    pdf: bool = False


def classify_link(link: ExtractedLink) -> ClassifiedLink:
    url = link.absolute_url or ""
    parsed = urlsplit(url)
    path = words(parsed.path)
    text = " ".join((link.text or link.accessible_label or link.title or "").split())
    generic = not text or GENERIC.fullmatch(text)
    label = link.heading if generic and link.heading else text
    item = ClassifiedLink(source_url=link.source_url, url=url, label=label[:240],
                          context=link.context, region=link.region, kind="irrelevant",
                          pdf=link.is_pdf)
    if (not url or (link.is_download and not link.is_pdf)
            or re.search(r"\b(news|events|press releases|alumni|sports news|social media|login|logout|privacy|cookies)\b", path)
            or re.search(r"\.(?:png|jpg|jpeg|svg|webp|mp4|mp3|gif|css|js)$", path)):
        return item
    if link.is_pagination or re.fullmatch(r"next(?: page)?|[›»]", text, re.I):
        item.kind = "pagination"
        return item
    # Degree words in neighboring menu items are not evidence about this link.
    leaf = parsed.path.rstrip("/").split("/")[-1]
    direct = words(" ".join([text, link.title or "", link.accessible_label or "", leaf]))
    level = degree(direct)
    if level == "unknown" and generic and link.region in ("main", "body"):
        level = degree(f"{label} {link.context[:100]}")
    if level == "unknown" and re.search(r"/(?:masters|msc|mba)/[^/]+/?$", parsed.path, re.I):
        level = "master"
    item.degree = level
    topics = [k for k, pattern in TOPICS.items() if re.search(pattern, direct)]
    if not topics and link.is_pdf and link.heading:
        topics = [k for k, pattern in TOPICS.items() if re.search(pattern, words(link.heading))]
    if not topics and generic:
        hint = words(f"{link.heading or ''} {link.context}")
        topics = [k for k, pattern in TOPICS.items() if re.search(pattern, hint)]
    detail = bool(re.search(r"\bdetail[s]?\b", path))
    catalog = CATALOG.search(direct) and not detail
    if (not item.pdf and not topics and
            (detail or (level != "unknown" and not catalog)
             or re.search(r"/(?:program(?:me)?s?|courses?|degrees?)/[^/]+/?$", parsed.path)
             and not catalog)):
        item.kind = "program"
    elif topics:
        item.kind = "support"
        item.topics = topics
    elif not item.pdf and (catalog or CATALOG.search(path)):
        item.kind = "catalog"
    return item
