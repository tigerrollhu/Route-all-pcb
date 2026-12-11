"""Common v2.1 / v1.5 task policy, coverage/pass gates, and 3-layer continuous scoring."""
import math
import re
from collections import defaultdict

CORE={"SPC","BOL","Stub-L","Pair-Skew","DQ-Mar","CA-Mar","V-Stub"}
CORE_V11=CORE-{"SPC"}
LOWER={"Esc-k","RVR","DQ-Mar","CA-Mar","Topo-Pass","Dec-Via"}
METRIC_SCALES={
    "Esc-k": 10.0,
    "Neck-L": 3.8,
    "SPC": 2.0,
    "Ref-Max": 2.0,
    "RVR": 20.0,
    "XT-L": 10.0,
    "BOL": 2.0,
    "UCL-Max": 10.0,
    "SCV": 3.0,
    "Pair-Skew": 5.0,
    "DQ-Mar": 15.0,
    "CA-Mar": 25.0,
    "Topo-Pass": 20.0,
    "Stub-L": 2.54,
    "V-Stub": 0.4,
    "Dec-L": 1.5,
    "Dec-Via": 20.0,
    "Pwr-W": 5.0,
}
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
    newer = bool(re.search(r'(?<![A-Z])(?:LP)?DDR[45](?!\d)', spec['id'], re.I))
    if not re.search(r'(?<![A-Z])(?:LP)?DDR[2345](?!\d)', spec['id'], re.I):
        newer = any(re.search(r'(?<![A-Z])(?:LP)?DDR[45](?!\d)', s, re.I) for s in spec.get('nets', []))
    for r in spec['rules']:
        m=r['metric']
        if m in ('SPC','Ref-Max'):r['antipad_extra_mm']=cfg['antipad_extra_mm']
        elif m=='Esc-k':r['outside_pad_required']=True
        elif m=='Pwr-W':r['pad_fanin_mm']=cfg['pad_fanin_mm']
        elif m=='Pair-Skew':r['limit']=cfg['new_ddr_skew_ps'] if newer else cfg['other_ddr_skew_ps']
        elif m=='DQ-Mar':r['window_ps']=(config['ddr']['dq_window_ps'] if supplied else cfg['unmodeled_dq_window_ps'])[:]
        elif m=='UCL-Max':
            r['limit']=config['coupling']['ucl_max_mm']
            frac=config['coupling']['gap_tolerance_fraction']
            if isinstance(r['distance_mm'],dict):
                r['tolerance_mm']={l:d*frac for l,d in r['distance_mm'].items()}
            else:
                r['tolerance_mm']=r['distance_mm']*frac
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


def _is_proven_na(metric, row):
    """Allow not_applicable ONLY when backed by proven zero-applicability evidence."""
    if row.get('status') != 'not_applicable' or row.get('value') is not None or row.get('reason'):
        return False
    if metric in ('Dec-L', 'Dec-Via') and row.get('total_caps') == 0:
        return True
    if metric in ('Esc-k', 'RVR') and row.get('denominator') == 0:
        return True
    if metric == 'V-Stub':
        return True
    if metric in ('XT-L', 'BOL') and row.get('total_paths') == 0:
        return True
    return False


def _reconciled_hard_rows(metric, metrics, spec):
    """Match measured rows against frozen hard-rule IDs so absent or unproven-N/A rows
    cannot vanish from denominators or earn credit."""
    declared = [r for r in spec.get('rules', []) if r.get('metric') == metric and r.get('hard') and 'id' in r]
    raw_rows = [r for r in metrics.get(metric, {}).get('objects', []) if r.get('hard')]
    if not declared:
        return [row for row in raw_rows if row.get('status') != 'not_applicable']
    by_id = {row['id']: row for row in raw_rows if 'id' in row}
    out = []
    for r in declared:
        rid = r['id']
        row = by_id.get(rid)
        if row is None:
            out.append(dict(id=rid, hard=True, status='unverified', value=None,
                            limit=r.get('limit'), reason='missing hard-rule result'))
        elif row.get('status') == 'not_applicable':
            if _is_proven_na(metric, row):
                continue
            out.append(dict(row, status='unverified', value=None, reason='unproven not_applicable'))
        else:
            out.append(row)
    return out


