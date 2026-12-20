
from research_engine import HttpFetcher
from pathlib import Path
import json

url = input("Enter a website or PDF URL: ").strip()

fetcher = HttpFetcher()
result = fetcher.fetch(url)

print("\n===== RETRIEVAL RESULT =====\n")

print(json.dumps(
    result.model_dump(mode="json", exclude={"content"}),
    indent=4
))

if result.success:
    print("\nRetrieval successful!")

    output_dir = Path("outputs")
    output_dir.mkdir(exist_ok=True)

    if result.category == "html":
        output_file = output_dir / "retrieved_page.html"

        print("\n===== HTML PREVIEW =====\n")
        print(result.content[:2000].decode(
            result.encoding or "utf-8",
            errors="replace"
        ))

    else:
        output_file = output_dir / "retrieved_document.pdf"

    output_file.write_bytes(result.content)

    print(f"\nFull content saved to: {output_file}")

else:
    print(f"\nRetrieval failed: {result.error}")
