"""Conservative, local tool selection. The catalogue remains the execution authority."""
from __future__ import annotations

import re

from mcp_server.countries import country_by_name
from mcp_server.normalization import plain_characters, normalize_country, normalize_degree_level, normalize_language

from .local_tools import RECALL_TOOL_NAME, SAVE_TOOL_NAME

TOOL_CATEGORIES = {
    "database_search": {"program_search", "get_program_details"},
    "eligibility": {"eligibility"},
    "readiness": {"application_readiness"},
    "comparison": {"program_comparison"},
    "scholarship": {"scholarship_search", "scholarship_match"},
    "document": {"read_document"},
    "application_management": {"create_application", "get_application_status", "update_application_status",
                               "cancel_application_action", "manage_application_documents", "get_application_deadlines"},
    "profile": {SAVE_TOOL_NAME},
    "memory": {RECALL_TOOL_NAME},
}

# AGENT_MODE=several: each specialist sees only its own tools, plus the two that belong to every conversation.
SPECIALISTS = {
    "programs": TOOL_CATEGORIES["database_search"] | TOOL_CATEGORIES["eligibility"] | TOOL_CATEGORIES["comparison"],
    "scholarships": TOOL_CATEGORIES["scholarship"],
    "applications": TOOL_CATEGORIES["application_management"] | TOOL_CATEGORIES["readiness"] | TOOL_CATEGORIES["document"],
}
SHARED_TOOLS = TOOL_CATEGORIES["profile"] | TOOL_CATEGORIES["memory"]


def chosen_specialists(reply: str) -> list[str]:
    """The coordinator's choice: at most two known names in its order. Anything else goes to the programs specialist."""
    found = list(dict.fromkeys(re.findall("|".join(SPECIALISTS), reply.lower())))
    return found[:2] or ["programs"]


# Only unambiguous, standalone list requests qualify for deterministic execution.
_LIST = re.compile(
    r"(?:please )?(?:find|search(?: for)?|show(?: me)?|list) "
    r"(?:(?P<degree>master(?:'s|s)?|msc|bachelor(?:'s|s)?|phd) )?"
    r"(?:(?P<field_before>[a-z][a-z -]{0,60}?) )?programs?"
    r"(?:(?: in (?P<field_after>[a-z][a-z -]{0,60}?))? in (?P<country>[a-z .]+))?"
    r"(?: please)?[.!?]?", re.I,
)
_COMPLEX = re.compile(
    r"\b(and|or|also|then|with|without|best|top|cheap\w*|afford\w*|rank\w*|"
    r"scholarship\w*|fund\w*|eligib\w*|suit\w*|recommend\w*|compar\w*|"
    r"requirements?|deadline\w*|online|part.time|full.time|english|german|free|more|"
    r"my|mine|first|last|same|those|these|them|tuition|budget|near|except|"
    r"university|universities|college|colleges|prestigious|accredited|international|"
    r"available|online|distance|hybrid|popular|good|no|not)\b", re.I,
)


_EVERYDAY = re.compile(
    r"(?:please )?(?:(?:can|could|would) you )?(?:please )?"
    r"(?:tell me(?: about)?|(?:show|give|get|find) me|do you have|have you got|are there|is there|show|find|list|(?:i want|i need|i'?m looking for|i am looking for|i would like)(?= (?:an? |my )?(?:master|msc|bachelor|phd))|(?=any ))\s*"
    r"(?:(?:a|an|any|some|all(?: the)?) )?(?=\S)", re.I)


def _plain(text: str) -> str:
    """'do you have any programs in Germany' -> 'find programs in Germany'. Only the opening words change."""
    text = re.sub(r"\bprogramme(s?)\b", r"program\1", " ".join(text.replace("\u2019", "'").split()), flags=re.I)
    return _EVERYDAY.sub("find ", text, count=1) if _EVERYDAY.match(text) else text


