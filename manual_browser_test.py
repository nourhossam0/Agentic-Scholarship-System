"""Run only with a development URL whose document and origin are approved."""
import json
from pathlib import Path
import sys

from research_engine import clean_html
from research_engine.browser_fetcher import BrowserFetcher


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    url = input("Approved public development URL: ").strip()
    selector = input("Readiness selector (optional): ").strip() or None
    result = BrowserFetcher(approved_urls={url}).fetch(url, readiness_selector=selector)
    metadata = result.model_dump(mode="json", exclude={"content"})
    metadata["success"] = result.success
    page = clean_html(result) if result.success else None
    if page:
        metadata["cleaning"] = page.model_dump(exclude={"markdown", "links", "json_ld"})
    print(json.dumps(metadata, indent=2, ensure_ascii=False))
    out = Path("outputs")
    out.mkdir(exist_ok=True)
    (out / "rendered_metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    # Clear old exports on failure so they cannot be mistaken for this run.
    (out / "rendered_page.html").write_bytes(result.content)
    (out / "rendered_cleaned_page.md").write_bytes(page.markdown.encode() if page else b"")
    links = [item.model_dump() for item in page.links] if page else []
    (out / "rendered_links.json").write_text(
        json.dumps(links, indent=2, ensure_ascii=False), encoding="utf-8")
    if page:
        print(page.markdown[:1500])
    return int(not page or not page.success)


if __name__ == "__main__":
    raise SystemExit(main())
