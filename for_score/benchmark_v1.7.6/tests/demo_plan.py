"""Timed demo on the synthetic board. "moved" shifts a part: it must count 0 alone, and the methods after it must still run."""
from pathlib import Path
import csv
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common17 import *
from tournament import create_plan,run_slot,rank
where=BASE/'tests'/safe_id(sys.argv[1] if len(sys.argv)>1 else 'timed_examples')
create_plan(read(BASE/'examples/plan.json'),where)
for name in ['direct','moved','foreign','spaced','open']:
    status=run_slot(where,name,'unseen_demo',7)
    print(name,status,flush=True)
    require(status==('REJECTED_SUBMISSION' if name in ('moved','foreign') else 'SCORED'),'check trusted demo router')
summary,pairs=rank(where)
assert len(summary)==6 and len(pairs)==15 and all(x['track']=='HS-Score' for x in summary+pairs)
q=index([r for r in summary if r['track']=='HS-Score'],'method')
require(q['direct']['cp']==q['spaced']['cp']==1 and all(q[m]['cp']==q[m]['HS-Score']==0 for m in ('absent','open','moved','foreign')),'eligibility test')
require(q['spaced']['HS-Score']>q['direct']['HS-Upper'],'spaced improves')
require(q['open']['Rout']>0==q['moved']['Rout']==q['absent']['Rout'],'connected share')
# The main table and the pairwise comparison must tell the same story.
place={r['method']:r['HS-Score'] for r in summary}
for p in pairs:
    if p['order'] in ('LEFT','RIGHT'):require((place[p['left']]>place[p['right']])==(p['order']=='LEFT'),'main table against pairs.csv')
with open(where/'paper.csv',encoding='utf-8-sig',newline='') as f:head=next(csv.reader(f))
require({'CP','Rout','HS-Score','HS-Upper','WL','Via'}<=set(head) and not set(CORE)&set(head),'main table columns')
for name in ('paper.csv','leaderboard.csv','human_leaderboard.csv'):
    with (where/name).open(encoding='utf-8-sig',newline='') as f:
        fields=next(csv.reader(f))
    require(sorted(k for k in fields if k.startswith('HS-'))==['HS-Score','HS-Upper'],name+' score columns')
require((where/'metrics_detail.csv').is_file() and (where/'common_metrics.csv').is_file(),'side tables')
print([(m,x['cp'],round(x['Rout'],1),x['HS-Score']) for m,x in q.items()])
