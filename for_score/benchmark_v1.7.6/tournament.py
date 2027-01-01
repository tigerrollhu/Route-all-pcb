"""Trusted organiser plans, supervised local runner and one HS-Score leaderboard."""
from __future__ import annotations
from common17 import *
import signal,subprocess,itertools,uuid
from contextlib import suppress
from evaluate17 import verify
from protocol import temporal
from design17 import scored_a
EVALUATION_S=5400
OPEN='INVALID_OR_EVALUATION_ERROR'
def create_plan(description,where):
    where=dest(where)
    require(not where.exists(),'fresh plan directory required')
    index(description['methods'],'name')
    require(description['cases'] and description['methods'] and description['seeds'],'empty plan')
    methods=description['methods'];seeds=description['seeds']
    require(len(seeds)==len(set(seeds)) and all(type(x)is int and 0<=x<2**31 for x in seeds),'seed list')
    for m in methods:
        safe_id(m['name'])
        command=m['command']
        require(isinstance(command,list) and command and all(type(x)==str and x for x in command),'argument list required')
        require('{output}' in command and '{exam}' in command,'command must accept {exam} and {output}')
    cases=[]
    for rel in description['cases']:
        path=(BASE/rel).resolve()
        require(path.is_relative_to(BASE),'use compiled candidate tasks')
        d,lock,tid=verify_task(path)
        require(not d['quarantine'],'quarantined board cannot be ranked')
        cases.append(dict(case=str(path.relative_to(BASE)),id=d['id'],board_id=d['board_id'],task_sha=tid,family=d['family_id'],
                          budget_s=d['budget_s'],memory_limit_mib=MEMORY_MIB,A=any(scored_a(x)for x in d['A']),B=any(q['m'] in CORE and q['role']!='DM_DBI' for q in d['B']),
                          required=sum(bool(a.get('required')) for a in d['A']),normalizer=max(1,len(d['nets']))))
    index(cases,'id');index(cases,'board_id')
    data=dict(version=VERSION,plan_id=uuid.uuid4().hex,cases=cases,methods=methods,seeds=seeds,engine_sha=engine_sha(),
              controller_sha=sha(Path(__file__)))
    dump(where/'plan.json',seal('tournament',data))
def plan_data(folder):
    data=opened('tournament',read(folder/'plan.json'))
    require(data['engine_sha']==engine_sha() and data['controller_sha']==sha(Path(__file__)),'outdated plan')
    for r in data['cases']:
        require(verify_task(BASE/r['case'])[2]==r['task_sha'],'stale plan case')
    return data
def slot(folder,m,i,seed):
    return folder/'attempts'/safe_id(m)/safe_id(i)/str(seed)
