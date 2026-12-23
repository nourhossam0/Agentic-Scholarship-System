# Catalogue enrichment milestone — 2026-12-23

Execution used `feature/research-integration` and the actual local `admissions_agent` database. The database now has 14 audited canonical changes across nine existing programs: seven empty `field` values filled and seven `program_url` values corrected using same-host HTTPS redirects with separately grounded program identity. Migrations 007 and 008 were applied after rehearsals on a restored copy. No program was removed. An archived 2016–2017 catalogue was excluded from canonical population.

## Dataset baseline and results

The existing PostgreSQL catalogue is the import source for this run. No original CSV or imported data file was present in the project inventory. The original snapshot and separate enriched CSV export are under `outputs/catalogue_enrichment/`. There are 117 programs, 80 universities, 47 German, 39 US and 31 UK programs. All 310 distinct original URLs were attempted (114 program, 117 StudyQA and 80 university URLs, with one overlap). 197 yielded usable content and 113 failed or were restricted. By role, 29/114 program URLs, 117/117 source URLs and 52/80 university URLs yielded content. Three programs have no catalogue program URL. Supporting research attempted another 47 distinct URLs, 43 of which yielded evidence in the retained extraction sources.

| Database columns | Populated before | Populated after |
|---|---:|---:|
| program_id, university_id, name, degree_level, language, requirements, description, source_url, last_verified_at | 117 each | 117 each |
| field | 47 (40.2%) | 54 (46.2%) |
| duration_months | 98 (83.8%) | 98 (83.8%) |
| tuition_amount, tuition_currency | 70 each (59.8%) | 70 each (59.8%) |
| application_deadline | 89 (76.1%) | 89 (76.1%) |
| program_url | 114 (97.4%) | 114 (97.4%) |
| universities: university_id, name, country, city, website | 80 each | 80 each |
| universities: description | 0 | 0 |
| scholarships: all fields | 0 rows | 0 rows |

Nonempty values do not establish accuracy. Existing deadlines are estimated; legacy tuition has no payment-period field. `last_verified_at` is an existing aggregate catalogue value and was not advanced based on a single field. StudyQA results served as discovery inputs. The batch retained all old values for which a trustworthy canonical replacement could not be established.

All 117 records have research outcomes: 26 partial, four failed extraction, and 87 unresolved. The final mapping has 12 eligible program identities, 17 unresolved identities, one historical source and 87 without usable extraction. There are 25 baseline values confirmed against source evidence, separately from the 14 changed fields, and two conflicting extracted fields; 1,482 field comparisons retain unresolved status (including catalogue metadata), across all 117 programs. Four bounded local Ollama calls timed out; deterministic extraction and validated citations supplied the actual changes. The scholarship table remains empty; funding is a research topic and the current extraction schema lacks full scholarship-opportunity records. No tuition or deadline was flattened from a conditional, period-specific or undated record. Semester durations remain structured unless a source explicitly states months or years.

The failure breakdown is 59 robots unavailable, 12 access denied, 19 HTTP errors, six timeouts, six rate limits, four DNS failures, two robots denied, two static-content failures, two access challenges and one invalid URL. The pipeline attempted exact program-name replacement links from the available institution and aggregator content. Redirect identities were accepted only after grounding the title/subject and checking the institution domain. Broader replacement discovery and extraction accuracy on inaccessible pages remain unresolved.

## Mapping and evidence

`research_engine/catalogue_enrichment.py` maps supported program field, teaching language, description and explicitly representable duration, plus same-host verified HTTPS destination. Existing differences require complete source evidence; a degree-title subject alone cannot overwrite a nonempty field of study. Conditional financial, academic, language-test, application and deadline facts remain structured under the existing observation read path. Missing values do not imply zero cost or waived requirements. The tool and existing explorer show separately labelled automated research; the agent receives bounded structured values, status and source links. The original institution, program, source and scholarship field mappings are recorded in the baseline and plan output; unresolved legacy fields are explicitly preserved.

Example actual changes:

| Program | Column | Previous | Stored |
|---|---|---|---|
| Rutgers #32 | field | NULL | Computer Science |
| Trier Environmental Campus #3 | field | NULL | Applied Computer Science |
| RWTH Aachen #6 | field | NULL | Management and Engineering in Computer Aided Mechanical Engineering |
| Göttingen #10 | program_url | `http://www.uni-goettingen.de/en/40954.html` | `https://www.uni-goettingen.de/en/668042.html` |
| Georgia Tech #40 | field | NULL | Human-Computer Interaction |
| Cornell #101 | program_url | `http://www.cs.cornell.edu/ms` | `https://www.cs.cornell.edu/master-science-computer-science` |

The audit table `research_enrichment_audit` stores old value, new value, stable candidate ID, source excerpt and retrieval date; it marks changes `automatically_extracted_unreviewed`. All 14 stored values matched their proposed values and retained primary source excerpts. All 211 extracted evidence references matched their source/chunk identifiers. Those are measured persistence and evidence-grounding checks; there is no independent human-labeled full-dataset factual accuracy measurement. The actual tool returned 14 published observations across 12 programs (including earlier snapshots).

## Running and resuming on Windows PowerShell

Run from the project root using the existing virtual environment. Collection is read-only against PostgreSQL and caches each original URL under its SHA-256 filename. It writes atomic record files and skips completed records on resume. Reuse the same output directory to resume; create a new directory for a later independent baseline. `--retry-failed` is optional and bounded by the fetcher's retry policy; use only after investigating access restrictions and timeouts. Do not repeatedly retry robots denials or challenges.

