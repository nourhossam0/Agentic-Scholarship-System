"""Report catalogue enrichment progress and export the canonical program dataset."""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp_server.config import get_settings
from scripts.batch_enrichment import catalogue, save


def present(value):
    return value is not None and str(value).strip() != ''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'outputs' / 'catalogue_enrichment')
    args = parser.parse_args()
    baseline = json.loads((args.output / 'baseline.json').read_text(encoding='utf-8'))
    with psycopg.connect(get_settings().database_url, row_factory=dict_row, options='-c default_transaction_read_only=on') as conn:
        if conn.execute('select current_database() as name').fetchone()['name'] != 'admissions_agent':
            raise RuntimeError('Unexpected database')
        current = catalogue(conn)
        audits = conn.execute('SELECT * FROM research_enrichment_audit ORDER BY audit_id').fetchall()
    urls = {r[k] for r in baseline for k in ('program_url','source_url','university_url') if r[k]}
    retrieved = {}
    for path in (args.output / 'urls').glob('*.json'):
        doc = json.loads(path.read_text(encoding='utf-8'))
        if doc.get('success') and re.search(r"making sure you.re not a bot|access denied|just a moment|verify you are human", doc.get('title') or '', re.I):
            doc['success'], doc['error'] = False, 'access_challenge'
        retrieved[doc['requested_url']] = {k:doc.get(k) for k in ('requested_url','final_url','status_code','success','error','cause','retrieved_at')}
    results = {}
    for path in args.output.glob('*/result.json'):
        row = json.loads(path.read_text(encoding='utf-8'))
        results[row['program_id']] = row
    field_results = {}
    for plan_path in (args.output / 'pilot_population_plan.json', args.output / 'final_population_plan.json'):
        if plan_path.exists():
            for entry in json.loads(plan_path.read_text(encoding='utf-8')):
                comparison = entry['comparison']
                field_results[comparison['program_id']] = comparison['fields']
    verification_plan = args.output / 'verification_plan.json'
    if verification_plan.exists():
        for entry in json.loads(verification_plan.read_text(encoding='utf-8')):
            comparison = entry['comparison']
            fields = field_results.setdefault(comparison['program_id'], {})
            for name, value in comparison['fields'].items():
                if value['status'] == 'confirmed' and fields.get(name, {}).get('status') in (None,'unresolved'):
                    fields[name] = value
    changed_fields = {(audit['program_id'],audit['field_name']) for audit in audits}
    verified_fields = sum(field['status'] == 'confirmed' and (pid,name) not in changed_fields
                          for pid,fields in field_results.items() for name,field in fields.items())
    conflicting = 0
    supporting_urls = {}
    for path in args.output.glob('*/research.json'):
        research = json.loads(path.read_text(encoding='utf-8'))
        for source in research['sources'].values():
            address = source['requested_url']
            if address not in urls:
                supporting_urls[address] = supporting_urls.get(address, False) or bool(source.get('success'))
    for result in results.values():
        replacement = result.get('replacement_attempt')
        if replacement and replacement.get('requested_url') not in urls:
            address = replacement['requested_url']
            supporting_urls[address] = supporting_urls.get(address, False) or bool(replacement.get('success'))
    evidence_refs = 0
    valid_refs = 0
    for path in args.output.glob('*/extraction.json'):
        result = json.loads(path.read_text(encoding='utf-8'))
        sources = {s['source_id'] for s in result['sources']}
        chunks = {c['chunk_id']: c['source_id'] for c in result['evidence_chunks']}
        records = [result['program'], result['university']]
        for section in ('study_options','financial','academic','language','professional','documents','deadlines','application'):
            records.extend(result[section])
        for record in records:
            for field in record['provenance'].values():
                conflicting += field['status'] == 'conflicting'
                for candidate in field['candidates']:
                    for ref in candidate['evidence']:
                        evidence_refs += 1
                        valid_refs += ref['source_id'] in sources and chunks.get(ref['chunk_id']) == ref['source_id']
    coverage = {key: {'before':sum(present(r[key]) for r in baseline), 'after':sum(present(r[key]) for r in current)} for key in baseline[0]}
    report = {'programs':len(current), 'universities':len({r['university_id'] for r in current}), 'distinct_dataset_urls':len(urls),
              'attempted_dataset_urls':len(urls & retrieved.keys()), 'successful_dataset_urls':sum(bool(retrieved[u]['success']) for u in urls & retrieved.keys()),
              'failed_dataset_urls':sum(not retrieved[u]['success'] for u in urls & retrieved.keys()),
              'unattempted_urls':sorted(urls-retrieved.keys()), 'url_failures':dict(Counter(retrieved[u]['error'] for u in urls & retrieved.keys() if not retrieved[u]['success'])),
              'program_results':dict(Counter(r['status'] for r in results.values())), 'processed_programs':len(results),
              'matched_programs':sum((r.get('match') or {}).get('status') == 'matched' for r in results.values()),
              'updated_programs':len({r['program_id'] for r in audits}), 'populated_fields':sum(r['previous_value'] is None or r['previous_value']=='' for r in audits),
              'corrected_fields':sum(r['previous_value'] is not None and r['previous_value']!='' for r in audits), 'coverage':coverage,
              'confirmed_fields':verified_fields, 'conflicting_extracted_fields':conflicting,
              'supporting_urls_attempted':len(supporting_urls), 'supporting_urls_researched':sum(supporting_urls.values()),
              'unresolved_field_count':sum(field['status'] in ('unresolved','unresolved_difference') for fields in field_results.values() for field in fields.values()),
              'programs_with_unresolved_fields':sum(any(field['status'] in ('unresolved','unresolved_difference') for field in fields.values()) for fields in field_results.values()),
              'citation_reference_validity':{'valid':valid_refs,'total':evidence_refs},
              'field_results':field_results,
              'audit':audits, 'url_results':list(retrieved.values()), 'per_program_results':list(results.values())}
    save(args.output / 'report.json',report)
    with (args.output / 'programs_enriched.csv').open('w',encoding='utf-8-sig',newline='') as file:
        writer = csv.DictWriter(file, fieldnames=list(current[0])); writer.writeheader(); writer.writerows(current)
    print(json.dumps({k:v for k,v in report.items() if k not in ('audit','url_results','per_program_results','unattempted_urls','coverage','field_results')},indent=2))


if __name__ == '__main__':
    main()
