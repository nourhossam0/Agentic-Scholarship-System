# Agentic Scholarship System

StudyQA's PostgreSQL admissions platform and the University Research Engine share
one project environment. The platform imports, searches and compares programs,
checks eligibility, tracks applications and provides an AI assistant. The Research
Engine retrieves and extracts evidence from authorized university sources. It can
also run independently of PostgreSQL and Ollama.

## Windows setup

Open PowerShell in the repository root. Use the existing `.venv\Scripts\python.exe`
interpreter, or create a virtual environment with a compatible Python installation.
The Research Engine was developed with Python 3.11.9.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

For Research Engine browser rendering and the automated Chromium tests, install the
matching Playwright headless shell once (this downloads browser binaries).

```powershell
python -m playwright install --only-shell chromium
```

The platform's database configuration is described below. Research Engine HTTP,
HTML and PDF operations do not require that configuration or an API key.

---

## StudyQA -> PostgreSQL integration

This project imports Master's programs for Germany, United Kingdom, and United States
from the official StudyQA REST API into the existing PostgreSQL `universities` and
`programs` tables.

### Important safety behavior

- Does NOT create, drop, or alter database tables.
- Starts in `DRY_RUN=true` mode and makes no database changes.
- Deduplicates by existing `source_url` / `program_url`, then normalized program name
  plus university ID.
- Uses the current schema columns only.
- Creates CSV reports under `reports/`.
- StudyQA IDs/slugs are used only during the API run; no new database columns are required.

### Database and API configuration (Windows PowerShell)

```powershell
Copy-Item .env.example .env
notepad .env
```

Edit `DATABASE_URL` with the PostgreSQL connection details for the database that already
contains the 42 universities and 52 programs. Keep `.env` private and do not upload it
to GitHub or send your database password in chat.

For larger imports, request a free StudyQA API key at:
https://studyqa.com/api/key
Then paste it into `STUDYQA_API_KEY` in `.env`.

### First run: preview only

```powershell
python import_studyqa.py
```

The first run leaves the database unchanged. Review the CSV files in `reports/`:
- `new_programs_*.csv`
- `new_universities_*.csv`
- `duplicates_*.csv`
- `errors_*.csv`

### Actual import

Only after reviewing the preview reports, change this line in `.env`:

```env
DRY_RUN=false
```

Then run:

```powershell
python import_studyqa.py
```

### Notes

- StudyQA documents `level=master`, country slugs, `page`, and `per_page` (maximum 20).
- The API limits `page * per_page` to 1000 per query. If a country has more than 1000
  matching programs, the script warns that the query needs to be split into smaller
  filters; it does not silently claim it fetched everything.
- The API rate limit is 60 requests/hour without a key and 5,000/day with a free key.
- Program details are fetched individually when `STUDYQA_FETCH_DETAILS=true`, so a key
  is strongly recommended for a full catalogue import.
- StudyQA terms require linking each imported item to its StudyQA page. Tuition and
  deadlines should be confirmed on the university's official site.

---

## MCP Server: Master Admission System

An MCP server (official MCP Python SDK 2.x, stdio transport) that exposes the admissions
database as tools. Full tool reference: `MCP_Tools_Documentation.pdf`.

```
MCP client  --stdio-->  mcp_server/server.py  -->  mcp_server/tools/*.py  -->  PostgreSQL
(mcp_client.py,         (registration only)        (business logic,           (DATABASE_URL)
 later an LLM agent)                                Pydantic validation)
```

| Tool | Purpose |
|---|---|
| `program_search` | Filter programs (country, university, field, degree level, tuition + currency, language, deadline range) |
| `profile_extraction` | Validate/normalize structured student fields; optionally create or update a student |
| `eligibility` | Criterion-by-criterion check: eligible / not_eligible / needs_review |
| `program_comparison` | Side-by-side comparison; ranking only from explicit preferences |
| `create_application` | Create a draft application |
| `get_application_status` | Status, allowed transitions, documents, history |
| `update_application_status` | Validated status change; sensitive changes are only prepared |
| `confirm_application_action` | Execute a prepared sensitive change with the student's code |
| `cancel_application_action` | Cancel a prepared change |
| `manage_application_documents` | Track required / submitted / verified documents |
| `get_application_deadlines` | Deadlines labelled verified / estimated / missing |

