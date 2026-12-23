# Research-to-existing-detail milestone — 2026-12-23

The actual application database was read only. All migrations, imports and
publications described here were performed on a verified isolated restored copy.
No real human review or attestation was invented.

## Batch and measured coverage

| Existing catalogue entry | Retrieval | Machine identity suggestion | Structured outcome |
|---|---|---|---|
| University of Freiburg, Computer Science, #70 | Two same-origin pages; partial | Matched exact URL, university and name | Initial extraction: name and URL. Deterministic replay additionally found a four-semester study option; no fees, deadlines or requirements. |
| Rutgers University, Computer Science, #32 | Four same-origin pages; partial | Matched exact URL, university, degree and the specifically grounded subject beneath a generic heading | Program name, field and degree; one conditional academic requirement preserving a degree-or-prerequisite alternative. No fees or deadlines. |
| University of Oxford, Software Engineering, #88 | Failed: robots rules unavailable | Unresolved | No usable records. |
| Northumbria University, Computer Science, #85 | Failed: HTTP 404 | Unresolved | No usable records. The research attempt used the page URL without its fragment; no equivalence to a replacement is assumed. |
| University College London, Computer Graphics, Vision and Imaging, #46 | Current official page failed: HTTP 403 | Unresolved | No usable records. The catalogue URL differs from the current page; no alias was assumed. |

All matches are machine suggestions, not human confirmation. The Rutgers
admissions record carries `program_scope_review` and `condition_review` and
the three source citations; the duplicated “or or” in the original statement
remains for human interpretation. Both successful sources were marked partial
because static retrieval might omit JavaScript-dependent information.

The Freiburg page visibly contains study, language and multiple applicant- and
intake-specific deadline details, but the deterministic output did not capture
those deadlines or language conditions. Rutgers' saved admissions source has
GRE and category-specific deadlines that were not extracted as program-scoped
records. No official tuition schedule was retrieved. These are observed
extraction gaps, not proof that no such information exists.

A bounded Freiburg hybrid replay made two local-model calls, each timed out,
and added no facts. It did not run indefinitely. The deterministic outputs and
complete source evidence remain under the ignored `outputs/milestone_20261223_*`
folders; no retrieved fact was labeled human verified.

## Isolated end-to-end result

The restored copy has three published unreviewed snapshots for two programs:
Rutgers has one snapshot containing one academic record, and Freiburg has an
initial snapshot plus the replay containing one study-option record. No
extracted fee or deadline records were published. The existing program-detail
tool and FastAPI route returned those snapshots, and the existing JavaScript
rendered their source links, values and unreviewed labels. Authentication and
the agent/MCP transport were stubbed for that test; it was not a live browser
test. Legacy values were not modified. The original application database has
zero newly published observations from this work.

The full archive was restored into the separate cluster and table counts matched;
see `research_observation_deployment_20261223.md` for verification limits and
the approval-gated deployment procedure. The restore contains application data
and is retained in the stopped disposable cluster; protect it like the backup.
