"""v1.7 frozen denominator, interval utility, qualification and signed-file checks."""
from common17 import *
import tof_dq
import multipath
from continuous_ref import continuous
from disclosure import LABEL,inspect_ucl
from design17 import validate,core_obj,scored_a
def lower_decile(seq):
    xs=sorted(seq)
    require(xs,'no objects')
    n,r=divmod(len(xs),10)
    return (10*math.fsum(xs[:n])+r*xs[n])/len(xs)
def pool(values):
    require(values,'empty scoring domain')
    return .8*mean(values)+.2*lower_decile(values)
def condition(states):
    if not states:return 'NOT_APPLICABLE'
    if 'FAIL' in states:return 'FAIL'
    if 'UNKNOWN' in states:return 'UNKNOWN'
    require(set(states)=={'PASS'},'unexpected engineering decision')
    return 'PASS'
def utility(x,rule,track):
    B=rule['B'];k=rule['k']
    if track=='A':
        return math.exp(-max(x-B,rule['lo']-x,0)/k)
    require(x>=0,'negative adverse measurement')
    return (1-.1*min(x/B,1))*math.exp(-max(0,x-B)/k)
def intervals(value,rule,track,halfwidth=0):
    if value is None:return 'UNKNOWN',0.,1.
    require(numeric(value) and numeric(halfwidth) and halfwidth>=0,'nonfinite/boolean scalar')
    a=value-halfwidth;b=value+halfwidth
    if track=='B':a=max(0,a)
    low=rule.get('lo',0);up=rule['B'];ends=rule.get('interval','[]')
    def below(x):return x<low or (x==low and ends[0]=='(')
    def above(x):return x>up or (x==up and ends[1]==')')
    status='FAIL' if below(b) or above(a) else 'UNKNOWN' if below(a) or above(b) else 'PASS'
    lo=min(utility(a,rule,track),utility(b,rule,track))
    hi=utility(a,rule,track) if track=='B' else (1. if a<=up and b>=low else max(utility(a,rule,track),utility(b,rule,track)))
    require(0<=lo<=hi<=1,'invalid scalar interval')
    return status,lo,hi
def expectations(spec):
    for t in ('A','B'):
        for r in spec[t]:
            if r['m']=='RVR':continue
            if r['m']=='XT-L':
                for net,why in sorted({p['net']:p.get('diagnostic_reason') for p in spec['xt'].values()}.items()):
                    yield t,'XT-L:'+net,net,dict(r,diagnostic_reason=why) if why else r
            else:yield t,r['id'],r['net'],r
