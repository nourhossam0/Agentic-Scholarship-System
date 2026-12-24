"""Regression coverage for the hybrid extraction entry point."""
import json

from research_engine import ExtractionLimits, ProviderError, ProviderReply, extract_program
from test_extraction import research_for


def test_hybrid_keeps_deterministic_facts_when_provider_unavailable():
    class Unavailable:
        def extract(self, request, *, timeout):
            raise ProviderError("model_unavailable")

    result = extract_program(research_for(), mode="hybrid", provider=Unavailable(), limits=ExtractionLimits(max_retries=0))
    assert result.program.name == "Data Engineering MSc"
    assert "deterministic" in result.program.provenance["name"].candidates[0].extraction_methods
    assert any(d.code == "model_unavailable" for d in result.diagnostics)


def test_compact_citations_are_reconstructed_and_unknown_ids_rejected():
    class Provider:
        def extract(self, request, *, timeout):
            payload = json.loads(request.user)
            for row in payload["evidence"]:
                if "Minimum German grade 2.5" in row["text"]:
                    return ProviderReply(json.dumps({"records": [
                        {"kind": "academic", "chunk_id": row["id"], "values": {"kind": "grade", "grade": 2.5}},
                        {"kind": "academic", "chunk_id": "invented", "values": {"kind": "grade", "grade": 9.0}},
                    ]}))
            return ProviderReply('{"records":[]}')

    result = extract_program(research_for(), mode="hybrid", provider=Provider(), limits=ExtractionLimits(max_chunks=25, max_calls=4))
    assert any(record.grade == 2.5 for record in result.academic)
    assert all(record.grade != 9.0 for record in result.academic)
    assert any(d.code == "invalid_citation" for d in result.diagnostics)
    record = next(record for record in result.academic if record.grade == 2.5)
    # The deterministic parser fully covers this simple unit, so hybrid mode does not ask the model
    # for academic records from it and the grade must be attributed to the parser.
    assert record.provenance["grade"].candidates[0].extraction_methods == ["deterministic"]


def test_empty_predictions_and_incomplete_labels_have_honest_metrics():
    from research_engine.extraction_evaluation import calculate_metrics
    empty = calculate_metrics({"expected": 2})
    assert empty["field_recall"] == 0
    assert empty["field_precision"] is None
    assert empty["field_f1"] == 0
    partial = calculate_metrics({"expected": 1, "predicted": 2, "true_positive": 1, "unlabelled_prediction": 1})
    assert partial["unsupported_claim_rate"] is None
    assert partial["labelled_contradiction_rate"] == 0
    assert partial["unlabelled_prediction_rate"] == 0.5


def test_accepted_certificate_option_is_not_a_mandatory_test():
    from research_engine import prepare_evidence
    from test_extraction import SUPPORT, verified

    research = research_for()
    research.sources[SUPPORT].content = (
        "# Recognized English Language Certificates\n\n"
        "IELTS Academic minimum overall score 6.5."
    )
    research.sources[SUPPORT].pages[0].text = research.sources[SUPPORT].content
    index = prepare_evidence(research)
    record = verified(index, "language", "IELTS Academic minimum overall score 6.5.",
                      {"test": "ielts_academic", "overall_score": 6.5, "requirement_status": "mandatory"},
                      source=SUPPORT)
    assert record.test is None
    assert record.overall_score is None
    assert record.provenance["overall_score"].status == "needs_review"


def test_default_deterministic_does_not_call_provider():
    class UnexpectedProvider:
        def extract(self, request, *, timeout):
            raise AssertionError("default extraction attempted inference")
    result = extract_program(research_for(), provider=UnexpectedProvider())
    assert result.metrics.calls == 0
    assert result.program.name == "Data Engineering MSc"


def test_typical_background_is_not_statistic_or_flat_alternative():
    from research_engine import prepare_evidence
    from test_extraction import PROGRAM, verified
    research = research_for()
    sentence = ('Applicants should typically hold a strong academic record in computing or a related field, '
                'and demonstrate programming proficiency gained through academic study or professional experience.')
    research.sources[PROGRAM].content += '\n\n' + sentence
    index = prepare_evidence(research)
    record = verified(index, 'academic', sentence, {'kind': 'discipline'})
    assert record.requirement_status == 'typical'
    assert record.relationship is None
    assert record.provenance['relationship'].status == 'needs_review'
    rejected = verified(index, 'academic', sentence, {'kind': 'discipline', 'relationship': 'alternative'})
    assert rejected.relationship is None
    assert rejected.provenance['relationship'].status in {'unsupported', 'needs_review'}


def test_same_portal_merges_unscoped_and_conditioned_evidence():
    from test_extraction import PROGRAM
    research = research_for()
    research.sources[PROGRAM].content += (
        '\n\nApply through the [application portal](https://example.org/apply).'
        '\n\nApply through the [application portal](https://example.org/apply). '
        'Applications are processed if all documents are submitted.'
    )
    result = extract_program(research)
    portals = [record for record in result.application if str(record.portal_url) == 'https://example.org/apply']
    assert len(portals) == 1
    assert portals[0].condition and 'if all documents' in portals[0].condition
    assert len(portals[0].provenance['portal_url'].candidates[0].evidence) == 2
