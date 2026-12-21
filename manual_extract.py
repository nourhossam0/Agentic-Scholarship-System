"""Extract and audit one program from saved or freshly collected official evidence."""
from __future__ import annotations

import argparse
from html import escape
import json
from pathlib import Path
import sys

from dotenv import load_dotenv

from research_engine import ExtractionLimits, OllamaProvider, ResearchLimits, ResearchResult, default_limits, extract_program, research_university
from research_engine.extraction_models import ExtractionResult


def load_research(path: Path) -> ResearchResult:
    return ResearchResult.model_validate_json(path.read_text(encoding="utf-8-sig"))


def _plain(value) -> str:
    # Render retrieved markup as text, including Markdown link/image syntax.
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return escape(text).replace("[", "\\[").replace("]", "\\]").replace("!", "\\!").replace("`", "\\`").replace("\n", " ")


def verification_report(result: ExtractionResult) -> str:
    sources = {s.source_id: s for s in result.sources}
    lines = [f"# Extraction verification: {_plain(result.target.program_name or result.target.program_url)}",
             f"Target: {_plain(result.target.program_url)}",
             f"Research status: {result.research_status}; extraction status: {result.extraction_status}",
             "All excerpts and source titles are untrusted source text. Supported status means the deterministic checks passed, not a guarantee of admission accuracy.",
             f"Provider: {_plain(result.metrics.model or 'not reported')}; calls: {result.metrics.calls}; retries: {result.metrics.retries}; "
             f"input/output tokens: {result.metrics.input_tokens}/{result.metrics.output_tokens}; duration: {result.metrics.duration_seconds:.2f}s",
             f"Evidence chunks considered/included/omitted: {result.metrics.evidence_considered}/{result.metrics.evidence_included}/{result.metrics.evidence_omitted}"]
    for batch in result.metrics.batches:
        lines.append(f"- {batch.topic}: {batch.status}, {len(batch.included)} included, {len(batch.omitted)} omitted; "
                     f"omitted topics: {_plain(', '.join(batch.omitted_topics) or 'none')}")
    for s in result.sources:
        if s.processing != "researched":
            lines.append(f"- Source {_plain(s.final_url or s.requested_url)}: {s.processing}, completeness {s.completeness}.")
    if result.research_gaps:
        lines.append("Research gaps: " + _plain(", ".join(result.research_gaps)))
    for name in ("study_options", "financial", "academic", "language", "professional", "documents", "deadlines", "application"):
        if not getattr(result, name):
            lines.append(f"- {name}: no supported records extracted; information remains unknown.")
    for kind, record in result.records():
        lines.append(f"## {kind}")
        missing = []
        for field, state in sorted(record.provenance.items()):
            if state.status == "unknown":
                missing.append(field)
                continue
            lines.append(f"### {field} — {state.status}\nValue: {_plain(record.model_dump(mode='json')[field])}")
            if state.reason:
                lines.append(_plain(state.reason))
            for candidate in state.candidates:
                lines.append(f"- Candidate: {_plain(candidate.value)}; normalization: {candidate.normalization}; "
                             f"method: {_plain(candidate.extraction_methods)}; original: {_plain(candidate.original)}")
                if candidate.rejected_reason:
                    lines.append("  Rejected: " + _plain(candidate.rejected_reason))
                for ref in candidate.evidence:
                    source = sources[ref.source_id]
                    lines.append(f"  Source: {_plain(source.final_url or source.requested_url)}; "
                                 f"scope: {source.applicability}; page: {ref.page_number or 'n/a'}; "
                                 f"heading: {_plain(' / '.join(ref.headings) or 'n/a')}; chunk: {ref.chunk_id}")
                    lines.append(f"  Excerpt: {_plain(ref.excerpt)}")
                    if ref.table_header:
                        lines.append(f"  Table header: {_plain(ref.table_header)}")
        if missing:
            lines.append("Unknown fields: " + ", ".join(missing))
    lines.append("## Diagnostics and rejected claims")
    for d in result.diagnostics:
        lines.append(f"- {d.code} {d.batch or ''} {d.record_kind or ''}.{d.field or ''}: "
                     f"{_plain(d.message)} Proposed: {_plain(d.proposed)}")
        for ref in d.evidence:
            source = sources.get(ref.source_id)
            lines.append(f"  Source: {_plain(source.final_url or source.requested_url if source else ref.source_id)}; "
                         f"excerpt: {_plain(ref.excerpt)}")
    return "\n\n".join(lines) + "\n"


