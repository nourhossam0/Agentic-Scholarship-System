"""Create and verify a restricted PostgreSQL archive in a disposable local cluster."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp_server.config import get_settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pg-bin', type=Path, default=Path(r'C:\Program Files\PostgreSQL\17\bin'))
    parser.add_argument('--port', type=int, default=55439)
    parser.add_argument('--plan', type=Path, help='Also rehearse a previously generated population plan')
    args = parser.parse_args()
    url = get_settings().database_url
    with psycopg.connect(url, options='-c default_transaction_read_only=on') as original:
        database, port = original.execute('select current_database(),inet_server_port()').fetchone()
        if database != 'admissions_agent' or port == args.port:
            raise ValueError('Unexpected source database or overlapping restore port')
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    identity = subprocess.check_output(['whoami'], text=True).strip()
    subprocess.run(['icacls', str(folder), '/inheritance:r', '/grant:r', identity + ':(OI)(CI)F'], check=True, stdout=subprocess.DEVNULL)
    info = conninfo_to_dict(url)
    env = os.environ.copy()
    for key, var in [('host','PGHOST'),('port','PGPORT'),('user','PGUSER'),('password','PGPASSWORD'),('dbname','PGDATABASE')]:
        if key in info:
            env[var] = info[key]
    archive = folder / 'application.dump'
    def pg(command, *arguments, environment=None, **kwargs):
        return subprocess.run([str(args.pg_bin / (command + '.exe')), *map(str, arguments)], check=True, env=environment, **kwargs)
    pg('pg_dump','-Fc','--file',archive,environment=env)
    with (folder/'archive_listing.txt').open('wb') as listing:
        pg('pg_restore','--list',archive,stdout=listing)
    password = secrets.token_urlsafe(32)
    password_file = folder/'temporary_password.txt'
    password_file.write_text(password + '\n',encoding='ascii')
    cluster = folder/'cluster'
    try:
        pg('initdb','-D',cluster,'-U','enrichment_test','-A','scram-sha-256','--pwfile',password_file,'--encoding=UTF8',stdout=subprocess.DEVNULL)
    finally:
        password_file.unlink(missing_ok=True)
    pg('pg_ctl','-D',cluster,'-l',folder/'postgres.log','-o',f'-p {args.port} -h 127.0.0.1','-w','start',stdout=subprocess.DEVNULL)
    restore_env = {**os.environ,'PGHOST':'127.0.0.1','PGPORT':str(args.port),'PGUSER':'enrichment_test','PGPASSWORD':password,'PGDATABASE':'postgres'}
    test_url = make_conninfo(host='127.0.0.1',port=args.port,user='enrichment_test',password=password,dbname='enrichment_test')
    try:
        pg('createdb','enrichment_test',environment=restore_env)
        pg('pg_restore','-d','enrichment_test','--no-owner','--no-acl','--exit-on-error',archive,environment=restore_env)
        with psycopg.connect(url,options='-c default_transaction_read_only=on') as original, psycopg.connect(test_url,options='-c default_transaction_read_only=on') as restored:
            query = "select tablename from pg_tables where schemaname='public' order by tablename"
            original_tables = original.execute(query).fetchall()
            assert original_tables == restored.execute(query).fetchall()
            counts = {}
            for (table,) in original_tables:
                count = sql.SQL('select count(*) from {}').format(sql.Identifier(table))
                counts[table] = original.execute(count).fetchone()[0]
                assert counts[table] == restored.execute(count).fetchone()[0],table
            assert original.execute('select * from programs order by program_id').fetchall() == restored.execute('select * from programs order by program_id').fetchall()
        verification = {'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'row_counts':counts,'program_rows_equal':True}
        if args.plan:
            test_env = {**os.environ,'DATABASE_URL':test_url}
            subprocess.run([sys.executable,'-B','db/migrate.py'],env=test_env,cwd=ROOT,check=True)
            subprocess.run([sys.executable,'-B','scripts/populate_enrichment.py','--database','enrichment_test','--plan',str(args.plan.resolve()),'--apply'],env=test_env,cwd=ROOT,check=True)
            entries = json.loads(args.plan.read_text(encoding='utf-8'))
            changes = 0
            with psycopg.connect(test_url,options='-c default_transaction_read_only=on') as restored:
                for entry in entries:
                    comparison = entry['comparison']
                    if comparison['status'] == 'availability':
                        item=entry['availability']
                        assert restored.execute('SELECT count(*) FROM research_program_availability WHERE program_id=%s AND source_hash=%s',(item['program_id'],item['source_hash'])).fetchone()[0]==1
                        continue
                    if comparison['status'] == 'replacement':
                        pid=comparison['program_id']
                        for field,entry in comparison['fields'].items():
                            value=entry['new']
                            assert restored.execute(sql.SQL('SELECT {} FROM programs WHERE program_id=%s').format(sql.Identifier(field)),(pid,)).fetchone()[0]==value
                            assert restored.execute('''SELECT count(*) FROM research_enrichment_audit a JOIN research_program_observations o USING(candidate_id)
                                WHERE a.program_id=%s AND a.field_name=%s AND a.new_value=to_jsonb(%s::text)''',(pid,field,value)).fetchone()[0]==1
                            changes += 1
                        continue
                    if comparison['status'] == 'scholarship_regulation':
                        item = entry['regulation']
                        assert restored.execute('''SELECT count(*) FROM research_scholarship_regulation_audit a
                            JOIN research_scholarship_evidence e USING(scholarship_id)
                            WHERE e.opportunity_key=%s AND a.source_hash=%s''',(item['key'],item['source_hash'])).fetchone()[0] == 1
                        continue
                    if comparison['status'] == 'scholarship':
                        item = entry['scholarship']
                        assert restored.execute('''SELECT count(*) FROM scholarships s JOIN research_scholarship_evidence e USING(scholarship_id)
                            WHERE e.opportunity_key=%s AND s.name=%s AND s.university_id=%s AND s.program_id IS NULL''',
                            (item['key'],item['name'],item['university_id'])).fetchone()[0] == 1
                        continue
                    if comparison['status'] != 'matched':
                        continue
                    for field, value in comparison['fields'].items():
                        if value['status'] not in ('populate','correct'):
                            continue
                        pid = comparison['program_id']
                        current = restored.execute(sql.SQL('SELECT {} FROM programs WHERE program_id=%s').format(sql.Identifier(field)),(pid,)).fetchone()[0]
                        new = value['new']
                        assert (Decimal(current) == Decimal(new) if field == 'duration_months' else current == new)
                        assert restored.execute('''SELECT count(*) FROM research_enrichment_audit
                            WHERE program_id=%s AND field_name=%s AND candidate_id=%s''',
                            (pid,field,comparison['candidate_id'])).fetchone()[0] == 1
                        changes += 1
            verification['rehearsed_changes'] = changes
            verification['rehearsed_plan_sha256'] = hashlib.sha256(args.plan.read_bytes()).hexdigest()
        (folder/'verification.json').write_text(json.dumps(verification,indent=2),encoding='utf-8')
        print('Verified archive and isolated restore:',folder)
    finally:
        pg('pg_ctl','-D',cluster,'-m','fast','-w','stop',stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    main()
