#!/bin/bash
# Runs once, when the database volume is empty. Creates two least-privilege roles and loads the seed.
set -euo pipefail
export PGUSER="${POSTGRES_USER:-postgres}" PGDATABASE="$POSTGRES_DB"   # psql would otherwise use the database "postgres"
secret() { cat "${SECRETS_DIR:-/run/studyqa}/$1"; }
SEED="${SEED_DIR:-/seed}"
psql -q -v ON_ERROR_STOP=1 -v app_pw="$(secret app)" -v mcp_pw="$(secret mcp)" -v db="$POSTGRES_DB" <<'SQL'
CREATE ROLE studyqa_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE studyqa_tools LOGIN PASSWORD :'mcp_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO studyqa_app, studyqa_tools;
GRANT TEMPORARY ON DATABASE :"db" TO studyqa_app;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO studyqa_app;
GRANT USAGE ON SCHEMA public TO studyqa_tools;
SQL
for file in "$SEED"/01_schema.sql "$SEED"/02_catalogue.sql; do
  PGOPTIONS='-c role=studyqa_app' psql -q -v ON_ERROR_STOP=1 -f "$file" >/dev/null
done
echo "studyqa: catalogue seed loaded"
