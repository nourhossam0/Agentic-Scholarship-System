# Final implementation plan

Approved on 24 December 2026, with all later additions by the user. Deadline: Saturday 26 December 2026. Continue at section 14 of `PROJECT_HANDOVER.md`. "You" means the user, "I" means the Claude session. "Tonight" means Thursday 24 December.

## Status

| Phase | State |
|---|---|
| Agent, scholarships, oversight, memory, guards, evaluation tools, simulator, monitoring code, documents | **Completed** (commits `b7e5ee4` to `8740f30`) |
| Docker installed, app image built, Groq key checked | **Completed** |
| 0 Chat timeout fix | **Completed**, tested: the screenshot sentence is answered in 0.7 s without a model |
| 5b Quota control | **Completed**, tested with a fake server: pause at 75, retries counted, resume, 25 kept |
| Colleague's Ollama package | **Built** (`outputs/package/studyqa-e95d0aa.zip`), its command tested without a model. The colleague did not use the package: the Ollama run was made on 26 December from the repository at `f1b7630` |
| 4 Docker stack, monitoring and alerts live | **Completed and tested** at `e95d0aa`: stack, 300 simulated sessions, all 4 alerts fired and cleared, drift, browser use (`docs/evidence_monitoring/`). Repeated on the newer code `13417e8` on 25 December: all 4 alerts fired and stopped again (`docs/evidence_monitoring/13417e8/`) |
| 1 Live database update | **Completed** on 25 December: migrations 012-016, 8 new programs, 22 scholarships, 97 fee rows, 125 program reviews, 345 requirements, 55 deadlines, after a backup with a proven restore. Student rows and the first 117 program rows are unchanged |
| 2 Costs and scholarships for every program, three universities | **Completed**: 48 of 77 active programs have an official fee (corrected on 26 December from 52, which also counted rows without an amount), the others say "Not verified". The user allowed applying verified values without asking for each one |
| Personal admission readiness (added by the user on 25 December) | **Completed and tested**: requirements, private documents, values read from files, program page, assistant, browser journey with two synthetic students |
| 2b New sources and better extraction, reason for each missing fact | **Completed** as far as pages allow reading: every program has a review and a reason, see `docs/database_quality.md`. 25 fees and 45 requirement lists stay open |
| 3 Seed rebuild | **Completed**: live and Docker database hold the same values in all 7 public tables |
| 5 Real-model evaluation, judge and labels | Held-out cases: Qwen on the old version 52 of 56 passed; on the new version Qwen 37 of 40 and GPT-OSS 120B 33 of 40 passed (corrected on 26 December from 31, `docs/decisions.md` 2c); judge against 32 human labels (28 shared): kappa 0.352 grounded and 0.246 helpful, target 0.6 not met; the user decided not to label more. DeepTeam attacks, a stronger guard, login limit and a shadow run of the new release are done. One agent against several (4 and 6 of 8, one agent stays) and 11 attacks through a model (2 succeeded without guards, 1 with) are done. Local Qwen3 4B: all 70 cases, 5 runs with prompt v1 (cases that need a model: 95 of 145 development, 45 of 60 held-out) and 1 run with prompt v2 (29 against 28 of 41, not promoted), `docs/decisions.md` 2d. Open with Qwen 27B: prompt v2 against v1, 5 runs per case; the other 11 attacks |
| 6 Colleague's PC, documents, five user tests, rehearsal | Documents and rehearsal of the five instructor checks done. Colleague's PC: app, monitoring and the Ollama evaluation ran there on 26 December. Open: 2 of 5 user tests |
| Evening of 26 December | **Completed and tested** at `32093e8`: program names in the chat, how sure a fact is, no unrecorded scores, limit on parallel password hashes, cases from failed traces, second round of labels (target not met). Granite run finished: 105 of 205 against 183 of 205 with Qwen3 4B |

**Always:** back up before database changes; apply only values with official wording; no paid use, push or merge without approval.

## Context

Most of the capstone code is written on `feature/capstone-final` (last commit `8740f30`, not pushed). You asked for three things: the database filled with everything we gathered plus as much new scraping as time allows, verification on both computers, and **no push yet**. Real-model results and the live Docker stack are also still missing; without the stack the grade is capped.

## Findings of 24 Dec (read-only checks)

| | Your live database | Copy used by Docker |
|---|---|---|
| Universities / programs | 80 / 117 | 80 / 117 |
| Programs with scraped research | 16 | 16 |
| Scholarships | **3** | **20** |
| Last migration | **011** | 014 |

