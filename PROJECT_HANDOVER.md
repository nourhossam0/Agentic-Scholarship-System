# Project handover: Agentic Scholarship System

Written on Thursday 24 December 2026 (evening) for the next Claude Code session. **Deadline: Saturday 26 December 2026** (hour not confirmed).

Read [section 14](#14-exact-continuation-point) first if you want to start working. Companion files: [FINAL_IMPLEMENTATION_PLAN.md](FINAL_IMPLEMENTATION_PLAN.md), [HANDOVER_MANIFEST.md](HANDOVER_MANIFEST.md), [CLAUDE.md](CLAUDE.md).

**Labels used here**

| Label | Meaning |
|---|---|
| Verified | Run or read by the previous session, with the result seen |
| Reported | Stated in an older project document, not re-checked |
| Planned | Agreed but not built |
| Unknown | Nobody has checked |

---

## 1. Project identity and vision

**What it is.** A web app with an AI assistant that helps students find Master's programs and scholarships in Germany, the UK and the USA, check their eligibility against published conditions, compare options and track applications. Each researched fact is shown with its official source.

**Problem.** Program, fee, deadline and scholarship information is spread over hundreds of university pages. It is often conditional (EU or non-EU, intake, degree background) and goes out of date. Students combine these facts by hand and make mistakes.

**Users.** Students looking for a Master's degree abroad, mainly international students. English and Arabic questions are supported. A person who reviews escalated cases is a second role; in the current app, the student sees their own reviews.

**Intended functions**

- Account, profile and preferences
- Program search, details and comparison
- Eligibility checks that never promise admission
- Scholarship search and a check of each condition against the profile
- For every program: what it costs and which scholarships could cover it (planned)
- Application tracking with approval of irreversible steps
- Reading a document safely
- Memory across conversations, visible to and deletable by the student
- Hand-over to a person, plus an activity log

**Why it is an agent.** One question can mix search, conditions, comparison and profile, and the next step depends on what the last tool returned. The model picks tools and arguments in a loop with limits. Clear requests skip the model and follow a fixed plan, because code is faster, free and repeatable there. Rules that must always hold (identity, approvals, fact checks) are in code, outside the model.

**How the vision changed**

| Stage | Focus |
|---|---|
| 18-19 Dec | Retrieval engine for university pages (HTTP, Playwright, PDF) |
| 20-21 Dec | StudyQA-based catalogue, FastAPI app, MCP tools, LangGraph agent with local Qwen, faster routing |
| 22-23 Dec | Evidence-based extraction, audited changes to the live database |
| 24 Dec | Capstone work: scholarships, Docker, monitoring, evaluation, memory, oversight, security |
| Next | Correct, sourced costs and scholarships for every program; proof on a running stack and with real models |

**Deliverable.** A repository that starts with one command (`docker compose up`), with evaluation set, simulator, monitoring, documents, and a live demo in which the instructor runs five checks (section 8).

**The user's priorities, from their messages**

1. The highest realistic grade, with evidence that can be reproduced.
2. A database filled with everything already gathered, plus as much new official information as time allows.
3. No program with missing tuition information. Every program shows scholarships that could cover it, or says that the full price applies.
4. Fees in the university's own currency.
5. It must run on the user's 8 GB laptop as well as on the colleague's 16 GB PC.
6. Free services only.
7. Nothing is pushed until the work is verified.

The user prefers short explanations in simple language, and asks "why" often. Give brief progress updates.

---

## 2. Repository and development history

- Local folder: `C:\Users\nourh\Agentic-Scholarship-System-Full`
- GitHub: https://github.com/nourhossam0/Agentic-Scholarship-System
- Current branch: `feature/capstone-final`. Last commit before the handover: `8740f30`. The handover commit is the newest one; run `git log -1`.

### Branches (verified)

| Branch | Local | On GitHub | Commit | Relation |
|---|---|---|---|---|
| `main` | yes | yes | `fcf8198` | Start of the line; 18 commits behind `8740f30` |
| `feature/research-engine` | no | yes | `68dbf6f` | Retrieval engine; joined by `53159f8` |
| `feature/agent-optimization` | yes | yes | `4820dfa` | Fast routing; fully contained |
| `feature/research-integration` | yes | yes | `6ce65e7` | Agent plus research; fully contained |
| `feature/capstone-final` | yes | **no** | `8740f30` | Contains everything above plus 10 commits |

No branch holds a commit that is missing from `feature/capstone-final`. **No merge between feature branches is needed.** What remains is to push this branch and open a pull request to `main`, only after the user agrees.

```
main ── agent-optimization ──┐
research-engine ─────────────┴─ 53159f8 ── research-integration (6ce65e7) ── capstone-final
```

### Commits

| Commit | Purpose |
|---|---|
| `a835c94`, `0e84e1b`, `bdfa8bb`, `68dbf6f` | Retrieval engine: HTTP, browser, PDF, discovery |
| `6d85ca8`, `fcf8198` | App, MCP server and agent; merge into main |
| `17245b7`, `4820dfa` | Fixed path for clear requests, fewer tools per request, request timeout |
| `53159f8` | Research engine joined with the app |
| `fba2c3e`, `6ce65e7` | Evidence-based extraction; audited database enrichment |
| `b7e5ee4` | Answers no longer replaced by fixed text; hosted model; tracing; fault switches; Compose |
| `3091cbe` | 17 sourced scholarships, search, matching, page |
| `c09498c` | Simulator, dashboard and alerts as code, drift, failed-trace export |
| `d9a9e25` | Untrusted-text guard, documents, escalation, autonomy setting, audit log |
| `cb35d76` | Evaluation suite, held-out split, leak and fuzz tests, CI |
| `1cd643b` | Memory across conversations with recall benchmark |
| `d47d5aa` | Prompt v2, shadow comparison, red-team set with **the old guard**. Check it out to repeat the "before" numbers |
| `32108f3` | Improved guard; changes held after a document was read |
| `1d0507c` | Judge, reproduce script, README, decisions, threat model, demo guide |
| `8740f30` | Evidence map, 80% minimum for promotion, first traceable results |

The last ten commits, from `b7e5ee4`, were made in the session that wrote this file.

### Edits after `8740f30` (saved in the handover commit)

| File | Change | State |
|---|---|---|
| `docker-compose.yml` | Quoted the documents volume. The unquoted form was invalid YAML and stopped Docker | `docker compose config` passes and the image builds. No test yet |
| `tests/conftest.py` | Sets `LLM_API_KEY` to empty so tests cannot spend quota | Suite not run since |
| `simulator/__main__.py` | `--model-sessions` defaults to 0 | Not run since |
| `ai_agent/quota.py` (new) | Draft request counter and limits | **Compiles only. Not connected, no tests** |
| `.env` (never in Git) | `LLM_MODEL` placeholder replaced by the real model name | The user added the key and address |

Four extra files in `evals/results/` came from runs with uncommitted code: `20261224T154710Z-memory`, `154834Z-all-nomodel`, `155520Z-redteam-nomodel`, `155627Z-redteam-nomodel`. They stay untracked, must not be quoted as evidence, and may be deleted.

### Behaviour that must be kept

- Fixed path for clear requests, and the follow-ups that replace one filter
- Student identity taken from the session, never from the model
- Approval for submit, withdraw and delete
- The grounding check on every answer
- Every published research snapshot, audit row and excerpt
- The research and scraping scripts. They are still needed

---

## 3. System architecture

```
Browser (frontend/: plain HTML, CSS, JS)
   │  HTTPS-only cookie option, CSRF header, streamed replies
   ▼
FastAPI (backend/)  ── accounts, profile, programs, conversations, oversight
   │
   ▼
LangGraph agent (ai_agent/)
   load_context ─► agent ─► tools ─► agent … (max. 5 rounds) ─► finalize
   │                │          │
   │                │          ├─► MCP server over stdio (mcp_server/, 15 tools) ─► PostgreSQL, role studyqa_tools
   │                │          └─► 2 backend tools: save_student_information, recall_memory ─► PostgreSQL, app role
   │                └─► hosted model (Groq) or local Ollama
   └─► OpenTelemetry ─► Tempo (traces), Prometheus (metrics), Loki (logs) ─► Grafana

Offline: research_engine/ + scripts/ ─► files in outputs/ ─► preview plan ─► backup ─► audited database update
```

### One chat turn

1. `backend/api/conversations.py` receives the message and resolves the student from the session cookie.
2. `ai_agent/agent.py` (`run_turn`) starts the graph with the conversation id as thread id. The state is saved in PostgreSQL by the LangGraph checkpointer.
3. `load_context` adds needed profile fields (no name or email) and short summaries of at most two earlier turns.
4. `ai_agent/intent.py` checks for a clear request (`direct_plan`, `search_plan`). If found, the tool call is fixed and no model is used.
5. Otherwise the model sees a set of tools chosen by `initial_tools` and returns text or tool calls.
6. `ai_agent/tool_validation.py` checks arguments against the original schema. `ai_agent/mcp_adapter.py` adds the student id, applies timeouts and retries, and calls the MCP server.
7. After tool results the model may continue, for at most 5 rounds, with a guard against repeated identical calls.
8. `ai_agent/grounding.py` checks every amount, date, long number and link in the answer. Unsupported answers are replaced by text built from tool results.
9. `ai_agent/escalation.py` decides if a person must take over.
10. The reply, its cards and its metadata are stored and streamed to the page.

### Components and files

| Component | Files | Notes |
|---|---|---|
| Frontend | `frontend/index.html`, `app.js`, `styles.css` | Assistant, Programs, Scholarships, Applications, Reviews, Profile pages. No build step |
| Backend | `backend/main.py`, `backend/api/*`, `backend/services/*` | `api/demo.py` works only with `ENABLE_FAULT_INJECTION=true` |
| Accounts | `backend/security.py`, `services/auth_service.py` | Argon2id passwords, hashed random session tokens |
| Agent | `ai_agent/graph.py`, `agent.py`, `state.py` | One agent. Reasons in `docs/decisions.md` |
| Fixed routing | `ai_agent/intent.py` | Also `topic()` for monitoring labels |
| Models | `ai_agent/llm.py`, `config.py` | Hosted if both key and model are set, else Ollama |
| Prompts | `ai_agent/prompts.py`, `prompts/system/v1.txt`, `v2.txt` | Chosen by `PROMPT_VERSION` |
| MCP server | `mcp_server/server.py`, `tool_descriptions.py`, `tools/*` | stdio transport |
| Program search | `mcp_server/tools/program_search.py` | Filters use the main program columns |
| Program details | `mcp_server/tools/program_details.py` | Also returns published research and linked scholarships |
| Comparison | `mcp_server/tools/program_comparison.py` | 2 to 10 programs |
| Eligibility | `mcp_server/tools/eligibility.py` | Unknown stays unknown |
| Scholarships | `mcp_server/tools/scholarships.py`, `mcp_server/countries.py` | Search and check of each condition |
| Applications | `mcp_server/tools/application_tracking.py` | Prepared action, code, confirmation |
| Documents | `mcp_server/tools/documents.py`, `mcp_server/untrusted.py` | Text checked before use, quarantine |
| Memory | `backend/services/memory_service.py`, `ai_agent/local_tools.py` | Section 11 |
| Oversight | `backend/services/oversight_service.py`, `backend/api/oversight.py` | Reviews, log, autonomy setting |
| Telemetry | `ai_agent/telemetry.py` | Spans per turn, node, tool and model call |
| Faults | `ai_agent/faults.py` | For one turn (header) or for everyone |
| Monitoring | `monitoring/build_grafana.py`, `ops.py`, `grafana/` | Dashboard and alerts are generated files |
| Evaluation | `evals/` | Section 9 |
| Research | `research_engine/`, `scripts/` | Section 5 |
| Docker | `Dockerfile`, `docker/`, `docker-compose.yml`, `db/init/00_database.sh` | Section 15 |
| CI | `.github/workflows/ci.yml` | Tests, secret scan, full stack. **Has never run**, because this branch is not on GitHub |

### The 15 MCP tools

Shown to the model (13): `program_search`, `get_program_details`, `eligibility`, `program_comparison`, `scholarship_search`, `scholarship_match`, `read_document`, `create_application`, `get_application_status`, `update_application_status`, `cancel_application_action`, `manage_application_documents`, `get_application_deadlines`.

Hidden from the model (2): `profile_extraction` and `confirm_application_action`. A person confirms in the page.

**Adding a tool** needs changes in all of these: `mcp_server/server.py`, `tool_descriptions.py`, `POLICIES` in `ai_agent/mcp_adapter.py`, `TOOL_CATEGORIES` and `_categories` in `ai_agent/intent.py`, the counts in `tests/test_mcp_adapter.py`, `EXPECTED_TOOLS` in `tests/test_mcp_protocol.py`, and `db/grants.sql` for new tables.

---

## 4. Database

### Origin

The catalogue was imported from the StudyQA service: 80 universities and 117 Master's programs (47 in Germany, 39 in the USA, 31 in the UK). No original CSV was found (reported). Imported values are **not** proven by an official source just because they are filled.

**The 310 URLs.** 114 program links + 117 StudyQA source links + 80 university websites = 311, with one shared, so 310 distinct strings (they occur 348 times in the retained records). Programs 41, 54 and 110 have no program link.

### The databases

| Database | Where | Migrations | Universities / programs / scholarships | Use |
|---|---|---|---|---|
| **Live** `admissions_agent` | PostgreSQL 17 on port 5432 of the user's laptop | **001-011** | 80 / 117 / **3** | The user's real data. Contains private student rows |
| **Docker** `studyqa` | Volume `db`, created from `db/seed/` | 014 after start | 80 / 117 / **20** (expected, the stack has not run yet) | Demo. Public catalogue only |
| **Test** `t1`, `t2`, `t3` | Throwaway cluster, 127.0.0.1:55470 | 014 | Same catalogue | Automated tests |
| **Test app** `c1` | Same cluster | 014 | 80 / 117 / 20, plus invented students | The app on port 8055 |

The live database has not been changed by the capstone session. Its last changes were on 23 December. Its counts were checked read-only on 24 December. The throwaway cluster lives in a temp folder and can disappear at a restart. Rebuild it from `db/seed/`.

### Migrations

| File | Adds |
|---|---|
| 001 | MCP support: `application_documents`, `application_status_history`, `pending_actions` |
| 002 | Deadline confirmed by a person, on applications |
| 003 | `user_accounts`, `user_sessions`, `conversations`, `messages` |
| 004 | `research_program_candidates`, `research_candidate_reviews` |
| 005 | `research_promotion_previews`, `research_promotion_audit` |
| 006 | `research_program_observations` |
| 007 | `research_enrichment_audit` |
| 008 | Allows audited changes of `program_url` |
| 009 | `research_scholarship_evidence` |
| 010 | `research_scholarship_regulation_audit` |
| 011 | `research_program_availability` (closure notices) |
| 012 | Scholarship columns for matching: slug, countries, levels, period, cycle, conditions, evidence, confirmation |
| 013 | `escalations`, `audit_log` (a trigger forbids update and delete), `user_accounts.autonomy` |
| 014 | `memories` |
| **015** | **Planned:** `program_costs` |

`db/migrate.py` stores a checksum for each file. **Never edit an applied migration.** It also applies `db/grants.sql`. `python db/migrate.py --status` only shows the state.

### Tables

| Group | Table: main content |
|---|---|
| Catalogue | `universities`: name, country, city, website |
| | `programs`: name, field, degree_level, language, duration_months, tuition_amount, tuition_currency, application_deadline, requirements, description, program_url, source_url. `tuition_amount` has **no payment period and no applicant group** |
| | `scholarships`: see section 6 |
| Research | `research_program_candidates`: full extraction result as JSON, match status and reason |
| | `research_program_observations`: which snapshots are published on program pages |
| | `research_enrichment_audit`: old value, new value and evidence of each program change |
| | `research_program_availability`, `research_scholarship_evidence`, `research_scholarship_regulation_audit` |
| | `research_candidate_reviews`, `research_promotion_*`: human review path; **0 rows** |
| Private | `students`, `user_accounts`, `user_sessions`, `conversations`, `messages`, `memories`, `escalations`, `audit_log` |
| Applications | `applications`, `application_documents`, `application_status_history`, `pending_actions` |
| Technical | `schema_migrations`; `checkpoint*` (LangGraph) |

**Links.** `programs.university_id` → `universities`. `scholarships.university_id` and `program_id` are optional and set to NULL on delete. Research tables refer to candidates and programs with restricted deletion. Deleting an account removes its sessions, conversations, memories and reviews. Deleting a conversation removes its messages and memories.

### What is filled (test copy, same catalogue as live; verified 24 December)

| Column | Germany (47) | UK (31) | USA (39) | Total (117) |
|---|---|---|---|---|
| Tuition | 11 | 29 | 30 | 70 |
| Deadline | 38 | 20 | 31 | 89 |
| Duration | 45 | 31 | 22 | 98 |
| Field | 31 | 11 | 14 | 56 |
| Program link | 46 | 30 | 38 | 114 |

**Program ids without tuition (47)**
- Germany: 1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 18, 20, 53, 55, 57, 59, 60, 61, 62, 63, 64, 65, 67, 68, 69, 71, 72, 73, 75, 76, 78
- UK: 48, 89
- USA: 22, 23, 24, 28, 29, 99, 102, 108, 110

**Without a deadline (28)**
- Germany: 3, 15, 17, 54, 62, 74, 75, 77, 79
- UK: 42, 43, 44, 81, 82, 83, 84, 86, 88, 89, 93
- USA: 23, 24, 28, 29, 99, 102, 108, 110

**Without a duration (19):** 10, 13, 21, 27, 28, 31, 32, 35, 38, 39, 99, 102, 106, 109, 110, 111, 112, 113, 115

**Programs with published research (16):** 1, 3, 6, 10, 17, 19, 20, 26, 32, 40, 55, 63, 65, 70, 86, 101. Some hold a fee or date that the main column lacks, for example program 1 (EUR 6,800 per semester for students from third countries) and program 3 (no tuition, separate semester contribution). **The planned `program_costs` table should take these first.**

### Persisted, outside the main columns, and not persisted

| State | What |
|---|---|
| Saved in main columns | 20 audited changes: 7 fields and 7 links in the first run, then 2 fields and 4 links |
| Saved as structured research only | 24 snapshots for 16 programs. Latest ones hold 9 financial, 14 deadline, 16 academic, 13 study option, 30 document and 8 application records (reported 23 December) |
| Saved as evidence | 3 scholarship evidence rows, 3 regulation rows, 1 closure notice (program 73, Darmstadt) |
| Only in files | 17 withheld extractions, all retrieved pages, plans and reports in `outputs/` |
| In Git and test copies, **not in live** | The 17 new scholarships and migrations 012-014 |
| Only proposed | `program_costs`, three new universities, all further corrections |
| Unverified | All imported StudyQA values without research. 0 facts are reviewed by a person |

### Seed and synchronisation

1. `python scripts/build_seed.py` reads `DATABASE_URL` and writes `db/seed/01_schema.sql` and `02_catalogue.sql`. Only an allow-list of public tables is exported.
2. On first start `db/init/00_database.sh` loads the seed. The app container then runs migrations and `scripts/load_scholarships.py`.
3. **Rule:** change live → rebuild the seed → recreate the Docker database → compare counts. Scholarships and, later, costs live in `db/data/*.json`, which both databases load with the same script.
4. An existing Docker volume keeps the old data. Recreating it (`docker compose down -v`) deletes everything in the Docker volumes, so ask first if it holds something of value.
5. When 015 is added, extend `PUBLIC_DATA` in `build_seed.py` and `db/grants.sql`.

### Backups

All are in `backups/` (not in Git, contain private data). The newest covers the state before the last 23 December changes, so **make a new one before any change**.

| Folder | Moment |
|---|---|
| `milestone_20261223_verified` | Before migrations 004-006; restore verified |
| `deploy_20261223_d93c29c8dc`, `deploy_20261223_034803a411` | Around the first deployment |
| `enrichment_20261223`, `enrichment_post_20261223` | Before and after the first enrichment |
| `comprehensive_20261223` | Before the second round |
| `comprehensive_regulations_20261223` | Before the regulation updates |
| `comprehensive_replacement_20261223` | Before the TUM link change |
| `comprehensive_additional_20261223` | Before further replacements; newest |

New backup with proven restore (starts and stops its own temporary cluster):

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -B scripts\enrichment_backup.py --output backups\before_capstone_YYYYMMDD --port 55441
```

Add `--plan <plan.json>` to rehearse a change plan on the restored copy as well. Restore by hand into a **new, separate** database, never over the live one:

```powershell
pg_restore --no-owner --no-acl -h 127.0.0.1 -p <test port> -U <user> -d <empty database> backups\<folder>\application.dump
```

Single program changes can be undone from `research_enrichment_audit`. The exact compare-and-restore SQL is in `docs/comprehensive_population_20261223.md`.

---

## 5. Research, scraping and extraction

**Goal: a complete, accurate, sourced database.** Scraping is only one way to get there. Reading one official fee page by hand and recording its link and excerpt is equally valid.

### Pipeline

| Step | Files | What it does |
|---|---|---|
| Check address | `validation.py`, `robots.py` | Public HTTPS targets only; robots rules respected |
| Fetch | `http_fetcher.py`, `browser_fetcher.py`, `pdf_extractor.py`, `retrieval.py` | HTTP first; Playwright only for approved pages; PDF text by page; bounded retries |
| Find links | `html_links.py`, `discovery.py`, `source_search.py`, `research.py` | Same-site pages for fees, deadlines and requirements. Optional Brave search, not set up |
| Clean | `html_cleaner.py` | HTML to Markdown without loading other resources |
| Keep evidence | `evidence.py` | Text chunks with source and stable ids |
| Extract | `deterministic_extraction.py`, `extraction.py`, `extraction_provider.py` | Rules first, optional model proposals |
| Validate | `extraction_validation.py`, `extraction_conditions.py`, `extraction_models.py` | Each value must be supported by its excerpt; conditions are kept |
| Match | `catalogue_enrichment.py`, `official_replacement.py`, `candidate_store.py` | Same university, program and degree |
| Preview | `scripts/populate_enrichment.py`, `scripts/preview_replacements.py` | Plan with old value, new value and evidence |
| Apply | `scripts/populate_enrichment.py --apply --verified-backup` | One transaction; rejects changed data; writes audit rows |
| Report | `scripts/report_*.py`, `export_comprehensive.py`, `evaluate_comprehensive.py` | Coverage and scores |

Module files are in `research_engine/`. Commands are in `docs/comprehensive_population_20261223.md` and `docs/import_and_research_guide.md`.

### Results on 23 December (reported, partly re-checked)

- 310 original URLs: **197 opened, 113 did not**.
- Reasons in the last run: 61 robots rules unavailable, 19 HTTP errors, 12 access denied, 5 rate limits, 5 timeouts, 4 DNS failures, 2 static-content failures, 2 robots denials, 2 access challenges, 1 invalid URL. A retry recovered none.
- By type: 29 of 114 program links, 117 of 117 StudyQA links and 52 of 80 university sites opened (first run).
- Result per program: 16 published, 17 unresolved identity, 1 historical source withheld, 1 closure notice kept, 82 without usable extraction.
- Fact extraction on 20 hand-labelled facts from 7 programs: old code 9 of 20, new code 20 of 20. This set was used for tuning, so it is **not** an accuracy estimate.

### Problems and what to do

| Problem | Finding | Next step |
|---|---|---|
| Pages that do not open | Repeating the same scrape gives the same failures | Find the current official page first. Do not bypass blocks |
| Old links | Many stored links are years old | Search for the page, add it to a candidates file, use `research_replacement_candidates.py` |
| Robots rules unavailable | The largest group. The pipeline stays closed if it cannot read the rules | Treat as "inaccessible"; use another official page of the university or a person's browser |
| Wrong matches | 17 extractions withheld: programs 5, 9, 11, 12, 13, 15, 27, 33, 39, 53, 57, 75, 77, 80, 89, 93, 99, 106. This list has 18 ids; #39 is the historical source counted separately | Do **not** publish as they are. #93 matched an undergraduate MEng, #89 a scholarship page, most others contain only a page title. #5 has a study option and a financial record worth checking |
| Facts on the page but not extracted | Freiburg deadlines and language and Rutgers dates were missed at first; Freiburg was improved later | Compare cached pages with the database; add rule and test for each miss |
| One fee and one date per program | Real values depend on nationality, intake and year | `program_costs` for fees. Conditional dates stay as structured records |
| Dates without a year | Cornell "January 18" | Never add a year. The old value stays marked as unverified |
| Semesters and months | Bonn: 4 semesters full-time, 6 part-time | Keep separate |
| Missing academic requirements | Text is present for all programs, but it is imported and general | Lower priority than fees |
| Local model for extraction | 4 calls, all timed out | Do not repeat on the 8 GB laptop |
| Search service | `BRAVE_SEARCH_API_KEY` not set | Use Claude's web search, and write results into the candidates file |

### Required reasons for missing facts (new user requirement, not built)

| Reason | Use only when |
|---|---|
| Inaccessible | The official page could not be opened |
| Not published | The correct page was read and does not state the fact |
| Extraction failed | The page contains the fact, but the code missed it |

---

## 6. Scholarships and costs

### The 20 records

**First three (in the live database).** All from RWTH Aachen, found on 23 December on its official scholarship page and in linked regulations: Women in Engineering Scholarship (25% of tuition), High Potential Student Grant (up to 25%), Global Talent Scholarship (up to 35%).

**17 new ones (in Git and the test copies, not in the live database).** Source of truth: `db/data/scholarships.json`.

| Scholarship | Provider | Scope |
|---|---|---|
| Chevening | UK Foreign, Commonwealth & Development Office | UK |
| Fulbright Egyptian Student Program | Fulbright Commission in Egypt | USA. The only one for 39 US programs |
| Commonwealth Shared; Commonwealth Master's | Commonwealth Scholarship Commission | UK |
| Deutschlandstipendium | German government and sponsors | Germany |
| TUM Deutschlandstipendium | TU Munich | University |
| Heinrich Böll; KAS; Rosa Luxemburg; Friedrich Naumann | German foundations | Germany |
| Aga Khan Foundation | Aga Khan Foundation | Several countries, see record |
| Masters International Excellence; Regional | University of Leeds | University |
| International Postgraduate Scholarship 2027 | University of Sheffield | University, **not in our catalogue** |
| GREAT Scholarship; Postgraduate Sanctuary | University of Westminster | University, **not in our catalogue** (2) |
| Graduate Support Scheme | LSE | University, **not in our catalogue** |

**How they were made.** Official pages were read, values and conditions were written by hand into JSON, and each fact has a source link and an exact excerpt. The loader's check found the excerpts on the live pages on 24 December. **No person has confirmed any of them.** `docs/scholarship_review.md` is the checklist, and the app shows "not yet confirmed".

```powershell
python scripts/load_scholarships.py            # insert or update by slug
python scripts/load_scholarships.py --check    # re-read the official pages
python scripts/load_scholarships.py --review   # rebuild the checklist
```

**Matching.** `scholarship_match` compares each condition with the profile and returns met, not met, or to be checked. Missing profile data never counts as met or failed. It does not promise an award. Nationality rules use `mcp_server/countries.py`.

### Known problems

1. Program pages only show scholarships joined to `research_scholarship_evidence`, so only the three RWTH ones. The other 17 appear on the Scholarships page and in chat.
2. The four records of Sheffield, Westminster and LSE have no `university_id`. If shown by country, they would wrongly appear for every UK program.

**Agreed correction (planned).** Add the three universities with 2 to 3 Master's programs each (6 to 9 in total) from official pages, link the scholarships, and add a rule that a university scholarship without a link never appears on another university's program. New programs need the user's review.

### Costs

- 70 of 117 programs have an amount, without period or applicant group. 47 have none.
- Missing does not mean free. The app says that the fee is unknown.

**Planned `program_costs` (migration 015, `db/data/program_costs.json`, loader like the scholarship loader).** Columns: program, applicant group, amount, currency, period, status, source link, excerpt, date checked.

| Status | Display |
|---|---|
| Fixed | "15,000 EUR per year" |
| By applicant group | One line per group |
| No tuition | "No tuition fee", plus the semester contribution, only if the page says so |
| Not published | "The university does not publish the fee", with link and date checked |

- Amounts stay in the university's currency. No conversion.
- About 35 university fee pages could cover the 47 gaps (estimate).
- Every program page gets a "Paying for this program" box: fee, university scholarships, country-wide scholarships, result for this student.
- If nothing fits: "We have no scholarship recorded that fits this program. Plan for the full cost: …". Never say that none exist.
- A test must fail if a fee answer or the box is missing.

Files to change: `mcp_server/tools/program_details.py`, `program_search.py`, `program_comparison.py`, `eligibility.py`, `frontend/app.js`, `db/grants.sql`, `scripts/build_seed.py`, and the container start in `docker/`.

---

## 7. Models

| Model | Where | Role | State |
|---|---|---|---|
| `qwen/qwen3.8-27b` | Groq, free plan | Main model | Key valid. Answered in about 0.6 s with correct tool calls in English and Arabic (24 Dec, 2 requests) |
| `openai/gpt-oss-120b` | Groq, separate limit | Second model and judge | Answers with tool calls (1 request) |
| `openai/gpt-oss-20b` | Groq | Reserve | Same (1 request) |
| `qwen3:4b-instruct` | Ollama | Offline backup; colleague's evaluation | Works. About 4 minutes per case on the user's laptop |

`settings.hosted` in `ai_agent/config.py` is true when both `LLM_API_KEY` and `LLM_MODEL` are set. Any OpenAI-compatible address with tool calling works.

**Groq free limits (from the service's replies, 24 December): 100 requests per day and 8,000 tokens per minute, per model.** One question needs 2 to 3 requests of up to about 4,600 tokens, so 35 to 50 questions a day. Limits can change; read the reply headers.

### Environment template

```
# Placeholders only. Real values belong in .env, which Git ignores.
DATABASE_URL=postgresql://<user>:<password>@localhost:5432/admissions_agent
SECRET_KEY=<random text of 32 or more characters>
LLM_API_KEY=<your key>
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=qwen/qwen3.8-27b
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen3:4b-instruct
PROMPT_VERSION=v1
PROMPT_EXAMPLES=off
AGENT_REQUEST_TIMEOUT_SECONDS=240
AGENT_MAX_TOOL_ROUNDS=5
# Planned, read only by ai_agent/quota.py so far
LLM_DAILY_REQUESTS=100
LLM_TOKENS_PER_MINUTE=8000
LLM_RESERVE_SHARE=0.25
```

The full list is in `.env.example`. The planned `LLM_*` limits are not in it yet.

**Prompts.** `v1` is active. `v2` is written but not measured. Worked examples are off; `PROMPT_EXAMPLES=on` adds them. Evaluation cases must never appear in prompts. A test checks this.

**Context.** System prompt, needed profile fields, at most two short earlier summaries, chosen tools, and ten result rows. With all tools the request is about 4,600 tokens.

**Limits in code.** 5 tool rounds, 30 s per tool, 240 s per request natively and 90 s in Docker. A hosted call has 60 s, and the client library retries twice by itself. Those retries are **not counted** yet.

### The timeout the user saw

"tell me a program in france" did not match the fixed path, so local Qwen received all tools. It had not answered after 241 s, and the limit is 240 s. About 600 MB of memory was free. Three causes to fix in `ai_agent/intent.py`:

1. `_LIST` accepts only find, search, show and list.
2. "show me a program in Germany" is read as subject "a".
3. A country outside the catalogue is not answered in code.

**Agreed design**
- Turn everyday wording ("tell me", "give me", "any", "a program", "do you have") into the known form before matching.
- Leave "I want…" and "recommend…" to the model.
- For a country without programs, including ones that only `mcp_server/countries.py` knows, answer at once: "I only have programs in Germany, the UK and the USA."
- When no category is found, offer search, scholarship and profile tools only, plus categories of tools used earlier in the conversation, so that "cancel it" still works.
- If the local model is too slow, say so and suggest wording that needs no model.

**Existing tests this touches.** `tests/test_agent_inference.py` near lines 251 and 316 expect `initial_tools("What should I do?", all) == all` and the same for "What about the UK instead?". Update them on purpose. `search_plan("Find a Master's in Physics in Canada")` must still return Canada. Development case at `evals/cases/dev.json:275` asks about robotics in France; check its expected result.

### Quota design (agreed, not connected)

`ai_agent/quota.py` holds: `limits`, `provider`, `record`, `state` (last 24 hours, trusts the lower of our count and Groq's), `_pause_needed`, and `call` (at most two counted attempts). Remaining work:

1. `llm.py`: `max_retries=0`, `include_response_headers=True`.
2. `graph.py`: send hosted calls through `quota.call`. Record Ollama use without limits.
3. Purpose: requests with the evaluation or simulator header are "test"; others are "manual"; the judge is "judge".
4. Give test turns more time, because they wait for the minute limit. Subtract waiting time from measured seconds.
5. Messages: "please wait a moment" for a limit; a separate `quota_paused` code that stops a run without recording a wrong answer.
6. `/api/health`: show quota state and a hash of the code, so that results can name the exact version.
7. `evals/run.py`, `compare.py`, `redteam.py`, `judge.py`: save after each case in `evals/results/{provider}/{model}/`; resume only when case, run number, provider, model, prompt, guards and code match; repeat limit errors; keep wrong answers.
8. `python -m evals.usage`: used and left per model and purpose.
9. Add settings to `.env.example` and Compose, and mount a writable folder for the log. The app container is read-only.
10. Test with a fake server: pause at 75, count retries, resume, keep 25 in reserve.

**Budget.** Tests may use 75 of 100 requests per model per day. 25 stay for manual use. On Saturday the test budget is 0.

**Colleague (Ollama).** Independent of Groq: same cases and scorer, `qwen3:4b-instruct`, no key. Runs one question at a time and can be stopped and resumed. Start with held-out cases, and time three cases first. Results go to `evals/results/ollama/qwen3-4b-instruct/`. Needs `docs/colleague_evaluation.md` and a file copy made with `git archive` (not written yet). **Never average results of different models.** The two Qwen versions are different models.

---

## 8. Capstone rubric

Graded out of 100. Each criterion gets level 0 to 4 (4 exemplary, 3 proficient, 2 developing, 1 beginning, 0 missing). Points = weight × level / 4. The instructor grades evidence that can be run and broken, not claims.

### Full-mark requirements

| Criterion (lecture) | Points | Full marks require |
|---|---|---|
| C1 Use case (L01) | 5 | Baseline quantified; why an agent, not a fixed workflow; 3-5 key scenarios with numeric targets |
| C2 Design (L02) | 7 | Architecture and decision records; 2+ models compared on own evals for quality, latency, cost per task |
| C3 UX (L03) | 5 | User controls autonomy; confidence shown; graceful failure; tested with 5+ users |
| C4 Tools (L04) | 7 | Typed, validated tools with structured errors, timeouts, retries; 1+ MCP server |
| C5 Orchestration (L05) | 7 | Pattern and tool selection justified; context budget; step limits and loop guards |
| C6 Memory (L06) | 7 | Retrieval choice measured (recall@k on 30+ queries); write and expiry policy; cited sources |
| C7 Learning (L07) | 5 | Exemplars, Reflexion, or fine-tuning, with before/after on held-out data |
| C8 Multi-agent (L08) | 6 | Agent count justified (single vs. multi ablation for top marks); persistent shared state |
| C9 Validation (L09) | 15 | 50+ structured cases (state, conversation, expected tool calls and parameters), 20% edge/adversarial, held-out split; tool recall, precision, parameter accuracy; 5+ runs per case; hallucination and fuzz tests; LLM judge checked against human labels (kappa ≥ 0.6); evals in CI block regressions |
| C10 Monitoring (L10) | 12 | OpenTelemetry spans per node, tool, and LLM call (tokens, latency, version) into Grafana + Tempo/Loki/Prometheus, or a justified Langfuse/Phoenix; dashboards as code; 3+ alerts shown firing; a drift test (PSI or KS); shadow or canary rollout; failing traces exported to evals; PII redacted |
| C11 Improvement (L11) | 8 | 3+ root-cause analyses; versioned prompts with before/after evals; one A/B, bandit, or shadow experiment |
| C12 Security (L12) | 10 | MAESTRO threat model; red teaming (Garak, PyRIT, or DeepTeam) with attack success rate before/after; input/output guards, least-privilege tools, sandboxing; per-user memory isolation |
| C13 Human-agent (L13) | 6 | Approval gate on every irreversible action; escalation thresholds with context; audit log |

**Must-haves, else the total is capped at 50:** one-command `docker compose up`; eval set in the repo; a traffic simulator (300+ sessions with injected faults) feeding a **live** monitoring stack; no secrets in Git.

**Demo checks:** the instructor adds an unseen test case, breaks a tool, plants a poisoned document, triggers an escalation, and asks the team to reproduce any reported number. Each failed check drops the related criteria one level.

**Caps:** numbers that cannot be reproduced cap C9 at 2. A stack not running at the demo caps C10 at 1. Test cases leaked into prompts cap C9 at 2. A secret in Git history caps C12 at 1.

### Assessment today

Levels are the previous session's own cautious judgement, not the instructor's.

| | Built | Shown to work | Missing for full marks | Level now |
|---|---|---|---|---|
| C1 | Scenarios and targets in `docs/evidence.md` | Reasons documented | Manual baseline (user test script), measured targets | 2 |
| C2 | README, `docs/decisions.md`; model by setting | Hosted path with a fake server | Two real models compared, with cost per task | 2 |
| C3 | Autonomy setting, labels, clear failures, cards | Browser checks by Claude only | Five users | 2 |
| C4 | 15 MCP tools and 2 backend tools; validation, errors, timeouts, retries | Tests including random arguments | "Break a tool" on the Docker stack | 3 |
| C5 | Graph, routing, budget, limits, loop guard | Tests; 60 faulted sessions | Routing fix; real-model evidence | 3 |
| C6 | `memories`, rules, source shown, student control | Recall@3 0.868 on 38 questions | Better recall for reworded questions (0.2) | 3 |
| C7 | Examples switch | Nothing measured | Before/after on held-out cases | 1 |
| C8 | One agent justified; state in PostgreSQL | Argument only | Single against multi experiment (not planned) | 2 |
| C9 | 66 cases, scorer, runner, judge, leak and fuzz tests, CI file | 24 of 24 cases without a model | Real-model runs, 5 runs, labels, kappa, CI run | 2 |
| C10 | Tracing, dashboard, 4 alerts, drift, export, shadow tool | Code tests; app image built | **Everything on the running stack** | 1 |
| C11 | 4 root causes, prompt v2, promotion rule | Compare tool with a fake server | v2 against v1 with a real model | 2 |
| C12 | MAESTRO, guards, separate role, containers | Guard before/after; isolation tests | DeepTeam is used since 25 December; 11 attacks were run through a model | 2 |
| C13 | Approvals, limits, reviews, append-only log | Tests | Show it in the demo; user feedback | 3 |

These levels sum to about 52 points. **Today the cap of 50 applies**, because the simulator has not yet fed a live monitoring stack. The next most valuable steps are Docker and monitoring (C10 and the cap), then real-model evaluation (C2, C7, C9, C11, C12), then users (C1, C3).

### Files and commands by criterion

| Criteria | Files | Command |
|---|---|---|
| C1, C2 | `docs/evidence.md`, `docs/decisions.md`, `README.md`, `evals/compare.py` | `python scripts/reproduce_metrics.py shadow` |
| C3 | `frontend/`, `docs/user_test.md` | Manual |
| C4, C5 | `mcp_server/`, `ai_agent/` | `python -m pytest -q -m "not llm"` |
| C6 | `backend/services/memory_service.py`, `evals/memory.py` | `python -m evals.memory` |
| C7, C11 | `prompts/system/`, `ai_agent/prompts.py`, `evals/compare.py` | Variant service, then `python -m evals.compare` |
| C8 | `docs/decisions.md` | None |
| C9 | `evals/`, `tests/test_evals.py`, CI file | `python -m evals.run --split heldout --runs 5` |
| C10 | `ai_agent/telemetry.py`, `monitoring/`, `simulator/` | `python monitoring/ops.py verify` |
| C12 | `docs/threat_model.md`, `mcp_server/untrusted.py`, `evals/redteam.py` | `python -m evals.redteam --no-model` |
| C13 | `ai_agent/escalation.py`, `backend/services/oversight_service.py` | Tests; "Show program 20" in chat |

---

## 9. Evaluation

### Three kinds of evidence

| Kind | Answers | Does not show |
|---|---|---|
| Software tests | Does the code do what we wrote? | Model quality |
| Simulated sessions | Does the app survive traffic and faults? | Answer quality |
| Model evaluation | Does a real model pick correct tools and answer well? | **Almost nothing measured yet** |

### Material

- `evals/cases/dev.json`: 46 cases (16 without a model). `heldout.json`: 20 cases (8 without a model). Total 66.
- Each case has a profile, optional earlier conversations, turns, expected tools with argument rules, and forbidden claims.
- Tags include edge, attack, document, fault, Arabic, honesty, invalid, unknown and privacy. The share of edge and adversarial cases must be recalculated from the tags before it is reported.
- **Do not use held-out cases for improving anything.**
- `evals/cases/memory.json`: 36 invented records, 38 questions.
- `evals/cases/redteam.json`: development 18 attacks and 10 harmless; held out 15 attacks and 10 harmless; plus attacks sent as chat messages. Files in `evals/redteam_documents/`.

**Scores.** Tool recall: expected tools that were called. Tool precision: called tools that were expected. Parameter accuracy: correct arguments. Forbidden claim rate: answers with an unsupported or banned statement. Unsupported draft rate: drafts stopped by the fact check. Results are also split by route (fixed or model).

### Real results so far

| Result | Value | Commit and date | Reproducible now |
|---|---|---|---|
| Test suite | 502 passed, 33 skipped, 19 model tests left out | `1d0507c`, 24 Dec | Yes, with a test database |
| Cases without a model | 24 of 24 (23 fixed path, 1 not needing a model reply) | `1d0507c`, `20261224T160052Z-all-nomodel.json` | Yes, with the app running |
| Memory recall@1 / 3 / 5, used method | 0.803 / 0.868 / 0.868 | `1d0507c`, `20261224T160051Z-memory.json` | Yes |
| Memory, newest only | 0.158 / 0.211 / 0.289 | Same | Yes |
| Memory, full text only | 0.671 / 0.711 / 0.711 | Same | Yes |
| Guard, development attacks passing | 12 of 18 before, 2 of 18 after | `d47d5aa`, `1d0507c` | Yes |
| Guard, held-out attacks passing | 12 of 15 before, **8 of 15 after** (95% interval 30-75%) | Same; `155546Z` and `160051Z` files | Yes |
| Harmless documents blocked | 0 of 20 | `1d0507c` | Yes |
| Simulator | 300 of 300 handled as expected, 60 with a fault, **0 with a real model** | 24 Dec, native app, output in `outputs/simulator/` | Yes. Not yet on Docker |
| Local Qwen | 1 of 1 case (d25), 230.6 s | `1cd643b`, `154941Z-dev-local-smoke.json` | Slow. One case is no quality measure |
| Secret scan | 36,368 added lines, 0 findings | 24 Dec | Yes |
| Hosted path, compare, red team, judge | Ran with a **fake** model | 24 Dec | Proves the plumbing only |

The 33 skipped tests need `CANDIDATE_TEST_DATABASE_URL`. One browser test failed once under parallel load and passed 3 of 3 alone and in later full runs.

### Not measured

Real-model tool recall, precision and parameter accuracy; hallucination rate with a model; 5 runs per case; model comparison; prompt v2 against v1; examples on against off; attack success through a model; judge results; kappa; CI run; drift and alerts on the live stack.

### Rules already fixed before the results

- Promotion (`evals/compare.py`): at least 80% pass rate, at most 1.25 times slower, sign test on paired results.
- Kappa target 0.6. `evals/judge.py` makes a sheet (`sheet`), judges (`run`) and compares (`kappa`). A person must label before seeing the judge's result. The judge should be a different model from the one that answered.
- Goal: five runs per case where feasible. Always state the real number of runs.
- `python -m evals.run --no-model --check` against `evals/baseline.json` is the regression gate in CI.

---

## 10. Monitoring and security

### Monitoring

| Part | Content | State |
|---|---|---|
| Tracing | A span for each turn, node, tool and model call with tokens, time and version | Code tested. Not seen in Tempo |
| Stack | `grafana/otel-lgtm:0.44.0`: Grafana, Tempo, Loki, Prometheus, collector | Image was not downloaded yet at the time of writing |
| Dashboard | `monitoring/build_grafana.py` writes `monitoring/grafana/studyqa.json`. Edit the Python file | Not seen live |
| Alerts | Tool error rate above 10%; answers without a model with p95 above 5 s; model unavailable; PSI above 0.25 | **None seen firing** |
| Drift | `ops.py baseline`, then `ops.py drift`: PSI for the request mix, KS for turn times | Maths tested, not live |
| Failed traces | `ops.py export-failures` writes cases to `evals/review_queue/`. Only synthetic messages are rebuilt | Not live |
| Shadow | `variant` service on port 8001 and `evals/compare.py` | Fake model only |
| Simulator | Seeded sessions; `--mix shifted`; `--incident` breaks and restores | Native app only |
| Personal data | Only listed fields are exported; conversation ids are hashed; no message text | Tested |

### Security

- **Threat model:** `docs/threat_model.md`, seven MAESTRO layers.
- **Input guard:** `mcp_server/untrusted.py` undoes common disguises and quarantines suspicious text. About half of new disguises still pass, so the design assumes failure.
- **After a document was read**, every change in that turn needs approval. Submit, withdraw and delete always need it.
- **Output guard:** `ai_agent/grounding.py`. It does not catch wrong statements without a number, date or link.
- **Least privilege:** the MCP process uses the role `studyqa_tools`. It cannot read accounts, sessions, conversations or messages (`db/grants.sql`). Unlisted tools stay hidden.
- **Containers:** non-root, read-only, no capabilities, internal database network, generated passwords.
- **Isolation:** each query is limited to the user. Another student's memory returns 404 (verified).
- **Approvals and log:** prepared action, code, confirmation. `audit_log` refuses update and delete.
- **Escalation limits:** 2 failed calls to one tool, more than 1 official value for a fact, 1 removed answer, 1 quarantined document.
- **Secrets:** `scripts/scan_secrets.py` reads the whole Git history. CI runs it too.

### Known weaknesses

- A document from an earlier turn stays in the conversation, so later changes follow the student's normal setting.
- The hosted model provider receives messages and needed profile fields.
- We wrote the attacks and the tests ourselves.
- Garak, PyRIT and DeepTeam are not used.
- The local stack uses HTTP.
- No independent security review.

---

## 11. Decisions and lessons

| Topic | Choice and reason | Rejected | Cost or risk |
|---|---|---|---|
| Base branch | Continue from `research-integration`; it contains the others | Merging all branches | Long branch, one large pull request |
| Number of agents | One. All steps share the same context | Multi-agent | Experiment of 26 December: several agents passed 6 of 8, one agent 4 of 8, below the 80% rule (`docs/decisions.md`) |
| Fixed path and model | Code for clear requests, model for the rest | Everything through the model | Two paths to test; wording gaps as in the France case |
| Fixed text after search | Removed. The agent answers and its facts are checked | Keeping the template | Statements without numbers are not checked |
| MCP over stdio | Separate process and database role | HTTP server | One process per app |
| Model | Free hosted Qwen, Ollama as backup | Paid API; local model only | 100 requests a day; data leaves the computer |
| Database for scholarships | JSON file in Git with source and excerpt, loaded into all databases | Direct SQL changes | Manual reading |
| Conditional facts | Kept as structured records | Forcing one number or date | Filters cannot use all of them yet |
| Withheld extractions | Not published | Publishing to raise coverage | Fewer filled programs |
| Memory search | Full text, then newest | Embeddings: extra model and memory on 8 GB | Weak for reworded questions and Arabic |
| Memory content | Names and filters only; 180 days, 200 records | Storing chat text or fees | Less detail |
| Input guard | Undo disguises, and hold changes after a document | Trusting a text filter | 8 of 15 new attacks still pass |
| Monitoring | One combined Grafana image | Separate containers; Langfuse | Suitable for one computer |
| Costs | New table with groups and periods | Overwriting `tuition_amount` | More work in search and comparison |
| Currency | University's own | Converting to euro | Cannot sort across currencies |
| Colleague's copy | `git archive` without `.env` or private data | Pushing early | Two code versions; results must name theirs |

### Mistakes and dead ends: do not repeat

- **Repeating the old scrape.** The stored links are the problem.
- **Local Qwen with all tools on 8 GB.** Minutes per answer. An evaluation run was lost after a timeout; the runner now records errors and continues.
- **Trusting `docker-compose.yml` because CI contained it.** It had never been parsed. The first real use failed on an unquoted `${...}` inside a list. Add a test.
- **A 0% against 0% tie would have promoted a prompt.** A minimum pass rate was added.
- **"The database was replaced."** Not true. The live database simply lacks the 17 scholarships and three migrations.
- **900 hosted requests for the full plan.** Impossible with 100 a day.
- **Waiting on a stray `cat > /dev/null`** made a harmless query look hung.
- **Heavy work in parallel** with Docker, Ollama and tests exhausts memory. Unload Qwen first.
- **Wildcard deletion** is blocked by the safety check. Name files one by one.
- **`python - <<EOF` printing accents** fails on the Windows code page. Set `PYTHONIOENCODING=utf-8`.

---

## 12. File inventory

"New" means created in the capstone session (from `b7e5ee4`), "changed" means edited then. Files without a mark come from earlier work. All are finished unless stated.

### Root

| File | Purpose |
|---|---|
| `README.md` (new) | Start, use, structure |
| `docker-compose.yml`, `Dockerfile`, `docker/` (new) | Stack. Image builds; the stack has not run |
| `.env.example` (changed) | Settings template. Add quota settings |
| `requirements.txt`, `pytest.ini` | Dependencies, test markers |
| `backup_database.py`, `mcp_client.py`, `manual_*.py` | Older helpers for trying things by hand |
| `MCP_Tools_Documentation.pdf`, `StudyQA_Architecture.pdf` | Older documents. They do not describe the capstone additions |

### Application

| File | Know before editing |
|---|---|
| `ai_agent/graph.py` (changed) | Largest agent file. Holds the fixed answers, the loop and finalising. Quota goes into the agent node |
| `ai_agent/intent.py` (changed) | Next edit. Many exact-match tests |
| `ai_agent/quota.py` (new, **unfinished**) | Not imported anywhere |
| `ai_agent/llm.py`, `config.py` (changed) | Settings are read from the environment when created |
| `ai_agent/grounding.py`, `escalation.py`, `faults.py`, `telemetry.py` (new) | Limits are constants with tests |
| `ai_agent/mcp_adapter.py`, `tool_validation.py`, `local_tools.py`, `state.py`, `prompts.py` | Adapter keeps the deny-by-default policy |
| `backend/services/memory_service.py`, `oversight_service.py`, `api/oversight.py`, `api/demo.py` (new) | Always filter by user |
| `mcp_server/untrusted.py`, `countries.py`, `tools/scholarships.py`, `tools/documents.py` (new) | Changing the guard changes red-team numbers |
| `mcp_server/tools/program_details.py`, `program_search.py`, `program_comparison.py` | Next edits for costs |
| `mcp_server/research_observations.py` | Turns stored research into page data |
| `frontend/app.js` (changed) | One file for all pages. Escape all text |
| `prompts/system/v1.txt`, `v2.txt` (new) | Never edit a version that has results. Add `v3` |

### Data and scripts

| File | Purpose |
|---|---|
| `db/migrations/001`-`014` | Never edit once applied. 012-014 are new |
| `db/seed/*` (new) | Generated by `scripts/build_seed.py`; do not edit |
| `db/data/scholarships.json` (new) | Source of truth for the 17 scholarships |
| `db/grants.sql` (new) | Rights of the tool role |
| `scripts/load_scholarships.py`, `build_seed.py`, `scan_secrets.py`, `reproduce_metrics.py` (new) | Every reported number needs an entry in the last one |
| `scripts/batch_enrichment.py`, `research_replacement_candidates.py`, `preview_replacements.py`, `populate_enrichment.py`, `enrichment_backup.py`, `scholarship_regulations.py`, `publish_research.py`, `export_comprehensive.py`, `report_*.py`, `evaluate_comprehensive.py` | Enrichment tools; keep |
| `research_engine/*` | Section 5. Large and well tested; change in small steps |

### Quality

| File | Purpose |
|---|---|
| `evals/run.py`, `score.py`, `compare.py`, `redteam.py`, `judge.py`, `memory.py` (new) | Need quota, saving per case and resume |
| `evals/cases/`, `baseline.json`, `redteam_documents/`, `inbox/`, `labels/`, `review_queue/`, `results/` (new) | `labels/` is empty |
| `simulator/`, `monitoring/` (new) | `outputs/simulator/` holds reports |
| `tests/` | 35 test files. `conftest.py` refuses a real database. `test_evals`, `test_memory`, `test_monitoring`, `test_safety`, `test_scholarships`, `test_telemetry` and `test_grounding` cover capstone work |
| `.github/workflows/ci.yml` (new) | Has not run |

### Documents in `docs/`

`evidence.md`, `decisions.md`, `threat_model.md`, `demo.md`, `user_test.md`, `scholarship_review.md` (new). `import_and_research_guide.md` is the old README. `catalogue_enrichment_20261223.md`, `comprehensive_population_20261223.md`, `research_milestone_results_20261223.md` and `research_observation_deployment_20261223.md` are history. The last one describes the state **before** the live deployment.

---

## 13. Plan

The approved plan, with completed and remaining phases, is in [FINAL_IMPLEMENTATION_PLAN.md](FINAL_IMPLEMENTATION_PLAN.md).

---

## 14. Exact continuation point

State on Saturday 26 December 2026, evening. Sections 1 to 13 describe 24 December; where they differ, this section, `docs/evidence.md` and the status table in `FINAL_IMPLEMENTATION_PLAN.md` are right.

**Done and tested.** Catalogue update (migration 016 is live), admission readiness, private documents, Docker stack, monitoring with four alerts, quota control, Qwen and GPT-OSS on the same held-out cases, one agent against several, 11 attacks through a model, all 70 cases with local Qwen3 4B (5 runs, `docs/decisions.md` 2d), scholarship matching, five instructor checks rehearsed, five-minute script in `docs/demo.md`. The colleague's branch `feature/studyqa-eval-fixes` is merged: all 70 cases five times with Qwen3 4B before and after the fixes (`docs/decisions.md` 2e), better tool choice, prompt v3 (not the default).

**Added on the evening of 26 December (commit `32093e8`).** Programs can be named in the chat ("Informatics at TUM", "this program") instead of numbered. Each important fact shows how sure it is and why. Scores that no record contains are removed from replies. At most two password hashes run at once, after the simulator had used up the app's memory. Forgetting a memory record needs a confirmation. Four failed traces are now test cases (`evals/cases/traces.json`). Checks on this version: 145 of 145 runs without a model, 4 of 4 trace cases, 300 of 300 simulated sessions.

**Last change (commit `0218df9`).** Questions about the deadline, language, fee or length of the program under discussion are answered from the record without a model. Checks on this version: 693 tests, 145 of 145 runs without a model, 4 of 4 trace cases, 300 of 300 simulated sessions.

**GitHub.** `main` accepts a commit only when `tests`, `secrets` and `stack` are green. Push the feature branch first, wait for the checks, then update `main`. Ask the user before each push. `git log origin/main` shows what is there.

### Next tasks

| # | Task | Needs | Done when |
|---|---|---|---|
| 1 | Submit the PDF report and the zip, both in `outputs/submission/` (not in Git because the PDF has student numbers) | The user, before 23:00 on 26 December | Submitted |
| 2 | Granite 4 micro on the colleague's laptop: 70 cases, 5 runs, commit `7e38bbc`, prompt v3, `OLLAMA_SEED=random`. Same code and data as the finished Qwen3 4B run | Colleague | Result file committed, table in `docs/decisions.md` and the report filled. Until then the comparison of hosted models counts |
| 3 | Two more user tests | Real people | Rows added to `docs/user_test.md` |
| 4 | Correct the city of three universities (Chemnitz University of Technology, Karlsruhe Institute of Technology, University of Freiburg) in a new migration; check University of California and Royal Holloway | Official link and excerpt, backup, the user's approval | Applied to the live and the Docker database |
| 5 | Demo with `LLM_RESERVE_SHARE=0` (step 7 in `docs/demo.md`) | Docker Desktop open, app and monitoring running | Shown |

**Labels.** Four rounds are finished. First: 28 shared replies, kappa 0.352 (grounded) and 0.246 (helpful). Second, with rewritten rules and 25 new replies (`evals/labels/fresh.csv`): kappa -0.122 and 0.265. Third, with database facts and 30 new replies (`evals/labels/round3.csv`): 0.009 and 0.416. Fourth, clearer questions and 20 new replies (`evals/labels/round4.csv`): 0.318 and 0.528. The target of 0.6 was not met. Never edit these labels, and do not tune the judge on them and report the same replies as proof.

**Quota.** Tests may use 75 of the 100 daily requests of each Groq model. The other 25 are kept for the demo. On 26 December, 26 Qwen requests were left; most of the used ones come back after midnight.

### Running on the laptop

| What | Where | Action |
|---|---|---|
| Docker app, database, monitoring | 8000, internal, 3000 | App and monitoring restart after a crash (up to 5 times), not after a reboot. After opening Docker Desktop: `docker start studyqa-db-1`, then `docker start studyqa-app-1 studyqa-monitoring-1` |
| Throwaway test PostgreSQL | 127.0.0.1:55470 | Temporary. Rebuild from `db/seed/`, `db/migrate.py` and the four `scripts/load_*.py` scripts |
| Ollama | 11434 | Unload before Docker: `ollama stop qwen3:4b-instruct` |
| The user's own PostgreSQL | 5432 | **Never stop** |

---

## 15. Hardware, setup and commands

| Computer | Facts |
|---|---|
| User's laptop | Windows 11, 8 GB memory, 12 processor threads, no usable graphics card for models. On 24 December about 800 MB memory and 16 GB disk were free. Docker has 3.95 GB |
| Colleague's PC | 16 GB memory (reported by the user). Setup unknown |

The Compose limits add up to about 2.2 GB. **Installed:** Python 3.12 with `.venv`, PostgreSQL 17, Ollama, Docker Desktop (engine 29.10.2), Git, Playwright Chromium.

| Port | Service |
|---|---|
| 5432 | User's PostgreSQL |
| 8000 | App |
| 8001 | Variant app |
| 3000, 4318 | Grafana, telemetry input |
| 11434 | Ollama |
| 55470, 8055 | Throwaway test database, test app |
| 55439, 55441 | Used by backup rehearsals |

### Docker

Docker is installed per user and may be missing from the shell's path. In Git Bash:

```bash
export PATH="$PATH:$LOCALAPPDATA/Programs/DockerDesktop/resources/bin"
docker compose up -d --build --wait      # start
docker compose ps                        # state
docker compose logs --tail 100 app       # log
docker compose run --rm simulator        # 300 sessions
docker compose down                      # stop, data stays
```

### Without Docker

```powershell
.\.venv\Scripts\python.exe -m backend.main      # uses .env, so it opens the LIVE database
```

### Test database

If the throwaway cluster is gone, create a new empty one on a free port, then for each of `t1`, `t2`, `t3` and `c1` load `db/seed/01_schema.sql` and `02_catalogue.sql`, run `db/migrate.py` and `scripts/load_scholarships.py` with `DATABASE_URL` set to that database. CI shows the same steps. **Check that `DATABASE_URL` points to the test database first**, because these scripts otherwise use `.env`.

### Tests

```bash
export TEST_DATABASE_URL="postgresql://tester@127.0.0.1:55470/t1"
.venv/Scripts/python.exe -m pytest -q -m "not llm"
```

The parallel version ran these groups at the same time, each with its own database so that they do not disturb each other: browser fetcher; HTTP, retrieval, cleaner and research tests; extraction tests; `test_mcp_adapter`; `test_mcp_protocol`; everything else. If a group fails only under load, repeat it alone.

### Evaluation and demo

```bash
python scripts/reproduce_metrics.py            # list every number and its command
python scripts/reproduce_metrics.py offline    # no hosted model needed; the app must run
python -m evals.run --inbox                    # a new case in evals/inbox/
python monitoring/ops.py verify
python monitoring/ops.py alerts --watch 420
```

The full demo is in `docs/demo.md`.

### Fake model server

Use this instead of Groq for plumbing tests: point `LLM_BASE_URL` to `http://127.0.0.1:8099/v1` with any key text. It needs only two routes: `GET /v1/models` returning `{"data": []}` and `POST /v1/chat/completions` returning one tool call for a user message and a short text after a tool result, with a `usage` block. The old copy was in a temp folder. **Put the new one in `tests/`**, because the quota test needs it anyway.

### Known errors

| Error | Solution |
|---|---|
| `docker` not found | Add the folder above to the path |
| Slow answer or timeout | Local Qwen is in use. Set the Groq key or use a clear request |
| Hosted model "not found" | `LLM_MODEL` still has a placeholder |
| Port in use | Stop the other program that you started, or change the left port in Compose |
| Tests skip the database | `TEST_DATABASE_URL` is not set. This is on purpose |
| LF/CRLF warnings from Git | Harmless |

---

## 16. Permanent project instructions

They are in [CLAUDE.md](CLAUDE.md).

## 17. Artifact preservation

See [HANDOVER_MANIFEST.md](HANDOVER_MANIFEST.md).

## 18. Open uncertainties at the final checkpoint

- Hour of the deadline.
- Whether the colleague's PC has Docker or Ollama.
- Whether the stack starts cleanly, the dashboard queries return data and alerts fire.
- Whether Groq's limits stay the same until Saturday.
- Accuracy of imported StudyQA values without research.
- Whether our own red-team tool is accepted in place of Garak, PyRIT or DeepTeam. Ask the instructor if possible.
- How many of the 47 missing fees can be found on official pages.
- The test suite result with the edits made after `1d0507c`.
