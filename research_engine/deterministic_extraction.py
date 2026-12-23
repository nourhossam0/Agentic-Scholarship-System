"""Conservative proposals from explicit local labels and statements.

All proposals go through the same citation, applicability and field validators
as model output. Patterns operate only on an indexed evidence unit and its
local section, never on concatenated unrelated source text.
"""
from __future__ import annotations

import re
from time import monotonic
from urllib.parse import urlsplit

from .evidence import (EvidenceIndex, canonical, explicit_shared_program_scope, _GENERIC_PROGRAM_HEADING,
                       qualified_program_heading, source_applicable, target_mentioned)
from .extraction_provider import RecordProposal
from .extraction_validation import (ACADEMIC_KINDS, DEADLINE_KINDS, DEGREES, FEE_LABELS, MONEY,
                                    _date_support, _dates, _decimal, _has, _language_options,
                                    _matches, _status_for, _test_score, NUMBERS, teaching_language_values,
                                    alternative_teaching_languages, labelled_free_tuition)

DEGREE = r"(?:M\.?\s*Sc\.?|M\.?\s*S\.?|M\.?\s*Eng\.?|M\.?\s*A\.?|MBA|B\.?Sc\.?|B\.?A\.?|Ph\.?D\.?)"
LANGUAGES = r"English|German|French|Spanish|Italian|Dutch|Portuguese|Arabic|Chinese|Japanese"
LINK = re.compile(r"\[([^\[\]]+)\]\((https?://[^\s)]+)\)")