> In SDK 2.x `FastMCP` was renamed `MCPServer` (`mcp.server.mcpserver`). This project uses
> `MCPServer`; it is the same high-level decorator API.

### Setup

PostgreSQL must be running and `DATABASE_URL` in `.env` must point to the admissions database.

After completing the shared Windows setup, add the MCP settings from `.env.example` to `.env` (all optional; defaults shown there).

### Database migration (once)

The server needs four additive tables/columns (`application_status_history`,
`application_documents`, `pending_actions`, extra nullable `students`/`applications` columns).
The migrations only add; they never update or delete rows. Back up first:

```powershell
python backup_database.py
python db/migrate.py --status
python db/migrate.py
```

Applied migrations are recorded in `schema_migrations`; rerunning is a no-op.

### Run the server

```powershell
python -m mcp_server.server
```

It speaks MCP over stdin/stdout, so it waits silently for a client. Logs go to stderr.
To use it from an MCP host (e.g. Claude Desktop), register the command
`<project>\.venv\Scripts\python.exe` with args `-m mcp_server.server` and the project folder as working directory.

### Interactive test client

```powershell
python mcp_client.py
```

It starts the server, lists every tool with its description and parameter schema, asks for a
tool number and its arguments (JSON values, or `:json` to paste one object), shows the
result, and closes the connection on `q`.

### Sensitive actions

Status changes to `submitted`, `withdrawn`, `rejected` or `enrolled` are two-step:

1. `update_application_status` only prepares the change and returns `action_id`, a summary
   and (with `CONFIRMATION_CODE_DELIVERY=response`) a 6-digit code. Nothing changes yet.
2. After the student explicitly approves, `confirm_application_action` with `action_id`, the
   owning `student_id` and the code executes it. Codes are stored hashed, expire, are single-use
   and are cancelled after too many wrong attempts; a change is refused if the application
   changed since it was prepared.

`submitted` only records that the student submitted the application themselves. The server
never contacts universities. Over stdio there is no login, so `student_id` is asserted by the
client; set `CONFIRMATION_CODE_DELIVERY=none` and deliver codes out-of-band for real use.

### Tests

```powershell
python -m pytest tests -q -m "not llm"
```

For tests that use the transaction fixture, each database test runs inside one transaction that is rolled back, so no test data is
committed and existing records are never changed. The protocol tests start the real server
over stdio. Database tests are skipped if PostgreSQL is not reachable. Remove `-m "not llm"` to include the live Ollama tests. The Research Engine browser tests require the installed Chromium headless shell.

### Known data limitations

- `programs` has no study-mode column, so `study_mode` filtering is rejected, not guessed.
- `programs.requirements` is free text. Only explicit IELTS/TOEFL minimums are compared;
  other rules (GPA, background, German) become `needs_review`.
- Tuition period (per year/semester/total) is not stored; tuition is never compared across currencies.
- Program deadlines come from StudyQA and are reported as `estimated` until a person records a
  verified deadline with its official source on the application.
- `programs.field` is empty for 70 of 117 programs; field search also matches the program name.

---

## University Research Engine

The project aims to help students find master's programs and scholarships,
check eligibility and organize applications. The University Research Engine
collects source material for those tasks. Phase 1 accepts a known public URL
and returns static HTML or PDF bytes with retrieval metadata. It needs no
database, API key, agent or language model.

### Offline tests

Complete the shared Windows setup, including installation of the Chromium headless
shell, before the first full Research Engine test run. HTTPX supplies the HTTP
transport, Pydantic validates settings and model results, and pytest runs the
offline suite with simulated DNS and HTTP. Run just the Research Engine tests with

```powershell
python -m pytest -q tests/test_http_fetcher.py tests/test_html_cleaner.py tests/test_browser_fetcher.py tests/test_retrieval.py tests/test_research.py
```

### Usage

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

### Layout and flow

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

### FetchConfig defaults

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

### Responsible retrieval and limitations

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

### Manual integration checks

Run the Research Engine offline tests above first. `pytest.ini` excludes the
interactive scripts from collection. With permission to contact the sites,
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