def simple_search(text: str) -> dict | None:
    text = _plain(text).rstrip(".!?")
    text = re.sub(r" please$", "", text, flags=re.I)
    match = _LIST.fullmatch(text)
    if not match or _COMPLEX.search(text):
        return None
    parts = match.groupdict()
    country = None
    if parts["country"]:
        country = _country(parts["country"])
        if not country:
            return None
    if parts["field_before"] and parts["field_after"]:
        return None
    filters = {"country": country} if country else {}
    if field := parts["field_before"] or parts["field_after"]:
        if field.casefold() in {"public", "private", "research", "taught", "local"} or _country(field):
            return None
        subject = field.casefold()
        filters["field_contains"] = {"cs": "computer science", "ai": "artificial intelligence",
                                     "ml": "machine learning"}.get(subject, subject)
    if parts["degree"]:
        filters["degree_level"] = normalize_degree_level(parts["degree"])
    return filters


_SCHOLARSHIP_LIST = re.compile(
    r"(?:please )?(?:find|search(?: for)?|show(?: me)?|list) (?:me )?(?:all |some |available )?(?:(?P<degree>master(?:'s|s)?|phd) )?"
    r"scholarships?(?: (?:in|for studying in|to study in) (?P<country>[a-z .]+))?", re.I)
_SCHOLARSHIP_MATCH = re.compile(
    r"(?:which|what) scholarships? (?:(?:am i|i am|i'm) eligible for|(?:can|could) i (?:apply (?:for|to)|get)|(?:fit|match|suit)s? (?:me|my profile))"
    r"(?: (?:in|to study in) (?P<country>[a-z .]+))?", re.I)


_DOCUMENT = re.compile(r"(?:please )?(?:read|check|open|summari[sz]e)(?: (?:the|my))?(?: (?:document|file))?:? (?P<file>[\w][\w .()-]*\.(?:pdf|txt|md))", re.I)
_DETAILS = re.compile(r"(?:please )?(?:show|open|read|get|give me|tell me about)(?: me)?(?: the)?(?: details (?:of|for|about))? program(?:me)?(?: id)? #?(?P<id>\d{1,9})(?: details)?", re.I)


_RECALL = re.compile(
    r"(?:what (?:do you remember|did (?:i|we) (?:search for|look at|look for|open|compare|check))|"
    r"(?:which|what) (?:[a-z][a-z -]{0,60} )?(?:programs?|programmes?|scholarships?) did (?:i|we) (?:search for|look at|look for|open|compare|check))"
    r"(?: (?:about|for|in) [a-z][a-z -]{0,60}?)?(?: (?:last time|before|earlier|previously|recently))?", re.I)


_READY = re.compile(
    r"(?:what|which) (?:documents?|requirements?|papers|files|information)(?: and (?:documents?|requirements?|information))? "
    r"(?:am i (?:still )?missing|do i (?:still )?(?:need|miss)|are (?:still )?missing) (?:for|to apply (?:for|to)) (?:the )?program(?:me)?(?: id)? #?(?P<a>\d{1,9})|"
    r"(?:am i ready to apply|what (?:should|do) i (?:do next|need)(?: to apply)?|what are my next steps|show my readiness) (?:for|to) (?:the )?program(?:me)?(?: id)? #?(?P<b>\d{1,9})", re.I)
_CLOSEST = re.compile(
    r"(?:which|what) programs? (?:have|has|need|require)s? the (?:fewest|least)(?: number of)? (?:missing |outstanding |further |remaining )?(?:requirements?|documents?|steps?)"
    r"(?: (?:for me|left))?(?: in (?P<country>[a-z .]+?))?(?: for me)?|(?:which|what) programs? am i (?:closest to|most ready for)(?: in (?P<country2>[a-z .]+))?", re.I)
_NEEDS_DOCUMENT = re.compile(
    r"(?:which|what) (?:of the )?(?:programs?|courses?) (?:need|require|ask for|want)s? (?:a |an |the )?(?P<doc>[a-z -]+?)s?(?: in (?P<country>[a-z .]+))?", re.I)
_DOCUMENT_WORDS = {"motivation letter": "motivation_letter", "letter of motivation": "motivation_letter", "statement of purpose": "motivation_letter",
                   "personal statement": "motivation_letter", "recommendation letter": "recommendation_letter", "letter of recommendation": "recommendation_letter",
                   "letters of recommendation": "recommendation_letter", "reference": "recommendation_letter", "cv": "cv", "resume": "cv",
                   "transcript": "transcript", "portfolio": "portfolio", "essay": "essay", "passport": "passport"}