```powershell
$python = '.\.venv\Scripts\python.exe'
$out = 'outputs\catalogue_enrichment'
& $python -B scripts\batch_enrichment.py --output $out --limit 5
& $python -B scripts\batch_enrichment.py --output $out --collect-urls
& $python -B scripts\batch_enrichment.py --output $out
& $python -B scripts\batch_enrichment.py --output $out --follow-upgrades
& $python -B scripts\batch_enrichment.py --output $out --reextract
# Optional targeted, bounded model extraction of cached sources:
& $python -B scripts\batch_enrichment.py --output $out --reextract --hybrid --program-id 3 --program-id 70
# Monitoring (safe during collection):
(Get-ChildItem "$out\urls" -Filter '*.json').Count
(Get-ChildItem $out -Recurse -Filter result.json).Count
```

The application database already contains this milestone's updates. To prepare a **new** run, generate a fresh comparison and a new private backup directory. The backup script performs a full archive restore, compares public table counts and all program rows, rehearses the exact plan, verifies changed values/audit rows, and stops the isolated cluster. Its restore uses `--no-owner --no-acl`; ownership and grants are outside the verified restore scope. Choose a free loopback test port distinct from the application server. Apply only the exact verified plan after reviewing the proposed values. The application writer checks the archive and plan hashes and recomputes the comparison in the transaction to detect state drift.

```powershell
$plan = "$out\new_population_plan.json"
$backup = "backups\enrichment_$(Get-Date -Format yyyyMMdd_HHmmss)"
& $python -B scripts\populate_enrichment.py --output $out --plan $plan
& $python -B scripts\enrichment_backup.py --output $backup --port 55439 --plan $plan
& $python -B db\migrate.py
& $python -B scripts\populate_enrichment.py --output $out --plan $plan --apply --verified-backup $backup
& $python -B scripts\report_enrichment.py --output $out
```

## Backup and rollback

The pre-population full archive is `backups/enrichment_20261223/application.dump`, SHA-256 `cae613cd418552cd022a00d6d213e7788d11100d3407af6164ce1dd00f4752af`. The restricted directory also contains the archive manifest, `verification.json` (22 public table counts and identical program rows) and `final_rehearsal.json` (13 subsequent canonical changes verified after the one-field pilot). The isolated cluster was stopped. The reusable backup command was also executed against the updated database at `backups/enrichment_post_20261223/`; it verified a fresh restore and a no-op resume rehearsal. Protect these archives and restore copies as application data; do not publish them or restore over the live database as a routine rollback.

For a targeted rollback, inspect the audit row and current value, then revert only when the current value still equals that audit's new value and no later audit supersedes it. The exact SQL below is for a chosen **field** audit. For `program_url`, use the same statement with `field` replaced by `program_url` in the SET, predicate and RETURNING clauses. Inspect the returned row and commit only if exactly one expected program is returned; otherwise roll back. This preserves the original audit and observation history. If a later update conflicts, investigate rather than force the rollback.

```sql
BEGIN;
SELECT * FROM research_enrichment_audit WHERE audit_id = 1;
UPDATE programs p SET field = a.previous_value #>> '{}'
FROM research_enrichment_audit a
WHERE a.audit_id = 1 AND a.field_name = 'field'
  AND p.program_id = a.program_id
  AND p.field IS NOT DISTINCT FROM (a.new_value #>> '{}')
  AND NOT EXISTS (SELECT 1 FROM research_enrichment_audit later
                  WHERE later.program_id = a.program_id AND later.field_name = a.field_name
                    AND later.audit_id > a.audit_id)
RETURNING p.program_id, p.field;
-- Review the result, then COMMIT; or ROLLBACK;
```

## Verification and artifacts

The local application started successfully with the real LangGraph agent, PostgreSQL and MCP connection. `/api/health` returned `ready: true`, Ollama and its model available. Real detail routes were verified for all nine changed programs; the program search returned the populated Applied Computer Science rows. The authentication dependency was substituted only in the temporary test process to avoid creating student records. The real existing JavaScript explorer renderer displayed the canonical values, automated labels and sources for all nine programs. This is not a full logged-in browser or chatbot-conversation test. The temporary service was stopped. Focused regression tests returned 71 passed and four skipped; broader extraction/MCP suites stalled in this environment and were interrupted.

Key files in `outputs/catalogue_enrichment/`:

- `baseline.json`, `baseline_coverage.json`, `programs_original_snapshot.csv`: pre-write catalogue and coverage.
- `urls/*.json`: complete cached original URL responses and diagnostic status; `<program_id>/research.json`, `extraction.json`, `result.json` preserve supporting sources and each extraction/match outcome where available.
- `pilot_population_plan.json`, `final_population_plan.json`, `verification_plan.json`: old/proposed values, field-by-field decisions and evidence. The final population plan covers every program; the later verification plan records additional baseline-agreeing values.
- `report.json`, `programs_enriched.csv`, `accuracy_verification.json`: actual after-state, completeness, failures and audited examples.
- `final_backend_verification.json`, `<changed_program_id>/explorer_verification.html`: actual backend data and rendered explorer verification.
- `3/hybrid_extraction.json`, `70/hybrid_extraction.json`: local-model timeout diagnostics and deterministic results.

The entire original dataset was attempted and the safely representable facts found in this run were populated. At least some information remains unresolved for every program. The result is a real but partial enrichment: substantial additional official replacement discovery and field-specific extraction are required for comprehensive scholarship, fees, admissions and deadline coverage.