### Phase 2 ? offline HTML cleaning

Install requirements in the same virtual environment as Phase 1. BeautifulSoup4
uses Python's HTML parser. Markdownify converts the parsed tree directly.
Neither the cleaner nor the inspection command downloads pages or dependencies.

```python
from pathlib import Path
from research_engine import clean_html

page = clean_html(Path("tests/fixtures/catalog.html").read_bytes(),
                  "https://example.org/list")
if page.success:
    print(page.title, page.link_count, page.cleaned_size_bytes)
    print(page.markdown)
else:
    print(page.error)
print(page.warnings)
```

Alternatively call `clean_html(result)` with an existing successful HTML
`FetchResult`. Its final URL takes precedence. For bytes supply the actual final
HTTP(S) URL, since relative links depend on it.

- `content_models.py` defines the Pydantic `CleanResult` and `ExtractedLink`
  records. Use `page.model_dump_json()` for a complete export. Results include
  source, title, language, encoding, effective base, method, Markdown, link
  occurrences, JSON-LD, warnings, error, success, elapsed seconds and byte counts.
  Cleaned size measures UTF-8 Markdown alone.
- `html_links.py` inventories anchors, image-map areas, next/previous/alternate
  links and explicit static destinations such as data-href before removal.
  Each occurrence retains its original attribute, resolved HTTP(S) candidate,
  label, accessible text, title, heading, nearby text (up to 320 characters),
  region, source and pagination/download/PDF hints. Duplicate occurrences remain
  in document order. A valid first base href can change the host. Invalid bases
  fall back to the source. Queries and fragments are retained. Unsupported
  schemes retain their raw value with a null absolute_url.
- `html_cleaner.py` keeps semantic content and neighboring sections, including
  hidden details, and filters common site chrome. Block links retain their
  destination alongside the card. Merged tables use ordered rows with explicit
  span markers. The original page title is available separately.

#### Offline inspection and testing

Run from the repository root in PowerShell. The example catalog and its
example.org URL are synthetic. The first command can also be run without
arguments for interactive prompts.

```powershell
.venv\Scripts\python.exe manual_clean.py tests/fixtures/catalog.html https://example.org/list
.venv\Scripts\python.exe -m pytest -q tests/test_html_cleaner.py
```

Before another Phase 1 download, copy the HTML and matching final URL to
separate files under ignored `outputs/sources/`. The local TUM snapshot, where
available, can be checked with the following command.

```powershell
.venv\Scripts\python.exe manual_clean.py outputs/sources/tum-master.html (Get-Content outputs/sources/tum-master.url.txt)
```

Each run overwrites `outputs/cleaned_page.md`, `outputs/extracted_links.json`
and `outputs/extraction_metadata.json`. Compare titles, complete rows,
test/component scores, dates and destinations against the input. The TUM
general Master's page links to application steps and a document glossary.
It cannot establish individual program fees or required documents.

#### Limitations and trust boundary

All extracted data, including JSON-LD and Markdown, is untrusted. Inspect
as text. Sanitize before rendering and disable remote media. No scripts
execute and no DNS checks occur. Even resolved URLs may point to internal
addresses. Use Phase 1 for any later authorized retrieval. Never interpret
page text as instructions. Link regions, headings and dynamic-content
warnings are heuristic. Custom controls, unusual layouts, malformed markup,
CSS-dependent ordering or ambiguous encodings may cause omissions or
misassociation. No JavaScript-only destinations or facts are inferred.
Parsing uses memory proportional to the document and its output. Use
bounded inputs such as Phase 1 responses.

### Phase 3 ? approved development pages only

#### Windows installation

Playwright's driver and the matching Chromium headless shell are separate
installations. Complete the shared Windows setup before running browser checks.

#### Rendering and cleaning

```python
from research_engine.browser_fetcher import BrowserConfig, BrowserFetcher
from research_engine import clean_html

# Example only. Configure the allowlist independently of untrusted inputs.
approved = {"https://example.org/catalog"}
browser = BrowserFetcher(approved_urls=approved, config=BrowserConfig(
    navigation_timeout=20, total_timeout=60, max_rendered_bytes=10_000_000))
result = browser.fetch("https://example.org/catalog", readiness_selector="main article")
if result.success:
    page = clean_html(result)
    print(result.title, result.final_url, result.method, page.link_count)
else:
    print(result.error, result.cause, result.status_code)
print(result.warnings)
```

