from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common17 import *
from tournament import create_plan,run_slot,rank
where=BASE/'tests'/safe_id(sys.argv[1] if len(sys.argv)>1 else 'timed_examples')
create_plan(read(BASE/'examples/plan.json'),where)
for name in ['direct','spaced','open']:
    status=run_slot(where,name,'unseen_demo',7)
    print(name,status,flush=True)
    require(status=='SCORED','check trusted demo router')
summary,pairs=rank(where)
assert len(summary)==4 and len(pairs)==6 and all(x['track']=='HS-Score' for x in summary+pairs)
q=index([r for r in summary if r['track']=='HS-Score'],'method')
require(q['absent']['cp']==q['open']['cp']==0 and q['direct']['cp']==q['spaced']['cp']==1,'eligibility test')
require(q['spaced']['HS-Pot.']>q['direct']['HS-Upper'],'spaced improves')
print([(m,x['cp'],x['HS-Pot.']) for m,x in q.items()])
