"""Verified official replacement when old and new hosts share a retrieved institution root."""
from urllib.parse import urlsplit
from psycopg.types.json import Jsonb
from .catalogue_enrichment import grounded,historical_url
from .candidate_store import _url,_same_name,_same_program_name,_master_title_subject,import_candidate
from .observations import publish_observation
from mcp_server.normalization import normalize_degree_level


def replacement_preview(conn,pid,result,home,old_source):
    row=conn.execute('SELECT p.*,u.website AS university_website,u.name AS university_name FROM programs p JOIN universities u USING(university_id) WHERE p.program_id=%s',(pid,)).fetchone()
    if not row or not home.success or old_source.success or _url(home.requested_url)!=_url(row['university_website']) or _url(old_source.requested_url)!=_url(row['program_url']):
        return None
    official=(urlsplit(home.final_url or '').hostname or '').removeprefix('www.')
    target=_url(result.target.program_url)
    old=_url(row['program_url'])
    if not official or not target or not old or urlsplit(target).scheme!='https' or historical_url(target):return None
    if not all((urlsplit(u).hostname==official or urlsplit(u).hostname.endswith('.'+official)) for u in (old,target)):
        return None
    name_matches = _same_program_name(result.program.name,row['name']) or _same_program_name(_master_title_subject(result.program.name or ''),row['name'])
    if not (name_matches and _same_name(result.target.university,row['university_name']) and
            normalize_degree_level(result.program.degree_level or '')==normalize_degree_level(row['degree_level'] or '')=='Master'):
        return None
    name=grounded(result,result.program,'name'); degree=grounded(result,result.program,'degree_level')
    if not name or not degree or not all(_url(e['source']['final_url'])==target for e in name+degree):return None
    if conn.execute('SELECT 1 FROM programs WHERE lower(program_url)=lower(%s) AND program_id<>%s',(target,pid)).fetchone():return None
    fields={'program_url':{'old':row['program_url'],'new':target,'status':'correct','evidence':name+degree}}
    subject=grounded(result,result.program,'field')
    if not row['field'] and subject and _same_program_name(result.program.field,row['name']):
        fields['field']={'old':row['field'],'new':result.program.field,'status':'populate','evidence':subject}
    return {'program_id':pid,'status':'replacement','fields':fields,
            'institution_redirect':{'requested_url':home.requested_url,'final_url':home.final_url,'title':home.title,'retrieved_at':home.retrieved_at.isoformat()}}


def apply_replacement(conn,pid,result,home,old_source,approved):
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute('LOCK TABLE universities,programs,research_program_candidates IN SHARE ROW EXCLUSIVE MODE')
        plan=replacement_preview(conn,pid,result,home,old_source)
        if plan!=approved:raise ValueError('Replacement evidence or catalogue changed')
        field=plan['fields']['program_url']
        row=conn.execute('UPDATE programs SET program_url=%s WHERE program_id=%s AND program_url=%s RETURNING program_id',(field['new'],pid,field['old'])).fetchone()
        if not row:raise ValueError('Replacement target changed')
        candidate=import_candidate(conn,result)
        publish_observation(conn,candidate.candidate_id)
        evidence=[{**e,'institution_redirect':plan['institution_redirect']} for e in field['evidence']]
        conn.execute('''INSERT INTO research_enrichment_audit(program_id,candidate_id,field_name,previous_value,new_value,evidence)
            VALUES (%s,%s,'program_url',%s,%s,%s)''',(pid,candidate.candidate_id,Jsonb(field['old']),Jsonb(field['new']),Jsonb(evidence)))
        if 'field' in plan['fields']:
            subject=plan['fields']['field']
            updated=conn.execute('UPDATE programs SET field=%s WHERE program_id=%s AND field IS NOT DISTINCT FROM %s RETURNING program_id',
                                 (subject['new'],pid,subject['old'])).fetchone()
            if not updated:raise ValueError('Replacement subject changed')
            conn.execute('''INSERT INTO research_enrichment_audit(program_id,candidate_id,field_name,previous_value,new_value,evidence)
                VALUES (%s,%s,'field',%s,%s,%s)''',(pid,candidate.candidate_id,Jsonb(subject['old']),Jsonb(subject['new']),Jsonb(subject['evidence'])))
        return candidate.candidate_id