def readiness_plan(line: str) -> dict | None:
    """Questions about missing requirements that name one program, one document, or the whole catalogue."""
    if found := _READY.fullmatch(line):
        return {"program_ids": [int(found["a"] or found["b"])]}
    if found := _CLOSEST.fullmatch(line):
        arguments, place = {}, found["country"] or found["country2"]
    elif (found := _NEEDS_DOCUMENT.fullmatch(line)) and found["doc"].lower() in _DOCUMENT_WORDS:
        arguments, place = {"document_type": _DOCUMENT_WORDS[found["doc"].lower()], "limit": 50}, found["country"]
    else:
        return None
    if place:
        country = _country(place)
        if not country:
            return None
        arguments["country"] = country
    return arguments


_ONE = r"(?:the )?(?:programs? |numbers? |ids? )?#?\d{1,9}"
_SEVERAL = rf"{_ONE}(?:(?:,? (?:and|or|with|to|against|vs\.?|versus)|,) {_ONE})+"
_MEASURE = (r"(?:(?:is|are|costs?|has|have|takes?|closes?) )?(?:the )?(?:cheap(?:er|est)|less(?: expensive| money| time)?|least(?: expensive)?|short(?:er|est)|"
            r"more expensive|most expensive|long(?:er|est)|(?:lower|lowest|higher|highest) (?:fees?|tuition|costs?|price)|(?:earlier|earliest|later|latest)(?: deadline)?)")
_WHICH = rf"which(?: one| program| of them)? {_MEASURE}"
_COMPARE = re.compile(
    rf"(?:(?:please|can you|could you) )?(?:compare {_SEVERAL}|(?:put|show|place)(?: me)? {_SEVERAL} (?:side by side|next to each other))(?: for me)?|"
    rf"(?:what is|what's|what are|show me) the differences? between {_SEVERAL}|"
    rf"(?:between|of|out of) {_SEVERAL},? {_WHICH}|{_WHICH}[,:]?(?: between)? {_SEVERAL}|is {_ONE} {_MEASURE} than {_ONE}|"
    r"(?:قارن|مقارنة)(?: لي)?(?: بين)?(?: ال\w+| برنامج)? \d{1,9}(?: ?و ?(?:ال\w+ |برنامج )?\d{1,9})+", re.I)


def comparison_plan(line: str) -> dict | None:
    """A question that names its programs by number and asks for facts. "Better" or "best" needs judgement and goes to the model."""
    line = re.sub(r"\bprogramme(s?)\b", r"program\1", line, flags=re.I)
    ids = [int(n) for n in re.findall(r"\d+", line)]
    return {"program_ids": ids} if _COMPARE.fullmatch(line) and 2 <= len(ids) <= 10 and len(set(ids)) == len(ids) and 0 not in ids else None


def direct_plan(text: str) -> dict | None:
    """Requests that name exactly one tool and its argument: scholarships, one document, one program."""
    line = re.sub(r" please$", "", " ".join(plain_characters(text).split()).rstrip("!?؟").removesuffix("."), flags=re.I)
    if found := _DOCUMENT.fullmatch(line):
        return {"tool": "read_document", "arguments": {"file_name": found["file"]}, "eligibility_count": None}
    if (found := _DETAILS.fullmatch(line)) and int(found["id"]) > 0:
        return {"tool": "get_program_details", "arguments": {"program_ids": [int(found["id"])]}, "eligibility_count": None}
    if (arguments := readiness_plan(re.sub(r"\bprogramme(s?)\b", r"program\1", line, flags=re.I))) is not None:
        return {"tool": "application_readiness", "arguments": arguments, "eligibility_count": None}
    if (arguments := comparison_plan(line)) is not None:
        return {"tool": "program_comparison", "arguments": arguments, "eligibility_count": None}
    if _RECALL.fullmatch(line):
        return {"tool": RECALL_TOOL_NAME, "arguments": {"query": line}, "eligibility_count": None}
    return scholarship_plan(text)


