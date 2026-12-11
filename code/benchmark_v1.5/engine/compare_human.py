"""Compare scored submissions against the frozen human reference by board and metric."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import mean


METRICS = "CP Rout DRV WL Via Esc-k Neck-L SPC Ref-Max RVR XT-L BOL UCL-Max SCV Pair-Skew DQ-Mar CA-Mar Topo-Pass Stub-L V-Stub Dec-L Dec-Via Pwr-W HS-Pass".split()
HIGHER = {"CP","Rout","Esc-k","RVR","DQ-Mar","CA-Mar","Topo-Pass","Dec-Via","HS-Pass"}


def measurements(run):
    result={}
    for name in METRICS:
        metric=run['metrics'][name]
        objects=metric.get('objects',[])
        value=metric['value']
        extra={}
        if name=='Esc-k':
            rings={row['id']:[row['numerator'],row['denominator']] for row in objects if row.get('denominator')}
            extra['rings']=rings
            denom=sum(d for _,d in rings.values())
            value=100*sum(n for n,_ in rings.values())/denom if denom else None
        numeric=type(value) in (int,float) and math.isfinite(value)
        complete=numeric and metric['status'] not in ('not_applicable','not_enabled','unverified')
        complete=complete and not any(row['status']=='unverified' or row.get('unverified_paths')
            or row.get('unknown_caps') or row.get('open_caps')
            or (row['status']=='fail' and row.get('value') is None) for row in objects)
        result[name]=dict(value=value if numeric else None,status=metric['status'],complete=complete,
                          raw=metric.get('raw_value'),**extra)
    return result


def match_counts(cases,submitted):
    for scope in ('All-Admitted','Tier1-Gold','Tier2-Silver','Tier3-OpenReal'):
        selected=[c for c in cases if scope=='All-Admitted' or c['tier']==scope]
        for m in METRICS:
            wins=ties=losses=eligible=0
            for case in selected:
                human=case['public_reference']
                h=human[m]
                if not h['complete'] or (m in ('WL','Via') and human['Rout']['value']!=100):continue
                require_routed = m not in ('CP', 'Rout', 'DRV', 'HS-Pass')
                items = [r[m] for r in submitted.get(case['id'], [])
                         if (not require_routed or r['Rout']['value'] == 100) and r[m]['complete']]
                if m=='Esc-k':
                    hr=h['rings']
                    items=[x for x in items if x['rings'].keys()==hr.keys()
                           and all(x['rings'][k][1]==hr[k][1] for k in hr)]
                    if not items:continue
                    won = all(mean(x['rings'][k][0] for x in items) >= n - 1e-9 for k, (n, _) in hr.items())
                    tied = won and all(abs(mean(x['rings'][k][0] for x in items) - n) <= 1e-9 for k, (n, _) in hr.items())
                else:
                    if not items:continue
                    v=mean(x['value'] for x in items)
                    tied=abs(v-h['value'])<=1e-9
                    won=v>=h['value']-1e-9 if m in HIGHER else v<=h['value']+1e-9
                eligible+=1
                if won:wins+=1
                if tied:ties+=1
                elif not won:losses+=1
            yield dict(tier=scope,metric=m,wins=wins,ties=ties,losses=losses,eligible_boards=eligible,
                       total_boards=len(selected),
                       match_beat_human_pct=100*wins/eligible if eligible else None)


def paired_human_deltas(cases, submitted_runs, include_missing_as_zero=True):
    """Compute paired (submission - human) HS-Quality deltas and family-macro averages.
    Missing or unreadable submissions count as 0.0 so skipping hard boards can never inflate the mean.
    """
    from collections import defaultdict
    deltas = []
    by_family = defaultdict(list)
    for case in cases:
        h_val = case.get('human_hs_quality')
        if h_val is None or not math.isfinite(h_val):
            continue
        runs = submitted_runs.get(case['id'], [])
        if not runs:
            if not include_missing_as_zero:
                continue
            sub_val = 0.0
        else:
            vals = [float(r['HS-Quality']) if (r.get('HS-Quality') is not None and math.isfinite(r['HS-Quality']))
                    else 0.0 for r in runs]
            sub_val = mean(vals)
        delta = sub_val - h_val
        deltas.append(delta)
        by_family[case.get('family_id', case['id'])].append(delta)
    if not deltas:
        return dict(n_boards=0, n_families=0, board_mean_delta=None, board_median_delta=None,
                    board_iqr_delta=None, family_macro_delta=None)
    s = sorted(deltas)
    n = len(s)
    med = s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])
    q1 = s[n // 4]
    q3 = s[min(n - 1, (3 * n) // 4)]
    fam_means = [mean(vs) for vs in by_family.values()]
    return dict(n_boards=n, n_families=len(by_family),
                board_mean_delta=mean(deltas), board_median_delta=med,
                board_iqr_delta=q3 - q1, family_macro_delta=mean(fam_means))


def main():
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from score_exam import sha,verify_package
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('results',nargs='+',type=Path,help='Submission output directories for a single method')
    p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    root=Path(__file__).resolve().parents[1];manifest=verify_package(root)
    fingerprint=sha(root/'benchmark_manifest.json');runs={}
    for folder in a.results:
        proof=json.loads((folder/'provenance.json').read_text(encoding='utf8'))
        data=json.loads((folder/'scores/scores.json').read_text(encoding='utf8'))
        if proof['manifest']!=fingerprint:raise ValueError(f'{folder}: different benchmark')
        board,=data['boards'];run,=board['runs']
        if run['id']=='submission' and run['fixed_layout_ok']:
            runs.setdefault(board['id'],[]).append(measurements(run))
    rows=list(match_counts(manifest['boards'],runs))
    with a.out.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)


if __name__=='__main__':main()
