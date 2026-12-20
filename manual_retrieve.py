"""Interactive single-source inspection. Run only for permitted public URLs."""
import argparse
import json
from pathlib import Path
import sys

from research_engine import BrowserFetcher, retrieve_content


def main():
    sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?")
    parser.add_argument("--mode", choices=("http", "auto", "browser"))
    args = parser.parse_args()
    url = args.url or input("Permitted URL: ").strip()
    mode = args.mode or input("Mode [http/auto/browser, default http]: ").strip() or "http"
    if mode not in ("http", "auto", "browser"):
        parser.error("Choose http, auto or browser")
    browser = selector = None
    if mode != "http":
        approved = input("Exact URL approved for browser rendering (blank for none): ").strip()
        if approved:
            browser = BrowserFetcher(approved_urls={approved})
            selector = input("Optional readiness selector: ").strip() or None
    result = retrieve_content(url, mode=mode, browser=browser, readiness_selector=selector)
    folder = Path("outputs") / "unified" / (result.category or "failure")
    folder.mkdir(parents=True, exist_ok=True)
    metadata = result.model_dump(mode="json", exclude={"content", "links", "pages"})
    metadata["pages"] = [{"page_number": p.page_number, "characters": len(p.text),
                          "truncated": p.truncated} for p in result.pages]
    links = [link.model_dump() for link in result.links]
    for name, data in [("metadata", metadata), ("links", links)]:
        (folder / f"{name}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False),
                                             encoding="utf-8")
    readable = result.content
    if result.pages:
        readable = "\n\n".join(f"## Page {p.page_number}\n\n{p.text}" for p in result.pages)
    (folder / "content.md").write_text(readable, encoding="utf-8")
    print(json.dumps({k: v for k, v in metadata.items() if k not in ("metadata", "pages")},
                     indent=2, ensure_ascii=False))
    print(readable[:1200])
    print(f"Saved to {folder}")
    return int(not result.success)


if __name__ == "__main__":
    raise SystemExit(main())
