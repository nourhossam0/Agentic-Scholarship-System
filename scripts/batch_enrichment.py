"""Resumable catalogue research. No catalogue writes in the collection stage."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp_server.config import get_settings
from research_engine import ExtractionLimits, ResearchLimits, ResearchResult, extract_program, research_university
from research_engine.candidate_store import preview_program
from research_engine.config import FetchConfig
from research_engine.http_fetcher import HttpFetcher
from research_engine.retrieval import retrieve_content
from research_engine.retrieval import ContentResult
from research_engine.browser_fetcher import BrowserFetcher, BrowserConfig
from research_engine.evidence import canonical
from research_engine.source_search import configured_search
import httpx


def save(path, value):
    temporary = path.with_suffix('.part')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    temporary.replace(path)


def catalogue(conn):
    return conn.execute('''SELECT p.*, u.name AS university_name, u.website AS university_url,
        u.country, u.city FROM programs p JOIN universities u USING(university_id)
        ORDER BY p.program_id''').fetchall()


def retryable(data):
    return (data.get('error') in {'timeout','rate_limited','dns_failure','robots_unavailable','network_error','connection_error'}
            or data.get('status_code') in {408,429,500,502,503,504})


def collect_urls(urls, cache, retry_failed=False):
    """Fetch different hosts concurrently, with one paced client per host."""
    groups = defaultdict(list)
    for url in sorted(urls):
        groups[urlsplit(url).hostname].append(url)

    def fetch_group(group):
        client = HttpFetcher(FetchConfig(total_timeout=12, connect_timeout=4, read_timeout=6, max_retries=1, max_wait=3))
        for url in group:
            path = cache / (hashlib.sha256(url.encode()).hexdigest() + '.json')
            if path.exists():
                previous = json.loads(path.read_text(encoding='utf-8'))
                if not retry_failed or not retryable(previous):
                    continue
            data = retrieve_content(url, http=client).model_dump(mode='json')
            save(path, data)
            print(f'URL {url} {data.get("status_code")} {data.get("error") or "retrieved"}', flush=True)

    with ThreadPoolExecutor(max_workers=6) as executor:
        list(executor.map(fetch_group, sorted(groups.values(), key=len, reverse=True)))


def process_group(group, args, cache):
    with psycopg.connect(get_settings().database_url, row_factory=dict_row,
                         options="-c default_transaction_read_only=on") as conn:
        client = HttpFetcher(FetchConfig(total_timeout=12, connect_timeout=4, read_timeout=6, max_retries=1, max_wait=3))
        for row in group:
            pid = row['program_id']
            directory = args.output / str(pid)
            directory.mkdir(exist_ok=True)
            summary = directory / 'result.json'
            if summary.exists():
                previous = json.loads(summary.read_text(encoding='utf-8'))
                primary_outcome = previous['urls']['program_url']
                follow_upgrade = (args.follow_upgrades and primary_outcome.get('success')
                    and (primary_outcome.get('requested_url') or '').startswith('http://')
                    and (primary_outcome.get('final_url') or '').startswith('https://')
                    and urlsplit(primary_outcome['requested_url']).hostname == urlsplit(primary_outcome['final_url']).hostname
                    and (directory / 'research.json').exists()
                    and len(json.loads((directory / 'research.json').read_text(encoding='utf-8'))['sources']) == 1)
                if args.reextract and (directory / 'research.json').exists():
                    research = ResearchResult.model_validate_json((directory / 'research.json').read_text(encoding='utf-8'))
                    extraction = extract_program(research, mode='hybrid', limits=ExtractionLimits(
                        max_calls=2, max_retries=0, call_timeout=25, total_timeout=55,
                        max_evidence_chars=5000, max_chunks=6, output_tokens=768)) if args.hybrid else extract_program(research)
                    save(directory / 'extraction.json', extraction.model_dump(mode='json'))
                    match = preview_program(conn, extraction)
                    previous.update(status=extraction.extraction_status, match=match.__dict__)
                    save(summary, previous)
                    print(f'{pid} re-extracted: {match.status}', flush=True)
                    continue
                if not follow_upgrade and (not args.retry_failed or (previous.get('match') or {}).get('status') == 'matched'):
                    continue
            outcomes = {}
            documents = {}
            for key in ('program_url', 'source_url', 'university_url'):
                url = row[key]
                if not url:
                    outcomes[key] = {'status': 'missing'}
                    continue
                path = cache / (hashlib.sha256(url.encode()).hexdigest() + '.json')
                data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
                if data is None or (args.retry_failed and retryable(data)):
                    page = retrieve_content(url, http=client)
                    data = page.model_dump(mode='json')
                    save(path, data)
                if (key == 'program_url' and data.get('error') == 'no_static_content'
                        and data.get('final_url') == url and not data.get('metadata', {}).get('render_attempted')):
                    browser = BrowserFetcher(approved_urls={url}, config=BrowserConfig(total_timeout=20))
                    rendered = retrieve_content(url, mode='browser', browser=browser).model_dump(mode='json')
                    rendered['metadata']['render_attempted'] = True
                    rendered['metadata']['static_retrieval_error'] = data['error']
                    data = rendered
                    save(path, data)
                documents[key] = data
                outcomes[key] = {k: data.get(k) for k in ('requested_url','final_url','status_code','success','error','cause','retrieved_at')}
                print(f'{pid} {key} {data.get("status_code")} {data.get("error") or "retrieved"}', flush=True)
            report = {'program_id': pid, 'urls': outcomes, 'status': 'unresolved', 'match': None}
            url = row['program_url']
            primary = documents.get('program_url', {})
            # Discover exact-name links on the university home page or aggregator.
            # A replacement remains unresolved until its catalogue identity can be verified.
            if not primary.get('success'):
                home = documents.get('university_url', {})
                host = (urlsplit(home.get('final_url') or row['university_url'] or '').hostname or '').removeprefix('www.')
                for doc in (home, documents.get('source_url', {})):
                    for link in doc.get('links', []):
                        destination = link.get('absolute_url') or ''
                        domain = urlsplit(destination).hostname or ''
                        if host and (domain == host or domain.endswith('.' + host)) and canonical(link['text']).casefold() == canonical(row['name']).casefold():
                            url = destination
                            primary = retrieve_content(url, http=client).model_dump(mode='json')
                            report['replacement_attempt'] = {k: primary.get(k) for k in ('requested_url','final_url','success','error')}
                            break
                    if primary.get('success'):
                        break
                provider = configured_search()
                if not primary.get('success') and provider and host:
                    try:
                        candidates = provider.search(row['university_name'],host,row['name'],'master programme admissions tuition deadlines')
                        report['search_candidates'] = candidates
                        for candidate in candidates[:2]:
                            data = retrieve_content(candidate,http=client).model_dump(mode='json')
                            report.setdefault('search_attempts',[]).append({k:data.get(k) for k in ('requested_url','final_url','success','error')})
                            if data.get('success'):
                                url, primary = candidate, data
                                break
                    except httpx.HTTPError as exc:
                        report['search_error'] = type(exc).__name__
                elif not primary.get('success') and not provider:
                    report['search_error'] = 'provider_not_configured'
            if url and primary.get('success') and 'studyqa' not in (urlsplit(url).hostname or '').lower():
                research = research_university(row['university_name'], url, program_urls=[url],
                                               limits=ResearchLimits(max_programs=1, max_pages=5, max_depth=2, total_timeout=30),
                                               cached_pages={url: ContentResult.model_validate({k:v for k,v in primary.items() if k not in ('success','link_count')})})
                save(directory / 'research.json', research.model_dump(mode='json'))
                extraction = extract_program(research)
                save(directory / 'extraction.json', extraction.model_dump(mode='json'))
                match = preview_program(conn, extraction)
                report.update(status=extraction.extraction_status, match=match.__dict__)
            save(summary, report)
            print(f'{pid} finished: {report["status"]}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'outputs' / 'catalogue_enrichment')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--retry-failed', action='store_true')
    parser.add_argument('--reextract', action='store_true', help='Replay cached research using the current extractors')
    parser.add_argument('--follow-upgrades', action='store_true', help='Research supporting pages after a same-host HTTPS upgrade')
    parser.add_argument('--collect-urls', action='store_true', help='Only retrieve all distinct dataset URLs')
    parser.add_argument('--program-id', type=int, action='append', help='Restrict a targeted follow-up to these IDs')
    parser.add_argument('--hybrid', action='store_true', help='Bounded local-model extraction of cached research')
    args = parser.parse_args()
    if args.hybrid and not args.reextract:
        parser.error('--hybrid requires --reextract')
    args.output.mkdir(parents=True, exist_ok=True)
    cache = args.output / 'urls'
    cache.mkdir(exist_ok=True)
    load_dotenv(ROOT / '.env')
    with psycopg.connect(get_settings().database_url, row_factory=dict_row,
                         options='-c default_transaction_read_only=on') as conn:
        if conn.execute('SELECT current_database() AS name').fetchone()['name'] != 'admissions_agent':
            raise RuntimeError('Unexpected database')
        rows = catalogue(conn)
        baseline = args.output / 'baseline.json'
        if not baseline.exists():
            save(baseline, rows)
        urls = {row[k] for row in rows for k in ('program_url', 'source_url', 'university_url') if row[k]}
        print(f'{len(rows)} programs, {len(urls)} distinct dataset URLs', flush=True)
        if args.collect_urls:
            collect_urls(urls, cache, args.retry_failed)
            return
        # Pilot spans countries, subsequent runs resume the same ordered catalogue.
        pilot = []
        for country in sorted({r['country'] for r in rows}):
            pilot.extend([r for r in rows if r['country'] == country][:1])
        pilot.extend([r for r in rows if r not in pilot][:max(0, 5-len(pilot))])
        ordered = pilot + [r for r in rows if r not in pilot]
        if args.program_id:
            ordered = [r for r in ordered if r['program_id'] in args.program_id]
        groups = defaultdict(list)
        for row in ordered[:args.limit]:
            host = urlsplit(row['university_url'] or row['program_url'] or '').hostname
            groups[host or row['university_id']].append(row)
    with ThreadPoolExecutor(max_workers=1 if args.hybrid else 4) as executor:
        list(executor.map(lambda group: process_group(group, args, cache), groups.values()))


if __name__ == '__main__':
    main()