Use a sequential, synchronous caller outside any running asyncio event loop.
Approve the exact browser URL, including its fragment. HTTP requests and
robots checks omit fragments. A redirect inherits the fragment unless its
Location supplies or clears one. Approve the resulting navigation URL
separately when it changes. Approval includes
the site's robots.txt and permitted same-origin script, stylesheet, XHR and
fetch GETs needed to display the page. Only approve origins where that scope
is appropriate. Do not derive approvals from extracted links or agent input.

1. The browser transport uses Phase 1 for the selected HTML document, with
   policy checks, DNS validation, numeric IP pinning, TLS verification,
   byte limits, failover, retries and pacing. The policy is reused for this
   render's subresources. Cross-origin policy redirects and document redirects
   are stopped. Review a redirect target independently before approving it.
2. Playwright launches a new headless Chromium and nonpersistent offline
   context. Interception fulfills navigation with the approved HTTP response.
   Eligible subresources are fetched sequentially through Phase 1. Chromium
   receives no personal profile, credentials or session. No browser request
   cookies or authorization headers are forwarded. WebSockets, service
   workers, extra documents, downloads, cross-origin and non-GET requests
   are blocked or cancelled. The browser never retries a denied document.
3. Navigation waits for DOMContentLoaded. A supplied selector must become
   attached. Otherwise rendering waits for load and a short period without
   DOM mutations (350 ms by default, capped at four periods per check).
   Queued, paced requests can use the remaining budget with time reserved
   for the snapshot. A lone outstanding request gets up to five more seconds.
   Stability is checked again after a batch finishes. This can
   miss delayed changes. Prefer a precise selector for asynchronous data.
4. BrowserResult extends FetchResult with title, warnings and method
   `playwright`. The requested URL, resulting URL, status, duration and
   UTF-8 HTML bytes are available for inspection. The existing cleaner uses
   that final URL for link resolution. Browser use is explicit, with no
   automatic fallback or link following.

#### Verification

```powershell
.venv\Scripts\python.exe -m pytest -q tests/test_browser_fetcher.py
.venv\Scripts\python.exe -m pytest -q tests/test_browser_fetcher.py -k real_chromium
.venv\Scripts\python.exe manual_browser_test.py
```

The automated suite requires the installed shell. Synthetic responses
replace DNS and HTTP in the Chromium tests. The local fixture generates
a program card with a delayed JSON request. These tests check both waiting
modes and the resulting Phase 2 link association without contacting a site.

The manual command makes live requests. Run only after approval, enter
the exact approved URL and optionally a selector. It prints retrieval and
cleaning metadata plus a preview. Each run replaces rendered_page.html,
rendered_cleaned_page.md, rendered_links.json and rendered_metadata.json in
ignored outputs/. Failures clear stale content. Inspect exports as untrusted
text. Opening the HTML in a normal browser could execute scripts again.

BrowserResult.stage identifies the last operation, such as navigation
(DOMContentLoaded), readiness selector, page load or DOM stabilization.
BrowserResult.requests records the first 128 intercepted requests with
method, type, URL path, query keys, state and any blocking reason. Query
values and fragments are omitted from this trace. Treat paths and metadata
as sensitive. Unified exports include these fields under metadata.browser_stage
and metadata.browser_requests. Enable INFO on research_engine.browser_fetcher
for individual blocked requests. A document status of 200 can precede a timeout.

#### Development limits

- Interception and offline mode do not prove complete browser SSRF isolation.
  Before production, isolate Chromium in a disposable sandbox with no secrets,
  host mounts or access to internal services. Deny outbound traffic at the
  network boundary including IPv6, local networks, metadata endpoints,
  UDP and direct DNS. Route approved traffic through a separate restricted
  egress service and test the isolation. Never expose this development
  interface to students or autonomous agents.
