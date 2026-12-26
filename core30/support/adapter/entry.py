"""Runs only inside one AppContainer. No scoring module or archival data in this runtime."""
import os,sys,time,subprocess,json,ctypes as c,hashlib,traceback,shutil,re,uuid,math
from pathlib import Path
from collections import Counter,defaultdict
HERE=Path(__file__).resolve().parent;D=Path(os.environ['PCB_KICAD_ROOT']);WORK=Path.cwd()
sys.path[:0]=[str(HERE),str(D/'pcbr/router/py'),str(D/'pcbr/harness'),str(D/'deps')]
from child import invoke,SLOT
KPY=D/'bin/python.exe';CLI=D/'bin/kicad-cli.exe';RUST=D/'pcbr.exe'
EX=WORK.parent/'exam';SRC=EX/'input.kicad_pcb'
def read(p):return json.loads(Path(p).read_bytes().decode('utf-8-sig'))
def save(p,v):
    path=Path(p);tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False),'utf8');tmp.replace(path)
def sha(p):
    with Path(p).open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()
def ac(process=-1):
    adv=c.windll.advapi32;h=c.c_void_p();v=c.c_ulong();n=c.c_ulong()
    assert adv.OpenProcessToken(c.c_void_p(process),8,c.byref(h))
    try:
        assert adv.GetTokenInformation(h,29,c.byref(v),4,c.byref(n))
        return bool(v.value)
    finally:c.windll.kernel32.CloseHandle(h)
def fence():
    assert ac() and __debug__ and os.environ['PCBR_HUMAN_REF']==os.environ['PCBR_ROLE_HUMAN']==os.environ['PCBR_PAIR_HGEO']=='0'
    assert 'PCBR_TARGETS' not in os.environ
    handle=c.windll.kernel32.CreateFileW;handle.restype=c.c_void_p
    def access(p,rights,expect):
        h=handle(str(p),c.c_uint(0x80000000 if rights=='read'else 0x40000000),7,None,3,0x02000000,None)
        if h==c.c_void_p(-1).value:err=c.windll.kernel32.GetLastError()
        else:c.windll.kernel32.CloseHandle(c.c_void_p(h));err=0
        if err!=expect:raise RuntimeError(('access check',str(p),rights,err,expect))
        return err
    blocks=read('probe.json');out={}
    for key,p in blocks.items():out[key]=access(p,'read',5)
    save('sandbox.json',dict(appcontainer=ac(),no_handles_inherited=True,negative_open=out,inside_dir=access(WORK,'read',0),
        blank_read=access(SRC,'read',0),exam_write_denied=access(SRC,'write',5),code_write_denied=access(HERE/'entry.py','write',5),
        original_assistance=False,exam={p.name:sha(p)for p in sorted(EX.glob('*'))}))
    Path('probe.json').unlink()
BEGIN=time.monotonic()
def log(t,**kw):
    with open('events.jsonl','a',encoding='utf8')as f:f.write(json.dumps(dict(offset=time.monotonic()-BEGIN,event=t,**kw),ensure_ascii=False)+'\n')
def launch(name,i,cmd,cwd,env,timeout,streams):
    def verify(pid,h,mask):
        assert ac(h)
        log('child',stage=name,attempt=i,pid=pid,appcontainer=True,in_job=True,affinity=mask,pre_resume=True,executable=Path(cmd[0]).name)
    wanted=SLOT if Path(cmd[0])==RUST else (SLOT&-SLOT)
    return invoke(cmd,cwd,env,timeout,streams,wanted,verify)
def run(name,cmd,timeout,env=None,crash_retry=False,accept=(0,),cwd=WORK):
    env=dict(os.environ)if env is None else env
    assert not any(('human.routes'in str(a).lower() or 'pairw'in str(a).lower())for a in cmd)
    for i in range(1,4 if crash_retry else 2):
        start=time.monotonic();log('start',stage=name,attempt=i,cmd=list(map(str,cmd)))
        p=Path(name+('_'+str(i)if i>1 else '')+'.log')
        with p.open('wb')as f,open(os.devnull,'rb')as inp:
            try:rc=launch(name,i,cmd,cwd,env,timeout,(inp,f,f))
            except subprocess.TimeoutExpired:
                log('end',stage=name,attempt=i,wall=time.monotonic()-start,timeout=True,rc=None)
                raise
        log('end',stage=name,attempt=i,wall=time.monotonic()-start,timeout=False,rc=rc)
        if rc in accept:return rc
        if not(crash_retry and (rc<0 or rc>=0xC0000000 or rc==75)):break
    raise RuntimeError((name,rc,p.read_text('utf8',errors='replace')[-960:]))
from contextlib import contextmanager
@contextmanager
def one_core():
    cur=c.c_void_p(-1);kernel=c.windll.kernel32
    prior=c.c_size_t();machine=c.c_size_t()
    assert kernel.GetProcessAffinityMask(cur,c.byref(prior),c.byref(machine))
    affinity=prior.value & -prior.value
    assert kernel.SetProcessAffinityMask(cur,c.c_size_t(affinity))
    try:
        log('single_core',mask=affinity)
        yield
    finally:assert kernel.SetProcessAffinityMask(cur,prior)
def initialize():
    import kquiet
    import pcbnew as k
    d=read(EX/'challenge.json')
    b=k.LoadBoard(str(SRC));assert b and not len(b.GetTracks())
    assert len(d['nets'])>0
    blank=dict(traces=len(b.GetTracks()),pads=sum(1 for f in b.GetFootprints()for p in f.Pads()),
        layers=[b.GetLayerName(j)for j in b.GetEnabledLayers().CuStack()],id=d['id'],hash=sha(SRC))
    assert blank['layers']==d['scales']['layers']
    save('blank.json',blank)
    return d
def ingest(spec):
    work=WORK/'s0';work.mkdir()
    raw=work/'input'
    def go(stage,*args):
        with one_core():run('s0_'+stage,[KPY,'-I','-B','-X','utf8',HERE/'reader.py',stage,*args],220,crash_retry=stage!='strip')
    go('strip',SRC,raw,'--dru',EX/'input.kicad_dru')
    go('one',raw/'input.kicad_pcb',work,'--id',spec['id'])
    if (work/'model.json').exists():go('fill',work)
    path=work/'board.pcbr'
    assert not any('human'in p.name.lower() or 'pairw' in p.name.lower()for p in work.rglob('*'))
    content=path.read_text('ascii')
    assert not re.search(r'(?m)^(PAIRGEO|PAIRW)\s',content)
    log('ingest_ok',model_sha=sha(path),diffpair_source=len(re.findall(r'(?m)^DIFFPAIR ',content)))
    return path
def main():
    fence()
    for sub in ['cfg','roaming','local']:Path(sub).mkdir(exist_ok=True)
    assert Path(os.environ['B2_RUNTIME']).samefile(D)and Path(os.environ['B2_TEMP']).samefile(WORK)
    with one_core():spec=initialize()
    mode=sys.argv[1]
    if mode.startswith('PCBR'):
        from pcbr_pipeline import execute
        execute(spec,mode)
    elif mode.startswith('FR'):
        from fr_pipeline import execute
        execute(spec,mode)
    else:raise ValueError(mode)
    log('complete',method=mode)
if __name__=='__main__':
    sys.modules['entry']=sys.modules[__name__]
    try:
        with one_core():main()
    except BaseException as exc:
        Path('error.txt').write_text(traceback.format_exc(),'utf8')
        raise
