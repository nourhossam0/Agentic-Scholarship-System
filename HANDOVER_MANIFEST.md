# Handover manifest

State on 24 December 2026. "In Git" means committed locally on `feature/capstone-final`. **That branch is not on GitHub**, so until it is pushed or copied, this laptop holds the only copy.

## Needs a private backup

Copy these to a private, encrypted place, such as an external drive. Do not put them in Git, a public link or the colleague's copy.

| Location | Size | Content | Importance |
|---|---|---|---|
| Whole project folder, including `.git` | About 0.7 GB plus `.git` and `.venv` (`.venv` can be left out) | All unpushed commits | **Highest** |
| `backups/` | 308 MB | Verified dumps of the live database, 9 folders. **Contains private student data** | High |
| Live database `admissions_agent` | In PostgreSQL, not in the folder | The newest dump is from 23 December. Later rows are not backed up | High. A new backup is step 1 of the database work |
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
| 17 scholarships with source and excerpt | `db/data/scholarships.json` | Yes |
| Reports of 23 December | `docs/*_20261223.md` | Yes |

## Evaluation and security

| Artifact | Location | In Git |
|---|---|---|
| Cases, attacks, red-team documents | `evals/cases/`, `evals/redteam_documents/` | Yes |
| Results that may be quoted | `evals/results/`: `20261224T154941Z-dev-local-smoke`, `155546Z-redteam-nomodel`, `160051Z-memory`, `160051Z-redteam-nomodel`, `160052Z-all-nomodel` | Yes |
| Results from uncommitted code, not to be quoted | `evals/results/`: `154710Z-memory`, `154834Z-all-nomodel`, `155520Z-redteam-nomodel`, `155627Z-redteam-nomodel` | No, on purpose |
| Regression baseline | `evals/baseline.json` | Yes |
| Prompt versions | `prompts/system/v1.txt`, `v2.txt` | Yes |
| Human labels | `evals/labels/` | **Do not exist yet** |
| Threat model and red-team report | `docs/threat_model.md` | Yes |
| User test results | Would follow `docs/user_test.md` | **Do not exist yet** |

## Monitoring

| Artifact | Location | In Git |
|---|---|---|
| Dashboard and alert rules | `monitoring/grafana/`, made by `monitoring/build_grafana.py` | Yes |
| Simulator report, 300 sessions | `outputs/simulator/20261224T155921Z-normal.json` | **No.** Commit a copy as evidence after the Docker run |
| Alerts, drift, exported traces | None | **Do not exist yet** |

## Session material

| Artifact | Location | In Git |
|---|---|---|
| Handover, plan, rules | `PROJECT_HANDOVER.md`, `FINAL_IMPLEMENTATION_PLAN.md`, `CLAUDE.md`, this file | Yes |
| Full session transcript | `C:\Users\nourh\.claude\projects\c--Users-nourh-Agentic-Scholarship-System-Full\` | No. Useful for details; keep private |
| Test database, helper scripts, fake model server | Temporary folder of the old session | No. Can disappear; section 15 of the handover explains how to rebuild them |
