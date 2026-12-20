
import os
import csv
from pathlib import Path
from datetime import datetime

import psycopg
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL missing from .env")

backup_dir = Path("backups")
backup_dir.mkdir(exist_ok=True)

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

tables = {
    "universities": "university_id",
    "programs": "program_id"
}

with psycopg.connect(DATABASE_URL) as conn:
    with conn.cursor() as cur:

        for table, id_column in tables.items():

            filename = backup_dir / f"{table}_{timestamp}.csv"

            query = f"""
                COPY (
                    SELECT *
                    FROM public.{table}
                    ORDER BY {id_column}
                )
                TO STDOUT WITH (FORMAT CSV, HEADER TRUE)
            """

            with cur.copy(query) as copy:
                with filename.open("wb") as f:
                    for block in copy:
                        f.write(block)

            cur.execute(f"SELECT COUNT(*) FROM public.{table}")
            count = cur.fetchone()[0]

            print(f"{table}: {count} rows backed up")
            print(f"File: {filename}")

print("\nBACKUP COMPLETED SUCCESSFULLY")
