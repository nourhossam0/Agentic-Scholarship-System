# StudyQA -> PostgreSQL integration

This project imports Master's programs for Germany, United Kingdom, and United States
from the official StudyQA REST API into the existing PostgreSQL `universities` and
`programs` tables.

## Important safety behavior

- Does NOT create, drop, or alter database tables.
- Starts in `DRY_RUN=true` mode and makes no database changes.
- Deduplicates by existing `source_url` / `program_url`, then normalized program name
  plus university ID.
- Uses the current schema columns only.
- Creates CSV reports under `reports/`.
- StudyQA IDs/slugs are used only during the API run; no new database columns are required.

## Setup (Windows PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Edit `DATABASE_URL` with the PostgreSQL connection details for the database that already
contains the 42 universities and 52 programs. Keep `.env` private and do not upload it
to GitHub or send your database password in chat.

For larger imports, request a free StudyQA API key at:
https://studyqa.com/api/key
Then paste it into `STUDYQA_API_KEY` in `.env`.

## First run: preview only

```powershell
python import_studyqa.py
```

The first run leaves the database unchanged. Review the CSV files in `reports/`:
- `new_programs_*.csv`
- `new_universities_*.csv`
- `duplicates_*.csv`
- `errors_*.csv`

## Actual import

Only after reviewing the preview reports, change this line in `.env`:

```env
DRY_RUN=false
```

Then run:

```powershell
python import_studyqa.py
```

## Notes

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

# MCP Server: Master Admission System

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

## Setup

PostgreSQL must be running and `DATABASE_URL` in `.env` must point to the admissions database.

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Add the MCP settings from `.env.example` to `.env` (all optional; defaults shown there).

## Database migration (once)

The server needs four additive tables/columns (`application_status_history`,
`application_documents`, `pending_actions`, extra nullable `students`/`applications` columns).
The migrations only add; they never update or delete rows. Back up first:

```powershell
python backup_database.py
python db/migrate.py --status
python db/migrate.py
```

Applied migrations are recorded in `schema_migrations`; rerunning is a no-op.

## Run the server

```powershell
python -m mcp_server.server
```

It speaks MCP over stdin/stdout, so it waits silently for a client. Logs go to stderr.
To use it from an MCP host (e.g. Claude Desktop), register the command
`<project>\.venv\Scripts\python.exe` with args `-m mcp_server.server` and the project folder as working directory.

## Interactive test client

```powershell
python mcp_client.py
```

It starts the server, lists every tool with its description and parameter schema, asks for a
tool number and its arguments (JSON values, or `:json` to paste one object), shows the
result, and closes the connection on `q`.

## Sensitive actions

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

## Tests

```powershell
python -m pytest tests -q
```

Each database test runs inside one transaction that is rolled back, so no test data is
committed and existing records are never changed. The protocol tests start the real server
over stdio. Database tests are skipped if PostgreSQL is not reachable.

## Known data limitations

- `programs` has no study-mode column, so `study_mode` filtering is rejected, not guessed.
- `programs.requirements` is free text. Only explicit IELTS/TOEFL minimums are compared;
  other rules (GPA, background, German) become `needs_review`.
- Tuition period (per year/semester/total) is not stored; tuition is never compared across currencies.
- Program deadlines come from StudyQA and are reported as `estimated` until a person records a
  verified deadline with its official source on the application.
- `programs.field` is empty for 70 of 117 programs; field search also matches the program name.
