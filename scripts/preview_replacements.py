"""Preview only exact identity replacement candidates on a verified institution domain."""
import argparse,json,sys,hashlib
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from mcp_server.config import get_settings
from research_engine import ResearchResult,extract_program
from research_engine.retrieval import ContentResult
from research_engine.official_replacement import replacement_preview
from research_engine.program_availability import closure_proposal
from scripts.batch_enrichment import save
out=ROOT/'outputs/catalogue_comprehensive'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--plan',type=Path,default=out/'replacement_plan.json')
args=parser.parse_args()
entries=[]
with psycopg.connect(get_settings().database_url,row_factory=dict_row,options='-c default_transaction_read_only=on') as conn:
    directories = {p.parent for p in out.glob('*/discovered_research.json')} | {p.parent for p in out.glob('*/replacement_*_research.json')}
    for directory in directories:
        pid=int(directory.name); row=conn.execute('SELECT p.program_id,p.name,p.program_url,u.website FROM programs p JOIN universities u USING(university_id) WHERE program_id=%s',(pid,)).fetchone()
        cache=lambda url:ContentResult.model_validate_json((out/'urls'/(hashlib.sha256(url.encode()).hexdigest()+'.json')).read_text(encoding='utf-8'))
        try:
            home=cache(row['website']); old=cache(row['program_url'])
        except (FileNotFoundError,TypeError):
            print(pid,'no original failed URL remains in the cache for the current catalogue',flush=True)
            continue
        choices=[]
        for source in directory.glob('replacement_*_primary.json'):
            closure=closure_proposal(row,ContentResult.model_validate_json(source.read_text(encoding='utf-8')),home)
            if closure:
                entries.append({'comparison':{'status':'availability','program_id':pid,'fields':{}},'availability':closure})
                print(pid,'official closure notice',flush=True)
                break
        for path in directory.glob('*_research.json'):
            result=extract_program(ResearchResult.model_validate_json(path.read_text(encoding='utf-8')))
            save(path.with_name(path.name.replace('_research.json','_extraction.json')),result.model_dump(mode='json'))
            plan=replacement_preview(conn,pid,result,home,old)
            print(pid,result.program.name,result.program.degree_level,'eligible',bool(plan),flush=True)
            if plan:
                facts=sum(state.status in ('supported','conditional') for _,record in result.records() for state in record.provenance.values())
                choices.append((facts,-len(plan['fields']['program_url']['new']),plan,result))
        if choices:
            _,_,plan,result=max(choices,key=lambda choice:choice[:2])
            entries.append({'comparison':plan,'extraction':result.model_dump(mode='json'),'home':home.model_dump(mode='json'),'old_source':old.model_dump(mode='json')})
save(args.plan,entries)