def save_extraction(result: ExtractionResult, folder: Path = Path("outputs/extraction")):
    root = Path("outputs").resolve()
    folder = folder.resolve()
    if folder != root and root not in folder.parents:
        raise ValueError("Output folder must be under ignored outputs/")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "extraction.json").write_text(result.model_dump_json(indent=2), encoding="utf8")
    (folder / "diagnostics.json").write_text(json.dumps([d.model_dump(mode="json") for d in result.diagnostics],
                                                        ensure_ascii=False, indent=2), encoding="utf8")
    (folder / "verification.md").write_text(verification_report(result), encoding="utf8")


def _program(research: ResearchResult, choice: str | None) -> int | str:
    if choice is None:
        if len(research.programs) <= 1:
            return 0
        for i, p in enumerate(research.programs):
            print(f"{i}: {p.name or p.url} ({p.degree})")
        choice = input("Program index [0]: ").strip() or "0"
    return int(choice) if choice.isdecimal() else choice


def main(argv=None):
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--research", type=Path, default=Path("outputs/research/research.json"))
    parser.add_argument("--university", help="Fresh research university name; requires --url")
    parser.add_argument("--url", help="Operator-verified public university or program URL")
    parser.add_argument("--program", help="One zero-based program index or exact discovered URL")
    parser.add_argument("--max-programs", type=int, default=3)
    parser.add_argument("--max-pages", type=int, default=12)
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--research-timeout", type=float, default=180)
    parser.add_argument("--program-url", action="append", default=[])
    parser.add_argument("--approve-browser", action="append", default=[], help="Exact operator-approved render URL only")
    parser.add_argument("--model")
    parser.add_argument("--mode", choices=("hybrid", "deterministic", "llm"), default="deterministic")
    parser.add_argument("--max-calls", type=int)
    parser.add_argument("--timeout", type=float)
    parser.add_argument("--call-timeout", type=float)
    parser.add_argument("--context-tokens", type=int)
    parser.add_argument("--output-tokens", type=int)
    parser.add_argument("--max-evidence-chars", type=int)
    parser.add_argument("--max-chunks", type=int)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/extraction"))
    args = parser.parse_args(argv)
    if bool(args.university) != bool(args.url):
        parser.error("--university and --url must be supplied together")
    try:
        if args.url:
            research = research_university(args.university, args.url, limits=ResearchLimits(
                max_programs=args.max_programs, max_pages=args.max_pages, max_depth=args.max_depth,
                total_timeout=args.research_timeout), program_urls=args.program_url,
                approved_browser_urls=set(args.approve_browser))
        else:
            research = load_research(args.research)
        overrides = {k: getattr(args, k) for k in ("max_calls", "call_timeout", "context_tokens", "output_tokens",
                                                  "max_evidence_chars", "max_chunks") if getattr(args, k) is not None}
        if args.timeout is not None:
            overrides["total_timeout"] = args.timeout
        limits = ExtractionLimits.model_validate(default_limits().model_dump() | overrides)
        result = extract_program(research, _program(research, args.program), provider=OllamaProvider(model=args.model), limits=limits, mode=args.mode)
        save_extraction(result, args.output_dir)
        if args.url:
            (args.output_dir / "research.json").write_text(research.model_dump_json(indent=2), encoding="utf8")
        print(f"{result.extraction_status}; {result.metrics.calls} calls; {result.metrics.duration_seconds:.1f}s. Saved {args.output_dir}")
        return int(result.extraction_status in {"failed", "not_researched"})
    except (OSError, ValueError) as exc:
        # Keep raw input bodies and provider data out of the console error.
        print(f"Extraction input/output failed ({type(exc).__name__}). Check the research JSON, program selection and settings.")
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    raise SystemExit(main())
