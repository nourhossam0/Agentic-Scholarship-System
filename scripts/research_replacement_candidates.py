"""Research explicit official replacement candidates obtained through search."""
import argparse,hashlib,json,sys
from pathlib import Path
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from research_engine import ResearchLimits,research_university,extract_program,retrieve_content
from research_engine.retrieval import ContentResult
from research_engine.http_fetcher import HttpFetcher
from research_engine.config import FetchConfig
from scripts.batch_enrichment import save


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidates',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=ROOT/'outputs/catalogue_comprehensive')
    args=parser.parse_args()
    baseline={r['program_id']:r for r in json.loads((args.output/'baseline.json').read_text(encoding='utf-8'))}
    for item in json.loads(args.candidates.read_text(encoding='utf-8-sig')):
        pid=item['program_id'];url=item['url'];row=baseline[pid];directory=args.output/str(pid)
        home_path=args.output/'urls'/(hashlib.sha256(row['university_url'].encode()).hexdigest()+'.json')
        home=ContentResult.model_validate_json(home_path.read_text(encoding='utf-8'))
        host=(urlsplit(home.final_url or '').hostname or '').removeprefix('www.');candidate_host=urlsplit(url).hostname or ''
        if not home.success or not host or not (candidate_host==host or candidate_host.endswith('.'+host)):
            print(pid,'candidate outside retrieved official institution domain',flush=True);continue
        stem='replacement_'+hashlib.sha256(url.encode()).hexdigest()[:12]
        path=directory/(stem+'_primary.json')
        if path.exists():page=ContentResult.model_validate_json(path.read_text(encoding='utf-8'))
        else:
            page=retrieve_content(url,http=HttpFetcher(FetchConfig(total_timeout=20,max_retries=1)));save(path,page.model_dump(mode='json'))
        print(pid,page.success,page.error,flush=True)
        research_path=directory/(stem+'_research.json')
        if page.success and not research_path.exists():
            research=research_university(row['university_name'],url,program_urls=[url],limits=ResearchLimits(max_programs=1,max_pages=5,max_depth=2,total_timeout=30),cached_pages={url:page})
            save(research_path,research.model_dump(mode='json'));save(directory/(stem+'_extraction.json'),extract_program(research).model_dump(mode='json'))

if __name__=='__main__':main()
