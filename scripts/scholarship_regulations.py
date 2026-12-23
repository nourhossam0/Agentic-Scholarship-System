"""Retrieve only the regulations linked by already planned official opportunities."""
import json,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from research_engine import ResearchResult
from research_engine.config import FetchConfig
from research_engine.http_fetcher import HttpFetcher
from research_engine.retrieval import retrieve_content,ContentResult
from research_engine.scholarship_enrichment import regulation_proposal
from scripts.batch_enrichment import save

out=ROOT/'outputs/catalogue_comprehensive'
items=[e['scholarship'] for e in json.loads((out/'population_plan.json').read_text(encoding='utf-8')) if 'scholarship' in e]
cache={}
for path in out.glob('*/research.json'):
    for page in ResearchResult.model_validate_json(path.read_text(encoding='utf-8')).sources.values():
        if page.success: cache[page.requested_url]=page
client=HttpFetcher(FetchConfig(total_timeout=30,max_retries=1))
entries=[]
for item in items:
    url=item['regulation_url']; path=out/('regulation-'+hashlib.sha256(url.encode()).hexdigest()[:12]+'.json')
    page=cache.get(url)
    if page is None and path.exists(): page=ContentResult.model_validate_json(path.read_text(encoding='utf-8'))
    if page is None: page=retrieve_content(url,http=client)
    save(path,page.model_dump(mode='json'))
    proposal=regulation_proposal(item,page)
    print(item['name'],page.success,page.error,'facts',bool(proposal),flush=True)
    if proposal: entries.append({'comparison':{'status':'scholarship_regulation','fields':{}},'regulation':proposal})
save(out/'regulation_plan.json',entries)
