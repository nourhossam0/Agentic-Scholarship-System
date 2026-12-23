"""Preview or apply a previously generated catalogue enrichment comparison."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp_server.config import get_settings
from research_engine.catalogue_enrichment import apply, preview, unresolved_fields
from research_engine.extraction_models import ExtractionResult
from research_engine import ResearchResult
from research_engine.scholarship_enrichment import opportunities, persist, persist_regulation
from research_engine.official_replacement import apply_replacement
from research_engine.retrieval import ContentResult
from research_engine.program_availability import persist_closure
from scripts.batch_enrichment import save


def serial(value):
    return json.loads(json.dumps(value, default=str, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'outputs' / 'catalogue_enrichment')
    parser.add_argument('--database', choices=('admissions_agent','enrichment_test'), default='admissions_agent')
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--verified-backup', type=Path, help='Verified archive directory containing the exact rehearsed plan hash')
    parser.add_argument('--program-id', type=int, action='append')
    args = parser.parse_args()
    options = '' if args.apply else '-c default_transaction_read_only=on'
    with psycopg.connect(get_settings().database_url, row_factory=dict_row, options=options) as conn:
        identity = conn.execute('SELECT current_database() AS name, inet_server_port() AS port').fetchone()
        if identity['name'] != args.database or (args.database == 'enrichment_test' and identity['port'] == 5432):
            raise RuntimeError('Unexpected database')
        if args.apply:
            if args.database == 'admissions_agent':
                if not args.verified_backup:
                    raise ValueError('Application writes require --verified-backup from enrichment_backup.py --plan')
                verification = json.loads((args.verified_backup / 'verification.json').read_text(encoding='utf-8'))
                if (not verification.get('program_rows_equal') or
                        verification.get('rehearsed_plan_sha256') != hashlib.sha256(args.plan.read_bytes()).hexdigest() or
                        verification.get('sha256') != hashlib.sha256((args.verified_backup / 'application.dump').read_bytes()).hexdigest()):
                    raise ValueError('Backup archive or isolated plan verification does not match')
            entries = json.loads(args.plan.read_text(encoding='utf-8'))
            for entry in entries:
                if entry['comparison']['status'] == 'availability':
                    persist_closure(conn,entry['availability']); print('Availability:',entry['availability']['program_id'],flush=True)
                    continue
                if entry['comparison']['status'] == 'replacement':
                    comparison = entry['comparison']
                    result = ExtractionResult.model_validate(entry['extraction'])
                    print('Replacement:',apply_replacement(conn,comparison['program_id'],result,
                        ContentResult.model_validate(entry['home']),ContentResult.model_validate(entry['old_source']),comparison),flush=True)
                    continue
                if entry['comparison']['status'] == 'scholarship_regulation':
                    print('Scholarship regulation:',persist_regulation(conn,entry['regulation']),flush=True)
                    continue
                if entry['comparison']['status'] == 'scholarship':
                    print('Scholarship:', persist(conn, entry['scholarship']), flush=True)
                    continue
                if entry['comparison']['status'] != 'matched':
                    continue
                result = ExtractionResult.model_validate(entry['extraction'])
                pid = entry['comparison']['program_id']
                fresh = preview(conn, result, pid)
                if serial(fresh) != entry['comparison']:
                    raise ValueError(f'Program {pid}: comparison changed, regenerate plan')
                changed = apply(conn, result, pid, fresh)
                print(f'{pid}: {changed}', flush=True)
            return
        # Existing observations can support enrichment even when a new fetch fails.
        candidates = {}
        for row in conn.execute('''SELECT o.program_id,c.extraction_result FROM research_program_observations o
            JOIN research_program_candidates c USING(candidate_id) ORDER BY o.published_at'''):
            candidates[row['program_id']] = ExtractionResult.model_validate(row['extraction_result'])
        for path in args.output.glob('*/extraction.json'):
            pid = int(path.parent.name)
            result = ExtractionResult.model_validate_json(path.read_text(encoding='utf-8'))
            previous = candidates.get(pid)
            if previous and (list(previous.records()),previous.sources,previous.target) == (list(result.records()),result.sources,result.target):
                continue
            if pid not in candidates or preview(conn, result, pid)['status'] == 'matched':
                candidates[pid] = result
        entries = []
        scholarship_items = {}
        for row in conn.execute('SELECT * FROM programs ORDER BY program_id'):
            pid = row['program_id']
            if args.program_id and pid not in args.program_id:
                continue
            result = candidates.get(pid)
            if result is None:
                entries.append({'comparison': serial({'program_id':pid,'status':'no_extraction','fields':unresolved_fields(row)}), 'extraction': None})
                continue
            plan = preview(conn, result, pid)
            entries.append({'comparison': serial(plan), 'extraction': result.model_dump(mode='json')})
            if plan['status'] == 'matched':
                print(pid, {k:v['status'] for k,v in plan['fields'].items() if v['status'] != 'unresolved'}, flush=True)
                path = args.output / str(pid) / 'research.json'
                if path.exists():
                    university = conn.execute('SELECT name,website FROM universities WHERE university_id=%s',(row['university_id'],)).fetchone()
                    research = ResearchResult.model_validate_json(path.read_text(encoding='utf-8'))
                    for item in opportunities(research,row['university_id'],university['name'],university['website']):
                        scholarship_items[item['key']] = item
        for item in scholarship_items.values():
            entries.append({'comparison':{'status':'scholarship','fields':{}},'scholarship':item})
        save(args.plan, entries)


if __name__ == '__main__':
    main()
