"""Candidate v1.7 command line. This trusted controller, never the contestant, signs measurements."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common17 import *
import argparse,subprocess
from evaluate17 import verify
from tournament import create_plan,run_slot,rank,rescore
def folder_for(arg):
    p=Path(arg)
    f=(BASE/p if p.is_absolute() or (BASE/p/'identity.json').exists() else CAT/p).resolve()
    require(f.is_relative_to(BASE) and (f/'identity.json').is_file(),'case not found or outside the candidate')
    return f
def child(script,*args):
    cmd=[str(KPY),'-B','-u','-X','utf8',str(BASE/script),*map(str,args)]
    subprocess.run(cmd,cwd=BASE,check=True)
def main():
    parser=argparse.ArgumentParser()
    cmds=parser.add_subparsers(dest='cmd',required=True)
    p=cmds.add_parser('make')
    p.add_argument('--blank',type=Path,required=True);p.add_argument('--design',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p=cmds.add_parser('score')
    p.add_argument('--case',required=True);p.add_argument('--pcb',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--reference',action='store_true',help='must exactly match the authorised human PCB')
    p=cmds.add_parser('verify')
    p.add_argument('--case',required=True);p.add_argument('--job',type=Path,required=True)
    p=cmds.add_parser('plan')
    p.add_argument('--design',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p=cmds.add_parser('run')
    p.add_argument('--plan',type=Path,required=True);p.add_argument('--case',required=True);p.add_argument('--method',required=True);p.add_argument('--seed',required=True,type=int)
    p=cmds.add_parser('rescore',help='judge a received file again after the scorer failed or was cut off')
    p.add_argument('--plan',type=Path,required=True);p.add_argument('--case',required=True);p.add_argument('--method',required=True);p.add_argument('--seed',required=True,type=int)
    p.add_argument('--close',metavar='REASON',help='count the slot as not completed: nothing was received, or two scorer runs failed')
    p=cmds.add_parser('rank');p.add_argument('--plan',type=Path,required=True)
    p=cmds.add_parser('audit-catalog')
    p=cmds.add_parser('replay')
    p.add_argument('--sample',required=True);p.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.cmd=='make':
        child('newcase.py',args.blank.resolve(),args.design.resolve(),dest(args.out))
        return
    if args.cmd=='plan':
        create_plan(read(args.design),dest(args.out));return
    if args.cmd=='run':
        print(run_slot(dest(args.plan),args.method,args.case,args.seed));return
    if args.cmd=='rescore':
        print(rescore(dest(args.plan),args.method,args.case,args.seed,args.close));return
    if args.cmd=='rank':
        summaries,pairs=rank(dest(args.plan));print(jdump(dict(results=summaries,pairs=pairs)));return
    if args.cmd=='audit-catalog':
        data=opened('catalog',read(CAT/'manifest.json'))
        require(len(data)==128,'incomplete catalog')
        for case in data:
            x,lock,tid=verify_task(CAT/case['id'])
            require(tid==case['task_sha'],'task registry drift')
        print('Verified',len(data),'cases');return
    if args.cmd=='replay':
        from evaluate17 import fixture
        ticket=fixture(args.sample);p=CAT/ticket['id'];out=dest(args.out)
        child('evaluate17.py','fixture',out,args.sample)
    else:
        p=folder_for(args.case)
        if args.cmd=='score':
            out=dest(args.out)
            child('evaluate17.py','reference' if args.reference else 'inspection',out,p,args.pcb.resolve())
        else:out=dest(args.job)
    v,origin=verify(out,p)
    print(jdump(dict(id=v['id'],version=VERSION,dq_method=v['dq_method'],mode=v['kind'],CP=v['L1']['CP'],physical=v['L1']['geometry_CP'],Rout=v['L1']['Rout'],
                     DRV=v['L1']['Copper_DRV'],narrow=len(v['L1']['manufacturing']['violations']),WL=v['L1']['WL'],Via=v['L1']['Via'],
                     required=v['required'],XT_physical=v['XT_physical'],native_diagnostics=[v['tracks']['A'][k]for k in ('lo','hi')],
                     **{k:v[k] for k in ('HS-Score','HS-Upper','HS-Bounds','multipath')},
                     official=v['L1']['official_entry'],result=str(out/'result.json'))))
if __name__=='__main__':main()