- **Nothing was deleted.** No file was removed, and `research_engine/` and your scraping scripts are unchanged.
- **All 16 programs with usable, matched research are already in your live database.** The only gathered data missing from it is the 17 new scholarships.
- **17 other extractions were held back, correctly.** Most landed on a home page, a bot check or the wrong course and contain only a page title. Example: program 93 matched an undergraduate degree. Publishing them would add wrong data.
- **The other programs mostly failed because their stored links are old or blocked**, and no search service was set up to find new ones. Repeating the same scrape would fail again. The fix is to find the current official page for each program first.

## Decisions

- **Model:** Qwen through a free hosted service for the tests; Qwen through Ollama stays as the offline backup.
- **Docker:** your laptop first, then your friend's PC as a clean check. Because nothing is pushed, your friend gets a file copy made from Git, without `.env` or private data.
- **User testing:** aim for five real people with `docs/user_test.md`. Report the real number, even if it is lower.
- **Evaluation runs:** aim for five runs per case wherever feasible. The free Groq limit will not allow this for every case, so Ollama on your colleague's laptop does the larger share. State the real number for each model.
- **Scraping:** as many programs as fit in the time limit, using your existing pipeline. No blocked site is bypassed.

## Progress so far (24 Dec, evening)

- Docker Desktop is installed and its engine runs. The Groq key works. The first image build was started and has not been confirmed as finished.
- Edited but **not committed or tested as a whole**: the model name in `.env`; a formatting error in `docker-compose.yml` that stopped Docker from starting; tests can no longer use the Groq key (`tests/conftest.py`); simulated sessions use no real model unless asked (`simulator/__main__.py`); first draft of the request counter `ai_agent/quota.py`, not connected yet.
- Your live database has not been changed.

**Order of work:** 0 and 5b → colleague's package → 4 (Docker) → 1 → 2 and 2b → 3 → 5 → 6. Groq evaluation runs alongside when its limit allows.

## Steps

### 0. Fix the chat timeout you hit (first, small)

**Cause (from the app log):** "tell me a program in france" was not recognised as a simple search, so it went to local Qwen with all 15 tools attached. Qwen had not answered after 241 seconds, and the limit is 240. Only about 600 MB of memory was free.

In `ai_agent/intent.py` and `ai_agent/graph.py`:
1. Recognise more everyday wording as a simple search: "tell me", "give me", "any", "a program", "do you have".
2. Fix a bug found while checking: "show me a program in Germany" searches for the subject "a".
3. For a country we do not cover, answer at once: "I only have programs in Germany, the UK and the USA", and offer those.
4. When the request type is unclear, send only the search, scholarship and profile tools instead of all 15.
5. When the local model runs out of time, say that the model was too slow and suggest wording that works without it.

Add these sentences as tests, plus new evaluation cases. The hosted Qwen key (step 5) is the real fix for free-form questions.

**Accept when:** the sentence in your screenshot gets a correct answer in under 2 seconds without a model.

### 1. Bring your live database up to date (tonight)
1. Make a full backup and prove it restores, with `scripts/enrichment_backup.py`.
2. Try every change on the restored copy first.
3. On the live database: run `db/migrate.py` (adds 012-014, which only add columns and tables), then `scripts/load_scholarships.py`.
4. Check: 20 scholarships, still 117 programs, and unchanged counts of students, accounts and messages.

### 2. Cost and scholarships on every program (your new requirement, comes first)

**No empty tuition.** 47 of 117 programs have no fee: 36 German, 9 US, 2 UK. A single number often cannot be right in Germany, where the fee can depend on nationality. So each program gets one of four clear answers, always with an official link and excerpt:

| Answer | Shown as |
|---|---|
| Fixed fee | "15,000 EUR per year" |
| Depends on the applicant | Each group with its own amount, for example EU and non-EU |
| No tuition fee | "No tuition fee" plus the semester contribution, only if the official page says so |
| Checked, not published | "The university does not publish the fee", with the page to ask and the date checked |

- **Currency:** every fee is shown in the currency the university uses: euros in Germany, pounds in the UK, dollars in the USA. No conversion, because exchange rates change.
- New migration `015_program_costs.sql`: table `program_costs` (program, applicant group, amount, currency, period, status, source URL, excerpt, date checked). Data lives in `db/data/program_costs.json`, loaded the same way as `scripts/load_scholarships.py`.
- One official page can cover all programs of a university, so about 35 university fee pages cover the 47 gaps. Then add the missing payment period to the 70 existing fees where the source states it.
- Fee search and ranking in `mcp_server/tools/program_search.py` use the student's group when nationality is known. Otherwise they say that the fee depends on it.

