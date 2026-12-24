"""Container start: read generated secrets, migrate, apply grants, run the web app."""
import os
import runpy
import sys
from pathlib import Path

import psycopg

SECRETS = Path("/run/studyqa")


def secret(name: str) -> str:
    return (SECRETS / name).read_text().strip()


def url(role: str, name: str) -> str:
    return f"postgresql://{role}:{secret(name)}@{os.environ.get('DB_HOST', 'db')}:5432/{os.environ.get('POSTGRES_DB', 'studyqa')}"


os.environ["DATABASE_URL"] = url("studyqa_app", "app")
os.environ["MCP_DATABASE_URL"] = url("studyqa_tools", "mcp")
os.environ["SECRET_KEY"] = secret("session")
sys.path.insert(0, "/app")
sys.argv = ["db/migrate.py"]
runpy.run_path("/app/db/migrate.py", run_name="__main__")
for loader in ("load_new_programs", "load_scholarships", "load_program_costs", "load_program_requirements"):
    sys.argv = [f"scripts/{loader}.py"]
    runpy.run_path(f"/app/scripts/{loader}.py", run_name="__main__")
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    conn.execute(Path("/app/db/grants.sql").read_text())
if len(os.environ.get("RUN_COMMAND", "").split()) > 0:
    os.execvp("python", ["python", *os.environ["RUN_COMMAND"].split()])
os.execvp("python", ["python", "-m", "backend.main"])
