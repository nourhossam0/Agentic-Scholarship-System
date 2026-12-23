"""Score explicit hand-labelled fact tuples against retained extraction results."""
import json
from pathlib import Path
from collections import Counter
ROOT=Path('outputs/catalogue_enrichment'); OUT=Path('outputs/catalogue_comprehensive')
# Labels were transcribed from the retained official programme pages and
# supporting source excerpts examined in the dataset audit. Exact tuple match
# includes the year-free date, intake, applicant category and application path.
def date(month,day):return [None,month,day]
LABELS={
 3:{'study':[[3,'semesters',None]],'fee':[['tuition',0,None,None,None],['semester_contribution',None,None,None,None]]},
 6:{'study':[[2,'years','full_time']],'teaching':[['English']]},
 10:{'teaching':[['English','German']]},
 20:{'study':[[4,'semesters',None]],'deadline':[['winter semester',None,'direct applications',date(4,15),date(5,31)],['winter semester',None,'applications via uni-assist e.V.',date(4,1),date(5,31)],['summer semester',None,None,date(11,1),date(12,15)]]},
 65:{'study':[[4,'semesters','full_time'],[6,'semesters','part_time']],'teaching':[['English']]},
 70:{'study':[[4,'semesters',None]],'teaching':[['German','English']],'deadline':[['winter semester','non-EU',None,date(4,15),date(5,31)],['winter semester','EU',None,date(4,15),date(7,15)],['summer semester','non-EU',None,date(11,1),date(12,15)],['summer semester','EU',None,date(11,1),date(1,15)]]},
 101:{'deadline':[['fall',None,None,None,date(1,18)]]},
}

def dv(d):return [d['year'],d['month'],d['day']] if d else None

def predicted(result,section):
 if section=='study':return [[x['duration'],x['duration_unit'],x['attendance']] for x in result['study_options'] if x['duration'] is not None]
 if section=='fee':return [[x['fee_type'],x['amount'],x['currency'],x['period'],x['applicant_category']] for x in result['financial'] if x['fee_type'] in ('tuition','semester_contribution')]
 if section=='teaching':return [result['program']['teaching_languages']] if result['program']['teaching_languages'] else []
 return [[(x['intake'] or '').lower() or None,x['applicant_category'],x['pathway'],dv(x['opening_date']),dv(x['closing_date'])] for x in result['deadlines'] if x['opening_date'] or x['closing_date']]

def score(root):
 details=[]; tp=fp=fn=0
 for pid,sections in LABELS.items():
  result=json.loads((root/str(pid)/'extraction.json').read_text(encoding='utf-8'))
  for section,expected in sections.items():
   actual=predicted(result,section)
   def key(value):
    return tuple(key(item) for item in value) if isinstance(value,list) else value
   a=Counter(key(x) for x in actual); b=Counter(key(x) for x in expected)
   matches=sum((a&b).values()); tp+=matches;fp+=len(actual)-matches;fn+=len(expected)-matches
   details.append({'program_id':pid,'section':section,'expected':expected,'actual':actual,'exact_matches':matches})
 return {'matched':tp,'predicted':tp+fp,'labelled':tp+fn,'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn),'details':details}
report={'scope':'Selected regression fact tuples; precision and recall are exact-match measurements for these labelled sections only. Extra facts outside those sections are not scored.', 'labels':LABELS,'before':score(ROOT),'after':score(OUT)}
(OUT/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print({phase:{k:v for k,v in report[phase].items() if k!='details'} for phase in ('before','after')})
