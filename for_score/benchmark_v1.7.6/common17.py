"""Shared I/O and organiser-side attestation. Keep the private key out of the router sandbox."""
from __future__ import annotations
import sys,os,csv,json,math,hashlib,hmac,secrets,time,gzip,re,shutil
from pathlib import Path
from collections import Counter,defaultdict
from statistics import mean
BASE=Path(__file__).resolve().parent
VENDOR=BASE/'vendor'
sys.path.insert(0,str(VENDOR))
sys.dont_write_bytecode=True
VERSION='candidate_v1.7.6'
HOME=BASE.parents[2]
PARENT=BASE.parent
CAT=BASE/'catalog'
DB=BASE/'private'
KPY=Path(os.environ.get('KPY') or ('E:/KiCad/bin/python.exe' if os.name=='nt' else shutil.which('python3') or sys.executable))
DEPS=Path(os.environ.get('HSBENCH_DEPS',BASE/'deps'))
LINUX_LOCK_HINT='Run generate_linux_lock.py inside the Linux KiCad 10.0.6 container.'
def platform_tag():
    return 'windows' if os.name=='nt' else 'linux'
def environment_lock_path():
    return BASE/('environment_lock.json' if platform_tag()=='windows' else 'environment_lock.linux.json')
def find_kicad_cli(cli=None):
    if cli is not None:return Path(cli)
    if os.environ.get('KICAD_CLI'):return Path(os.environ['KICAD_CLI'])
    if os.name=='nt':return Path(sys.executable).with_name('kicad-cli.exe')
    found=shutil.which('kicad-cli')
    if found:return Path(found)
    sibling=Path(sys.executable).with_name('kicad-cli')
    if sibling.is_file() and os.access(sibling,os.X_OK):return sibling
    raise ValueError('kicad-cli not found. Set KICAD_CLI or add KiCad 10.0.6 to PATH.')
CORE=('Pair-Skew','UCL-Max','DQ-Mar','CA-Mar','Ref-Max','XT-L')
DOMAINS={'differential':CORE[:2],'bus':CORE[2:4],'geometry':CORE[4:]}
STATUSES=('PASS','FAIL','UNKNOWN','NOT_APPLICABLE')
def require(cond,msg):
    if not cond:raise ValueError(msg)
REJECTED_EXIT=3
class Rejected(ValueError):
    """The submitted file itself breaks a submission rule: the slot counts as failed, the ranking goes on."""
def accept(cond,msg):
    if not cond:raise Rejected(msg)
def numeric(value):
    return type(value) in (int,float) and math.isfinite(value)
def positive(value):
    return numeric(value) and value>0
def safe_id(s):
    require(isinstance(s,str) and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}',s) and not s.endswith('.'),'invalid identifier')
    return s
def jdump(obj):
    return json.dumps(obj,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
def parse(s):
    def pairs(raw):
        obj=dict(raw)
        require(len(obj)==len(raw),'duplicate JSON field')
        return obj
    def invalid(v):
        raise ValueError('non-finite input '+v)
    def number(s):
        v=float(s)
        require(math.isfinite(v),'non-finite input')
        return v
    return json.loads(s,object_pairs_hook=pairs,parse_constant=invalid,parse_float=number)
def read(p):
    return parse(Path(p).read_text(encoding='utf-8-sig'))
# Per timed routing attempt. Geometric scoring configuration is independent.
BUDGET_S=3600
MEMORY_MIB=8192
KICAD_LANGUAGE='English'
def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def digest(obj):
    return hashlib.sha256(jdump(obj).encode('utf-8')).hexdigest()
def dest(p):
    p=Path(p).resolve()
    require(p.is_relative_to(BASE),'outside v1.7.6 operator directory')
    p.parent.mkdir(parents=True,exist_ok=True)
    return p
def write(p,text):
    f=dest(p);tmp=f.with_suffix(f.suffix+'.part')
    tmp.write_text(text,encoding='utf-8')
    tmp.replace(f)
def dump(p,obj,pretty=False):
    write(p,(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False) if pretty else jdump(obj))+'\n')
def rows(p):
    csv.field_size_limit(128*1024*1024)
    with open(p,encoding='utf-8-sig',newline='')as f:yield from csv.DictReader(f)
