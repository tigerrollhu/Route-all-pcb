"""Common v2.1 task policy and coverage/pass definitions."""
import re
from collections import defaultdict

CORE={"SPC","BOL","Stub-L","Pair-Skew","DQ-Mar","CA-Mar","V-Stub"}
CORE_V11=CORE-{"SPC"}
MISSING={"Pair-Skew":("Pair-Skew",),"DQ-Mar":("DQ-Mar",),"CA-Mar":("CA-Mar",),
         "flyby_order":("Stub-L","Topo-Pass"),"differential_endpoints":("UCL-Max",),
         "neck_endpoint_path":("Neck-L",),"high_speed_path":("SPC","Ref-Max","RVR","SCV"),
         "reference_plane":("SPC","Ref-Max","RVR")}


def upgrade(spec,config):
    cfg=config['v2_1']
    spec['evaluation_version']='2.1'
    spec['coverage_min_pct']=cfg['coverage_min_pct']
    audit=spec['auto_detection']
    pkg=spec.get('timing',{}).get('package_ps',{})
    supplied=spec.get('package_table_provided',any(v!=0 for v in pkg.values()))
    newer=bool(re.search(r'(?:LP)?DDR[45]',spec['id'],re.I))
    if not re.search(r'DDR[2345]',spec['id'],re.I):
        newer=any(re.search(r'(?:LP)?DDR[45]',s,re.I) for s in spec.get('nets',[]))
    for r in spec['rules']:
        m=r['metric']
        if m in ('SPC','Ref-Max'):r['antipad_extra_mm']=cfg['antipad_extra_mm']
        elif m=='Esc-k':r['outside_pad_required']=True
        elif m=='Pwr-W':r['pad_fanin_mm']=cfg['pad_fanin_mm']
        elif m=='Pair-Skew':r['limit']=cfg['new_ddr_skew_ps'] if newer else cfg['other_ddr_skew_ps']
        elif m=='DQ-Mar':r['window_ps']=(config['ddr']['dq_window_ps'] if supplied else cfg['unmodeled_dq_window_ps'])[:]
        elif m=='UCL-Max':
            r['limit']=config['coupling']['ucl_max_mm']
            r['tolerance_mm']=r['distance_mm']*config['coupling']['gap_tolerance_fraction']
        elif m=='SCV':
            net=next((g['paths'][r['path']]['net'] for g in spec['rules'] if g['metric']=='XT-L'
                      and r['path'] in g.get('paths',{})),None)
            widths=audit.get('dimensions',{}).get(net,{}).get('nominal_width_mm',{})
            # v2 tasks used a 3W threshold; retain the originating width for repeat upgrades.
            r.setdefault('nominal_width_mm',max(widths.values()) if widths else r['distance_mm']/3)
            r['distance_mm']=r['nominal_width_mm']*config['coupling']['meander_width_multiple']
            r['min_parallel_mm']=config['coupling']['meander_min_parallel_mm']
        elif m in ('Dec-L','Dec-Via'):r['measure_cap_connections']=True
    if audit.get('decoupling_targets') or audit.get('missing',{}).get('decoupling_target'):
        for m,lim in [('Dec-L',config['power']['dec_max_mm']),('Dec-Via',config['power']['dedicated_via_percent'])]:
            if m not in {r['metric'] for r in spec['rules']} and spec.get('applicability',{}).get(m)!='disabled_by_override':
                spec['rules'].append(dict(id=m+':auto',metric=m,hard=True,limit=lim,measure_cap_connections=True))
                spec.setdefault('applicability',{})[m]='enabled'
    spec['dec_ic_proximity_mm']=config['power']['ic_proximity_mm']
    omitted=defaultdict(set)
    for kind,targets in audit.get('missing',{}).items():
        for m in MISSING.get(kind,()):
            if spec.get('applicability',{}).get(m)=='disabled_by_override':continue
            for obj in targets:omitted[m].add(str(obj))
    # Decoupling is now rediscovered from all eligible cap endpoints, including previous unknowns.
    spec['missing_rule_counts']={m:len(names) for m,names in omitted.items()}
    return spec


def gate_set(metrics,spec,scope):
    verified=applicable=0
    failures=[]
    for m in scope:
        missing=spec.get('missing_rule_counts',{}).get(m,0)
        applicable+=missing
        for row in metrics.get(m,{}).get('objects',[]):
            if not row['hard'] or row['status']=='not_applicable':continue
            v,n=row.get('coverage_units',(int(row['status'] in ('fail','pass')),1))
            verified+=v;applicable+=n
            if row['status']=='fail':failures.append(row['id'])
    pct=100*verified/applicable if applicable else None
    return dict(verified=verified,applicable=applicable,coverage_pct=pct,failed_rules=failures,
                passes=pct is not None and pct>=spec['coverage_min_pct'] and not failures)


def tiers(metrics,spec,eligible):
    all_metrics={r['metric'] for r in spec['rules']}|set(spec.get('missing_rule_counts',{}))
    v11=spec.get('benchmark_version')=='1.1'
    scope=CORE_V11 if v11 else CORE
    core=gate_set(metrics,spec,scope);strict=gate_set(metrics,spec,all_metrics)
    if v11:
        core['per_metric']={m:gate_set(metrics,spec,(m,)) for m in sorted(scope)}
        if not core['applicable']:core['passes']=True
    return dict(core=core,strict=strict,**{"Core-HS-Pass":100*int(eligible and core['passes']),
                "Strict-HS-Pass":100*int(eligible and strict['passes'])})
