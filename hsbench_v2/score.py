"""Score KiCad boards against the 24-row V2 metric dictionary."""
import argparse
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
    seen=set()
    for r in spec['rules']:
        m=r['metric']
        if m not in SPECIAL or r['id'] in seen:
            raise ValueError(f"unknown metric or duplicate rule: {r}")
        seen.add(r['id'])
        if not isinstance(r['hard'],bool):
            raise ValueError('hard must be boolean')
        if r['hard'] and (not isinstance(r.get('limit'),(float,int)) or not math.isfinite(r['limit'])):
            raise ValueError(f"missing finite limit: {r['id']}")
    if not spec['nets'] or len(set(spec['nets']))!=len(spec['nets']):
        raise ValueError('nets must be a nonempty list of unique target net names')


def evaluate_run(root, out, spec, initial, init_groups, run, cli):
    result={m:entry(m,status='not_enabled') for m in GROUPS}
    record=dict(id=run['id'],metrics=result)
    result['CP']=entry('CP',0,'fail')
    result['HS-Pass']=entry('HS-Pass',0,'fail')
    if not run.get('board'):
        record['reason']='no submission'
        return record
    elapsed=run['elapsed_s']
    if not math.isfinite(elapsed) or elapsed<0:
        raise ValueError("invalid run time")
    path=root/run['board']
    try:
        b=Copper(path,set(spec['nets'])|set(spec.get('support_nets',[])),root/spec['initial'])
    except (FileNotFoundError,OSError,Unverified) as exc:
        record['reason']=f"unreadable submission: {exc}"
        return record
    record['board_sha256']=digest(path)
    # Pin identities survive router serialization via ref/number/position.
    intact=(sorted(initial.pad_ids.values())==sorted(b.pad_ids.values())
            and initial.placements==b.placements and initial.layers==b.layers)
    intact &= initial.fixed_regions()==b.fixed_regions()
    record['in_time']=elapsed<=spec['budget_s']
    locked=set(spec.get('locked_tracks',[]))
    editable=set(spec['nets'])|set(spec.get('editable_support_nets',[]))
    intact &= initial.fixed_copper(editable,locked)==b.fixed_copper(editable,locked)
    record['fixed_layout_ok']=intact
    final={n:b.groups(n) for n in spec['nets']}
    required=sum(g-1 for g in init_groups.values())
    rout=100*sum(init_groups[n]-final[n] for n in final)/required if required else None
    record['groups']=dict(initial=init_groups,final=final)
    connected=all(v==1 for v in final.values())
    result['Rout']=entry('Rout',rout,'not_applicable' if required==0 else 'pass' if connected else 'fail')
    errs=drc(cli,root/spec['initial'],b.board,out/'drc.json',spec.get('waivers',[]))
    result['DRV']=entry('DRV',len(errs),'fail' if errs else 'pass',errors=errs)
    clean=intact and connected and not errs
    result['CP']=entry('CP',100*int(clean),'pass' if clean else 'fail')
    result['WL']=entry('WL',sum(e.length for n in spec['nets'] for e in b.tracks[n]))
    result['Via']=entry('Via',sum(len(b.vias[n]) for n in spec['nets']))
    engine=Measurements(b,spec,errs)
    ok=clean and record['in_time']
    for r in spec['rules']:
        m=r['metric']
        group=result[m].setdefault('objects',[])
        engine.ratio_counts=None
        try:
            val=engine.measure(m,r)
            if val is None:
                status='not_applicable'
            elif not r['hard']:
                status='measured'
            elif (val>=r['limit']-1e-9 if m in LOWER else val<=r['limit']+1e-9):
                status='pass'
            else:
                status='fail'
            row=dict(value=val,status=status)
        except (Unverified,InvalidRoute) as exc:
            row=dict(value=None,status='unverified' if isinstance(exc,Unverified) else 'fail',reason=str(exc))
        except KeyError as exc:
            row=dict(value=None,status='unverified',reason=f"missing rule/model field {exc}")
        row.update(id=r['id'],hard=r['hard'],limit=r.get('limit'))
        if engine.ratio_counts is not None:
            row['numerator'],row['denominator']=engine.ratio_counts
        group.append(row)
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
    if not report['boards']:
        raise ValueError('empty benchmark')
    report['macro_percent']={m:sum(b[m] for b in report['boards'])/len(report['boards']) for m in ('CP','HS-Pass')}
    path=args.out/'scores.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(path,report['macro_percent'])


if __name__=='__main__':
    main()