def proposals(index: EvidenceIndex, deadline: float):
    qualified = [c for c in index.chunks.values() if qualified_program_heading(index, c)]
    for chunk in index.chunks.values():
        if monotonic() >= deadline:
            return
        source = index.sources[chunk.source_id]
        direct = source.applicability == "program_specific"
        # Associated general policies can describe distinct programs or pathways.
        # Require explicit target scope for deterministic extraction from those pages.
        scoped_shared = explicit_shared_program_scope(index, chunk) if not direct else None
        primary = next((item for item in index.sources.values() if item.applicability == 'program_specific'), None)
        primary_path = urlsplit((primary.final_url if primary else index.target.program_url) or '').path.rstrip('/')
        source_path = urlsplit(source.final_url or '').path
        linked_section = (source.applicability == 'program_linked' and bool(primary_path)
                          and source_path.startswith(primary_path + '/')
                          and target_mentioned(' '.join(chunk.headings), index.target.program_name))
        if not direct and not target_mentioned(chunk.text, index.target.program_name) and not scoped_shared and not linked_section:
            continue
        if not source_applicable(index, chunk):
            continue
        raw = chunk.text
        if len(raw) > 4000 or raw.lstrip().startswith(">"):
            continue
        text = canonical(LINK.sub(r"\1", raw).replace("**", ""))
        context = "\n".join(chunk.headings + [chunk.table_header or ""])
        local = text + "\n" + context

        def proposal(record_kind, **values):
            return RecordProposal(kind=record_kind, values=values, evidence=[{
                "source_id": chunk.source_id, "chunk_id": chunk.chunk_id, "excerpt": raw}])

        if direct:
            name = index.target.program_name or ""
            generic_title = bool(_GENERIC_PROGRAM_HEADING.fullmatch(name.strip()))
            title_match = qualified_program_heading(index, chunk)
            if title_match:
                title, subject = title_match
                yield proposal("program", name=title, field=subject, degree_level="master")
            if raw.startswith("# ") and canonical(raw[2:]) == canonical(name):
                values = {"url": index.target.program_url}
                if len(qualified) != 1:
                    values["name"] = name
                field = re.sub(rf"^(?:{DEGREE})\s+|\s+(?:{DEGREE})$|\s+\((?:{DEGREE})\)$", "", name, flags=re.I).strip()
                field = re.sub(r'^Master(?: of (?:Science|Arts|Engineering))?(?: in)?\s+', '', field, flags=re.I).strip()
                if field != name:
                    field = re.sub(r'^in\s+', '', field, flags=re.I).strip()
                if field and field != name and len(qualified) != 1 and not generic_title:
                    values["field"] = field
                yield proposal("program", **values)
            qualified_degree = (raw.startswith('## ') and len(chunk.headings)==2 and
                canonical(chunk.headings[0])==canonical(name) and re.fullmatch(rf'##\s+(?:Master|Bachelor|Doctor)\s+of\s+\w+(?:\s+\({DEGREE}\))?',text,re.I))
            labelled_degree = (not generic_title and len(chunk.headings)==1 and canonical(chunk.headings[0])==canonical(name) and re.fullmatch(DEGREE,text,re.I))
            if qualified_degree or labelled_degree or (raw.startswith('# ') and not generic_title and canonical(raw[2:])==canonical(name)) or (chunk.start_line <= 15 and re.fullmatch(rf"(?:Master|Bachelor|Doctor)\s+of\s+\w+(?:\s+\({DEGREE}\))?|{DEGREE}", text, re.I)):
                levels = _matches(DEGREES, text)
                if "integrated_master" in levels:
                    levels = ["integrated_master"]
                designation = re.search(rf"(?<!\w){DEGREE}(?!\w)", text, re.I)
                if len(levels) == 1:
                    values = {"degree_level": levels[0]}
                    if designation:
                        values["degree_designation"] = designation[0]
                    yield proposal("program", **values)
            if index.target.university and re.search(r"(?<!\w)" + re.escape(index.target.university) + r"(?!\w)", text, re.I) and not _has(r"\b(?:alumni|graduate|career)\b", context):
                yield proposal("university", name=index.target.university)
            if name and re.search(r'\b(?:in the field of|field of study:)\s+' + re.escape(name) + r'\b', text, re.I):
                yield proposal('program', field=name)
            teaching = re.search(rf"\b(?:language of instruction|teaching language)(?: for (?:this|the) (?:program(?:me)?|course))?\s*(?:is|:)\s*({LANGUAGES})(?:\s*\.|$)", text, re.I)
            explicit_languages = teaching_language_values(raw, context) or alternative_teaching_languages(raw, context)
            if explicit_languages:
                yield proposal('program', teaching_languages=explicit_languages)
            elif teaching:
                yield proposal("program", teaching_languages=[teaching[1]])
            study = {}
            if _has(r"\b(?:duration|length of stud|standard period of study|type of study|study mode|attendance|key data|quick facts)\w*\b", local) and not _has(r"\b(?:prerequisite|previous degree|work experience|admission requirement)\b", local):
                duration = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(years?|months?|semesters?|weeks?|days?)\b", text, re.I)
                if duration and _has(r"\b(?:duration|length of stud|standard period of study)\w*\b", local):
                    study.update(duration=float(_decimal(duration[1])), duration_unit=duration[2].lower().rstrip("s") + "s")
                modes = [v for v in ("full_time", "part_time") if _has(r"\b" + v.replace("_", "[- ]?") + r"\b", text)]
                if len(modes) == 1:
                    study["attendance"] = modes[0]
            credit = re.fullmatch(r"(?:[-*+] )?(\d+(?:[.,]\d+)?)\s*(ECTS|credits?)", text, re.I)
            if credit and _has(r"\b(?:credits?|key data|quick facts|curriculum)\b", context) and not _has(r"\b(?:prerequisite|admission|entry requirement)\b", context):
                study.update(credits=float(_decimal(credit[1])), credit_type=credit[2])
            if study:
                yield proposal("study", **study)

        # A single explicit monetary amount in a uniquely typed fee statement.
        if labelled_free_tuition(raw, context):
            yield proposal('fee', fee_type='tuition', amount=0)
            yield proposal('fee', fee_type='semester_contribution')
        fee_labels = _matches(FEE_LABELS, text) or _matches(FEE_LABELS, context)
        if len(fee_labels) == 1 and not _has(r"\b(?:calculator|estimate|approximately|average|example|up to|between)\b", text):
            money = re.findall(rf"{MONEY}\s*([\d.,]+)|([\d.,]+)\s*{MONEY}", text, re.I)
            amounts = [_decimal(a or b) for a, b in money]
            if len(amounts) == 1 and amounts[0] is not None:
                yield proposal("fee", fee_type=fee_labels[0], amount=float(amounts[0]))
            elif fee_labels == ["tuition"] and _has(r"\b(?:no tuition|tuition.free|tuition is waived)\b", text):
                yield proposal("fee", fee_type="tuition", amount=0)

        kinds = _matches(DEADLINE_KINDS, local)
        specific = [k for k in kinds if k != "application"]
        if len(specific or kinds) == 1 and not _has(r"\b(?:payment|lecture|exam|visa) deadline\b|\b(?:test|exam|assessment) date\b", text):
            values = {"kind": (specific or kinds)[0]}
            pathway = re.search(r'\((direct applications|applications via [\w .-]+)\)\s*$', text, re.I)
            if pathway:
                values['pathway'] = pathway[1]
            dates = list(_dates(raw))
            # Multiple dates must be an explicit opening/closing window, not
            # separate term dates or a list with an unbound continuation.
            explicit_window = (_has(r"\b(?:open|opens|opening|start|starts|from)\b", raw)
                               and _has(r"\b(?:close|closes|closing|until|to)\b", raw))
            range_window = (len(dates) == 2 and _has(r"\bapplication (?:periods?|windows?)\b", local)
                            and _has(r"[–—-]|\bto\b", raw[dates[0][2]:dates[1][1]]))
            if len(dates) <= 1 or explicit_window or range_window:
                for field in ("opening_date", "closing_date"):
                    supported = [date for date, _, _ in dates if _date_support(date, field, raw, context)]
                    if len(supported) == 1:
                        values[field] = supported[0].model_dump(mode="json")
            if len(values) > 1:
                yield proposal("deadline", **values)

        if _status_for(text, context) == "mandatory" and _has(r"\b(?:IELTS|TOEFL)\b", text):
            for test, score in _language_options(text):
                if not test.startswith(("ielts", "toefl")):
                    continue
                values = {"test": test, "overall_score": score}
                for field in ("reading", "writing", "listening", "speaking", "each_component"):
                    numbers = [_decimal(m[0]) for m in NUMBERS.finditer(text)]
                    scores = {float(n) for n in numbers if n is not None and _test_score(float(n), field, test, text)}
                    if len(scores) == 1:
                        values[field] = scores.pop()
                yield proposal("language", **values)

        if direct and _has(r"\bdocuments? (?:required|to submit)\b", context) and re.match(r"^\s*(?:[-*+] |\d+[.)] )", raw):
            item = re.sub(r"^(?:[-*+] |\d+[.)] )", "", text).strip()
            if item and len(item) <= 250:
                # Preserve the literal condition in the full evidence; the document
                # label itself is the text preceding the conditional clause.
                name = re.split(r"\s+(?:if|unless|provided that|subject to)\b", item, maxsplit=1, flags=re.I)[0]
                yield proposal("document", document=name)
        if (scoped_shared and _has(r"\b(?:applicants?|candidates?)\b.*\bmust\b.*\b(?:undergraduate|bachelor(?:'s)?)\s+degree\b", text)
                and _has(r"\bor\b.*\bprerequisite\s+coursework\b", text)):
            # Preserve the complete either/or statement; never promote the
            # degree branch as an independently mandatory requirement.
            yield proposal("academic", kind="prior_degree", requirement=text)
        if (direct or linked_section) and _has(r'\b(?:admission|entry|academic|application) requirements?\b', context) and len(raw) <= 1000:
            status = _status_for(text, context)
            academic = [kind for kind in ('prior_degree','grade','gre','gmat','prerequisite')
                        if _has(ACADEMIC_KINDS[kind], text)]
            if len(academic) == 1 and status in ('mandatory','optional','recommended','conditional','not_required'):
                values = {'kind':academic[0],'requirement':canonical(raw),'requirement_status':status}
                if academic[0] == 'grade':
                    grade = re.search(r'\b(?:GPA|grade)\s+(?:of\s+)?(\d+(?:[.,]\d+)?)',text,re.I)
                    if grade:
                        values['grade'] = float(_decimal(grade[1]))
                yield proposal('academic', **values)
        if direct:
            for link in LINK.finditer(raw):
                if _has(r"\b(?:application portal|apply online|apply now)\b", link[1]) and _has(r"\b(?:apply|application)\b", local):
                    yield proposal("procedure", portal_url=link[2])
            # Only explicitly stated minimum entry requirements and typical profiles.
            status = _status_for(text, context)
            # A simple, single GRE sentence can retain both optional status and
            # its full recommendation wording. A trailing applicant qualifier
            # after "but" may apply only to the recommendation: abstain.
            gre = re.fullmatch(
                r"(?i)(?:for (?:international|domestic) (?:applicants?|students?),\s*)?"
                r"(?:the )?GRE is optional(?: but (?:strongly|highly) (?:recommended|encouraged))?"
                r"(?: for (?:international|domestic) (?:applicants?|students?))?\.?", text)
            if gre and not (_has(r"\bbut\b", text) and _has(r"\bfor (?:international|domestic) (?:applicants?|students?)\b", text)
                            and not _has(r"^for (?:international|domestic)", text)):
                yield proposal("academic", kind="gre", requirement=text)
            degree = re.search(r"\b(?:recogni[sz]ed|accredited) undergraduate degree\b", text, re.I)
            if status == "mandatory" and degree and _has(r"\b(?:minimum requirements|applicants? must|entry requirements)\b", text):
                yield proposal("academic", kind="prior_degree", previous_degree=degree[0])
            if status == "mandatory" and _has(ACADEMIC_KINDS["aptitude"], text) and _has(r"\b(?:minimum requirements|applicants? must|entry requirements)\b", text):
                yield proposal("academic", kind="aptitude")
            if status == "typical" and _has(r"\bapplicants? should typically hold\b", text) and _has(r"\bacademic record in\b", text):
                yield proposal("academic", kind="discipline", requirement_status="typical")