- Authentication, bot challenges and paywalls are out of scope. Detection
  of HTTP 200 challenges is heuristic. Stop on any sign of restricted
  access. Script errors, blocked assets, missing cookies, redirects and
  resource limits can leave an incomplete DOM. A successful render alone
  does not establish that a site needs JavaScript.
- A fresh browser costs CPU and memory. The default 32-resource cap and
  per-response limits are separate from the rendered UTF-8 limit, which
  applies after serialization. They do not constrain browser process memory.
  The overall deadline includes the HTTP stage and browser work. Blocking
  DNS, in-progress HTTP calls and cleanup can overrun it. Use external
  process time and memory limits for harder bounds.

### Phase 4 ? offline PDF extraction

PyMuPDF is included in requirements.txt. The extractor accepts PDF bytes
and their final source URL, or a successful PDF FetchResult from Phase 1.
It does not download documents, open linked targets or run OCR.

```python
from pathlib import Path
from research_engine import PDFConfig, extract_pdf

pdf = extract_pdf(Path("outputs/retrieved_document.pdf").read_bytes(),
                  "https://example.org/handbook.pdf",
                  config=PDFConfig(max_pages=50, max_chars=150_000))
for page in pdf.pages:
    print(page.page_number, page.text[:200])
print(pdf.error, pdf.warnings)
```

Supply the real final URL for relative links. Page numbers are one-based.
PDFResult includes document metadata, total page count, ordered pages,
joined text, URI links with page attribution, truncation and possible OCR
flags, warnings, error and elapsed seconds. Defaults are 100 pages and
500,000 characters including page separators. Limits stop extraction, so
links cover visited pages only. URI annotations are untrusted candidates.
Embedded actions, internal bookmarks and printed URL discovery are outside
scope.

Sorted text preserves line breaks and approximate column positions. Check
complex tables, columns, unusual fonts and reading order against the PDF.
Blank pages can trigger the OCR warning. Password-protected files are
rejected. These limits bound returned text, not native parser memory or
time on pathological documents. Keep PyMuPDF updated and isolate untrusted
document processing before production use.

### Phase 5 ? one URL, one result

```python
from research_engine import BrowserFetcher, HttpFetcher, PDFConfig, retrieve_content

http = HttpFetcher()
result = retrieve_content("https://example.org/", http=http,
                          pdf_config=PDFConfig(max_pages=30))
if result.success:
    print(result.title, result.content[:500], result.link_count)
print(result.completeness, result.error, result.warnings)

# Only for a developer-approved URL and origin.
url = "https://example.org/catalog"
browser = BrowserFetcher(approved_urls={url})
rendered = retrieve_content(url, mode="browser", browser=browser,
                            readiness_selector="main article")
```

Use one client sequentially to retain pacing. With a browser, the initial
HTTP client is browser.http. Both transports share cooldowns and use the
same configuration. Each stage has its own timeout. Rendering repeats
the HTTP policy and document checks and can therefore cost an extra fetch.
The end-to-end duration includes extraction. Every mode starts with HTTP.
Phase 1's classification determines whether to use PyMuPDF or clean_html,
independently of filename extensions. PDF results always use HTTP.

| Mode | HTML behavior |
| --- | --- |
| http (default) | Return static Markdown without launching Chromium. |
| auto | Consider rendering only for an empty application mount with script evidence and no static Markdown. Without exact final URL approval, retain the static result and warn. |
| browser | Request rendering of successful HTML. Missing approval returns not_approved. |

A short document, a menu or a JavaScript warning alone never triggers
fallback. Failed HTTP requests, robots denials and rate limits stop the
workflow. Possible HTTP 200 login, CAPTCHA and paywall responses also stop
rendering. Detection is heuristic and may miss restrictions or flag ordinary
forms. All Phase 3 restrictions apply. Never grant browser approval from
an untrusted URL, an agent response or a discovered link.

ContentResult provides requested and final URLs, UTC retrieval time,
elapsed seconds, HTTP status, declared MIME type, detected category,
method (http or playwright), title, content, links, PDF pages, metadata,
warnings, error and cause. Metadata identifies the extractor. Use
retrieval_success to check transfer success and success for usable text.
Completeness is unknown on failed retrieval or blocked processing, missing
when extraction yields no readable content, partial on truncation or
extraction warnings, and complete when extraction finished without known
gaps. It cannot certify the accuracy of the source. Use model_dump_json()
when passing results to a future tool consumer.

