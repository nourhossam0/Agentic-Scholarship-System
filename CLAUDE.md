# Agentic Scholarship System

Capstone project. Deadline: Saturday 26 December 2026.

Before working:
1. Read section 14 of `PROJECT_HANDOVER.md` (exact continuation point). Look up other sections when needed.
2. Follow `FINAL_IMPLEMENTATION_PLAN.md`. Update its status table when a step is done.
3. `HANDOVER_MANIFEST.md` lists where data, backups and results are.

## Rules

**Data**
- Never invent university, fee, deadline or scholarship facts. Every new fact needs an official link and an exact excerpt.
- Do not overwrite a verified value without better official evidence. Keep old values in the audit tables.
- For a missing fact, record the reason: inaccessible, not published, or extraction failed. Missing never means free.
- Show the user a table (program, field, old, new, source) and wait for approval before applying researched values.
- Do not bypass blocked sites or robots rules.

**Databases**
- Make a backup with a proven restore before any change to the live database (`admissions_agent`, port 5432).
- `.env` points to the live database. Set `DATABASE_URL` or `TEST_DATABASE_URL` explicitly for tests, and never test on live data.
- Never edit an applied migration. Add a new one.
- Keep `research_engine/`, the enrichment scripts, `outputs/` and `backups/`.

**Evaluation**
- Report only numbers that a command in `scripts/reproduce_metrics.py` produces, with commit, model, provider and number of runs.
- Do not use held-out cases for improvement, and never put cases into prompts.
- Keep results of different models and providers separate. Do not weaken tests or expected results to make them pass.

**Safety and cost**
- Never show, log or commit keys, passwords, student data or backups. Keys belong only in `.env`.
- Free plans only. Paid use or a new provider needs the user's approval.
- Do not run Groq evaluations until `ai_agent/quota.py` is connected and tested. Tests may use 75% of the daily limit.
- Do not push, merge, reset or discard work without the user's approval.

## Working here

- The laptop has 8 GB of memory. Unload Ollama before starting Docker (`ollama stop qwen3:4b-instruct`), and avoid heavy jobs in parallel.
- Tests: `.venv/Scripts/python.exe -m pytest -q -m "not llm"` with `TEST_DATABASE_URL` set.
- Before a commit: tests and `python scripts/scan_secrets.py`.
- Explain things to the user briefly and in simple language.