def check_value(spec,t,net,r,v,aux,records,dq_model):
    if t=='B' and dq_model and tof_dq.is_dq(r):
        paths=[records[j] for j in r['paths']]
        for p in paths:
            if p['error'] is None:require('dq_segments' in p and (p['dq_segments'] or not p['layers_mm']),'missing DQ path witness')
        tof_dq.verify(dq_model,paths,v,aux)
        return
    if v is None:require(isinstance(aux.get('unknown'),str) and aux['unknown'],'unknown without reason');return
    require(numeric(v) and (v>=0 or t=='A'),'measurement scalar')
    if r['m']=='XT-L':
        fields=('x','C_mm','directed_mm','union_mm','g3l_union_mm')
        require(all(numeric(aux.get(k)) and aux[k]>=0 for k in fields),'XT geometry fields')
        require(v==aux['x']==max(aux['C_mm'],aux['directed_mm']) and
                aux['directed_mm']<=aux['g3l_union_mm']+1e-7,'XT child')
        w=aux.get('g3l_witness')
        if aux['directed_mm']>0:
            require(type(w)is dict and w['aggressor']!=net and w['layer'] in spec['scales']['layers']
                and w['paid_mm']==aux['directed_mm'] and w['in_mm']+1e-8>=w['paid_mm']
                and w['charged'] and all(numeric(a) and numeric(b) and b>a for a,b in w['charged'])
                and abs(math.fsum(b-a for a,b in w['charged'])-w['paid_mm'])<1e-8,'XT event witness')
        else:require(w is None,'spurious XT witness')
    if t=='B' and r['m']=='UCL-Max':
        z=[aux['positive_mm'],aux['negative_mm']]
        require(all(len(p)==2 and all(numeric(x) for x in p) and 0<=p[0]<=p[1]+1e-7 for p in z),'UCL child')
        require(abs(v-max(max(p[0]for p in z),.5*max(p[1]for p in z)))<=1e-8,'UCL aggregate')
        require(inspect_ucl(aux),'UCL cause or continuous discrepancy')
    if t=='B' and r['m'] in ('Pair-Skew','DQ-Mar','CA-Mar'):
        xs=[records[j]['eq_mm'] for j in r['paths']]
        require(xs==aux['legs'] and abs(abs(xs[0]-mean(xs[1:]))-v)<=1e-8,'timing child')
    if r['m']=='Ref-Max':
        keep=aux['unexempted']
        holes=aux['excluded_microgaps'];blocks=aux['blocks']
        require(len(keep)==aux['spc_diagnostic'] and len(keep)+len(holes)==aux['raw_spc']
                and aux['w_mm']==spec['scales']['xt_nominal_mm'],'ref scope')
        peaks=continuous(blocks,keep,holes,aux['w_mm'],spec['reference'],spec['micro_gap_max_mm'])
        end=blocks[-1]['station_mm'][1] if blocks else 0.
        require(abs(end-records[r['paths'][0]]['planar_mm'])<1e-7 and
                peaks==[aux['forward_mm'],aux['backward_mm']] and max(peaks)==v
                and aux['raw_ref_max_mm']==max((q['length_mm'] for q in keep+holes),default=0.),'ref child')

def geometry_check(spec,geom):
    require(set(geom)=={'paths','objects','coverage','diagnostics'},'snapshot geometry structure')
    require(spec['paths'].keys()==geom['paths'].keys(),'path set changed')
    options={}
    for pid,p in geom['paths'].items():
        a=spec['paths'][pid];require(a['net']==p['net'] and a['pins']==p['pins'],'endpoint mutation')
        if p['error'] is None:
            L=p['layers_mm'];idx=spec['scales']['layers']
            require(set(L)<=set(idx) and all(numeric(x) and x>=0 for x in L.values()),'layer lengths')
            total=math.fsum(L.values());hops=sum(abs(idx.index(u)-idx.index(v))for u,v,_ in p['transitions'])
            require(abs(total-p['planar_mm'])<1e-7 and abs(total+spec['scales']['p0']*hops/(len(idx)-1)-p['eq_mm'])<1e-7,'path denominator')
        else:require(type(p['error'])==str and p['error'],'path error')
        if 'route_graph' in p:
            proof=p['route_graph']
            start,end=tuple(proof['start']),tuple(proof['end'])
            require(start[0]==end[0]=='pad' and p['error']==f"cyclic track graph on requested path {start} to {end}",
                    'route terminals do not match')
            try:
                ways=multipath.routes(proof)
            except multipath.Limit as exc:
                require(p.get('limit')==str(exc) and 'route_count' not in p,'unverified path cap')
                continue
            require('limit' not in p and len(ways)>1 and len(ways)==p['route_count'],'incomplete route enumeration')
            options[pid]=[multipath.path_summary(proof,ns,es,p,spec['scales']) for ns,es in ways]
        else:require('limit' not in p and 'route_count' not in p,'missing path graph')
    dq_model=tof_dq.model_for(spec)
    targets=list(expectations(spec))
    require(targets and len(targets)==len(geom['objects']),'missing/duplicate object')
    seen=set()
    for observed,(t,key,net,r) in zip(geom['objects'],targets,strict=True):
        require((t,key)not in seen,'duplicate rule')
        seen.add((t,key))
        require(set(observed)=={'track','id','net','metric','value','details'} and
                [observed[k]for k in ('track','id','net','metric')]==[t,key,net,r['m']],'observation binding')
        v=observed['value'];aux=observed['details']
        eligible=t=='B' and core_obj(r) and r['m'] in multipath.METRICS
        if 'multipath' not in aux:
            require('candidates' not in aux,'orphan candidate measurements')
            if eligible and any(geom['paths'][pid]['error'] for pid in r['paths']):
                require(v is None,'missing multipath evidence')
            check_value(spec,t,net,r,v,aux,geom['paths'],dq_model)
            continue
        require(eligible and v is not None,'invalid multipath scope')
        choices=[options[pid] if pid in options else [geom['paths'][pid]] for pid in r['paths']]
        counts=list(map(len,choices))
        cases=aux['candidates']
        require(any(n>1 for n in counts) and all(not x['error'] for group in choices for x in group),
                'incomplete path evidence')
        for indexes,case in zip(multipath.selections(counts),cases,strict=True):
            current={pid:group[i] for pid,group,i in zip(r['paths'],choices,indexes)}
            require(set(case)=={'value','details'} and numeric(case['value']),'missing candidate')
            check_value(spec,t,net,r,case['value'],case['details'],current,dq_model)
        worst,expected=multipath.aggregate(r,counts,cases)
        require(numeric(v) and v==worst and aux==expected,'incorrect multipath reduction')
    require(set(geom['diagnostics'])=={'Esc-k','BOL','V-Stub','RVR','Topo_Stub'},'missing diagnostics')
    require(len(geom['diagnostics']['Esc-k'])==len(spec['escape']),'missing ring')
    require(len(geom['diagnostics']['V-Stub'])==len(spec['serial']),'missing serial')
