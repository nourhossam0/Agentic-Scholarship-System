# Agentic Scholarship System

The project aims to help students find master's programs and scholarships,
check eligibility and organize applications. The University Research Engine
collects source material for those tasks. Phase 1 accepts a known public URL
and returns static HTML or PDF bytes with retrieval metadata. It needs no
database, API key, agent or language model.

## Windows setup

Open PowerShell in the repository root. In VS Code select the existing
`.venv\Scripts\python.exe` interpreter (Python 3.11.9). On a fresh checkout
without that directory first run `py -3.11 -m venv .venv`.

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest -q
```

HTTPX supplies the HTTP transport, Pydantic validates settings and models
results, and Pytest runs the offline suite with simulated DNS and HTTP.

## Usage

```python
from research_engine import FetchConfig, HttpFetcher

fetcher = HttpFetcher(FetchConfig(read_timeout=20, max_bytes=5_000_000))
result = fetcher.fetch("https://example.org/")
if result.success:
    print(result.category, result.size_bytes, result.retrieved_at)
    raw_bytes = result.content
else:
    print(result.error, result.cause, result.status_code)
```

Pass a direct PDF URL to the same method. Check `result.category == "pdf"`
before treating the bytes as a PDF. No parsing or execution takes place.
The result records the requested URL, last target considered (possibly
blocked), redirect targets, last resource status, MIME type, declared HTML
charset, UTC completion time, elapsed seconds and retries including policy
requests. Failed results contain no body. A retry limit error retains the
underlying cause. URLs may contain private data. Avoid logging entire results
or enabling verbose transport logs.

## Layout and flow

```text
research_engine/
    __init__.py       Public imports
    config.py         Immutable FetchConfig settings
    models.py         FetchResult and error codes
    exceptions.py     Internal errors converted to results
    validation.py     URL parsing and public address resolution
    robots.py         Policy grouping, matching and pacing directives
    http_fetcher.py   Policy checks, HTTP streaming, retries and classification
tests/
    test_http_fetcher.py   Offline regression tests
requirements.txt      Dependency ranges
.gitignore            Local environments, secrets and generated files
README.md             Setup, interface and limitations
```

For each target the fetcher checks robots.txt, requests the resource and
either processes a redirect or reads the bounded response. Each attempt
uses a fresh HTTPX transport closed with its response. This isolates cookies
and TLS connections between origins. MIME headers guide classification.
PDFs need a PDF signature. Missing or generic types require recognizable
HTML or PDF prefixes. Only HTTP 200 bodies are accepted as resources.

## FetchConfig defaults

| Setting | Meaning |
| --- | --- |
| user_agent | ScholarResearchBot/1.0, replace with an identifiable project agent before deployment |
| total_timeout | 60 seconds shared across the entire fetch |
| connect_timeout, read_timeout | 5 and 15 seconds per connection and read operation |
| max_redirects | 5 hops per resource chain and per robots.txt chain |
| max_retries | 2 extra attempts per URL including separate policy requests |
| backoff | 1 second initial exponential delay for network errors and 408, 429, 500, 502, 503, 504 |
| max_wait | 60 seconds per wait. Longer delays stop retrieval without retrying early |
| min_interval | 1 second between starts per origin on one sequential fetcher |
| max_bytes, robots_bytes | 10,000,000 resource bytes and 512,000 policy bytes |

Reuse one fetcher sequentially. Each origin (scheme, host and port) has
its own next request time. Crawl-delay and Request-rate (seconds divided
by requests) can increase the minimum interval. Retry-After dates and
seconds can extend waits, including before following redirects. Pacing
state stays in memory for the instance lifetime and is not shared across
instances or processes.

The monotonic deadline covers DNS, robots.txt, resource requests, redirects,
backoff, pacing and streaming. Waits that cannot fit fail early. Each attempt
caps HTTPX operation timeouts at the remaining budget. This is a cooperative
limit. Synchronous DNS, TLS, header processing, an in-progress read or local
processing can overrun it. The fetcher checks between streamed chunks.
Policy timeouts can appear as robots_unavailable with cause timeout.

## Responsible retrieval and limitations

- Use only authorized public sources. A 200 login or challenge page can
  still look like HTML. Check site terms separately.
- Each resource hop gets its own policy check. Policy redirects are validated
  at every hop and the final rules apply to the original site. A 404 or 410
  means no policy. Access denials, exhausted redirects, invalid UTF-8,
  apparent HTML and retrieval failures block access.
- Matching follows RFC 9309 conventions for combined product-token groups,
  wildcard fallback, case-sensitive paths including queries, * wildcards
  and trailing $ anchors. The longest matching normalized pattern wins,
  with Allow winning ties. The local parser ignores unknown directives,
  rejects some malformed files and does not guarantee full RFC conformance.
  Policies are fetched anew without caching.
- Only HTTP on port 80 and HTTPS on 443 are accepted. Credentials and
  environment proxies are excluded. Each request resolves afresh and rejects
  the entire set if any IPv4 or IPv6 answer fails public-address checks.
  Attempts pin numeric addresses from that validated snapshot while retaining
  Host, TLS SNI and certificate verification. Connection failures and connect
  timeouts advance through distinct addresses in resolver order. HTTP responses
  never trigger address rotation. Failover consumes ordinary retries, so the
  default three attempts may leave addresses untried.
- Address classification cannot account for all custom routes, translations
  or sensitive public services. Enforce network egress controls before
  accepting untrusted input. Offline tests simulate DNS and HTTP.
- Identity encoding is requested. Compressed responses are rejected. Both
  declared and streamed sizes are checked. Bodies reside in memory. MIME and
  signature checks do not establish document validity or safety.

## Manual integration checks

Run the offline pytest command above first. pytest.ini excludes the
interactive script from collection. With permission to contact the sites,
run the following command separately for each public URL.

```powershell
.venv\Scripts\python.exe manual_test.py
```

Start with https://eui.edu.eg/ and check the title, status, retry count
and size. Other smoke checks include https://example.org/,
[Oxford's MSc page](https://www.ox.ac.uk/admissions/graduate/courses/msc-advanced-computer-science)
and the [W3C sample PDF](https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf).
Record policy failures separately and respect denials. Successful downloads
overwrite outputs/retrieved_page.html or outputs/retrieved_document.pdf.
Treat these files as untrusted.

## Roadmap

Phases 2 through 5 cover HTML cleaning and links, browser retrieval, PDF
extraction and a unified retrieval interface. Phases 6 through 10 cover
official site verification, program and source discovery, structured LLM
extraction, agent orchestration and database integration with provenance
and updates. All remain future work.
