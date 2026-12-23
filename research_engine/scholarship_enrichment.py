"""Named scholarship discovery from already retrieved official master-applicant pages."""
import hashlib
import re
from urllib.parse import urlsplit


def opportunities(research, university_id, university_name, university_url):
    host = (urlsplit(university_url or '').hostname or '').removeprefix('www.')
    if not host:
        return []
    found = []
    for page in research.sources.values():
        domain = urlsplit(page.final_url or '').hostname or ''
        if not page.success or not (domain == host or domain.endswith('.' + host)):
            continue
        # Only an explicitly labelled master-applicant group and individually
        # named opportunities with eligibility/coverage language and regulations.
        match = re.search(r'(?ims)^##\s+Scholarships for Master Applicants\s*\n(.*?)(?=^##\s|\Z)', page.content)
        if not match:
            continue
        sections = re.split(r'(?m)^###\s+([^\n]+)\n', match[1])
        for name, body in zip(sections[1::2], sections[2::2]):
            name = name.strip()
            if not re.search(r'\b(?:scholarship|grant|award)\b', name, re.I):
                continue
            paragraph = body.strip().split('\n\n',1)[0]
            regulation = re.search(r'\]\((https?://[^\s)]+)\)', body)
            if not regulation or not re.search(r'\b(?:students|applicants|graduates)\b', paragraph, re.I):
                continue
            if not re.search(r'\b(?:scholarship|grant|funding|tuition)\b', paragraph, re.I):
                continue
            regulation_url = regulation[1]
            regulation_host = urlsplit(regulation_url).hostname or ''
            if not (regulation_host == host or regulation_host.endswith('.' + host)):
                continue
            key = hashlib.sha256(f'{university_id}:{name.casefold()}'.encode()).hexdigest()
            coverage = re.search(r'(?:up to\s+)?\d+% of (?:the )?(?:(?:program|master) )?tuition fees', paragraph, re.I)
            found.append({'key':key,'university_id':university_id,'name':name,'provider':university_name,
                          'source_url':page.final_url,'retrieved_at':page.retrieved_at.isoformat(),
                          'excerpt':name+'\n'+paragraph,'eligibility_scope':paragraph,
                          'coverage':coverage[0] if coverage else None,
                          'regulation_url':regulation_url})
    return found


def persist(conn, item):
    # The exact source-backed records are rehearsed in the same hashed plan as
    # program updates. The university scope is checked again at write time.
    university = conn.execute('SELECT name,website FROM universities WHERE university_id=%s',(item['university_id'],)).fetchone()
    host = (urlsplit(university['website'] or '').hostname or '').removeprefix('www.') if university else ''
    source_host = urlsplit(item['source_url']).hostname or ''
    if not university or university['name'] != item['provider'] or not host or not (source_host == host or source_host.endswith('.'+host)):
        raise ValueError('Scholarship university/source identity changed')
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute('LOCK TABLE scholarships IN SHARE ROW EXCLUSIVE MODE')
        existing = conn.execute('SELECT scholarship_id FROM research_scholarship_evidence WHERE opportunity_key=%s',(item['key'],)).fetchone()
        if existing:
            return existing['scholarship_id']
        if conn.execute('SELECT 1 FROM scholarships WHERE university_id=%s AND lower(name)=lower(%s)',(item['university_id'],item['name'])).fetchone():
            raise ValueError('Existing scholarship needs reconciliation')
        row = conn.execute('''INSERT INTO scholarships (university_id,name,provider,description,eligibility,source_url,coverage)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING scholarship_id''', (item['university_id'],item['name'],item['provider'],
            item['eligibility_scope']+'\nOfficial regulations: '+item['regulation_url'], item['eligibility_scope'],item['source_url'],item['coverage'])).fetchone()
        conn.execute('''INSERT INTO research_scholarship_evidence(scholarship_id,opportunity_key,source_url,retrieved_at,excerpt,eligibility_scope)
            VALUES (%s,%s,%s,%s,%s,%s)''',(row['scholarship_id'],item['key'],item['source_url'],item['retrieved_at'],item['excerpt'],item['eligibility_scope']))
        return row['scholarship_id']


def regulation_proposal(item, page):
    """Extract verbatim labelled provisions from the linked official regulation."""
    if not page.success or not page.final_url or page.category != 'pdf':
        return None
    if page.requested_url != item['regulation_url'] or urlsplit(page.final_url).hostname != urlsplit(item['regulation_url']).hostname:
        return None
    text = page.content
    # The heading must identify the named opportunity; 'Scholarship' is often
    # omitted in the title of the regulations.
    title = re.sub(r'\s+Scholarship$','',item['name'],flags=re.I)
    if not re.search(re.escape(title),text[:450],re.I):
        return None
    normalized = ' '.join(text.split())
    coverage = re.search(r'\b(?:covers|cover|reduction of)\s+(?:up to\s+)?\d+% of (?:the )?(?:(?:program|master) )?tuition fees',normalized,re.I)
    sections = []
    # Preserve the complete section text and literal grading scheme, category
    # and exclusions, rather than inferring a universal numerical threshold.
    for name in ('Preamble','Eligibility','Required Application Documents','Application Regulations and Selection Process'):
        match = re.search(r'(?im)^\s*(?:[^\w\n]\s*\d+\s+)?'+re.escape(name)+r'\s*\n(.*?)(?=^\s*[^\w\n]\s*\d+\s+[A-Z]|\Z)',text,re.S|re.M)
        if match:
            sections.append(name+'\n'+match[1].strip())
    if not sections and not coverage:
        return None
    return {'key':item['key'],'source_url':page.final_url,'retrieved_at':page.retrieved_at.isoformat(),
            'source_hash':hashlib.sha256(text.encode()).hexdigest(),'excerpt':'\n\n'.join(sections + ([coverage[0]] if coverage else [])),
            'coverage':coverage[0] if coverage else None,'eligibility':'\n\n'.join(sections)}


def persist_regulation(conn,item):
    from psycopg.types.json import Jsonb
    with conn.transaction():
        row=conn.execute('''SELECT s.scholarship_id,s.coverage,s.eligibility,e.source_url
            FROM scholarships s JOIN research_scholarship_evidence e USING(scholarship_id)
            WHERE e.opportunity_key=%s FOR UPDATE''',(item['key'],)).fetchone()
        if not row:
            raise ValueError('Scholarship opportunity missing')
        sid=row['scholarship_id']
        if urlsplit(row['source_url']).hostname != urlsplit(item['source_url']).hostname:
            raise ValueError('Regulation source authority changed')
        if conn.execute('SELECT 1 FROM research_scholarship_regulation_audit WHERE scholarship_id=%s AND source_hash=%s',(sid,item['source_hash'])).fetchone():
            return sid
        old={k:row[k] for k in ('coverage','eligibility')}
        new={'coverage':old['coverage'] or item['coverage'],'eligibility':old['eligibility']+'\n\nOfficial regulation:\n'+item['eligibility'] if item['eligibility'] else old['eligibility']}
        conn.execute('UPDATE scholarships SET coverage=%s,eligibility=%s,updated_at=now() WHERE scholarship_id=%s',(new['coverage'],new['eligibility'],sid))
        conn.execute('''INSERT INTO research_scholarship_regulation_audit(scholarship_id,source_url,retrieved_at,source_hash,excerpt,previous_values,new_values)
            VALUES (%s,%s,%s,%s,%s,%s,%s)''',(sid,item['source_url'],item['retrieved_at'],item['source_hash'],item['excerpt'],Jsonb(old),Jsonb(new)))
        return sid