def metric_stats(rows):
    bynet=groups(rows,'net')
    units=[]
    for net,obs in bynet.items():
        worst=min(obs,key=lambda q:(q['lo'],q['hi'],q['id']))
        units.append(dict(net=net,lo=min(z['lo']for z in obs),hi=min(z['hi']for z in obs),worst_id=worst['id']))
    units.sort(key=lambda z:(z['lo'],z['hi'],z['net']))
    return dict(lo=100*pool([z['lo']for z in units]),hi=100*pool([z['hi']for z in units]),units=len(units),objects=len(rows),
         unknown=sum(z['state']=='UNKNOWN'for z in rows),outside=sum(z['state']=='FAIL'for z in rows),
         partial_units=sum(z['lo']<z['hi']-1e-9 for z in units),worst=units[0],worst_decile=units[:math.ceil(.1*len(units))])
def quality(rows):
    items=[x for x in rows if x['scored']]
    sub={m:metric_stats(q)for m,q in groups(items,'metric').items()}
    vector={}
    for domain,cols in DOMAINS.items():
        active=[k for k in cols if k in sub]
        if active:
            vector[domain]={'metrics':active,**{v:mean(sub[k][v]for k in active)for v in ('lo','hi')}}
    for dom,entry in vector.items():
        for m in entry['metrics']:sub[m]['weight']=1/len(vector)/len(entry['metrics'])
    return dict(lo=mean(x['lo'] for x in vector.values()) if vector else None,
        hi=mean(x['hi'] for x in vector.values()) if vector else None,domains=vector,metrics=sub,
        status='SCORED' if vector else 'NOT_APPLICABLE',objects=len(items),units=sum(x['units']for x in sub.values()),
        unknown=sum(x['unknown']for x in sub.values()),outside=sum(x['outside']for x in sub.values()))