_P = r"program #?(?P<id>\d{1,9})"
_JUDGE = re.compile(r"\b(?:match\w*|eligible|qualif\w+|accept(?:s|ed)?|enough|meet|suit(?:s|able)?|fits?|can i (?:apply|get in\w*))\b", re.I)
_ME = re.compile(r"\b(?:i|i'm|me|my)\b", re.I)
_ASSUMED = re.compile(r"\b(?:if|would|had|were|assum\w*|suppose|instead|lower|higher|better|worse|different|another|without)\b", re.I)
_APPLY = re.compile(rf"(?:please )?(?:(?:i|i'd)(?: would)? (?:need|want|like|wish|plan) to |how (?:can|do) i |help me (?:to )?)apply (?:for|to) {_P}", re.I)
_STILL_OPEN = re.compile(r"(?:(?:what|which) (?:is|are) |what )?(?:the )?missing (?:requirements?|information|documents?)\b.{0,80}|what (?:else )?(?:is|do you) (?:still )?(?:missing|need)\b.{0,60}|"
                         r"(?:what|which) (?:documents?|requirements?) am i (?:still )?missing", re.I)


def program_plan(line: str, focus: int | None = None) -> dict | None:
    """One known program: its name alone, "do I match it", "I want to apply", or what is still missing. All read only."""
    line = " ".join(plain_characters(line).split()).rstrip("!?.؟ ")
    ids = re.findall(r"\bprogram #?(\d{1,9})\b", line, re.I)
    plan = lambda tool, arguments, **more: {"tool": tool, "arguments": arguments, "eligibility_count": None} | more  # noqa: E731
    if len(ids) == 1:
        number = int(ids[0])
        if re.fullmatch(_P, line, re.I):
            return plan("get_program_details", {"program_ids": [number]})
        if _APPLY.fullmatch(line):
            return plan("application_readiness", {"program_ids": [number]}, apply=number)
        if len(line) <= 120 and _JUDGE.search(line) and _ME.search(line) and not _ASSUMED.search(line):
            return plan("eligibility", {"program_id": number})
    if not ids and focus and _STILL_OPEN.fullmatch(line):
        return plan("application_readiness", {"program_ids": [focus]})
    return None


_FACTS = {"deadline": r"\b(?:deadlines?|closing date|close[sd]?|last day|apply by)\b", "language": r"\b(?:english|german|languages?|ielts|toefl)\b",
          "tuition": r"\b(?:tuition|fees?|costs?|price|expensive)\b", "duration": r"\b(?:duration|how long|how many (?:years|semesters|months))\b"}
_ASKS = re.compile(r"\b(?:what|what's|whats|which|when|how much|how long|how many|tell me|show me)\b", re.I)
_OTHER_TOPIC = re.compile(r"\b(?:scholarships?|funding|applications?|visa|if|instead|lower|higher|another|compar\w*|than|programs)\b", re.I)
_SHORT_FACT = re.compile(r"(?:(?:ok|okay|and|so) )?(?:what is|what's|whats|what are|when is|when's|tell me|show me|how much is|how much are|and) (?:the |its )?(?:application )?"
                         r"(?:deadlines?|tuition(?: fees?)?|fees?|costs?|price|duration|(?:english |german )?(?:language )?(?:requirements?|level)|languages?)(?: for it| of it)?|"
                         r"how long (?:is|does) it(?: take)?|how much does it cost|when does it close", re.I)


def fact_plan(line: str, focus: int | None = None) -> dict | None:
    """The deadline, language rule, fee or length of one known program, answered from the record without a model.
    With a name or "this program" the line holds "program N". Without either, only a short question such as "what is the deadline?" means the focus."""
    line = " ".join(plain_characters(line).split()).rstrip("!?.؟ ")
    facts = [name for name, words in _FACTS.items() if re.search(words, line, re.I)]
    ids = set(re.findall(r"\bprogram #?(\d{1,9})\b", line, re.I))
    if len(line) > 200 or not facts:
        return None
    if ids:
        number = int(ids.pop()) if len(ids) == 1 and _ASKS.search(line) and not _OTHER_TOPIC.search(line) else None
    else:
        number = focus if _SHORT_FACT.fullmatch(line) else None
    return {"tool": "get_program_details", "arguments": {"program_ids": [number]}, "eligibility_count": None, "facts": facts} if number else None


