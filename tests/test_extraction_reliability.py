"""Phase 9.1 regressions for real extraction failure modes."""
from __future__ import annotations

import asyncio
import json
from time import monotonic

import httpx
import pytest

from research_engine import ExtractionLimits, OllamaProvider, ProviderReply, ProviderRequest, extract_program, prepare_evidence
from research_engine.extraction import _decode, _request, _select, estimated_tokens
from research_engine.extraction_provider import ProviderError, RecordProposal
from research_engine.extraction_validation import validate_record
from test_extraction import PROGRAM, CASES, FixtureProvider, proposal, research_for, verified


def test_identity_accepts_relevant_citation_even_if_first_is_unrelated():
    index = prepare_evidence(research_for())
    unrelated = proposal(index, "university", "# Data Engineering MSc", {"name": CASES[0]["university"]})
    relevant = proposal(index, "university", CASES[0]["university"], {"name": CASES[0]["university"]})
    record, diagnostics = validate_record(RecordProposal(kind="university", values=relevant.values,
        evidence=unrelated.evidence + relevant.evidence), index, set(index.chunks))
    assert record.name == CASES[0]["university"]
    assert record.provenance["name"].candidates[0].evidence[0].excerpt == CASES[0]["university"]
    assert not diagnostics


def test_negated_fee_and_score_not_accepted_even_with_short_quote():
    r = research_for()
    r.sources[PROGRAM].content += "\n\n## Tuition\n\nTuition does not cost EUR 1500.\n\n## Language\n\nIELTS Academic 6.5 is not accepted."
    index = prepare_evidence(r)
    fee = verified(index, "fee", "EUR 1500", {"fee_type":"tuition","amount":1500,"currency":"EUR"})
    # Existing fixture also has an EUR 1500 table row, so select the negated statement explicitly.
    fee = verified(index, "fee", "Tuition does not cost EUR 1500.", {"fee_type":"tuition","amount":1500,"currency":"EUR"})
    score = verified(index, "language", "IELTS Academic 6.5 is not accepted.", {"test":"ielts_academic","overall_score":6.5})
    assert fee.amount is None and score.overall_score is None
    assert score.requirement_status == "not_accepted"


def test_mixed_average_minimum_not_relabelled():
    r = research_for()
    text = "Minimum GPA 3.0; average admitted GPA 3.8."
    r.sources[PROGRAM].content += "\n\n" + text
    index = prepare_evidence(r)
    result = verified(index, "academic", text, {"kind":"grade","grade":3.8,"requirement_status":"mandatory"})
    assert result.grade is None


def test_heading_scope_fee_year_and_third_country_scope():
    r = research_for()
    text = "The tuition fees for international students from third countries are 6,800 euros per semester."
    r.sources[PROGRAM].content += "\n\n## Academic year 2023/24\n\n" + text
    index = prepare_evidence(r)
    p = proposal(index, "fee", text, {"fee_type":"tuition","amount":6800,"applicant_category":"international"})
    result, diagnostics = validate_record(p, index, set(index.chunks))
    assert result.amount == 6800 and result.currency == "EUR" and result.period == "semester"
    assert result.applicant_category == "international students from third countries"
    assert result.academic_year == "2023/24"
    assert any(d.code == "historical_scope" for d in diagnostics)
    assert any(d.code == "scope_narrowed" for d in diagnostics)
    assert result.condition_expression.operator == "all"


def test_bold_labels_and_document_lists_do_not_share_wrong_exception():
    r = research_for()
    r.sources[PROGRAM].content += "\n\n## Key Data\n\n**Standard Duration of Studies**\n\n- 4 semesters (fulltime)\n\n### Documents required for the online application\n\n- Passport\n- APS certificate if applicants are from India."
    index = prepare_evidence(r)
    duration = verified(index, "study", "4 semesters (fulltime)", {"duration":4,"duration_unit":"semesters","attendance":"full_time"})
    passport = verified(index, "document", "Passport", {"document":"Passport"})
    # Select the new list rather than the existing synthetic prose.
    passport = verified(index, "document", "- Passport", {"document":"Passport"})
    aps = verified(index, "document", "APS certificate if applicants are from India.", {"document":"APS certificate"})
    assert duration.duration == 4 and duration.duration_months is None
    assert passport.document == "Passport" and passport.submission_stage == "application"
    assert passport.condition is None and aps.condition is not None