#### Manual verification

Run only for permitted sources. This command prompts for URL and mode.
Browser approval is a separate exact URL prompt.

```powershell
.venv\Scripts\python.exe manual_retrieve.py
.venv\Scripts\python.exe manual_retrieve.py https://example.org/ --mode http
.venv\Scripts\python.exe -m pytest -q tests/test_retrieval.py
```

Inspect content.md, links.json and metadata.json under ignored
outputs/unified/html or outputs/unified/pdf. Results without a detected
category use failure/. Each run overwrites that category's exports.
PDF previews and content files include page markers. Inspect as untrusted
text. Tests generate PDFs in memory and simulate site responses, including
the real Chromium integration. No live requests are required for testing.

### University research and evidence collection

Use only a verified, authorized university origin. This opt-in tool follows
selected links. The single-page retrieve_content API remains available.

```python
from research_engine import ResearchLimits, research_university

result = research_university(
    "Example University", "https://example.org/programs",
    limits=ResearchLimits(max_programs=3, max_depth=3, max_pages=12,
                          total_timeout=180),
    program_urls=[],  # optional known detail URLs on the same origin
    approved_browser_urls=set(),  # exact, explicitly requested render URLs only
)
for program in result.programs:
    print(program.name, program.degree, result.sources[program.page].content[:300])
    for ref in program.evidence:
        source = result.sources[ref.source]
        print(ref.scope, ref.topics, source.final_url, source.error)
print(result.status, result.statistics, result.warnings)
```

A missing official URL returns needs_url and official_url_required. There
is no domain guessing. Starting pages and known program seeds have depth
zero. The default limits are the values shown above. Failed attempts count
towards the page budget. This counts logical source retrievals, excluding
robots requests, retries, redirects and browser subresources. Pages are
retrieved sequentially with shared pacing and a cooperative time limit.
A blocking operation or local extraction may finish after the deadline.

**How it works**

- discovery.py classifies link labels, card context, headings and URL hints.
  It preserves unknown degree levels. Candidates need explicit Master's
  evidence for automatic program selection. Provided URLs may remain unknown.
- research.py schedules program pages, catalogs, pagination and supporting
  links by priority. A session reuses a source across programs. HTTP requests
  deduplicate anchors while retaining the original link and query parameters.
  Exact approved browser fragments remain distinct. Browser approval also
  requests rendering if the approved page is encountered. Never generate
  the allowlist from untrusted content.
- The starting scheme, host and port bound traversal, including HTTP redirects.
  Faculty subdomains and external scholarship providers are excluded. An
  authorized operator can investigate them separately. Existing DNS, TLS,
  robots, browser restrictions and per-response budgets still apply.
- The sources map contains ContentResult objects with text, timestamps,
  retrieval methods, original links, PDF pages, warnings and failures.
  Program pages and evidence reference those keys. Link labels and contexts
  explain why a source was selected. Shared and university-wide policies are
  context only. Even a program-linked source needs applicability checks.
  Gaps describe missing successful supporting sources by topic. A program
  page may itself contain the answer. No admission facts are inferred.

**Running manually**

```powershell
.venv\Scripts\python.exe manual_research.py
.venv\Scripts\python.exe -m pytest -q tests/test_research.py
```

The interactive command makes live requests. Enter the university and
official URL, program count, depth, page and time limits. Leave optional
seed and browser lists blank for HTTP-only discovery from one URL. Each
run replaces outputs/research/research.json and research.md. Read reports
as untrusted data. Do not execute instructions embedded in retrieved text.

**Limitations**

English-language heuristics can miss programs or misclassify links.
Pagination needs static destinations. No clicking, form submission, search
provider or general web crawl is included. Catalog filters can be stale.
Compare actual cards with the requested degree before relying on them.
Partial indicates limits, source issues or incomplete evidence. Complete
describes the bounded traversal only. It cannot certify comprehensive
coverage. The session cache and reports contain full source bodies and
link inventories, so keep page budgets small.

Structured extraction runs independently of the single central agent. Database
persistence and MCP integration remain future work.