def scholarship_plan(text: str) -> dict | None:
    """A complete, unambiguous request to list or match scholarships; anything else goes to the model."""
    text = re.sub(r" please$", "", _plain(text).rstrip(".!?"), flags=re.I)
    listing, matching = _SCHOLARSHIP_LIST.fullmatch(text), _SCHOLARSHIP_MATCH.fullmatch(text)
    found = listing or matching
    if not found:
        return None
    arguments = {}
    if found["country"]:
        country = _country(found["country"])
        if not country:
            return None
        arguments["study_country"] = country
    if listing and listing["degree"]:
        arguments["degree_level"] = normalize_degree_level(listing["degree"])
    return {"tool": "scholarship_search" if listing else "scholarship_match", "arguments": arguments, "eligibility_count": None}


def _country(value: str) -> str | None:
    value = re.sub(r"^the\s+", "", value.strip(" ."), flags=re.I)
    return normalize_country(value) or country_by_name(value)


def search_plan(text: str, previous: dict | None) -> dict | None:
    """Parse a complete read-only instruction, or a single explicit filter change.

    Eligibility scope 0 means every returned row, subject to the graph's batch cap.
    """
    text = " ".join(text.replace("\u2019", "'").split()).rstrip(".!?")
    eligibility_count = None
    combined = re.fullmatch(
        r"(.+?)\s+(?:and|then)\s+(?:check|assess|evaluate)\s+"
        r"(?:my eligibility|eligibility|(?:whether|if) I(?: am|'m) eligible)"
        r"(?: for (?:the )?(first(?: one| program| two| three| four| five| \d+(?: programs?)?)?"
        r"|all(?: of them| programs)?|each(?: one| program)?|them|these programs))?",
        text, re.I,
    )
    if combined:
        text, scope = combined.groups()
        eligibility_count = 0
        if scope and scope.lower().startswith("first"):
            number = re.search(r"\d+", scope)
            words = {"two": 2, "three": 3, "four": 4, "five": 5}
            eligibility_count = int(number.group()) if number else words.get(scope.lower().split()[-1], 1)
            if eligibility_count < 1:
                return None

    original, text = text, _plain(text)
    # Support explicit result counts and degree following a subject.
    count = re.match(r"((?:please )?(?:find|search(?: for)?|show(?: me)?|list) )(\d+) (.+)", text, re.I)
    limit = 10
    if count:
        limit = int(count[2])
        if not 1 <= limit <= 100:
            return None
        text = count[1] + count[3]
    text = re.sub(r"^((?:please )?(?:find|search(?: for)?|show(?: me)?|list) )"
                  r"(?:a |some )?(master(?:'s|s)?|msc|bachelor(?:'s|s)?|phd)(?: degrees?)? (?=in )",
                  r"\1\2 programs ", text, flags=re.I)
    text = re.sub(r"^((?:please )?(?:find|search(?: for)?|show(?: me)?|list) )"
                  r"([a-z][a-z -]+?) (master(?:'s|s)?|msc|bachelor(?:'s|s)?|phd) (programs?\b)",
                  r"\1\3 \2 \4", text, flags=re.I)
    filters = simple_search(text)
    if filters is not None:
        arguments = {("field" if k == "field_contains" else k): v for k, v in filters.items()}
        return {"arguments": arguments | {"limit": limit}, "eligibility_count": eligibility_count}
    if previous is None or count:
        return None
    text = original

    # Follow-ups replace one filter only, retaining all other validated search arguments.
    replacement = re.fullmatch(r"(?:(?:what|how) about|try|switch to|change country to|in) (?:in )?(.+?)(?: instead)?", text, re.I)
    changes = {}
    if replacement and (country := _country(replacement[1])):
        changes = {"country": country}
    elif match := re.fullmatch(r"(?:change|switch) (?:the )?field to ([a-z][a-z -]{0,60})", text, re.I):
        if not _COMPLEX.search(match[1]):
            changes = {"field": match[1]}
    elif match := re.fullmatch(r"(?:only|in|taught in|change language to) ([a-z]+)(?: only)?", text, re.I):
        if language := normalize_language(match[1]):
            changes = {"language": language}
    elif match := re.fullmatch(r"(?:under|below|(?:change )?budget(?: to)?|max tuition) (\d+(?:\.\d+)?) (EUR|USD|GBP)", text, re.I):
        if float(match[1]) > 0:
            changes = {"max_tuition": float(match[1]), "tuition_currency": match[2].upper()}
    elif match := re.fullmatch(r"(?:change degree to|only) (master(?:'s|s)?|msc|bachelor(?:'s|s)?|phd)", text, re.I):
        changes = {"degree_level": normalize_degree_level(match[1])}
    if not changes:
        return None
    arguments = dict(previous)
    if "country" in changes:
        arguments.pop("countries", None)
    arguments.update(changes, offset=0)
    return {"arguments": arguments, "eligibility_count": eligibility_count}