def gate_set(metrics,spec,scope):
    verified=applicable=0
    failures=[]
    for m in scope:
        missing=spec.get('missing_rule_counts',{}).get(m,0)
        applicable+=missing
        for row in _reconciled_hard_rows(m,metrics,spec):
            v,n=row.get('coverage_units',(int(row['status'] in ('fail','pass')),1))
            verified+=v;applicable+=n
            if row['status']=='fail':failures.append(row['id'])
    pct=100*verified/applicable if applicable else None
    return dict(verified=verified,applicable=applicable,coverage_pct=pct,failed_rules=failures,
                passes=pct is not None and pct>=spec['coverage_min_pct'] and not failures)


def _obj_continuous_score(metric, row):
    """Piecewise bounded compliance score in [0, 1] per Codex peer-review spec:
    pass -> 1.0; unverified / unrouted / missing / InvalidRoute -> 0.0;
    verified numeric fail -> 0.5 * exp(-excess / scale).
    """
    status = row.get('status')
    if status == 'pass':
        return 1.0
    if status != 'fail':
        return 0.0
    val = row.get('value')
    lim = row.get('limit')
    if val is None or lim is None or not (math.isfinite(val) and math.isfinite(lim)):
        return 0.0
    if row.get('open_caps'):
        return 0.0
    excess = max(0.0, (lim - val) if metric in LOWER else (val - lim))
    scale = METRIC_SCALES.get(metric, 1.0)
    return 0.5 * math.exp(-excess / scale)


def metric_continuous(metric, metrics, spec):
    """Compute rule-pass-rate (0-100) and continuous compliance score (0-100) for one metric."""
    missing = spec.get('missing_rule_counts', {}).get(metric, 0)
    hard_rows = _reconciled_hard_rows(metric, metrics, spec)
    total = missing + len(hard_rows)
    if total == 0:
        return None
    # Board-aggregate worst-case metrics blend item-level pass rate with worst-case severity
    # so both typical routing quality and worst-case outlier matter.
    if metric in ('XT-L', 'BOL') and len(hard_rows) == 1 and missing == 0 and hard_rows[0].get('total_paths'):
        row = hard_rows[0]
        tp = row['total_paths']
        pp = row.get('paths_passing', 0)
        item_rpr = pp / tp if tp else 0.0
        # If any path in the group is unverified, worst-case score is strictly 0.0.
        worst_sc = 0.0 if row.get('unverified_paths') else _obj_continuous_score(metric, row)
        score = 100.0 * (0.5 * item_rpr + 0.5 * worst_sc)
        return dict(rpr_pct=100.0 * item_rpr, score=score, passed=pp, total=tp)
    if metric == 'Dec-L' and len(hard_rows) == 1 and missing == 0 and hard_rows[0].get('total_caps'):
        row = hard_rows[0]
        tc = row['total_caps']
        cp_cnt = row.get('caps_passing', 0)
        item_rpr = cp_cnt / tc if tc else 0.0
        # Score Dec-L severity per frozen capacitor so turning a bad cap unverified
        # strictly lowers (never improves) the aggregate score.
        caps = row.get('capacitors')
        lim = row.get('limit')
        if caps and lim is not None and math.isfinite(lim) and len(caps) == tc:
            scale = METRIC_SCALES.get('Dec-L', 1.5)
            cap_scores = []
            for c in caps:
                if c.get('status') != 'measured':
                    cap_scores.append(0.0)
                else:
                    worst_end = max(c['power']['length_mm'], c['ground']['length_mm'])
                    if worst_end <= lim + 1e-9:
                        cap_scores.append(1.0)
                    else:
                        cap_scores.append(0.5 * math.exp(-max(0.0, worst_end - lim) / scale))
            worst_sc = min(cap_scores)
        else:
            worst_sc = 0.0 if (row.get('unknown_caps') or row.get('open_caps')) else _obj_continuous_score(metric, row)
        score = 100.0 * (0.5 * item_rpr + 0.5 * worst_sc)
        return dict(rpr_pct=100.0 * item_rpr, score=score, passed=cp_cnt, total=tc)
    if metric in ('Esc-k', 'RVR', 'Dec-Via') and hard_rows and missing == 0:
        num = sum(r.get('numerator', 0) for r in hard_rows if r.get('denominator'))
        den = sum(r.get('denominator', 0) for r in hard_rows if r.get('denominator'))
        if den > 0 and all(r.get('denominator') for r in hard_rows):
            item_rpr = num / den
            obj_scores = [_obj_continuous_score(metric, r) for r in hard_rows]
            # Ratio metrics reflect exact verified item compliance blended with gate compliance.
            score = 100.0 * (0.5 * item_rpr + 0.5 * (sum(obj_scores) / len(obj_scores)))
            return dict(rpr_pct=100.0 * item_rpr, score=score, passed=num, total=den)
    passed = sum(1 for r in hard_rows if r.get('status') == 'pass')
    scores = [_obj_continuous_score(metric, r) for r in hard_rows] + [0.0] * missing
    return dict(rpr_pct=100.0 * passed / total, score=100.0 * sum(scores) / total, passed=passed, total=total)