**Scholarships on every program.** Today program pages show only the 3 RWTH scholarships; the 17 new ones appear only on the Scholarships page.
- Extend `mcp_server/tools/program_details.py` and the program page in `frontend/app.js` with a "Paying for this program" box: the fee, scholarships of this university, then country-wide ones. Each shows what it covers, open or closed, and the result for the student's profile from `scholarship_match`.
- If none fit: "We have no scholarship recorded that fits this program. Plan for the full cost: ...". It does not say that none exist, because we cannot know that.
- **Fix found while checking:** four scholarships belong to universities outside our catalogue (Westminster has two, LSE and Sheffield one each) but are stored without a university. They would wrongly appear for every UK program. **Add the three universities behind them** (Sheffield, Westminster, LSE), each with 2 to 3 Master's programs in the subjects we already cover, taken from official pages with fee, duration, language, deadline and link. Then link each scholarship to its university. Only add programs that the scholarship's own rules allow. This is about 6 to 9 new programs, reviewed in the same table as the other changes.
- Add a scope check anyway: a university scholarship without a linked university is never shown on other universities' programs.
- Add US scholarships, because there is only one for 39 US programs, and check funding pages of universities we already list.
- **Accept when:** no program shows a blank fee, every program shows the box, and a test fails if either is no longer true.

### 2b. New scraping round (tonight and Friday morning)
1. For the programs without research, I search for the current official page of each one. Start with those missing a deadline (28).
2. Add the links to a candidates file and run the existing `scripts/research_replacement_candidates.py`. It only accepts pages on the university's own site.
3. Build the change plan with `scripts/preview_replacements.py`. Exact identity is required: same university, program and Master's level.
4. **You review a short table** (program, field, old value, new value, source link) and reject anything wrong.
5. Back up, rehearse and apply only the accepted rows with `scripts/populate_enrichment.py --apply --verified-backup`. Old values stay in the audit table, so each change can be undone.
6. **Stop at Friday 13:00**, whatever the count. Fees or dates that depend on conditions stay as evidence and are not forced into one field.
7. If a program no longer exists, record its closure instead of guessing.

**Better extraction (added at your request)**
- Compare the official pages already saved in `outputs/catalogue_comprehensive/` with the database. Where a page states a fact that the database lacks, improve the extraction and add a test based on that page. Then add the value to the review table.
- Record one reason for every important fact that is still missing, and never mix them:

| Reason | Meaning |
|---|---|
| Inaccessible | The official page could not be opened (blocked, robots rules, error, dead link) |
| Not published | We read the right official page and it does not state the fact |
| Extraction failed | The page contains the fact, but our code did not read it correctly |

- "Not published" is used only after the correct page was really read. Show the counts per reason in the documents.

### 3. Make the Docker copy match
- Run `scripts/build_seed.py` on the updated live database. It exports public catalogue tables only, never students or chats.
- Rebuild the test database from it. Some test cases name specific programs, so re-check their expected results without weakening them.
- Compare row counts of both databases.

### 4. Docker on your laptop (as soon as it is installed)
1. `docker compose up --build`, then health check and one full use in the browser.
2. `monitoring/ops.py verify`, 300 simulated sessions, drift test, and failed traces exported.
3. Each alert shown firing and clearing.
4. Unload local Qwen while Docker runs, because the laptop has 8 GB.

### 5. Real-model results (as soon as the key is in `.env`)
0. **Decided: free only.** Service: Groq with `qwen/qwen3.8-27b`. You paste the key into `.env` yourself; I never display it. Ollama stays as the backup.
**Checked 24 Dec:** the key works. Qwen answers in 0.6 s and chose the right tool in English and Arabic. The free limit is **100 requests a day and 8,000 tokens a minute for each model**. One question uses 2 to 3 requests and up to 4,600 tokens each, so about 35 to 50 model questions a day. The original 900 requests are not possible.

1. In `.env`, replace the placeholder `LLM_MODEL=MODEL_NAME` with `qwen/qwen3.8-27b` (only this line).
2. Shorten what is sent to the model (step 0.4), because the token limit is the tighter one.
3. Make `evals/run.py`, `evals/compare.py`, `evals/redteam.py` and `evals/judge.py` wait for the limit and continue after a stop, so no request is wasted. A question that hits the limit is repeated, not counted as wrong. In the app, show "please wait a moment" when the limit is hit.
4. Spend the requests in this order and report the real number of runs:

| When | Qwen (100 a day) | `openai/gpt-oss-120b` (separate 100 a day) |
|---|---|---|
| Thursday night | Held-out cases, as many runs as fit | Same held-out cases: model comparison with cost per task |
| Friday | Prompt v2 against v1, then attacks | Judge for up to 40 replies, which you also label |
| Saturday | **Kept for the demo only** | Backup model for the demo |

5. Development cases with the model, worked examples and extra runs only if requests are left.

The numbers above are the full limits. Tests may use at most 75% of them; see 5b.

### 5b. Quota rules and the colleague's Ollama run (added at your request)

