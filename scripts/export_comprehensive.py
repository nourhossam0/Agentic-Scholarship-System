"""Export current canonical and structured catalogue data from PostgreSQL."""
import csv,json,sys
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mcp_server.config import get_settings
from mcp_server.research_observations import read_observations
from scripts.batch_enrichment import catalogue,save


def csv_export(path, rows):
    if not rows:
        path.write_text('',encoding='utf-8')
        return
    with path.open('w',encoding='utf-8-sig',newline='') as file:
        writer=csv.DictWriter(file,fieldnames=rows[0].keys()); writer.writeheader()
        for row in rows:
            writer.writerow({k:json.dumps(v,ensure_ascii=False,default=str) if isinstance(v,(dict,list)) else v for k,v in row.items()})


def main():
    out=ROOT/'outputs/catalogue_comprehensive'; out.mkdir(exist_ok=True)
    phase=sys.argv[1] if len(sys.argv)>1 else 'after'
    if phase not in ('before','after'): raise ValueError('Expected before or after')
    with psycopg.connect(get_settings().database_url,row_factory=dict_row,options='-c default_transaction_read_only=on') as conn:
        assert conn.execute('select current_database() as name').fetchone()['name']=='admissions_agent'
        rows=catalogue(conn); ids=[r['program_id'] for r in rows]
        observations=read_observations(conn,ids)
        scholarships=conn.execute('SELECT * FROM scholarships ORDER BY scholarship_id').fetchall()
        evidence=conn.execute('SELECT * FROM research_scholarship_evidence ORDER BY scholarship_id').fetchall() if conn.execute("SELECT to_regclass('public.research_scholarship_evidence') IS NOT NULL AS present").fetchone()['present'] else []
        regulations=conn.execute('SELECT * FROM research_scholarship_regulation_audit ORDER BY regulation_id').fetchall() if conn.execute("SELECT to_regclass('public.research_scholarship_regulation_audit') IS NOT NULL AS present").fetchone()['present'] else []
        availability=conn.execute('SELECT * FROM research_program_availability ORDER BY program_id,created_at').fetchall() if conn.execute("SELECT to_regclass('public.research_program_availability') IS NOT NULL AS present").fetchone()['present'] else []
        audits=conn.execute('SELECT * FROM research_enrichment_audit ORDER BY audit_id').fetchall()
    counts={}; related=[]
    for pid, snapshots in observations.items():
        if not snapshots: continue
        for record in snapshots[0]['records']:
            section=record['section']; counts[section]=counts.get(section,0)+1
            related.append({'program_id':pid,'section':section,'candidate_id':snapshots[0]['candidate_id'],'fields':record['fields']})
    result={'programs':rows,'observations':observations,'scholarships':scholarships,'scholarship_evidence':evidence,'scholarship_regulation_audit':regulations,'program_availability':availability,'audit':audits,
            'summary':{'program_count':len(rows),'universities':len({r['university_id'] for r in rows}),'programs_with_observations':len(observations),
                       'latest_snapshot_records':counts,'scholarship_count':len(scholarships),'scholarship_regulation_updates':len(regulations),'availability_notices':len(availability),'audit_count':len(audits),
                       'coverage':{k:sum(r[k] is not None and str(r[k]).strip()!='' for r in rows) for k in rows[0]}}}
    save(out/f'database_{phase}.json',result)
    if phase=='after':
        csv_export(out/'programs_enriched.csv',rows)
        for section in ('financial','deadlines','academic','language','professional','documents','study_options','application','program'):
            csv_export(out/f'{section}.csv',[r for r in related if r['section']==section])
        csv_export(out/'scholarships.csv',scholarships)
        csv_export(out/'program_availability.csv',availability)
    print(json.dumps(result['summary'],indent=2))


if __name__=='__main__':main()