def continuous_summary(metrics, spec, cp_pct):
    all_metrics = sorted({r['metric'] for r in spec['rules'] if r.get('hard', True)} | set(spec.get('missing_rule_counts', {})))
    v11 = spec.get('benchmark_version') == '1.1'
    core_scope = sorted((CORE_V11 if v11 else CORE) & set(all_metrics))
    per_metric = {}
    for m in all_metrics:
        res = metric_continuous(m, metrics, spec)
        if res is not None:
            per_metric[m] = res
    core_vals = [per_metric[m] for m in core_scope if m in per_metric]
    all_vals = [per_metric[m] for m in all_metrics if m in per_metric]
    core_rpr = sum(x['rpr_pct'] for x in core_vals) / len(core_vals) if core_vals else None
    all_rpr = sum(x['rpr_pct'] for x in all_vals) / len(all_vals) if all_vals else None
    core_score = sum(x['score'] for x in core_vals) / len(core_vals) if core_vals else None
    hs_quality = sum(x['score'] for x in all_vals) / len(all_vals) if all_vals else None
    cp_gated = (cp_pct / 100.0) * hs_quality if (hs_quality is not None and cp_pct is not None) else 0.0
    return {
        "Core-RPR (%)": core_rpr,
        "All-RPR (%)": all_rpr,
        "Core-HS-Score": core_score,
        "HS-Quality": hs_quality,
        "CP-Gated-HS-Score": cp_gated,
        "per_metric_scores": per_metric,
    }


def tiers(metrics,spec,eligible,cp_pct=None):
    all_metrics={r['metric'] for r in spec['rules']}|set(spec.get('missing_rule_counts',{}))
    v11=spec.get('benchmark_version')=='1.1'
    scope=CORE_V11 if v11 else CORE
    core=gate_set(metrics,spec,scope);strict=gate_set(metrics,spec,all_metrics)
    if v11:
        core['per_metric']={m:gate_set(metrics,spec,(m,)) for m in sorted(scope)}
        if not core['applicable']:core['passes']=True
    core_complete=bool(eligible and not core['failed_rules'] and (core['applicable']==0 or core['verified']==core['applicable']))
    strict_complete=bool(eligible and not strict['failed_rules'] and strict['applicable']>0 and strict['verified']==strict['applicable'])
    if cp_pct is None:
        cp_val=metrics.get('CP',{}).get('value')
        cp_pct=float(cp_val) if cp_val is not None else (100.0 if eligible else 0.0)
    cont=continuous_summary(metrics,spec,cp_pct)
    return dict(core=core,strict=strict,
                **{"Core-HS-Pass":100*int(eligible and core['passes']),
                   "Core-Complete-Pass":100*int(core_complete),
                   "Strict-HS-Pass":100*int(strict_complete),
                   **cont})
