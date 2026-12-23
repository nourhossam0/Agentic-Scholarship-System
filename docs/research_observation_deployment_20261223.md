# Research observation deployment — review before authorization

No application migration or publication was performed on 2026-12-23. This
procedure is prepared for a later explicit authorization, not an instruction
to execute it now.

## What would change

Migrations 004–006 add candidate snapshots, field review and promotion audit,
and a link from an existing program to a complete candidate observation. The
new link does not update legacy fees, deadlines, requirements or field values.
The existing detail tool and page display linked research separately as
automatically extracted, including source excerpts, scope, uncertainty and any
exact local field decisions. Local decisions are not authenticated and do not
verify the rest of a record. A machine match is a suggestion requiring review.

## Verified backup and isolated rehearsal

`backups/milestone_20261223_verified/application.dump` is a full custom-format
PostgreSQL archive stored in an ACL-restricted directory. `metadata.json`
contains its creation time and SHA-256; `restore_verification.json` records the
checks. The archive was fully restored to a verified separate local cluster,
with `--no-owner --no-acl`; the hash, public table set and all 17 public-table
row counts matched at comparison. This does not verify ownership/grants or
prove application behavior. The restored copy contains sensitive application
data, is retained in the disposable cluster, and must be protected accordingly.
The cluster was stopped after work. The backup is a point-in-time snapshot;
refresh and verify it immediately before any real deployment if data changed.

On that restored copy, `db/migrate.py --status`, `db/migrate.py`, and a second
status check completed with checksums for 001–006. Two real unreviewed
observations were published on the copy only. The FastAPI detail route and
existing JavaScript renderer were exercised with authentication and MCP
transport stubbed; this was not a browser or full production startup test.

## Before authorizing writes

1. Confirm the exact target database and environment without printing its DSN;
   check `python db/migrate.py --status` and investigate any new migration or
   checksum difference. Recheck backup age, restricted access and restore plan,
   including ownership, grants, sequences, roles and a current restore rehearsal.
2. Review migrations 004, 005 and 006, database-role permissions, the table
   locks used by publication, downtime/rollback procedures and storage growth.
   Coordinate a maintenance window and obtain explicit deployment approval.
3. Review each official page and the machine match, especially the Rutgers
   generic-heading identity. Confirm source accuracy, scope, conflicting values
   and partial retrieval. Automated observations remain unreviewed; publication
   is not an operator attestation or a decision that data is current.
4. After authorization, using the confirmed environment, run:

   ```powershell
   python db/migrate.py --status
   python db/migrate.py
   python db/migrate.py --status
   ```

   Stop on any unexpected output or failure; do not edit an applied migration.
5. Preview each extraction first. This command is read-only:

   ```powershell
   python scripts/publish_research.py outputs/milestone_20261223_rutgers/extraction.json
   python scripts/publish_research.py outputs/milestone_20261223_freiburg_replay/extraction.json
   ```

   After explicit authorization of each matched observation, rerun the desired
   command with `--publish`. It imports the immutable candidate and publishes
   the observation in one transaction. Unresolved matches fail without a write.
   No human review is created by this command.
6. Check the program detail endpoint and UI, verify that unreviewed and partial
   warnings and exact source links appear, and confirm legacy program values
   have not changed. Monitor failures and database load. Publishing currently
   reads all observations for a program; pagination and stronger access controls
   are needed before scaling. Do not claim the assistant can use this research
   until its tool-result path has been separately implemented and tested.

Any later legacy-column promotion has its own preview, attestation, explicit
confirmation and audit requirements; it is not part of this deployment.