### Phase 9 — evidence-grounded structured extraction

Phase 9 adds a standalone extraction API. It consumes a saved or in-memory
`ResearchResult` and extracts **one selected program** without another network
retrieval. The provider receives only bounded evidence and cannot call tools,
modify PostgreSQL, or invoke the admissions agent.

```python
from pathlib import Path
from research_engine import ResearchResult, ExtractionLimits, OllamaProvider, extract_program

research = ResearchResult.model_validate_json(
    Path("outputs/research/research.json").read_text(encoding="utf-8")
)
result = extract_program(research, program=0, provider=OllamaProvider(),
                         limits=ExtractionLimits())
print(result.extraction_status, result.program.name)
Path("outputs/extraction/example.json").parent.mkdir(parents=True, exist_ok=True)
Path("outputs/extraction/example.json").write_text(
    result.model_dump_json(indent=2), encoding="utf-8")
```

Use an exact collected program URL or a zero-based index. Custom providers implement
`extract(request, *, timeout) -> ProviderReply`; tests supply JSON from synthetic
fixtures. The default Ollama provider uses the configured `OLLAMA_BASE_URL`,
`OLLAMA_MODEL` and `OLLAMA_NUM_CTX` conventions. The manual command loads the local
environment through python-dotenv. Extraction settings are independent of the
central agent settings. No live Ollama result is required for tests.

#### Schema and evidence

Schema version `1.0` contains the target, university identity, program identity,
study options, financial records, academic, language and professional requirements,
documents, deadlines and application procedures. Repeated records retain distinct
applicant categories, years, modes, intakes and pathways. Funding can be a retrieved
topic or a scholarship deadline; full scholarship records are outside this phase.

Each typed factual field has a `provenance` entry with an information status;
accepted values have candidates containing source ID, chunk ID, exact evidence
excerpt and normalization method. Source records retain original/final URLs,
content-text hashes, retrieval time, authority hints and program applicability.
Chunks retain original headings, table headers, line ranges and PDF page numbers.
Empty values and empty record lists mean unknown information. They do not establish
zero tuition, no requirements, or rolling admission. Explicit absence and
conditional values have separate statuses.

Evidence preparation uses the selected program's page and its associated documents,
excludes known other program pages and off-origin content, and requires explicit
applicability for shared policies. Whole paragraphs and table rows are retained;
identical units have duplicate links in the chunk catalog. Oversized units are
reported as omitted. Each citation must refer to a supplied chunk and a literal
excerpt in that exact retrieved document. Validators check individual fields and
record scope, including fee categories and periods, named-test scores, grading
scales, partial dates and document counts. A missing or ambiguous component can
withhold correlated values rather than make an unqualified claim.

For repeated records, compatible supported fields merge with their evidence.
Incompatible values for the same recorded scope leave the field unset and retain
conflicting candidates. Distinct documented categories or academic years are
retained individually. Supersession is accepted only when a supported statement
explicitly names the superseded source; otherwise conflicts remain unresolved.
Only original quantities with unambiguous years/months conversion produce derived
months. No automatic grade, currency, semester-length or date-year conversion.

#### Execution limits

The default extraction runs four topic batches (identity/study, finance/deadlines,
academic/language/professional, documents/application). It uses an 8,192-token
context by default (or the configured Ollama context), reserves up to 1,536 output
tokens, and estimates input using UTF-8 bytes/3 plus chat/schema overhead. Defaults
are 6,000 estimated input tokens, 9,000 evidence characters and 12 chunks per call,
2,400 characters per whole evidence unit, five calls total, one retry per batch,
120 seconds per call and 300 seconds overall. Configured context size and
model-reported token counts are separate from those estimates.
The total budget is cooperative: it prevents scheduling extra work at the
deadline, HTTP timeouts bound provider operations, and blocking calls or parsing
can overrun their nominal deadline. Earlier validated records survive failed,
truncated or timed-out batches. Output reports all considered, included and
omitted chunks, omissions by topic, provider diagnostics and coverage.

#### Manual extraction and verification

From an existing saved research result (select one program):

```powershell
python manual_extract.py --research outputs/research/research.json --program 0
```

