"""Single-input, fresh KiCad execution. No caller-supplied caches, score files or elapsed values."""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common17 import *
from protocol import reproduce,temporal
def hashes(job):
    files=['geometry.json','level1.json','result.json','origin.json','measured.kicad_pcb',
           'native/drc.json','native/roles.json','native/source.json']
    if (job/'native/uncoupled.json').exists():files.append('native/uncoupled.json')
    return {p:sha(job/p) for p in files+['geometry_disclosure.csv','multipath.csv']}
def execute(folder,pcb,job,ticket):
    job=dest(job);job.mkdir(exist_ok=False)
    configure(job)
    began=time.monotonic()
    spec,lock,tid=verify_task(folder)
    require(tid==ticket['task_sha'],'wrong task')
    temporal(spec,lock,ticket)
    require(pcb.is_file() and pcb.suffix.lower()=='.kicad_pcb','submit an actual KiCad PCB')
    require(sha(pcb)==ticket['submitted_sha'],'file identity changed after registration')
    saved=job/'supplied.kicad_pcb'
    shutil.copyfile(pcb,saved)
    require(sha(saved)==ticket['submitted_sha'],'source changed during intake')
    dump(job/'origin.json',seal('origin',ticket))
    source_version=engine_sha()
    from native17 import drc_and_board
    from runtime_id import runtime_lock
    require(runtime_lock()==read(BASE/'environment_lock.json'),'unapproved KiCad runtime')
    from geometry import calculate
    b,l1,errors=drc_and_board(Path(folder).resolve(),saved,job,spec,ticket['kind'])
    middle=time.monotonic()
    geom=calculate(b,spec,l1,errors,Path(folder).resolve(),job)
    dump(job/'geometry.json',geom)
    dump(job/'level1.json',l1)
    # Judge exactly the serialized observations. GEOS computations may return numpy.float64.
    # JSON disallows non-finite values; semantic checks still reject booleans and empty evidence.
    geom=read(job/'geometry.json')
    l1=read(job/'level1.json')
    result=reproduce(spec,lock,ticket,l1,geom)
    dump(job/'result.json',result)
    export_disclosure(job/'geometry_disclosure.csv',result)
    export_paths(job/'multipath.csv',result)
    require(engine_sha()==source_version,'scorer changed in flight')
    receipt=dict(version=VERSION,engine_sha=source_version,task_sha=tid,submitted_sha=sha(saved),pcb_sha=sha(job/'measured.kicad_pcb'),
                 inventory=hashes(job),l1_seconds=middle-began,score_seconds=time.monotonic()-began)
    dump(job/'receipt.json',seal('evaluation',receipt))
    print('verified',ticket['sample'],result['L1']['CP'],result['L1']['geometry_CP'],result['tracks']['B']['lo'],result['tracks']['B']['hi'],flush=True)
def export_paths(path,result):
    fields='id object_id metric net unit B state value paths counts combinations minimum maximum passing crosses_limit best worst unknown_reason'.split()
    data=[]
    for row in result['objects']:
        if 'multipath' not in row and 'unknown_reason' not in row:continue
        values=dict(row,**row.get('multipath',{}))
        values.update(id=result['id'],object_id=row['id'])
        data.append({k:values.get(k) for k in fields})
    table(path,data,fields)

def export_disclosure(path,r):
    from disclosure import REASONS,LABEL
    data=[dict(metric='XT-L',label='同层唯一物理暴露对',**r['XT_physical'])]
    for q in r['objects']:
        if q.get('dq_method'):
            detail=q['timing']
            data.append(dict(metric='DQ-Mar',object_id=q['id'],net=q['net'],value=q['value'],unit=q['unit'],model=q['dq_method'],
                B=q['B'],kappa=q['kappa'],state=q['state'],scored=q['scored'],signed_delta=detail.get('signed'),legs=detail.get('legs'),
                planar_ps=detail.get('planar_ps'),via_ps=detail.get('via_ps'),reason=detail.get('unknown')))
        elif q.get('exposure') or q.get('reset'):
            data.append(dict(metric=q['metric'],object_id=q['id'],net=q['net'],value=q['value'],scored=q['scored'],
                state=q['state'],reason=q.get('diagnostic_reason'),**(q.get('exposure') or q['reset'])))
        elif q.get('deviation'):
            d=q['deviation']
            data.append(dict(metric=q['metric'],object_id=q['id'],net=q['net'],label=LABEL,value=q['value'],C_mm=d['C_mm'],half_A_mm=d['half_A_mm'],
                **{k+'_mm':(d['cause_mm']or{}).get(k)for k in REASONS},scored=q['scored'],state=q['state'],reason=q.get('diagnostic_reason'),
                nominal_gap_mm=q['nominal_gap_mm'],gap_provenance=q.get('gap_provenance')))
        elif q.get('diagnostic_reason'):
            data.append(dict(metric=q['metric'],object_id=q['id'],net=q['net'],value=q['value'],scored=False,state=q['state'],reason=q['diagnostic_reason']))
    table(path,data)
def fixture(tag):
    registry=opened('fixtures',read(DB/'fixtures.json'))
    ticket=index(registry,'sample')[tag]
    require(sha(ticket['receipt_path'])==ticket['receipt_sha'],'historical receipt mismatch')
    return ticket
def verify(job,folder,check_source=True):
    job=Path(job)
    spec,lock,tid=verify_task(folder)
    e=opened('evaluation',read(job/'receipt.json'))
    ticket=opened('origin',read(job/'origin.json'))
    require(e['engine_sha']==engine_sha() and e['version']==VERSION,'stale engine')
    require(e['task_sha']==tid==ticket['task_sha'],'stale task')
    if check_source and ticket['origin']=='historical':require(fixture(ticket['sample'])==ticket,'stale fixture')
    require(e['inventory']==hashes(job),'stale or modified measurement evidence')
    require(e['submitted_sha']==ticket['submitted_sha']==sha(job/'supplied.kicad_pcb') and e['pcb_sha']==sha(job/'measured.kicad_pcb'),'stale submission')
    a=read(job/'result.json')
    r=reproduce(spec,lock,ticket,read(job/'level1.json'),read(job/'geometry.json'))
    require(jdump(r)==jdump(a),'unverified score or derived metric')
    return r,ticket
def entry():
    mode=sys.argv[1];job=Path(sys.argv[2]).resolve()
    if mode=='fixture':
        ticket=fixture(sys.argv[3]);folder=CAT/ticket['id'];pcb=Path(ticket['source'])
    elif mode in ['inspection','reference']:
        folder=Path(sys.argv[3]).resolve();pcb=Path(sys.argv[4]).resolve()
        spec,lock,tid=verify_task(folder)
        ref=mode=='reference'
        ticket=dict(id=spec['id'],board_id=spec['board_id'],sample=mode+'/'+spec['id'],kind='human' if ref else mode,
                    origin='whitelist' if ref else 'unclocked',rankable=False,task_sha=tid,submitted_sha=sha(pcb),elapsed_s=None,
                    budget_s=spec['budget_s'],method=mode,seed=None)
    elif mode=='timed':
        folder=Path(sys.argv[3]).resolve();pcb=Path(sys.argv[4]).resolve()
        ticket=opened('timed_authorization',read(sys.argv[5]))
        require(ticket['kind']=='timed','controller authorization required')
    else:raise ValueError('unsupported source')
    try:execute(folder,pcb,job,ticket)
    except Rejected as why:
        print('rejected:',why,flush=True)
        sys.exit(REJECTED_EXIT)
if __name__=='__main__':entry()