_ELIGIBILITY_WORDS = re.compile(
    r"\b(?:(?:meet|satisfy|fulfil+|match)\w* (?:all |the |its |their |every )*(?:[a-z]+ )?(?:requirements?|conditions?|criteria)|"
    r"(?:can|could|would|may|will) i (?:still |even |actually )?(?:apply|qualify|get in|be accepted|be admitted)|(?:good|high|strong) enough)\b", re.I)
_COMPARISON_WORDS = re.compile(
    r"\b(?:side by side|differences? between|(?:vs|against each other)|which (?:one |of (?:them|these|those|the two) )?(?:is|costs?|has|takes?) "
    r"(?:the )?(?:less|more|cheaper|cheapest|shorter|longer|earlier|later|lower|higher)|(?:cheaper|shorter|longer|costs? (?:less|more)) than)\b", re.I)
# Words from the names and providers of the recorded scholarships: students often name one without saying "scholarship".
_SCHOLARSHIP_NAMES = re.compile(
    r"\b(?:chevening|fulbright|commonwealth|daad|deutschlandstipendium|knight.hennessy|aga khan|heinrich b(?:ö|oe?)ll|b(?:ö|oe)ll|friedrich naumann|"
    r"konrad adenauer|rosa luxemburg|erasmus|sponsor\w*)\b", re.I)

_NUMBER_LIST = r"#?\d{1,7}(?:(?:\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or|with|to|vs\.?|versus)\s+|\s*&\s*)(?:program(?:me)?\s+)?#?\d{1,7}\b)*"
_NAMED_PROGRAMS = re.compile(rf"\bprogram(?:me)?s?(?: (?:ids?|numbers?|no\.?))?\s+(?P<ids>{_NUMBER_LIST})", re.I)
_BARE_PAIR = re.compile(r"\b(?:between|compare)\s+(?P<ids>#?\d{1,7}\s+(?:and|with|to)\s+#?\d{1,7})\b(?!\s*(?:k\b|%|thousand|euros?|eur|usd|gbp|dollars?|pounds?|months?|years?))", re.I)


def named_programs(text: str) -> list[int]:
    """Program numbers the student wrote: "program 12", "programs 3, 4 and 9". A bare pair counts only in a comparison."""
    found = [m["ids"] for m in _NAMED_PROGRAMS.finditer(text)]
    if not found and (_COMPARISON_WORDS.search(text) or re.search(r"\bcompar\w*", text, re.I)):
        found = [m["ids"] for m in _BARE_PAIR.finditer(text)]
    return list(dict.fromkeys(int(n) for part in found for n in re.findall(r"\d+", part) if int(n) > 0))


def lookup(text: str, offered: set[str]) -> dict | None:
    """The read-only look-up for programs the student named, for when the model answers without having looked."""
    ids = named_programs(text)
    if 2 <= len(ids) <= 10 and "comparison" in _categories(text) and "program_comparison" in offered:
        return {"name": "program_comparison", "args": {"program_ids": ids}}
    if 1 <= len(ids) <= 5 and "get_program_details" in offered:
        return {"name": "get_program_details", "args": {"program_ids": ids}}
    return None


