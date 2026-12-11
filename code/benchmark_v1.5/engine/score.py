"""Score KiCad boards against the 24-row V2 metric dictionary."""
import argparse
from collections import defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

# KiCad's embedded Windows Python can ignore PYTHONPATH and script directories.
sys.path.insert(0,str(Path(__file__).resolve().parent))
if os.environ.get('HSBENCH_DEPS'):
    sys.path.insert(0,os.environ['HSBENCH_DEPS'])
from board import Copper, Unverified, k
from metrics import Measurements, InvalidRoute

GROUPS = {
    'CP':'%', 'Rout':'%', 'DRV':'count', 'WL':'mm', 'Via':'count',
    'Esc-k':'%', 'Neck-L':'mm','SPC':'count','Ref-Max':'mm','RVR':'%',
    'XT-L':'mm','BOL':'mm','UCL-Max':'mm','SCV':'count','Pair-Skew':'ps',
    'DQ-Mar':'ps','CA-Mar':'ps','Topo-Pass':'%','Stub-L':'mm','V-Stub':'mm',
    'Dec-L':'mm','Dec-Via':'%','Pwr-W':'count','HS-Pass':'%'
}
SPECIAL=list(GROUPS)[5:-1]
LOWER={'Esc-k','RVR','DQ-Mar','CA-Mar','Topo-Pass','Dec-Via'}


def read(p):
    with open(p,encoding='utf-8-sig') as f:
        return json.load(f)


def entry(metric,value=None,status='measured',**detail):
    return dict(value=value,unit=GROUPS[metric],status=status,**detail)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def edge_primitives(model):
    """Exact Edge.Cuts primitives, independent of polygon tessellation seed."""
    from itertools import chain
    board=model.board
    items=chain(board.GetDrawings(),*(f.GraphicalItems() for f in board.GetFootprints()))
    def point(v):return (v.x,v.y)
    out=[]
    for item in items:
        if item.GetLayer()!=k.Edge_Cuts:continue
        if not isinstance(item,k.PCB_SHAPE):return None
        shape=item.GetShape()
        start,end=point(item.GetStart()),point(item.GetEnd())
        if shape==k.SHAPE_T_SEGMENT: data=tuple(sorted((start,end)))
        elif shape==k.SHAPE_T_ARC:data=(*sorted((start,end)),point(item.GetArcMid()))
        elif shape==k.SHAPE_T_CIRCLE:data=(point(item.GetCenter()),item.GetRadius())
        elif shape==k.SHAPE_T_RECT:data=(tuple(sorted(point(v) for v in item.GetRectCorners())),)
        elif shape==k.SHAPE_T_BEZIER:
            v=(start,point(item.GetBezierC1()),point(item.GetBezierC2()),end);data=min(v,v[::-1])
        elif shape==k.SHAPE_T_POLY:data=(item.GetPolyShape().Format(),)
        else:return None
        out.append((int(shape),item.GetWidth(),data))
    return sorted(out) or None


def same_design(a,b,tolerance=1e-4):
    from shapely import from_wkb,equals_exact
    if a.layers!=b.layers or a.placements.keys()!=b.placements.keys(): return False
    for ref in a.placements:
        pa=getattr(a,'placement_instances',{}).get(ref,[a.placements[ref]])
        pending=list(getattr(b,'placement_instances',{}).get(ref,[b.placements[ref]]))
        if len(pa)!=len(pending):return False
        for pt,angle,layer in pa:
            for i,(other,rot,side) in enumerate(pending):
                if layer==side and abs((angle-rot+180)%360-180)<=1e-7 and math.dist(pt,other)<=tolerance:
                    pending.pop(i)
                    break
            else:return False
    pads,others=defaultdict(list),defaultdict(list)
    for name,net,pos,shape,size in a.pad_ids.values():
        pads[name,net,shape].append((pos,size))
    for name,net,pos,shape,size in b.pad_ids.values():
        others[name,net,shape].append((pos,size))
    if pads.keys()!=others.keys():return False
    for key,group in pads.items():
        pending=others[key]
        if len(group)!=len(pending):return False
        for pos,size in group:
            for i,(other_pos,other_size) in enumerate(pending):
                if math.dist(pos,other_pos)<=tolerance and math.dist(size,other_size)<=tolerance:
                    pending.pop(i)
                    break
            else:return False
    outline,zones=a.fixed_regions()
    boundary,other=b.fixed_regions()
    def same_polygon(x,y):
        return x==y or equals_exact(from_wkb(x),from_wkb(y),tolerance,normalize=True)
    if len(zones)!=len(other): return False
    if not same_polygon(outline,boundary):
        edges=edge_primitives(a) if hasattr(a,'board') else None
        if edges is None or edges!=edge_primitives(b):return False
    for x,y in zip(zones,other):
        if x[:2]!=y[:2] or x[3:]!=y[3:] or not same_polygon(x[2],y[2]): return False
    return True


