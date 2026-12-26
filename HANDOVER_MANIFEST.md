# Handover manifest

State on 26 December 2026. "In Git" means committed on `feature/capstone-final`. That branch is on GitHub; everything marked "No" exists only on this laptop.

## Needs a private backup

Copy these to a private, encrypted place, such as an external drive. Do not put them in Git, a public link or the colleague's copy.

| Location | Size | Content | Importance |
|---|---|---|---|
| Whole project folder, including `.git` | About 0.7 GB plus `.git` and `.venv` (`.venv` can be left out) | All files not in Git | **Highest** |
| `backups/` | 308 MB | Verified dumps of the live database, 9 folders. **Contains private student data** | High |
| Live database `admissions_agent` | In PostgreSQL, not in the folder | The newest dump, with a proven restore, is `backups/live_20261225_before_016`. Migration 016 and its data came after it and can be loaded again from `db/data/` | High |
| `outputs/catalogue_comprehensive/` | 85 MB | All pages retrieved and extractions of the second round | High. Needed for better extraction |
| `outputs/catalogue_enrichment/` | 53 MB | First round: original URLs, baseline, plans | High |
| `.env` | Small | Keys and passwords | Keep in a password manager. Never share or print |

## Research and data

| Artifact | Location | In Git |
|---|---|---|
| Retrieved original URLs | `outputs/catalogue_enrichment/urls/`, `outputs/catalogue_comprehensive/urls/` | No |
| Result per program | `outputs/catalogue_comprehensive/<program id>/` | No |
| Database before and after enrichment | `outputs/catalogue_comprehensive/database_before.json`, `database_after.json` | No |
| Original dataset snapshot | `outputs/catalogue_enrichment/programs_original_snapshot.csv` | No |
| Enriched dataset | `outputs/catalogue_comprehensive/*.csv` | No |
| Change plans, already applied | `population_plan.json`, `replacement_plan.json`, `additional_replacement_plan.json`, `regulation_plan.json` in the same folder | No |
| Candidate links | `discovery_candidates.json`, `additional_discovery_candidates.json` in the same folder | No |
| Audit reports | `comprehensive_report.json`, `evaluation.json`, `integrity_verification.json` in the same folder | No |
| Scholarship regulations | `regulation-*.json` in the same folder | No |
| Earlier trials | `outputs/milestone_20261223_*`, `outputs/phase9_*`, `outputs/real_program_review_*` | No. Low importance |
| Old test clusters | `outputs/phase10_*` (about 194 MB) | No. May contain copied private data; ask the user before deleting |
| Public catalogue for Docker | `db/seed/` | Yes |
| Scholarships, costs, requirements and deadlines with source and excerpt | `db/data/` | Yes |
| Reports of 23 December | `docs/*_20261223.md` | Yes |

## Evaluation and security

| Artifact | Location | In Git |
|---|---|---|
| Cases, attacks, red-team documents | `evals/cases/`, `evals/redteam_documents/` | Yes |
| Results that may be quoted | `evals/results/`: `20261224T154941Z-dev-local-smoke`, `155546Z-redteam-nomodel`, `160051Z-memory`, `160051Z-redteam-nomodel`, `160052Z-all-nomodel` | Yes |
| Results from uncommitted code, not to be quoted | `evals/results/`: `154710Z-memory`, `154834Z-all-nomodel`, `155520Z-redteam-nomodel`, `155627Z-redteam-nomodel` | No, on purpose |
| Results of the final code `0218df9` (and before it `32093e8`): all cases without a model (5 runs) and trace cases | `evals/results/`: `20261226T202305Z-all-nomodel`, `20261226T201755Z-traces-nomodel` (`20261226T191254Z-all-nomodel`, `20261226T191247Z-traces-nomodel`) | Yes |
| Cases made from failed traces | `evals/cases/traces.json` | Yes |
| Second round of labels, 25 new replies, and the judge | `evals/labels/fresh.csv`, `fresh.judge.json` | Yes |
| Third round of labels, 30 new replies, and the judge | `evals/labels/round3.csv`, `round3.judge.json` | Yes |
| Fourth round of labels, 20 new replies, and the judge | `evals/labels/round4.csv`, `round4.judge.json` | Yes |
| Submission: PDF report with student numbers, and the zip | `outputs/submission/` | **No**, on purpose |
| Regression baseline | `evals/baseline.json` | Yes |
| Prompt versions | `prompts/system/v1.txt`, `v2.txt` | Yes |
| Sheet for human labels | `evals/labels/20261224T211245Z-heldout.csv` (32 labels by one person); label page and the unusable mixed copy in `outputs/labels/` | Sheet yes |
| Judge labels, 28 of 32 | `evals/labels/20261224T211245Z-heldout.judge.json` | Yes |
| Results of Granite 4 micro: all 70 cases, 5 runs, prompt v3. `20261226T195312Z-dev-pilot` is only a pilot of 3 cases | `evals/results/ollama/granite4-micro/` | Yes |
| Results of the local model Qwen3 4B: all 70 cases with prompt v1 (5 runs), v2 (1 run) and after the fixes with v3 (5 runs, `random-seed`), development runs, ten new questions (`inbox`). `20261226T141426Z-heldout` is only a speed test of 3 cases | `evals/results/ollama/` | Yes |
| Results of the hosted models: held-out cases, comparisons, attacks. Files ending in `.rescored.json` are corrected copies, made by `evals/rescore.py` | `evals/results/groq/` | Yes |
| Threat model and red-team report | `docs/threat_model.md` | Yes |
| User test results | `docs/user_test.md` | Yes. 3 of 5 people |

## Monitoring

| Artifact | Location | In Git |
|---|---|---|
| Dashboard and alert rules | `monitoring/grafana/`, made by `monitoring/build_grafana.py` | Yes |
| Simulator report, 300 sessions | `outputs/simulator/20261224T155921Z-normal.json` | **No.** Commit a copy as evidence after the Docker run |
| Alerts, drift and simulator reports | `docs/evidence_monitoring/13417e8/` (all four alerts), `docs/evidence_monitoring/32093e8/`, `docs/evidence_monitoring/0218df9/` (final code) | Yes |

## Session material

| Artifact | Location | In Git |
|---|---|---|
| Handover, plan, rules | `PROJECT_HANDOVER.md`, `FINAL_IMPLEMENTATION_PLAN.md`, `CLAUDE.md`, this file | Yes |
| Full session transcript | `C:\Users\nourh\.claude\projects\c--Users-nourh-Agentic-Scholarship-System-Full\` | No. Useful for details; keep private |
| Test database, helper scripts, fake model server | Temporary folder of the old session | No. Can disappear; section 15 of the handover explains how to rebuild them |