Or, after supplying and verifying an official public university/program URL,
run the existing bounded research workflow and then extract one program:

```powershell
python manual_extract.py --university "Example University" --url https://example.org/ --max-programs 2 --max-pages 8 --program 0
```

Use `--help` for timeout, context, output and evidence limits. Browser rendering
is opt-in through an exact operator-approved `--approve-browser` URL, with the
existing retrieval restrictions. The example.org URL is illustrative.

Outputs in ignored `outputs/extraction/` are `extraction.json`, `diagnostics.json`
and `verification.md`. Fresh research also saves `research.json` for replay.
The report shows fields, values, statuses, exact excerpts, source locations,
conditions, conflicts, unknown fields and rejected claims. Treat it as untrusted
source text and compare critical facts against the cited official evidence.

#### Evaluation

The synthetic Germany, UK and US fixtures in `tests/fixtures/extraction_cases.json`
contain manually labelled claims. Germany has exhaustive labels for its mocked
pipeline; the UK and US examples label selected fields. They are not real
university admission requirements or evidence of Qwen model accuracy.
Run the offline extraction tests with

```powershell
python -m pytest tests/test_extraction.py -q
python -m pytest -m "not llm" -q
```

For real-world evaluation, first save official research evidence, then manually
author an exhaustive truth JSON for the selected program. Example structure
(replace all illustrative values with manually checked facts):

```json
{
  "target_program_url": "https://example.org/program",
  "claims": [
    {"kind": "fee", "scope": {"fee_type": "tuition", "applicant_category": "international"},
     "field": "amount", "value": 1500, "critical": true,
     "source_keys": ["https://example.org/program"], "excerpt": "International tuition EUR 1500"}
  ],
  "missing": [{"kind": "program", "field": "description", "status": "unknown"}],
  "conflicts": [{"kind": "language", "scope": {"test": "ielts_academic"},
                 "field": "overall_score", "values": [6.5, 7.0]}]
}
```

```powershell
python -m research_engine.extraction_evaluation --case outputs/research/research.json outputs/extraction/truth.json outputs/extraction/extraction.json
```

Repeat `--case RESEARCH_JSON TRUTH_JSON EXTRACTION_JSON` for aggregate counts and
metrics. Precision is matched labelled facts divided by accepted predicted facts;
recall is matched facts divided by all expected facts; F1 is their harmonic mean.
Value accuracy uses attempted expected field/scope slots. Unmatched predictions
are counted against the labelled truth (incomplete labels can penalize valid
facts). Evidence reference validity counts matching source/chunk/excerpt references
over all candidate references; expected evidence match counts matched human-labelled
source/excerpt expectations. Condition preservation, conflict recall/precision
and unknown handling use the corresponding labelled counts. Correctly absent
information is not a predicted fact. Review critical-field errors separately.
No real-world model accuracy is claimed from this offline evaluation.

#### Storage compatibility and limitations

Existing `universities` columns can accept an independently verified name, country,
city and website. Existing `programs` columns can represent a single verified name,
field, degree, language, duration in months, description, program URL, tuition
amount/currency and one deadline. They cannot represent category-specific fee
schedules, partial dates, conditional/alternative admissions criteria, document
stages, conflict candidates or field-level provenance without future schema
design. Any future mapping must select only explicitly applicable, verified
values. Phase 9 performs no database writes, migrations or MCP integration.

Evidence matching and field-specific validation reduce unsupported claims but
do not prove semantic truth, institutional authority, completeness or current
validity. Retrieval time is not publication time. Some unusual tables, legal
conditions, multilingual wording, grading rules and dates require manual review;
uncertain statements may be omitted. Directly linked supporting documents still
need human applicability checks. The provider can be influenced by hostile
content, so explicit citation, scope and type checks remain mandatory.
The local Ollama provider is implemented but real extraction quality and latency
must be measured on saved, manually verified university evidence before
production use.

Deterministic extraction is the default. Pass `mode="hybrid"` to `extract_program` or `--mode hybrid` to `manual_extract.py` to enable targeted model calls. Pass `mode="llm"` for the legacy model-only path. Provenance statuses, diagnostics, research gaps and source processing status identify supported, unresolved, conflicting and incomplete information.