def drc(cli, baseline, board, dest, waivers):
    # Load the result under the initial project's basename and frozen rule files.
    with tempfile.TemporaryDirectory(prefix='hsbench-') as temp:
        destboard=Path(temp)/baseline.name
        for ext in ('.kicad_pro','.kicad_dru'):
            src=baseline.with_suffix(ext)
            if src.is_file():
                shutil.copyfile(src,destboard.with_suffix(ext))
        if not k.SaveBoard(str(destboard),board,True):
            raise RuntimeError('failed to save refilled board')
        cmd=[str(cli),'pcb','drc','--format','json','--severity-error','--output',str(dest),str(destboard)]
        proc=subprocess.run(cmd,capture_output=True)
        if proc.returncode:
            raise RuntimeError(proc.stderr.decode(errors='replace')[-1500:])
    return drc_errors(dest,waivers)


def drc_errors(dest,waivers):
    report=read(dest)
    errs=[]
    for field in ('violations','unconnected_items','schematic_parity'):
        for v in report[field]:
            if v.get('severity')=='error':
                key=[v['type'],sorted(i.get('uuid','') for i in v.get('items',[]))]
                if key not in waivers:
                    errs.append(key)
    return errs


def validate(spec):
    budget=spec.get('budget_s')
    if type(budget) not in (int,float) or not math.isfinite(budget) or budget<=0:
        raise ValueError("missing or invalid budget_s")
    seen=set()
    for r in spec['rules']:
        m=r['metric']
        if m not in SPECIAL or r['id'] in seen:
            raise ValueError(f"unknown metric or duplicate rule: {r}")
        seen.add(r['id'])
        if not isinstance(r['hard'],bool):
            raise ValueError('hard must be boolean')
        if r['hard'] and (type(r.get('limit')) not in (float,int) or not math.isfinite(r['limit'])):
            raise ValueError(f"missing finite limit: {r['id']}")
    if not spec['nets'] or len(set(spec['nets']))!=len(spec['nets']):
        raise ValueError('nets must be a nonempty list of unique target net names')


def measure_rule(engine,r,freeze,v21):
    m=r['metric']
    engine.ratio_counts=None
    detail={}
    try:
        if freeze and m in ('SPC','Ref-Max'):
            from micro_gaps import micro_measure
            spc,refmax,detail=micro_measure(engine,r)
            val=spc if m=='SPC' else refmax
        elif m in ('XT-L','BOL') and 'paths' in r:
            from group_coupling import measure_group
            val,detail=measure_group(engine,r)
        elif v21 and m in ('Dec-L','Dec-Via') and r.get('measure_cap_connections'):
            from power_v21 import dec_result
            val,detail=dec_result(engine,m,r.get('limit'))
        else:
            val=engine.measure(m,r)
            if m=='Esc-k':detail=engine.escape_detail
        if val is not None:
            try:
                fval=float(val)
            except (TypeError,ValueError):
                fval=float('nan')
            if isinstance(val,bool) or not math.isfinite(fval):
                val=None
                status='unverified'
                detail['reason']='non-finite measurement'
            else:
                if not isinstance(val,(int,float)):
                    val=fval
                if not r['hard']:
                    status='measured'
                elif (val>=r['limit']-1e-9 if m in LOWER else val<=r['limit']+1e-9):
                    status='pass'
                else:
                    status='fail'
        else:
            status='unverified' if detail.get('unverified_paths') else 'not_applicable'
            if status=='unverified':detail.setdefault('reason','group coverage incomplete')
        if status!='fail' and detail.get('unverified_paths'):
            status='unverified'
            detail['reason']='group coverage incomplete'
        if detail.get('open_caps'):
            status='fail'
        elif detail.get('unknown_caps') and status!='fail':
            status='unverified'
            detail.setdefault('reason','unknown decoupling capacitor connections')
        row=dict(value=val,status=status,**detail)
    except (Unverified,InvalidRoute) as exc:
        row=dict(value=None,status='unverified' if isinstance(exc,Unverified) else 'fail',reason=str(exc))
    except KeyError as exc:
        row=dict(value=None,status='unverified',reason=f'missing rule/model field {exc}')
    row.update(id=r['id'],hard=r['hard'],limit=r.get('limit'))
    if engine.ratio_counts is not None:
        row['numerator'],row['denominator']=engine.ratio_counts
    return row