def temporal(spec,lock,ticket):
    require(ticket['board_id']==spec['board_id'] and ticket['id']==spec['id'] and ticket['task_sha']==digest(lock),'wrong board or task')
    require(ticket['budget_s']==spec['budget_s'] and positive(ticket['budget_s']),'inconsistent budget')
    elapsed=ticket['elapsed_s'];kind=ticket['kind']
    require(kind in ('human','inspection','timed','archive','automatic','width'),'unknown origin')
    expected={'human':'whitelist','timed':'controller','inspection':'unclocked'}.get(kind,'historical')
    require(ticket['origin']==expected,'origin conflict')
    require(type(ticket['rankable']) is bool and ticket['rankable']==(kind=='timed' and not spec['quarantine']),'rank entitlement conflict')
    require(type(ticket['submitted_sha'])==str and re.fullmatch(r'[a-f0-9]{64}',ticket['submitted_sha']),'missing submission')
    if kind in ('human','inspection'):
        require(elapsed is None,'reference/inspection time cannot be supplied')
        if kind=='human':require(lock.get('human_sha')==ticket['submitted_sha'],'not on reference whitelist')
        return None
    require(numeric(elapsed) and elapsed>=0,'invalid elapsed')
    if kind=='timed':
        require(type(ticket['start_ns'])==int and type(ticket['end_ns'])==int and ticket['start_ns']>=0 and
                ticket['end_ns']>ticket['start_ns'] and (ticket['end_ns']-ticket['start_ns'])/1e9==elapsed,'controlled clock mismatch')
        require(ticket['method'] and type(ticket['seed'])==int and ticket['plan_sha'] and ticket['attempt_id'],'missing planned identity')
    # A replay preserves its original clock, even when the current catalogue allows longer runs.
    if kind=='timed':
        require(ticket.get('memory_limit_mib')==MEMORY_MIB,'wrong job memory limit')
        return elapsed<=spec['budget_s']
    limit=ticket.get('original_budget_s',spec['budget_s'])
    require(positive(limit) and limit<=spec['budget_s'],'invalid historical budget')
    return elapsed<=limit
def qualify(spec,lock,ticket,l1):
    intime=temporal(spec,lock,ticket)
    a,z=l1['initial'],l1['final']
    require(set(a)==set(z)==set(spec['nets']) and all(type(x)==int and x>=1 for x in [*a.values(),*z.values()]),'invalid net set')
    n=sum(a.values())-len(a);m=sum(z.values())-len(z)
    require(n>0 and l1['required_links']==n and l1['unmet_links']==m and numeric(l1['Rout']) and abs(l1['Rout']-100*(n-m)/n)<1e-8,'invalid Rout')
    drv=l1['Copper_DRV']
    require(type(drv)==int and drv>=0 and drv==l1['native']['copper_drv']==sum(l1['native']['buckets'].values()),'invalid DRC')
    tech=l1['manufacturing']
    require(tech['required_nm']==spec['scales']['manufacturing']['floor_nm'] and tech['status']==('FAIL' if tech['violations']else 'PASS'),'manufacturing policy')
    require(l1['layout'] is True and l1['identity'] is True,'identity')
    require(numeric(l1['WL']) and l1['WL']>=0 and type(l1['Via'])==int and l1['Via']>=0,'invalid resource count')
    clean=int(m==0 and drv==0 and not l1['native']['error_caps'] and not tech['violations'])
    require(type(l1['geometry_CP'])==int and l1['geometry_CP']==clean,'geometry CP conflict')
    cp=None if ticket['kind']=='inspection' else int(clean and intime is not False)
    return dict(**l1,CP=cp,in_time=intime,elapsed_s=ticket['elapsed_s'],clock=ticket['origin'],
                official_entry=ticket['rankable'] and cp==1)
