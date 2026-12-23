# Comprehensive university and scholarship population — 2026-12-23

The actual `admissions_agent` PostgreSQL catalogue was enriched on `feature/research-integration`. It retains 117 programs and 80 universities. The prior baseline, source caches, migrations 001–008 and existing work were preserved. The current run added migrations 009 (scholarship evidence), 010 (regulation audit) and 011 (program availability), reused the program candidate/observation tables and made six more audited canonical updates and recorded one official closure notice. Three real university-linked scholarship opportunities and all three linked official regulation documents are now stored with provenance. There were no program or scholarship foreign-key orphans in the final integrity query.

## Execution and coverage

All 117 original records were revisited through the improved workflow. The original 310 distinct URLs (348 occurrences) remain 197 successful and 113 inaccessible; the bounded retry pass recovered no formerly unsuccessful original URL. Four verified current replacements were discovered and populated. The run recorded 35 new distinct supporting, replacement and regulation URLs, 30 with usable content. New source requests were bounded and respected the existing robots/access controls. The remaining original failures were 61 robots unavailable, 19 HTTP errors, 12 access denied, five rate limits, five timeouts, four DNS failures, two static-content failures, two explicit robots denials, two access challenges and one invalid URL. Targeted official discovery recovered current TUM Data Engineering and Analytics, TUM Informatics: Games Engineering, Notre Dame Computer Science and Engineering, and Royal Holloway Data Science and Analytics pages, and an explicit Darmstadt closure notice. Northumbria, Siegen, Delaware and RWTH Software Systems Engineering did not yield a sufficiently grounded exact identity. Oxford and Iowa State had unavailable robots rules and UCL returned HTTP 403. The optional `BRAVE_SEARCH_API_KEY` discovery provider was unconfigured. No paid search service was used. The complete per-URL, per-program and per-field report is `outputs/catalogue_comprehensive/comprehensive_report.json`.

| Metric | Before this milestone | Actual after |
|---|---:|---:|
| Canonical program rows | 117 | 117 |
| Universities | 80 | 80 |
| Field-of-study populated | 54 | 56 |
| Duration populated | 98 | 98 |
| Tuition/currency populated | 70 | 70 |
| Single legacy deadline populated | 89 | 89 |
| Requirements/language nonempty | 117 each | 117 each |
| Program URL populated | 114 | 114 |
| Programs with published research | 12 | 16 |
| Latest snapshot financial records | 1 | 9 |
| Latest snapshot deadline records | 4 | 14 |
| Latest snapshot academic requirement records | 1 | 16 |
| Latest snapshot study options | 8 | 13 |
| Latest snapshot document records | 0 | 30 |
| Latest snapshot application records | 5 | 8 |
| Latest snapshot teaching language records | 4 | 5 |
| Latest snapshot language-test records | 0 | 1 |
| Populated supported/conditional field entries in latest structured snapshots | 57 | 320 |
| Canonical program audit rows | 14 | 20 |
| University scholarship records | 0 | 3 |
| Scholarship regulation audit rows | 0 | 3 |
| Official closure notices | 0 | 1 |

The supported-field counts count individual populated fields with retained citations and supported, conditional or not-applicable status in the latest observation per program. They are evidence-grounding coverage, not an independently verified accuracy percentage. The final comparison contains 47 unchanged confirmed canonical comparisons, six actual changes, two unresolved differences, and 1,466 unresolved comparisons among 13 legacy fields across 117 programs. Sixteen identities are eligible/published (12 existing matches and four replacements); 17 remain unresolved, one historical source was withheld, one closure notice was retained, and 82 have no usable extraction. Ten programs have newly published or revised latest snapshots (14 total snapshots before, 24 after). Nonempty legacy values retain their previous uncertainty. No single fee or date was filled with a conditional, year-free, or ambiguously scoped record. The newly researched TUM program's existing tuition amount remains NULL because the official fee applies specifically to a defined applicant category and payment period; the actual stored structured record carries all of these qualifiers.

## Representative actual database improvements