def evaluate_run(root, out, spec, initial, init_groups, run, cli):
    result={m:entry(m,status='not_enabled') for m in GROUPS}
    record=dict(id=run['id'],metrics=result)
    v21=spec.get('evaluation_version')=='2.1'
    if v21:
        record.update({"Core-HS-Pass":0,"Core-Complete-Pass":0,"Strict-HS-Pass":0,
                       "Core-RPR (%)":0.0,"All-RPR (%)":0.0,"Core-HS-Score":0.0,
                       "HS-Quality":0.0,"CP-Gated-HS-Score":0.0,"per_metric_scores":{},
                       "Coverage (%)":None,"Core-Coverage (%)":None})
    result['CP']=entry('CP',0,'fail')
    result['HS-Pass']=entry('HS-Pass',0,'fail')
    if not run.get('board'):
        record['reason']='no submission'
        return record
    reference=run.get('kind')=='human_reference'
    elapsed=run.get('elapsed_s')
    if not reference and (type(elapsed) not in (int,float) or not math.isfinite(elapsed) or elapsed<0):
        raise ValueError("invalid run time")
    path=root/run['board']
    try:
        b=Copper(path,set(spec['nets'])|set(spec.get('support_nets',[])),root/spec['initial'])
    except (FileNotFoundError,OSError,Unverified) as exc:
        record['reason']=f"unreadable submission: {exc}"
        return record
    record['board_sha256']=digest(path)
    # Pin identities survive router serialization via ref/number/position.
    intact=same_design(initial,b)
    record['in_time']=None if reference else elapsed<=spec['budget_s']
    locked=set(spec.get('locked_tracks',[]))
    editable=set(spec['nets'])|set(spec.get('editable_support_nets',[]))
    locked.update(t.m_Uuid.AsString() for t in initial.board.GetTracks() if t.IsLocked())
    intact &= initial.fixed_copper(editable,locked)==b.fixed_copper(editable,locked,False)
    record['fixed_layout_ok']=intact
    final={n:b.groups(n) for n in spec['nets']}
    required=sum(g-1 for g in init_groups.values())
    rout=100*sum(init_groups[n]-final[n] for n in final)/required if required else None
    record['groups']=dict(initial=init_groups,final=final)
    connected=all(v==1 for v in final.values())
    result['Rout']=entry('Rout',rout,'not_applicable' if required==0 else 'pass' if connected else 'fail')
    freeze=spec.get('benchmark_version') in ('1.0','1.1')
    if freeze:
        from exam_native import native_report
        from exam_waivers import classify
        native=out/'native'
        native_report(path,root/spec['initial'],native,cli)
        policy=read(root/spec['waiver_file'])
        stats,errs=classify(read(native/'drc.json'),read(native/'roles.json'),policy)
        record['copper_drc']=stats
    elif reference:
        from reference_drc import ensure_report
        errs=drc_errors(ensure_report(path,root/spec['initial'],cli,out),spec.get('waivers',[]))
    else:
        errs=drc(cli,root/spec['initial'],b.board,out/'drc.json',spec.get('waivers',[]))
    result['DRV']=entry('DRV',len(errs),'fail' if errs else 'pass',errors=errs)
    clean=intact and connected and not errs and (not v21 or rout==100)
    result['CP']=entry('CP',100*int(clean),'pass' if clean else 'fail')
    result['WL']=entry('WL',sum(e.length for n in spec['nets'] for e in b.tracks[n]))
    result['Via']=entry('Via',sum(len(b.vias[n]) for n in spec['nets']))
    engine=Measurements(b,spec,errs,initial=initial)
    print("Measured connectivity and DRC", flush=True)
    ok=clean and (reference or record['in_time'])
    for ix,r in enumerate(spec['rules']):
        m=r['metric']
        if ix%128==0 or m in ("Dec-L","Dec-Via","XT-L","BOL","Pwr-W"):
            print(f"{ix+1}/{len(spec['rules'])} {r['id']}",flush=True)
        row=measure_rule(engine,r,freeze,v21)
        result[m].setdefault('objects',[]).append(row)
        if r['hard'] and row['status'] in ('fail','unverified'):
            ok=False
    for m in SPECIAL:
        obj=result[m].get('objects',[])
        if not obj:
            continue
        vals=[x['value'] for x in obj if x['value'] is not None]
        states={x['status'] for x in obj}
        status=next(s for s in ('fail','unverified','pass','measured','not_applicable') if s in states)
        if m in ('SPC','SCV','Pwr-W'):
            v=sum(vals)
        elif len(vals)>1 and m=='Esc-k':
            v=None  # retain each ring's own denominator
        elif vals and m in ('Dec-Via','RVR'):
            v=100*sum(x.get('numerator',0) for x in obj)/sum(x.get('denominator',0) for x in obj)
        elif vals:
            v=(min if m in LOWER else max)(vals)
            if m=='Topo-Pass':
                v=sum(vals)/len(vals)
        else:
            v=None
        result[m].update(value=v if vals else None,status=status)
        if freeze and m in ('SPC','Ref-Max'):
            key='raw_spc' if m=='SPC' else 'raw_ref_max_mm'
            raw=[o[key] for o in obj if key in o]
            result[m]['raw_value']=(sum(raw) if m=='SPC' else max(raw)) if raw else None
    if v21:
        from v21_policy import tiers
        split=tiers(result,spec,clean and (reference or record['in_time']),cp_pct=result['CP']['value'])
        record.update({k:split[k] for k in ('Core-HS-Pass','Core-Complete-Pass','Strict-HS-Pass',
                                             'Core-RPR (%)','All-RPR (%)','Core-HS-Score',
                                             'HS-Quality','CP-Gated-HS-Score','per_metric_scores')})
        record.update({"Coverage (%)":split['strict']['coverage_pct'],"Core-Coverage (%)":split['core']['coverage_pct'],"gate_counts":dict(core=split['core'],strict=split['strict'])})
        ok=bool(split['Strict-HS-Pass'])
    result['HS-Pass']=entry('HS-Pass',100*int(ok),'pass' if ok else 'fail')
    return record


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--kicad-cli',default=shutil.which('kicad-cli') or str(Path(sys.executable).with_name('kicad-cli.exe')))
    args=parser.parse_args()
    root=args.manifest.resolve().parent
    config=read(args.manifest)
    report=dict(kicad=k.GetBuildVersion(),manifest_sha256=digest(args.manifest),boards=[])
    for ix,spec in enumerate(config['boards']):
        validate(spec)
        initial=Copper(root/spec['initial'],spec['nets'])
        groups={n:initial.groups(n) for n in spec['nets']}
        if not all(groups.values()):
            raise ValueError(f"targets without pads: {groups}")
        runs=[]
        for j,run in enumerate(spec['runs']):
            folder=args.out/f'b{ix+1}_r{j+1}'
            folder.mkdir(parents=True,exist_ok=True)
            runs.append(evaluate_run(root,folder,spec,initial,groups,run,args.kicad_cli))
        if not runs:
            raise ValueError('expected at least one attempted run')
        report['boards'].append(dict(id=spec['id'],runs=runs,initial_sha256=digest(root/spec['initial']),
            enabled_hard_rules=[r['id'] for r in spec['rules'] if r['hard']],
            **{m:sum(r['metrics'][m]['value'] for r in runs)/len(runs) for m in ('CP','HS-Pass')}))
        if spec.get('evaluation_version')=='2.1':
            for name in ('Core-HS-Pass','Core-Complete-Pass','Strict-HS-Pass',
                         'Core-RPR (%)','All-RPR (%)','Core-HS-Score','HS-Quality','CP-Gated-HS-Score'):
                vals=[r.get(name) for r in runs if r.get(name) is not None]
                report['boards'][-1][name]=sum(vals)/len(vals) if vals else None
            for meta in ('family_id','difficulty','split','tier','timing_model_scope'):
                if meta in spec:
                    report['boards'][-1][meta]=spec[meta]
    if not report['boards']:
        raise ValueError('empty benchmark')
    report['macro_percent']={m:sum(b[m] for b in report['boards'])/len(report['boards']) for m in ('CP','HS-Pass')}
    if all('Core-HS-Pass' in b for b in report['boards']):
        for name in ('Core-HS-Pass','Core-Complete-Pass','Strict-HS-Pass',
                     'Core-RPR (%)','All-RPR (%)','Core-HS-Score','HS-Quality','CP-Gated-HS-Score'):
            vals=[b[name] for b in report['boards'] if b.get(name) is not None]
            report['macro_percent'][name]=sum(vals)/len(vals) if vals else None
    path=args.out/'scores.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(path,report['macro_percent'])


if __name__=='__main__':
    main()