def stream(p):
    with gzip.open(p,'rb') as f:
        for line in f:yield parse(line)
def table(p,records,keys=None):
    records=list(records)
    keys=keys or list(dict.fromkeys(k for row in records for k in row))
    f=dest(p);q=f.with_suffix(f.suffix+'.part')
    with q.open('w',encoding='utf-8-sig',newline='')as w:
        wr=csv.DictWriter(w,fieldnames=keys);wr.writeheader()
        for row in records:wr.writerow({k:jdump(v) if isinstance(v,(dict,list,tuple))else v for k,v in row.items()})
    q.replace(f)
def index(records,key):
    records=list(records)
    d={r[key]:r for r in records}
    require(len(d)==len(records),'repeated '+key)
    return d
def groups(records,key):
    g=defaultdict(list)
    for r in records:g[r[key]].append(r)
    return dict(g)
def private_key(init=False):
    p=DB/'organizer.key'
    if init and not p.exists():
        p=dest(p)
        fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_BINARY if os.name=='nt' else os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'wb')as f:f.write(secrets.token_bytes(32))
    require(p.is_file() and p.stat().st_size==32,'trusted organizer key unavailable')
    return p.read_bytes()
def sign(what,data):
    text=jdump([VERSION,what,data]).encode('utf8')
    return hmac.new(private_key(),text,hashlib.sha256).hexdigest()
def seal(what,data):
    return {'record':data,'signature':sign(what,data)}
def opened(what,obj):
    require(type(obj)==dict and set(obj)=={'record','signature'} and type(obj['signature'])==str and
            hmac.compare_digest(sign(what,obj['record']),obj['signature']),'invalid '+what+' signature')
    return obj['record']
def engine_sha():
    lock=environment_lock_path()
    if platform_tag()=='linux':
        require(lock.is_file(),f'Missing {lock.name}. {LINUX_LOCK_HINT}')
    # engine_locks.json stores the expected digest and cannot itself be part of it.
    src=[BASE/p for p in ['common17.py','tof_dq.py','design17.py','protocol.py','geometry.py','multipath.py','coupling.py','disclosure.py',
                         'evaluate17.py','native17.py','config.json','human_gap.py','tournament.py','bench.py','newcase.py','adoption.py',
                         'init_cases.py','generate_linux_lock.py']]
    return digest({p.relative_to(BASE).as_posix():sha(p) for p in [*src,lock,*sorted(VENDOR.glob('*.py'))]})
def task_files(p):
    return {f.relative_to(p).as_posix():sha(f)for s in ['exam','fixed'] for f in sorted((p/s).rglob('*')) if f.is_file()}
def freeze_task(p,board_id,human_sha=None,hold=False):
    rec=dict(board_id=board_id,version=VERSION,files=task_files(p),human_sha=human_sha,quarantine=hold)
    dump(p/'identity.json',seal('task',rec))
    return digest(rec)
def verify_task(folder):
    folder=Path(folder).resolve()
    lock=opened('task',read(folder/'identity.json'))
    require(lock['version']==VERSION and task_files(folder)==lock['files'],'rulebook or fixed input drift')
    spec=read(folder/'exam/challenge.json')
    require(lock['board_id']==spec['board_id'] and lock['quarantine']==spec['quarantine'],'board identity conflict')
    return spec,lock,digest(lock)
def configure(work):
    folder=dest(Path(work)/'runtime'/'tmpdir').parent
    folder.mkdir(exist_ok=True)
    # Waiver parsing requires English KiCad reports regardless of the host locale.
    dump(folder/'10.0/kicad_common.json',{'system':{'language':KICAD_LANGUAGE}})
    os.environ.update(KICAD_CONFIG_HOME=str(folder),TEMP=str(folder),TMP=str(folder),TMPDIR=str(folder),OPENBLAS_NUM_THREADS='1',
                      OMP_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',
                      LC_ALL='C.UTF-8',LANG='C.UTF-8',LANGUAGE='en_US:en')
    import tempfile
    tempfile.tempdir=str(folder)
    sys.path.insert(0,str(DEPS))