def reproduce(spec,lock,ticket,l1,geom):
    validate(spec);geometry_check(spec,geom)
    result=qualify(spec,lock,ticket,l1)
    require(geom['coverage']['tracks_scanned']==l1['manufacturing']['inspected'],'copper inventory mismatch')
    rows1=[]
    for ob,(t,key,net,r) in zip(geom['objects'],expectations(spec),strict=True):
        status,lo,hi=intervals(ob['value'],r,t,ob['details'].get('display_halfwidth',0))
        accepted=core_obj(r) if t=='B' else scored_a(r)
        rows1.append(dict(track=t,id=key,metric=r['m'],role=r['role'],net=net,value=ob['value'],unit=r['unit'],B=r['B'],kappa=r['k'],
                    lower=r.get('lo'),interval=r.get('interval'),state=status,lo=lo,hi=hi,scored=accepted,
                    required=bool(r.get('required')),origin=r['source']))
        if 'multipath' in ob['details']:
            rows1[-1]['multipath']=ob['details']['multipath']
        if t=='B' and accepted and status=='UNKNOWN':
            rows1[-1]['unknown_reason']=ob['details']['unknown']
        if t=='B' and tof_dq.is_dq(r):
            rows1[-1]['dq_method']=spec['dq_mar']['method']
            rows1[-1]['timing']={k:v for k,v in ob['details'].items() if k not in ('multipath','candidates')}
        if r.get('diagnostic_reason'):rows1[-1]['diagnostic_reason']=r['diagnostic_reason']
        if t=='B' and r['m']=='XT-L':
            rows1[-1]['exposure']={k:ob['details'].get(k) for k in ('C_mm','union_mm','directed_mm','g3l_union_mm')}
        if t=='B' and r['m']=='Ref-Max':
            rows1[-1]['reset']={k:ob['details'].get(k) for k in ('forward_mm','backward_mm','w_mm','raw_ref_max_mm')}
        if t=='B' and r['m']=='UCL-Max':
            rows1[-1]['nominal_gap_mm']=r['gap']
            if 'gap_provenance' in r:rows1[-1]['gap_provenance']=r['gap_provenance']
            rows1[-1]['deviation']=dict(label=LABEL,**{k:ob['details'].get(k)for k in ['C_mm','half_A_mm','cause_mm','arm_cause_mm','step_max_mm']})
    hard=[x['state']for x in rows1 if x['required']]
    physical={key:geom['coverage'][key] for key in ('unique_exposure_pairs','unique_net_pairs','unique_layer_net_pairs','all_pairs_including_diagnostic','scored_target_nets')}
    require(all(type(x)is int and x>=0 for x in physical.values())and physical['unique_net_pairs']<=physical['unique_layer_net_pairs']<=physical['unique_exposure_pairs']<=physical['all_pairs_including_diagnostic'],'invalid exposure counts')
    stats={t:quality([x for x in rows1 if x['track']==t])for t in ('A','B')}
    coverage=sum(x!='UNKNOWN' for x in hard)/len(hard) if hard else None
    hs=stats['B']
    # Inspection reports raw quality. Only official entries contribute to a leaderboard.
    gate=1 if result['CP'] is None else result['CP']
    score={k:gate*hs[k] if hs[k] is not None else None for k in ('lo','hi')}
    robust=[x['multipath'] for x in rows1 if 'multipath' in x]
    display={'HS-Score':score['lo'],'HS-Upper':score['hi'],'HS-Bounds':score,
             'multipath':dict(policy=multipath.POLICY,objects=len(robust),
                combinations=sum(x['combinations'] for x in robust),crossing=sum(x['crosses_limit'] for x in robust),
                unresolved=hs['unknown'],limited=sum(x.get('unknown_reason','').startswith('multipath ') for x in rows1))}
    return dict(**display,version=VERSION,dq_method=spec['dq_mar']['method'],id=spec['id'],board_id=spec['board_id'],family_id=spec['family_id'],split=spec['split'],
        task_sha=ticket['task_sha'],submitted_sha=ticket['submitted_sha'],sample=ticket['sample'],kind=ticket['kind'],
        quarantine=spec['quarantine'],L1=result,tracks=stats,objects=rows1,XT_physical=physical,required=dict(n=len(hard),status=condition(hard),coverage=coverage,
            passed=hard.count('PASS'),failed=hard.count('FAIL'),unknown=hard.count('UNKNOWN')),design_gaps=len(spec['design_gaps']))
