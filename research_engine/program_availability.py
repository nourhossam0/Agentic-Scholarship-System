"""Retain an explicit institutional closure notice without removing the program."""
import re,hashlib
from urllib.parse import urlsplit
from .evidence import canonical


def closure_proposal(row,page,home):
    if not page.success or not home.success or not page.final_url or not home.final_url:return None
    root=(urlsplit(home.final_url).hostname or '').removeprefix('www.')
    host=urlsplit(page.final_url).hostname or ''
    if not root or not (host==root or host.endswith('.'+root)):return None
    if not re.search(r'(?im)^#\s+Closure of study programs\b',page.content):return None
    for paragraph in page.content.split('\n\n'):
        text=canonical(paragraph)
        # The full closure sentence must name the exact program in its list.
        # Degree abbreviations contain dots, so match the explicit paragraph.
        listing=re.search(r'\bclosure of the\b(.{1,500}?)\bprograms\.',text,re.I)
        if listing and re.search(r'\bM\.\s*Sc\.\s*'+re.escape(row['name'])+r'\b',listing[1],re.I):
            return {'program_id':row['program_id'],'status':'closure_announced','source_url':page.final_url,
                    'retrieved_at':page.retrieved_at.isoformat(),'excerpt':paragraph,'source_hash':hashlib.sha256(page.content.encode()).hexdigest(),
                    'university_url':home.requested_url,'institution_root':home.final_url}
    return None


def persist_closure(conn,item):
    row=conn.execute('SELECT u.website FROM programs p JOIN universities u USING(university_id) WHERE p.program_id=%s',(item['program_id'],)).fetchone()
    root=(urlsplit(item['institution_root']).hostname or '').removeprefix('www.')
    host=urlsplit(item['source_url']).hostname or ''
    if not row or row['website']!=item['university_url'] or not root or not (host==root or host.endswith('.'+root)):
        raise ValueError('Closure source identity changed')
    conn.execute('''INSERT INTO research_program_availability(program_id,status,source_url,retrieved_at,excerpt,source_hash)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (program_id,source_hash) DO NOTHING''',
        (item['program_id'],item['status'],item['source_url'],item['retrieved_at'],item['excerpt'],item['source_hash']))


def read_availability(conn,ids):
    if not conn.execute("SELECT to_regclass('public.research_program_availability') IS NOT NULL AS present").fetchone()['present']:
        return {}
    rows=conn.execute('''SELECT DISTINCT ON (program_id) program_id,status,source_url,retrieved_at,excerpt,verification_status
        FROM research_program_availability WHERE program_id=ANY(%s) ORDER BY program_id,created_at DESC''',(ids,)).fetchall()
    return {r['program_id']:{**r,'retrieved_at':r['retrieved_at'].isoformat()} for r in rows}