def _categories(text: str) -> set[str]:
    categories = {name for name, pattern in (("eligibility", _ELIGIBILITY_WORDS), ("comparison", _COMPARISON_WORDS), ("scholarship", _SCHOLARSHIP_NAMES))
                  if pattern.search(text)}
    for category, pattern in {
        "database_search": r"\b(find|search|list|show|requirements?|details?|i want a master'?s?)\b|(?:ابحث|دور|اعرض|برامج|ماجستير)",
        "eligibility": r"\b(eligib\w*|qualify|chances|fit|suit\w*|can i apply|get into|international students)\b|(?:مؤهل|أهلية|فرص القبول|ينفع أقدم)",
        "readiness": r"\b(ready|readiness|missing|outstanding|next steps?|still need|transcripts?|motivation letters?|statement of purpose|recommendation letters?|cv|required documents?)\b|(?:ناقص|خطاب الدافع|الأوراق المطلوبة|المستندات المطلوبة)",
        "comparison": r"\b(compar\w*|rank\w*|better|versus|vs|recommend\w*|choose|best|pros and cons|cheap(?:er|est)|(?:costs?|pay) less|less expensive|differences?|differ|side by side|between)\b|(?:قارن|مقارنة|أفضل)",
        "application_management": r"\b(application\w*|(?<!can i )appl(?:y|ied|ying)|track\w*|withdraw\w*|cancel\w*|submit\w*|documents?|my deadlines?)\b|(?:طلب التقديم|طلبات|انسحاب|مستندات|قدم ?لي|التقديم|إلغاء|الغي|ألغي)",
        "scholarship": r"\b(scholarships?|funding|funded|financial aid|grants?|stipends?|bursar\w+)\b|(?:منحة|منح|تمويل)",
        "document": r"\b[\w-]+\.(?:pdf|txt|md)\b",
        "memory": r"\b(last time|last week|yesterday|previously|earlier|remember|did (?:i|we)|(?:i|we) (?:looked|searched|compared|opened|checked|saw))\b|(?:المرة اللي فاتت|المرة السابقة|امبارح|أمس|فاكر|تتذكر)",
        "profile": r"\b(gpa|ielts|toefl|i studied|i graduated|i prefer|i want|my budget|any country|any budget|save|corrected)\b|(?:معدلي|آيلتس|ايلتس|تخرجت|عايز|عاوز|أريد|اريد|درست|أفضل)",
    }.items():
        if re.search(pattern, text, re.I):
            categories.add(category)
    return categories


def topic(text: str) -> tuple[str, str]:
    """(category, language) for monitoring: coarse labels that reveal nothing about the student."""
    found = _categories(text)
    order = ("scholarship", "application_management", "eligibility", "comparison", "database_search", "profile")
    return next((c for c in order if c in found), "other"), "ar" if re.search(r"[\u0600-\u06ff]", text) else "en"


def initial_tools(text: str, available: set[str], earlier: set[str] = frozenset()) -> set[str]:
    """`earlier`: tools used in the last turns, so that "cancel it" or "yes" can still act on them."""
    if simple_search(text) is not None and "program_search" in available:
        return {"program_search"}
    categories = _categories(text)
    if not categories:   # unclear: the read-only basics, not all tools (a long list is slow and costs tokens)
        categories = {"scholarship", "profile"}
    categories.update(c for c, names in TOOL_CATEGORIES.items() if names & earlier)
    categories.add("database_search")
    if "database_search" in categories and re.search(r"\b(I|my|me)\b", text, re.I):
        categories.add("profile")
    return available & set().union(*(TOOL_CATEGORIES[c] for c in categories))


def subsequent_tools(text: str, available: set[str], results: list[dict]) -> set[str]:
    """Expand from the requested intent and tools actually used, never the full catalogue by default."""
    used = {entry["name"] for entry in results} & available
    categories = _categories(text)
    categories.update(category for category, names in TOOL_CATEGORIES.items() if names & used)
    if categories & {"eligibility", "comparison", "application_management"}:
        categories.add("database_search")
    selected = used | set().union(*(TOOL_CATEGORIES[c] for c in categories))
    return available & selected
