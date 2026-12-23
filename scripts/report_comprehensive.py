"""Compare the comprehensive run with its immutable original and database baselines."""
import json,hashlib,pathlib,collections,re
old=pathlib.Path('outputs/catalogue_enrichment'); out=pathlib.Path('outputs/catalogue_comprehensive')
load=lambda p:json.loads(p.read_text(encoding='utf-8'))
base=load(old/'baseline.json'); before=load(out/'database_before.json'); after=load(out/'database_after.json');
urls={r[k] for r in base for k in ('program_url','source_url','university_url') if r[k]}
def outcome(doc):
 if doc.get('success') and re.search(r"making sure you.re not a bot|access denied|just a moment|verify you are human",doc.get('title') or '',re.I):return False,'access_challenge'
 return bool(doc.get('success')),doc.get('error')
original=[]
for url in sorted(urls):
 name=hashlib.sha256(url.encode()).hexdigest()+'.json'; a=load(old/'urls'/name); b=load(out/'urls'/name); ok0,err0=outcome(a);ok1,err1=outcome(b)
 original.append({'url':url,'before_success':ok0,'after_success':ok1,'before_error':err0,'after_error':err1,'final_url':b.get('final_url')})
def sources(root):
 result={}
 for p in list(root.glob('*/research.json'))+list(root.glob('*/*_research.json')):
  for d in load(p)['sources'].values():result[d['requested_url']]=d
 for pattern in ('*/discovered_primary.json','*/official_*candidate.json','*/replacement_*_primary.json','regulation-*.json'):
  for p in root.glob(pattern):
   d=load(p);result[d['requested_url']]=d
 return result
prior=sources(old); current=sources(out); new=[{'url':url,'success':outcome(d)[0],'error':outcome(d)[1],'final_url':d.get('final_url')} for url,d in sorted(current.items()) if url not in prior and url not in urls]
plan=load(out/'population_plan.json'); replacements=load(out/'replacement_plan.json');
if (out/'additional_replacement_plan.json').exists():
 replacements+=load(out/'additional_replacement_plan.json')
by_id={e['comparison']['program_id']:e['comparison'] for e in plan if 'program_id' in e['comparison']}
for e in replacements:
 p=e['comparison']; by_id[p['program_id']]['fields'].update(p['fields']);by_id[p['program_id']]['status']='closure_announced' if p['status']=='availability' else 'replacement'
verification = out/'verification_plan.json'
if verification.exists():
 for e in load(verification):
  p=e['comparison']; pid=p.get('program_id')
  if pid not in by_id: continue
  for field,value in p['fields'].items():
   if value['status']=='confirmed' and by_id[pid]['fields'].get(field,{}).get('status')=='unresolved':
    by_id[pid]['fields'][field]=value
statuses=collections.Counter(x['status'] for x in by_id.values()); field_statuses=collections.Counter(f['status'] for p in by_id.values() for f in p['fields'].values())
changes=after['audit'][len(before['audit']):]
diagnostics=collections.Counter(d['code'] for e in plan if e.get('extraction') for d in e['extraction']['diagnostics'])
revised=[int(pid) for pid,items in after['observations'].items() if pid not in before['observations'] or items[0]['candidate_id']!=before['observations'][pid][0]['candidate_id']]
def supported_coverage(snapshot):
 counts=collections.Counter(); programs=collections.defaultdict(set)
 for pid,observations in snapshot['observations'].items():
  if not observations: continue
  for record in observations[0]['records']:
   for name,field in record['fields'].items():
    if field['status'] in ('supported','conditional','not_applicable') and field['value'] is not None and any(c['evidence'] for c in field['candidates'] if not c['rejected_reason']):
     counts[record['section']]+=1; programs[record['section']].add(pid)
 return {'fields_by_section':dict(counts),'total_fields':sum(counts.values()),'programs_by_section':{k:len(v) for k,v in programs.items()}}
report={'original_distinct_urls':len(urls),'original_success_before':sum(x['before_success'] for x in original),'original_success_after':sum(x['after_success'] for x in original),
 'recovered_original_urls':sum(not x['before_success'] and x['after_success'] for x in original),'original_failures':dict(collections.Counter(x['after_error'] for x in original if not x['after_success'])),
 'new_supporting_and_replacement_urls':new,'new_url_count':len(new),'new_url_success':sum(x['success'] for x in new),'program_mapping_status':dict(statuses),'field_status_counts':dict(field_statuses),
 'database_before':before['summary'],'database_after':after['summary'],'source_supported_before':supported_coverage(before),'source_supported_after':supported_coverage(after),'canonical_changes':changes,'revised_latest_observation_program_ids':revised,'extraction_diagnostic_counts':dict(diagnostics),'program_field_comparisons':by_id,'original_url_outcomes':original,
 'evaluation':load(out/'evaluation.json'),'scholarships':after['scholarships'],'scholarship_regulation_audit':after.get('scholarship_regulation_audit',[])}
(out/'comprehensive_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k not in ('original_url_outcomes','new_supporting_and_replacement_urls','program_field_comparisons','evaluation','canonical_changes','scholarships','scholarship_regulation_audit')},indent=2))
