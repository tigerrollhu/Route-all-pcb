"""Post-hoc, authenticated same-task comparisons only. Neither plan order nor quality depends on the human."""
from common17 import *
STATES=('WIN','LOSS','TIE','UNDETERMINED','ROUTER_FAIL','REFERENCE_INVALID','MISSING')
def classification(value,h,success,state):
    if h is None or not h['cp']:return 'REFERENCE_INVALID'
    if state=='MISSING':return 'MISSING'
    if not success:return 'ROUTER_FAIL'
    l,u=value
    if l>h['hi']:return 'WIN'
    if u<h['lo']:return 'LOSS'
    if l==u==h['lo']==h['hi']:return 'TIE'
    return 'UNDETERMINED'
def average(items,key):
    good=[x for x in items if x.get(key)is not None]
    if not good:return None
    return mean(mean(mean(v[key] for v in g)for g in groups(f,'id').values())for f in groups(good,'family').values())
def summary(method,rr):
    valid=[r for r in rr if r['reference_CP']]
    common=[r for r in valid if r['CP']]
    out=dict(method=method,slots=len(rr),boards=len(groups(rr,'id')),families=len(groups(rr,'family')),completed=sum(r['CP']for r in rr),
             CP_completion=average(rr,'CP'),reference_coverage=average(rr,'reference_CP'),common_slots=len(common),
             common_coverage=average(rr,'common'),**{'HS-Pot.':average(rr,'gated_lo'),'HS-Upper':average(rr,'gated_hi')},
             Human_Reference_Gap_lo=average(valid,'gap_lo'),Human_Reference_Gap_hi=average(valid,'gap_hi'),
             Human_Win_Rate=average(rr,'WIN'),valid_reference_win_rate=average(valid,'WIN'))
    for s in STATES:
        out[s+'_n']=sum(r[s]for r in rr);out[s+'_rate']=average(rr,s)
    for item in ['lo','hi','gap_lo','gap_hi','WIN','LOSS','TIE','UNDETERMINED','WL','Via','elapsed_s']:
        out['common_'+item]=average(common,item)
    for item in ('WL','Via','elapsed_s'):
        out['submitted_'+item]=average(rr,item)
        out['observed_'+item]=sum(x[item]is not None for x in rr)
        out['full_'+item]=average(rr,item) if out['observed_'+item]==len(rr)else None
    return out
def posthoc(folder,plan,data):
    file=DB/'human_reference.json'
    if file.exists():
        records=opened('posthoc_reference',read(file))
        require(records['engine']==engine_sha(),'reference release mismatch')
        human=index(records['rows'],'task_sha')
    else:human={}
    details=[];scores=[]
    for m,obs in data.items():
        rr=[]
        for b in plan['cases']:
            h=human.get(b['task_sha'])
            if h:require(h['id']==b['id'] and h['family']==b['family'],'reference identity')
            for seed in plan['seeds']:
                state,v=obs[b['id'],seed]
                cp=int(bool(v and v['L1']['official_entry']))
                truth=v['L1']if v else {};q=v['tracks']['B']if v else {}
                point=(q.get('lo'),q.get('hi'))
                reason=classification(point,h,cp,state)
                clock=folder/'attempts'/m/b['id']/str(seed)/'outcome.json'
                elapsed=opened('attempt',read(clock))['elapsed_s'] if clock.is_file()else None
                valid=int(bool(h and h['cp']));gated=point if cp else (0.,0.)
                rr.append(dict(method=m,id=b['id'],seed=seed,family=b['family'],attempt=state,CP=cp,Rout=truth.get('Rout'),WL=truth.get('WL'),Via=truth.get('Via'),
                   elapsed_s=elapsed,reference_CP=valid,common=cp*valid,status=reason,lo=point[0],hi=point[1],gated_lo=gated[0],gated_hi=gated[1],
                   H_lo=h['lo'] if h else None,H_hi=h['hi'] if h else None,
                   gap_lo=gated[0]-h['hi'] if valid else None,gap_hi=gated[1]-h['lo'] if valid else None,
                   **{s:int(reason==s)for s in STATES}))
        scores.append(summary(m,rr));details+=rr
    table(folder/'human_slots.csv',details);table(folder/'human_leaderboard.csv',scores)
    dump(folder/'human_gap.json',seal('posthoc_only',dict(plan=digest(plan),rows=details,summary=scores)))
    return index(scores,'method')