def run_router(cmd,work,env,log,timeout,memory_mib):
    if os.name=='nt':
        return _run_router_windows(cmd,work,env,log,timeout,memory_mib)
    # Linux memory limits belong to the container cgroup. Reserve a session for timeout cleanup.
    p=subprocess.Popen(cmd,cwd=str(work),env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    try:
        return p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(p.pid,signal.SIGTERM)
        with suppress(subprocess.TimeoutExpired):
            p.wait(timeout=5)
        # The leader may have exited while a descendant ignored SIGTERM.
        with suppress(ProcessLookupError):
            os.killpg(p.pid,signal.SIGKILL)
        p.wait()
        raise

def _run_router_windows(cmd,work,env,log,timeout,memory_mib):
    """Start suspended so descendants cannot escape the slot's Windows Job limit."""
    import pywintypes
    import msvcrt,win32job as job,win32process as proc,win32event,win32api,win32con
    deadline=time.monotonic()+timeout
    group=job.CreateJobObject(None,'')
    try:
        cfg=job.QueryInformationJobObject(group,job.JobObjectExtendedLimitInformation)
        cfg['BasicLimitInformation']['LimitFlags']=job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if memory_mib:
            cfg['BasicLimitInformation']['LimitFlags']|=job.JOB_OBJECT_LIMIT_JOB_MEMORY
            cfg['JobMemoryLimit']=memory_mib*1024**2
        job.SetInformationJobObject(group,job.JobObjectExtendedLimitInformation,cfg)
        with open(os.devnull,'rb') as devnull:
            si=proc.STARTUPINFO()
            si.dwFlags=win32con.STARTF_USESTDHANDLES
            si.hStdInput=msvcrt.get_osfhandle(devnull.fileno())
            si.hStdOutput=si.hStdError=msvcrt.get_osfhandle(log.fileno())
            os.set_inheritable(devnull.fileno(),True)
            os.set_inheritable(log.fileno(),True)
            try:
                child,thread,_,_=proc.CreateProcess(None,subprocess.list2cmdline(cmd),None,None,True,
                    subprocess.CREATE_NO_WINDOW|win32con.CREATE_SUSPENDED|win32con.CREATE_UNICODE_ENVIRONMENT,
                    env,str(work),si)
            except pywintypes.error as exc:
                raise OSError(str(exc)) from exc
            finally:
                os.set_inheritable(log.fileno(),False)
        try:
            try:
                job.AssignProcessToJobObject(group,child)
                proc.ResumeThread(thread)
            except BaseException:
                win32api.TerminateProcess(child,1)
                raise
            if win32event.WaitForSingleObject(child,max(1,int(1000*(deadline-time.monotonic()))))==win32event.WAIT_TIMEOUT:
                job.TerminateJobObject(group,1460)
                win32event.WaitForSingleObject(child,5000)
                raise subprocess.TimeoutExpired(cmd,timeout)
            return proc.GetExitCodeProcess(child)
        finally:
            thread.Close()
            child.Close()
    finally:
        group.Close()

def run_slot(folder,method,case_id,seed):
    plan=plan_data(folder)
    require(type(seed)is int and seed in plan['seeds'],'unregistered seed')
    method=index(plan['methods'],'name')[method]
    board=index(plan['cases'],'id')[case_id]
    attempt=dest(slot(folder,method['name'],case_id,seed))
    attempt.mkdir(exist_ok=False)
    work=attempt/'worker';work.mkdir()
    src=BASE/board['case']
    # The router is trusted by the operator or run by a separate isolated worker.
    # Never supply the signing key or run a shell expression from a submitted PCB.
    target=work/'output.kicad_pcb'
    cmd=[s.replace('{exam}',str(work/'exam/input.kicad_pcb')).replace('{task}',str(work/'exam/challenge.json'))
         .replace('{output}',str(target)).replace('{seed}',str(seed)).replace('{root}',str(BASE)) for s in method['command']]
    if os.name=='nt':
        env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','PATHEXT','COMSPEC','LOCALAPPDATA','USERPROFILE'}}
    else:
        allowed={'PATH','HOME','LANG','LC_ALL','LD_LIBRARY_PATH','DISPLAY','XDG_RUNTIME_DIR','KICAD_CLI','KPY','HSBENCH_DEPS'}
        env={k:v for k,v in os.environ.items() if k in allowed}
    env.update(TMP=str(work),TEMP=str(work),KICAD_CONFIG_HOME=str(work/'config'),PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    info=dict(id=case_id,board_id=board['board_id'],task_sha=board['task_sha'],attempt_id=uuid.uuid4().hex,plan_sha=digest(plan),
              method=method['name'],seed=seed,budget_s=board['budget_s'],memory_limit_mib=board['memory_limit_mib'],kind='timed',origin='controller',rankable=True,
              sample='/'.join([method['name'],case_id,str(seed)]))
    began=time.perf_counter_ns()
    state='STARTED'
    try:
        shutil.copytree(src/'exam',work/'exam')
        with (attempt/'router.log').open('wb')as log:
            timeout=max(0.001,board['budget_s']-(time.perf_counter_ns()-began)*1e-9)
            rc=run_router(cmd,work,env,log,timeout,board['memory_limit_mib'])
        if rc:state='ROUTER_FAILURE'
        elif not target.is_file() or target.is_symlink() or not target.stat().st_size:state='MISSING'
        else:
            shutil.copyfile(target,attempt/'intake.kicad_pcb')
            state='RECEIVED'
    except subprocess.TimeoutExpired:state='TIMEOUT'
    except OSError:state='EXECUTION_ERROR'
    ended=time.perf_counter_ns()
    elapsed=(ended-began)/1e9
    if elapsed>board['budget_s']:state='TIMEOUT'
    if state=='RECEIVED':
        pcb=attempt/'intake.kicad_pcb'
        receipt=dict(**info,start_ns=began,end_ns=ended,elapsed_s=elapsed,submitted_sha=sha(pcb))
        dump(attempt/'clock.json',seal('timed_authorization',receipt))
        state=judge(attempt,src,receipt)
    dump(attempt/'outcome.json',seal('attempt',dict(**info,state=state,elapsed_s=elapsed)))
    return state
def judge(attempt,src,receipt):
    """Score the received file. A scorer that fails or hangs ends with all its child processes and leaves the slot open for rescore()."""
    cmd=[str(KPY),'-B','-X','utf8',str(BASE/'evaluate17.py'),'timed',str(attempt/'score'),str(src),str(attempt/'intake.kicad_pcb'),str(attempt/'clock.json')]
    with (attempt/'evaluation.log').open('wb')as log:
        try:rc=run_router(cmd,BASE,dict(os.environ),log,EVALUATION_S,None)
        except (subprocess.TimeoutExpired,OSError) as why:
            log.write(f'\nscorer stopped: {why}\n'.encode('utf-8'))
            return OPEN
    if rc==REJECTED_EXIT:return 'REJECTED_SUBMISSION'
    if rc:return OPEN
    result,origin=verify(attempt/'score',src)
    require(origin==receipt,'score receipt mismatch')
    return 'SCORED'
def rescore(folder,method,case_id,seed,close=None):
    """Settle a slot whose scorer failed, or that was cut off by a crash or power loss. The router never runs again and no file is deleted.

    Without close, the file received in time is judged again. With close=reason the slot counts as not completed. That is
    allowed only if nothing was received, or if the same file has failed in at least two scorer runs.
    """
    plan=plan_data(folder)
    require(type(seed)is int and seed in plan['seeds'],'unregistered seed')
    method=index(plan['methods'],'name')[method]['name']
    board=index(plan['cases'],'id')[case_id]
    attempt=slot(folder,method,case_id,seed)
    require(attempt.is_dir(),'this slot was never started')
    out=attempt/'outcome.json'
    if out.exists():require(opened('attempt',read(out))['state']==OPEN,'this slot already has a final state')
    received=(attempt/'clock.json').is_file()
    tries=len(list(attempt.glob('evaluation*.log')))
    if received:
        receipt=opened('timed_authorization',read(attempt/'clock.json'))
        require(receipt['plan_sha']==digest(plan) and (receipt['method'],receipt['id'],receipt['seed'])==(method,case_id,seed) and
                sha(attempt/'intake.kicad_pcb')==receipt['submitted_sha'],'receipt does not belong to this slot')
        info={k:v for k,v in receipt.items() if k not in ('start_ns','end_ns','submitted_sha')}
    else:
        info=dict(id=case_id,board_id=board['board_id'],task_sha=board['task_sha'],plan_sha=digest(plan),method=method,seed=seed,elapsed_s=None)
    if close is None:
        require(received,'nothing was received in this slot, it can only be closed')
        # Keep every earlier trace beside the new one.
        for name in ('evaluation.log','score','outcome.json'):
            old=attempt/name
            if old.exists():old.rename(attempt/f'{old.stem}_{tries}{old.suffix}')
        state=judge(attempt,BASE/board['case'],receipt)
    else:
        require(isinstance(close,str) and close.strip(),'write down why the slot is closed')
        require(not received or tries>=2,'judge the received file again before closing the slot')
        state='UNSCORABLE' if received else 'INTERRUPTED'
        info['reason']=close.strip()
        if out.exists():out.rename(attempt/f'outcome_{tries}.json')
    dump(out,seal('attempt',dict(**info,state=state)))
    return state
def enrolled(folder,plan,board,m,seed):
    where=slot(folder,m,board['id'],seed)
    if not (where/'outcome.json').exists():return 'MISSING',None
    outcome=opened('attempt',read(where/'outcome.json'))
    require(outcome['plan_sha']==digest(plan) and outcome['seed']==seed and outcome['method']==m and outcome['task_sha']==board['task_sha'],'wrong planned slot')
    require(outcome['state']!=OPEN,f"scorer failed on {m} {board['id']} {seed}, run bench.py rescore first")
    if outcome['state']!='SCORED':return outcome['state'],None
    evidence=opened('timed_authorization',read(where/'clock.json'))
    result,ticket=verify(where/'score',BASE/board['case'])
    require(ticket==evidence and ticket['kind']=='timed' and ticket['rankable'] and all(ticket[k]==v for k,v in outcome.items() if k!='state'),'rank attempted with an unapproved receipt')
    return 'SCORED',result
def vector(plan,observations):
    # Each seed receives the same weight within a board. Missing attempts count as CP failures.
    rows=[]
    for board in plan['cases']:
        for seed in plan['seeds']:
            state,r=observations[board['id'],seed]
            success=bool(r is not None and r['L1']['official_entry'])
            v=dict(id=board['id'],seed=seed,family=board['family'],cp=int(success),attempt=state,Rout=r['L1']['Rout'] if r else 0.0)
            if board['required']:
                status=r['required']['status'] if success else 'FAIL'
                v.update(hlo=int(status=='PASS'),hhi=int(status in ('PASS','UNKNOWN')),
                         coverage=r['required']['coverage'] if success else 0)
            if board['B']:
                for q in ['lo','hi']:v['B_'+q]=r['tracks']['B'][q] if success else 0
                v.update({'HS-Score':v['B_lo'],'HS-Upper':v['B_hi']})
            if success:
                v.update(WL=r['L1']['WL']/board['normalizer'],Via=r['L1']['Via']/board['normalizer'],
                         cost=r['L1']['elapsed_s']/board['budget_s'])
            rows.append(v)
    return rows
def macro(rows,key):
    valid=[r for r in rows if key in r]
    if not valid:return None
    return mean(mean(mean(x[key] for x in slotlist) for slotlist in groups(members,'id').values()) for members in groups(valid,'family').values())
def compare(left,right,t):
    a,b=left,right
    # Empty tracks cannot declare a winner, even when the CP rates differ.
    if not any(t+'_lo' in x for x in a) or not any(t+'_lo' in x for x in b):return t,'NOT_APPLICABLE'
    def win(label,low,high):
        if low>1e-8:return label,'LEFT'
        if high< -1e-8:return label,'RIGHT'
        if abs(low)>1e-8 or abs(high)>1e-8:return label,'UNRESOLVED'
    # One order for table and comparison: an unfinished board already counts 0 in the score, so completion is not asked first.
    if not macro(a,'cp') and not macro(b,'cp'):return 'CP','NO_COMMON_COMPLETION'
    if macro(a,'hlo') is not None:
        h=win('REQUIRED',macro(a,'hlo')-macro(b,'hhi'),macro(a,'hhi')-macro(b,'hlo'))
        if h:return h
        if min(macro(a,'coverage'),macro(b,'coverage'))<1:return 'COVERAGE','UNRESOLVED'
    delta=macro(a,t+'_lo')-macro(b,t+'_lo')
    x=win(t,delta,delta)
    if x:return x
    sel=lambda z:{(v['id'],v['seed']) for v in z if v['cp'] and t+'_lo' in v}
    if not sel(a) or sel(a)!=sel(b):return 'EXACT','TIE'
    for k in ['WL','Via','cost']:
        x=macro([r for r in a if t+'_lo' in r],k)
        y=macro([r for r in b if t+'_lo' in r],k)
        if abs(x-y)>1e-8:return k,'LEFT' if x<y else 'RIGHT'
    return 'EXACT','TIE'
def interval(a,b=None,key='B_lo',rounds=2000):
    """95 % interval of a method's score, or of the difference of two, when the board families are drawn again at random."""
    import random
    def fam(z):
        return {f:mean(mean(x[key] for x in s) for s in groups(m,'id').values()) for f,m in groups([r for r in z if key in r],'family').items()}
    p=fam(a);q=fam(b) if b else dict.fromkeys(p,0)
    d=[p[f]-q[f] for f in sorted(p)]
    if not d:return None,None
    rng=random.Random(0);s=sorted(mean(rng.choices(d,k=len(d))) for _ in range(rounds))
    return s[int(.025*rounds)],s[int(.975*rounds)-1]
def metric_rows(name,plan,observations):
    """Side table: the six high-speed metrics of every scored board, complete or not. The main table never reads this."""
    for board in plan['cases']:
        for seed in plan['seeds']:
            r=observations[board['id'],seed][1]
            for m,x in (r['tracks']['B']['metrics'] if r else {}).items():
                yield dict(method=name,id=board['id'],family=board['family'],seed=seed,cp=int(bool(r['L1']['official_entry'])),metric=m,
                           lo=x['lo'],hi=x['hi'],nets=x['units'],objects=x['objects'],fail=x['outside'],unknown=x['unknown'])
def metric_summary(details,methods):
    """Mean of each metric over the boards a method completed, families weighted equally as in the main table."""
    for name in methods:
        for m in CORE:
            mine=[r for r in details if r['method']==name and r['metric']==m and r['cp']]
            yield dict(method=name,metric=m,lo=macro(mine,'lo'),hi=macro(mine,'hi'),completed_boards=len(groups(mine,'id')),
                       objects=sum(r['objects'] for r in mine),fail=sum(r['fail'] for r in mine),unknown=sum(r['unknown'] for r in mine))
def rank(folder):
    plan=plan_data(folder);vectors={};summary=[];pairs=[];evidence={};details=[]
    for m in plan['methods']:
        name=m['name']
        inputs={(r['id'],seed):enrolled(folder,plan,r,name,seed)for r in plan['cases'] for seed in plan['seeds']}
        evidence[name]=inputs
        vec=vectors[name]=vector(plan,inputs)
        details.extend(metric_rows(name,plan,inputs))
        low,high=interval(vec)
        summary.append(dict(method=name,track='HS-Score',**{'HS-Score':macro(vec,'B_lo'),'95lo':low,'95hi':high,'HS-Upper':macro(vec,'B_hi')},
                    slots=len(vec),success=sum(x['cp'] for x in vec),
                    track_status='ACTIVE' if any('B_lo' in x for x in vec) else 'NOT_APPLICABLE',
                    scoped=sum('B_lo' in x for x in vec),required_slots=sum('hlo'in x for x in vec),
                    WL_Via_boards=len(groups([x for x in vec if x['cp']],'id')),
                    **{k:macro(vec,k) for k in ['cp','Rout','hlo','hhi','coverage','WL','Via','cost']}))
    for (l,a),(r,b) in itertools.combinations(vectors.items(),2):
        why,order=compare(a,b,'B');low,high=interval(a,b)
        common=[(x,y) for x,y in zip(a,b,strict=True) if x['cp'] and y['cp'] and 'B_lo'in x]
        conf=[dict(id=x['id'],family=x['family'],dl=x['B_lo']-y['B_hi'],dh=x['B_hi']-y['B_lo'])for x,y in common]
        pairs.append(dict(track='HS-Score',left=l,right=r,deciding_stage='HS-Score' if why=='B' else why,
                          order=order,difference_95lo=low,difference_95hi=high,common_slots=len(common),common_low=macro(conf,'dl'),common_high=macro(conf,'dh')))
    # Resolve all comparisons before adding label-only reference statistics.
    from human_gap import posthoc
    gap=posthoc(folder,plan,evidence)
    for record in summary:
        record.update({k:v for k,v in gap[record['method']].items() if k not in record})
    # Best first, by the one score that also decides pairs.csv.
    summary.sort(key=lambda r:-(r['HS-Score'] if r['HS-Score'] is not None else -1))
    # WL (mm per net) and Via (per net) are means over completed boards only; WL_Via_boards says how many that are.
    columns={'method':'method','HS-Score':'HS-Score','95lo':'95lo','95hi':'95hi','HS-Upper':'HS-Upper','CP':'cp','Rout':'Rout',
             'WL':'WL','Via':'Via','WL_Via_boards':'WL_Via_boards','success':'success','slots':'slots'}
    table(folder/'paper.csv',[{k:r[v] for k,v in columns.items()} for r in summary],list(columns))
    table(folder/'metrics_detail.csv',details,'method id family seed cp metric lo hi nets objects fail unknown'.split())
    table(folder/'common_metrics.csv',metric_summary(details,vectors),'method metric lo hi completed_boards objects fail unknown'.split())
    table(folder/'leaderboard.csv',summary)
    table(folder/'pairs.csv',pairs)
    dump(folder/'ranking.json',seal('ranking',dict(plan_sha=digest(plan),slots=vectors,summary=summary,pairs=pairs)))
    return summary,pairs