def test_unambiguous_numeric_window_partial_dates_and_conflict():
    r = research_for()
    r.sources[PROGRAM].content += "\n\n**Application Period**\n\nWinter semester: 01.02. – 31.05.\n\n**Application period for winter semester: 01.01. – 31.05.**"
    index = prepare_evidence(r)
    for opening, quote in [(2, "Winter semester: 01.02. – 31.05."),(1, "Application period for winter semester: 01.01. – 31.05.")]:
        result = verified(index, "deadline", quote, {"kind":"application","opening_date":{"month":opening,"day":1,"precision":"partial"},
                                                     "closing_date":{"month":5,"day":31,"precision":"partial"}})
        assert result.opening_date.month == opening and result.closing_date.year is None
    provider = FixtureProvider([
        ("deadline","Winter semester: 01.02. – 31.05.",{"kind":"application","opening_date":{"month":2,"day":1,"precision":"partial"}}),
        ("deadline","Application period for winter semester: 01.01. – 31.05.",{"kind":"application","opening_date":{"month":1,"day":1,"precision":"partial"}}),
    ])
    result = extract_program(r, mode="llm", provider=provider, limits=ExtractionLimits(max_chunks=30, max_calls=4))
    assert any(d.provenance["opening_date"].status == "conflicting" for d in result.deadlines)


def test_structured_or_and_unless_with_complex_cutoff_review():
    index = prepare_evidence(research_for())
    alt = verified(index, "language", "IELTS Academic 6.5 or TOEFL iBT 90 required.", {"test":"ielts_academic","overall_score":6.5})
    assert alt.condition_expression.operator == "any"
    assert {c.predicate.value["test"] for c in alt.condition_expression.children} == {"ielts_academic", "toefl_ibt"}
    uk=prepare_evidence(research_for(CASES[1]))
    combined=verified(uk,"language","IELTS Academic overall 7.0 and each component 6.0 required.",{"test":"ielts_academic","overall_score":7,"each_component":6})
    assert combined.condition_expression.operator=="all"
    r=research_for()
    r.sources[PROGRAM].content += "\n\nEnglish certificate required unless previous degree taught in English.\n\nTOEFL iBT 4.5 or 90 if taken before Jan. 21, 2026; IELTS 7 required."
    index=prepare_evidence(r)
    exemption=verified(index,"language","English certificate required unless previous degree taught in English.",{"requirement":"English certificate required","exemption":"previous degree taught in English"})
    assert exemption.condition_expression.operator=="unless"
    complex_sample=verified(index,"language","TOEFL iBT 4.5 or 90 if taken before Jan. 21, 2026; IELTS 7 required.",{"test":"toefl_ibt","overall_score":4.5})
    assert complex_sample.provenance["condition_expression"].status=="needs_review" and complex_sample.condition_expression is None


def test_stem_opt_is_not_work_experience_requirement():
    r=research_for()
    r.sources[PROGRAM].content += "\n\n#### STEM-OPT extension eligible: Yes\n\nInternational students (F1) can extend U.S. work experience by 24 months."
    index=prepare_evidence(r)
    result=verified(index,"professional","International students (F1) can extend U.S. work experience by 24 months.",{"experience":24,"experience_unit":"months"})
    assert result.experience is None


def test_partial_json_recovers_only_complete_records_and_aliases_are_scoped():
    data='{"records":[{"kind":"program","values":{"name":"Data Engineering MSc"},"evidence":[{"source_id":"s1","chunk_id":"c1","excerpt":"# Data Engineering MSc"}]},{"kind":"fee","values":{"amount":'
    recovered=_decode(data,partial=True)
    assert len(recovered)==1 and recovered[0]["values"]["name"]=="Data Engineering MSc"
    with pytest.raises(ProviderError):
        _decode(data,partial=False)
    with pytest.raises(ProviderError):
        _decode('{"records":[{"kind":"program"',partial=True)
    index=prepare_evidence(research_for())
    limits=ExtractionLimits(max_chunks=4,max_evidence_chars=1200,output_tokens=512)
    ids,_=_select(index,"identity",("program","university","study"),{"identity","curriculum"},limits)
    request=_request(index,("program","university","study"),ids,limits)
    assert all(k.startswith("c") and len(k)<5 for k in request.chunk_aliases)
    assert estimated_tokens(request)+limits.output_tokens+256<=limits.context_tokens


def test_slow_stream_returns_partial_at_local_deadline():
    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"message":{"content":"{\\"records\\": ["},"done":false}\n'
            await asyncio.sleep(1)
        async def aclose(self):
            pass

    async def handle(_):
        return httpx.Response(200, stream=SlowStream())
    provider=OllamaProvider(transport=httpx.MockTransport(handle))
    start=monotonic()
    reply=provider.extract(ProviderRequest("sys","evidence",{"type":"object"},4096,512),timeout=0.1)
    assert reply.truncated and reply.termination=="timeout" and monotonic()-start<0.8