| Program or opportunity | Old value | Actual current value and evidence |
|---|---|---|
| Notre Dame #26 field and URL | NULL field and outdated URL | Computer Science and Engineering, [official MS programme](https://cse.nd.edu/graduate/ms-in-computer-science-and-engineering/). Two intake-specific recurring deadlines are preserved without an invented year. |
| Royal Holloway #86 URL and fees | Outdated URL | [Current programme](https://www.royalholloway.ac.uk/studying-here/postgraduate/computer-science/data-science-and-analytics/), structured UK GBP 12,500 and EU/international GBP 25,500 annually, full-time 2027/28. A generic course-options block was excluded because it mixes a separate year-in-industry variant. |
| TUM #63 URL | Outdated URL | Retrieved official current Games Engineering page with structured EUR 6,800 semester tuition for international students from third countries. |
| Darmstadt #73 availability | No explicit availability flag | `closure_announced`, from the [department closure notice](https://www.informatik.tu-darmstadt.de/studium_fb20/im_studium/studiengaenge_liste/schliessung.en.jsp), explicitly listing Distributed Software Systems. The record remains in the catalogue with an availability warning. |
| Cornell #101 field | NULL | Computer Science. The official [MS program page](https://www.cs.cornell.edu/master-science-computer-science) explicitly refers to an MS in the field of Computer Science. |
| Cornell #101 deadline | Legacy 2027-01-01 | Structured January 18, fall admission, year unknown. [Official application page](https://www.cs.cornell.edu/master-science-computer-science/apply). The legacy date is retained as unverified because the source does not explicitly bind January 18 to a year. |
| TUM #1 program URL | `http://www.in.tum.de/en/for-prospective-students/masters-programs/data-engineering-and-analytics.html` | [Current official programme](https://www.tum.de/en/studies/degree-programs/detail/data-engineering-and-analytics-master-of-science-msc). Retrieved institutional homepage redirect, same official institutional domain, exact program name and grounded master degree support the change. |
| TUM #1 tuition | NULL | Structured EUR 6,800 per semester for international students from third countries, taken from the actual retrieved official program page. Search index text reported a different amount; the actual page was used. Winter/summer application periods are structured with no assumed year. The assessment-test date was excluded. |
| Trier #3 | No tuition record | Explicit tuition amount 0, separate semester contribution with amount unknown, three semesters with original prior-degree qualifier retained in evidence. |
| Freiburg #70 | One legacy estimated deadline | Four structured year-free windows by winter/summer and EU/non-EU status; German and/or English preserved in the teaching-language evidence. |
| Passau #20 | One legacy estimated deadline | Separate direct and uni-assist winter periods, and summer period, all year-free. |
| Göttingen #10 | English-only legacy language | Official English and German retained in the structured program observation. The partial-source difference is flagged and the canonical value remains awaiting review. |
| Bonn #65 | 24 legacy months | Four semesters full-time and six part-time remain distinct. |
| RWTH #6 | 24 months, English | Both confirmed; EUR 24,000 explicitly labelled course fee is recorded as other fee with unspecified payment period. |
| New Mexico #39 | Historical 2016–2017 catalogue | Withheld from current population. |
| Women in Engineering Scholarship | No row | RWTH Aachen university-linked opportunity; official regulation states 25% tuition coverage and contains program list, applicant conditions, documents and recurring application timing. |
| High Potential Student Grant | No row | University-linked, listing states up to 25% tuition coverage. Linked regulations preserve exact eligibility and application text. |
| Global Talent Scholarship | No row | University-linked, listing states up to 35% tuition coverage. The 2027 regulation is preserved with its conditions. |

