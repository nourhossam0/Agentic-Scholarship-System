"""Bounded manual research for one authorized university origin."""
from pathlib import Path
import sys

from research_engine import ResearchLimits, research_university


def report(result):
    lines = [f"# {result.university}", str(result.university_url or "Official URL required"),
             f"Status **{result.status}** · {result.duration_seconds:.2f} seconds",
             f"Visited {len(result.visited_urls)} pages · {len(result.programs)} program packages",
             *result.warnings, "## Catalogs", *result.catalogs]
    if result.error:
        lines.append(result.error)
    for program in result.programs:
        lines.extend([f"## {program.name or program.url} ({program.degree})", program.url,
                      f"Program source {program.page}", "### Supporting evidence"])
        for ref in program.evidence:
            lines.append(f"- {ref.scope} · {', '.join(ref.topics)} · {ref.label} · {ref.source}")
        if program.gaps:
            lines.append("No separate successful source collected for " + ", ".join(program.gaps))
    lines.extend(["## Shared or university sources", *result.shared_sources,
                  "Applicability to individual programs is unverified.", "## Failed sources"])
    lines.extend(f"- {code} · {url}" for url, code in result.failed_urls.items())
    lines.append("## Relevant links (up to 25 examples, full list in JSON)")
    examples = [link for link in result.links if link.region in ("main", "body")
                and (link.kind != "program" or link.degree == "master")]
    lines.extend(f"- {link.kind} · {link.degree} · {link.label} · {link.url}"
                 for link in (examples or result.links)[:25])
    return "\n\n".join(lines)


def save_report(result):
    folder = Path("outputs/research")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "research.json").write_text(result.model_dump_json(indent=2), encoding="utf8")
    sections = [report(result), "## Source texts"]
    for key, page in result.sources.items():
        content = page.content
        if page.pages:
            content = "\n\n".join(f"#### Page {p.page_number}\n\n{p.text}" for p in page.pages)
        sections.extend([f"### {page.title or key}", key,
                         f"{page.retrieved_at.isoformat()} · {page.method} · {page.completeness}",
                         *page.warnings, content or page.error or "No text"])
    (folder / "research.md").write_text("\n\n".join(sections), encoding="utf8")


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    name = input("University name: ").strip()
    url = input("Official starting URL: ").strip()
    limits = ResearchLimits(
        max_programs=int(input("Maximum programs [3]: ") or 3),
        max_depth=int(input("Maximum depth [3]: ") or 3),
        max_pages=int(input("Maximum pages [12]: ") or 12),
        total_timeout=float(input("Time budget in seconds [180]: ") or 180))
    seeds = input("Optional program URLs separated by spaces: ").split()
    approved = input("Exact browser-approved URLs separated by spaces (blank for HTTP): ").split()
    result = research_university(name, url, limits=limits, program_urls=seeds,
                                 approved_browser_urls=set(approved))
    print(report(result))
    save_report(result)
    print("Saved outputs/research/research.json and research.md")


if __name__ == "__main__":
    main()
