"""Inspect an existing local download without fetching any URLs."""
import argparse
import json
import sys
from pathlib import Path

from research_engine import clean_html


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?")
    parser.add_argument("url", nargs="?")
    args = parser.parse_args()
    path = Path(args.path or input("Local HTML path: ").strip().strip('"'))
    url = args.url or input("Final source URL: ").strip()
    result = clean_html(path.read_bytes(), url)
    print(json.dumps(result.model_dump(exclude={"markdown", "links", "json_ld"}),
                     ensure_ascii=False, indent=2))
    out = Path("outputs")
    out.mkdir(exist_ok=True)
    (out / "cleaned_page.md").write_bytes(result.markdown.encode())
    links = [link.model_dump() for link in result.links]
    (out / "extracted_links.json").write_text(
        json.dumps(links, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "extraction_metadata.json").write_text(
        result.model_dump_json(indent=2, exclude={"links", "markdown"}), encoding="utf-8")
    print(result.markdown[:1500])
    return int(not result.success)


if __name__ == "__main__":
    raise SystemExit(main())