Scholarship opportunities are associated with the institution and its explicit restricted scope. `program_id` remains NULL because these opportunities can apply to several specific programs and the current programme FK is singular. The UI labels them as university opportunities requiring a program eligibility check. No amount, currency, exact deadline year, or human verification is invented. Listing and regulation differences are preserved in the source-backed records. The [official scholarship listing](https://www.academy.rwth-aachen.de/en/services/scholarships) and individually retrieved regulation links are included in the export. The scholarship opportunity audit and three regulation audits contain source URL, retrieval timestamp, excerpts and previous/new values as applicable.

## Implementation and evaluation

The deterministic pipeline now distinguishes fully labelled intake/category windows and admission pathways, reads direct no-tuition labels separately from fees, recognises explicit title-degree headings and program-linked admissions sections, and rejects assessment-test dates as application deadlines. It preserves an explicit teaching-language alternative in evidence and avoids flattening its condition in the legacy field. The existing research validation and citation system remains in use. A configurable search-provider interface supports an optional Brave Search API key, and a reusable explicit-candidate research command accepts a JSON list of official discovery URLs. Cross-subdomain replacement is allowed only with a retrieved institutional-root redirect, original programme URL on that root, original failed retrieval, successful direct official evidence, exact name/degree, unique destination and transaction-time revalidation.

Hand-labelled evaluation in `scripts/evaluate_comprehensive.py` uses 20 exact fact tuples from seven audited cached program sources, including durations, conditional deadlines, fee distinctions and teaching languages. The old extraction matched 9/20 labels from 10 predicted tuples (90% precision, 45% recall); the improved extraction matched 20/20 from 20 predicted tuples (100% exact-match precision and recall on this selected regression set). These are targeted regression metrics, not an exhaustive or dataset-wide factual accuracy estimate. The test suite additionally checks wrong URL/degree identity, historical catalogue identification, cross-host redirects, source relevance, and rejects the TUM assessment date. The final focused regression run was 83 passed and four skipped. Six canonical changes, three scholarship inserts, three regulation updates and the closure notice passed isolated rehearsals and were subsequently verified in PostgreSQL. Final health returned ready, real MCP details were exercised for twelve programs, and actual search, comparison and inline-profile eligibility consumed the stored research. The existing JavaScript renderer was exercised using twelve real backend payloads. Closure status was returned in search, excluded from comparison ranking, and marked for eligibility review. Authentication was substituted only for the temporary test process; a logged-in browser and end-to-end chat conversation were not tested. The temporary service and all isolated backup clusters were stopped.

## Commands (Windows PowerShell)

Use the existing virtual environment at the project root. All of the following collection and preview commands are read-only against PostgreSQL. Original `outputs/catalogue_enrichment` artifacts are preserved, and this milestone's output lives in `outputs/catalogue_comprehensive`.

```powershell
$python = '.\.venv\Scripts\python.exe'
$out = 'outputs\catalogue_comprehensive'
& $python -B scripts\batch_enrichment.py --output $out --reextract
& $python -B scripts\batch_enrichment.py --output $out --retry-failed
& $python -B scripts\batch_enrichment.py --output $out --reextract
# Optional authorized search API: BRAVE_SEARCH_API_KEY in the local .env
# Alternatively, research explicit official URL candidates from a JSON list:
& $python -B scripts\research_replacement_candidates.py --output $out --candidates "$out\discovery_candidates.json"
(Get-ChildItem $out -Recurse -Filter result.json).Count
& $python -B scripts\evaluate_comprehensive.py
```

The historical plans in this run were already applied. For future work generate a new program comparison and fresh restricted archive, rehearse on a different free loopback port, then apply only the exact plan:

```powershell
$plan = "$out\new_population_plan.json"
$backup = 'backups\comprehensive_next'
& $python -B scripts\populate_enrichment.py --output $out --plan $plan
& $python -B scripts\enrichment_backup.py --output $backup --port 55441 --plan $plan
& $python -B db\migrate.py
& $python -B scripts\populate_enrichment.py --plan $plan --apply --verified-backup $backup
& $python -B scripts\export_comprehensive.py after
& $python -B scripts\report_comprehensive.py
```

The replacement and regulation plan stages use the same verified backup/apply command with their specific JSON plan. `scripts/preview_replacements.py` builds the exact replacement comparison from saved replacement candidates, and `scripts/scholarship_regulations.py` retrieves and previews official PDF regulations for named opportunities. The current replacement, additional replacement/availability and regulation plans are preserved as historical records. Generate fresh plans/backup directories for new changes. Replaying an already applied regulation is idempotent by scholarship and content hash; candidate imports retain exact snapshots and the program plan revalidates every proposed value.

## Backups and targeted rollback

Fresh restricted full archives and `verification.json` receipts are located in:

- `backups/comprehensive_20261223/` — before program and named opportunity inserts.
- `backups/comprehensive_regulations_20261223/` — before three regulation updates.
- `backups/comprehensive_replacement_20261223/` — before TUM URL replacement.

Each restore matched the public table counts and all program rows before rehearsing the exact plan. Archive and plan hashes were checked before application. The restore verification used `--no-owner --no-acl`; ownership/grants are outside the rehearsal scope. Protect these archives as sensitive application data. Do not routinely restore over the live database.

Canonical audit IDs 15?20 comprise this milestone's changes. IDs 15 and 16 correspond to Cornell `field` and TUM Data Engineering `program_url`; the final export contains the exact IDs for the three further URLs and Notre Dame field. To revert a specific field, first inspect the exact audit and current value. Use a transaction and compare-and-swap, and reject a rollback when a later audit exists. For the URL example:

```sql
BEGIN;
UPDATE programs p SET program_url = a.previous_value #>> '{}'
FROM research_enrichment_audit a
WHERE a.audit_id = 16 AND a.field_name='program_url'
 AND p.program_id=a.program_id AND p.program_url IS NOT DISTINCT FROM (a.new_value #>> '{}')
 AND NOT EXISTS (SELECT 1 FROM research_enrichment_audit later
   WHERE later.program_id=a.program_id AND later.field_name=a.field_name AND later.audit_id>a.audit_id)
RETURNING p.program_id,p.program_url;
-- Check exactly one expected row and COMMIT; otherwise ROLLBACK;
```

Use the same pattern with audit ID 15 and column `field`. Scholarship regulation audit rows store previous and new coverage/eligibility JSON. A targeted rollback of a selected regulation should lock the scholarship, verify that its current values still equal the audit's `new_values` and that no later regulation audit exists, then restore the two `previous_values` in a single transaction while retaining the audit. Removing the three newly created scholarship opportunities would be a separate authorized rollback of their exact IDs and dependent evidence rows after reviewing any later references. The pre-population archive is available for a separate isolated restore. No rollback was executed during this milestone.

## Artifacts and remaining gaps

`outputs/catalogue_comprehensive/database_before.json` and `database_after.json` contain actual canonical rows, published observations, scholarship evidence and audit records. The separate CSVs `programs_enriched.csv`, `financial.csv`, `deadlines.csv`, `academic.csv`, `language.csv`, `documents.csv`, `study_options.csv`, `application.csv`, `program.csv`, `professional.csv`, `scholarships.csv`, and `program_availability.csv` preserve related records and embedded evidence. The original catalogue export remains preserved. `comprehensive_report.json` includes per-program mapping decisions, every original URL and retrieval outcome, new sources, measurements and audit values. `evaluation.json`, `integrity_verification.json`, and `application_verification_final.json` contain the accuracy, DB and application check results.

The milestone is a real improvement but comprehensive coverage is incomplete. Remaining blockers include inaccessible/robots-restricted sources, unmatched program names and historic catalogues, optional search-provider credentials, and conditional facts outside the current deterministic grammar. The 117-row run produced four verified replacements, six canonical updates, one closure notice and substantial structured records, but the majority of programs still need reliable official source discovery. No attempt was made to bypass access restrictions. Candidate-level observations remain labelled automated and unreviewed. Search filters and comparison rankings still use legacy canonical fields with structured observations available through details/comparison and eligibility; applicant-specific fee and date filters require further conditional matching logic. Four earlier bounded Ollama calls timed out; this run prioritized deterministic replay. Full authenticated browser and chat orchestration remain outside verified scope.