**Counting what is really used**
- Record every request that leaves the app or the judge in one usage log: time, provider, model, purpose (test, judge, manual), tokens in and out, result, and whether it was a retry. Failed requests and retries count too. No message text and no key in the log.
- The hosted client in `ai_agent/llm.py` currently retries up to 2 times on its own, which would hide requests. Turn that off and retry in our own code, where it is counted.
- Compare our count with the remaining quota that Groq reports in each reply, and trust the lower one.
- New command `python -m evals.usage`: requests and tokens used and left today, per model and purpose.

**Budgets**
- Settings per model in `.env.example`: `LLM_DAILY_REQUESTS=100`, `LLM_TOKENS_PER_MINUTE=8000`, optional `LLM_DAILY_TOKENS`, and `LLM_RESERVE_SHARE=0.25`.
- With today's limits, tests get 75 requests a day per model, and 25 stay free for your manual testing and surprises. On Saturday the test budget is 0.
- Before starting a case, check that enough budget is left for the whole case, so none stops halfway.
- When the test budget is reached, the run **pauses**: it saves, prints when it can continue, and exits without an error. The app itself keeps working from the reserve.

**Never paying twice for the same result**
- `evals/run.py`, `evals/compare.py`, `evals/redteam.py` and `evals/judge.py` save after every single case.
- `--resume` skips a finished case only if the case, run number, provider, model, prompt version and code version all match. Runner and limit errors are repeated; wrong answers are kept as real results.
- Cases without a model run first and separately with `--no-model`. They never reach the API, and a test checks that they use 0 requests.
- All tests with a fake model must pass before any Groq request is spent on evaluation.

**Colleague's 16 GB laptop with Ollama**
- Same cases, same scorer, model `qwen3:4b-instruct`, no key and no Groq use. **Prepared right after steps 0 and 5b, before the database work, so your colleague can start as early as possible.** It uses the current 117-program Docker copy, and the results name that data and code version. If later changes affect a case, that case is repeated. Shipped as an early file copy with a one-page guide `docs/colleague_evaluation.md`: install, `ollama pull`, one start command, one evaluation command, which file to send back.
- One question at a time, with a longer time limit, and it can be stopped and resumed overnight. Start with the held-out cases. First time three cases to estimate the total, because your laptop needed about 4 minutes for one.
- The result file is checked on return (same case set, same code version) before it is used.

**Separate results**
- Folders `evals/results/{provider}/{model}/`, for example `groq/qwen3.8-27b`, `groq/gpt-oss-120b`, `ollama/qwen3-4b-instruct`. Each file also names the machine type.
- Never average across models or providers. The report compares them side by side. The two Qwen versions are different models, so their results are not presented as the same system.

**No paid use**
- Only the free plan and the models listed here. No upgrade, credit purchase or switch to another provider without your approval. The app never switches provider by itself.

**When the quota is used up**
- Continue with the chat fix, database, fees, scholarships, scraping, Docker, monitoring and documents. None of them needs Groq.

**Accept when:** a test with a fake server shows that the run pauses at 75 requests, counts retries, resumes without repeating a finished case, and leaves the 25% reserve untouched.

### 6. Friend's PC, documents, rehearsal (Friday evening)
- Clean start from the file copy, using only the README.
- Update `docs/evidence.md`, `docs/decisions.md` and `docs/threat_model.md` with real numbers.
- Full rehearsal of the five instructor checks in `docs/demo.md`. Saturday is for repairs only.

## What only you can do

| Task | When | Your time |
|---|---|---|
| Review the table of new program data | Friday midday | ~20 min |
| Check the 17 scholarships with `docs/scholarship_review.md` | Friday | ~1 h |
| Label up to 40 replies | Friday afternoon | ~40 min |
| Colleague: start the Ollama run and send back the result file | As soon as the package is ready; can run overnight | ~20 min plus waiting |
| Find five people to test the app with `docs/user_test.md` | Friday | ~10 min each |

## If time runs short, cut in this order
1. More scraped deadlines and requirements (fees stay). 2. Second model. 3. Worked-examples comparison. 4. Fewer runs per case, stated openly.
**Never cut:** a clear fee and scholarship answer for every program, Docker on the demo computer, alerts firing, model evaluation, backups before database changes, rehearsal.

## Permissions
- Approving this plan allows me to back up and update **your live database** as in steps 1, 2 and 2b (including migration 015), with fee and program changes only after you accept the table.
- I will **not** push or merge. I will ask separately when we are ready.

## Verification
1. Live database: counts before and after, no missing links between tables, restore proven, private tables unchanged.
2. Every new value has an official link and an excerpt; `scripts/load_scholarships.py --check` still passes.
3. Full test suite (502 passing now), `evals.run --no-model --check` and `scripts/scan_secrets.py` after the new seed.
4. On both computers: one command starts everything, and a browser run works.
5. Every reported number has a command in `scripts/reproduce_metrics.py` and a saved result with its commit, model and provider.
6. The usage log agrees with Groq's own remaining count, and no paid use took place.
