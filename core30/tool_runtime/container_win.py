# Adapted from phase9c_ai_agent_pilot/src/cage.py. The outer v1.7.3 Job caps the whole worker.
"""Windows AppContainer, per-attempt SID, no inherited handles or network capabilities.
The restricted Python job opts out of ALL APPLICATION PACKAGES and uses registryRead.
Organizer limits the whole tree in one Job from suspended creation to checkout."""
from datetime import datetime
from pathlib import Path
import json, os, secrets, subprocess, time
import ctypes as c
from contextlib import contextmanager
from ctypes import wintypes as t
import win32job as J,win32api,win32security
import win32event
K32=c.WinDLL('kernel32',use_last_error=True)
U32=c.WinDLL('userenv',use_last_error=True)
ADV=c.WinDLL('advapi32',use_last_error=True)
PVOID=c.c_void_p;PSTR=c.c_wchar_p;DWORD=t.DWORD;HANDLE=t.HANDLE;SZ=c.c_size_t
class Cap(c.Structure):_fields_=[('sid',PVOID),('list',PVOID),('count',DWORD),('reserved',DWORD)]
class CapItem(c.Structure):_fields_=[('sid',PVOID),('attr',DWORD)]
def registry_read_sid():
    derive_cap=api(c.WinDLL('kernelbase',use_last_error=True),'DeriveCapabilitySidsFromName',t.BOOL,PSTR,c.POINTER(PVOID),c.POINTER(DWORD),c.POINTER(PVOID),c.POINTER(DWORD))
    ptr1=PVOID();ptr2=PVOID();num1=DWORD();num2=DWORD()
    require(derive_cap('registryRead',c.byref(ptr1),c.byref(num1),c.byref(ptr2),c.byref(num2)))
    assert num2.value==1
    return c.cast(ptr2,c.POINTER(PVOID))[0]
class SI(c.Structure):
    _fields_=[('cb',DWORD),('unused',PSTR),('desktop',PSTR),('title',PSTR)]+[(x,DWORD)for x in ('x','y','width','height','cx','cy','f','flags')]+[('show',t.WORD),('cb2',t.WORD),('r2',PVOID),('stdin',HANDLE),('out',HANDLE),('err',HANDLE),('attrs',PVOID)]
class PI(c.Structure):_fields_=[('proc',HANDLE),('thread',HANDLE),('pid',DWORD),('tid',DWORD)]
def api(mod,n,ty,*args):
    f=getattr(mod,n);f.restype=ty;f.argtypes=list(args);return f
def require(v):
    if not v:raise c.WinError(c.get_last_error())
derive=api(U32,'DeriveAppContainerSidFromAppContainerName',c.c_long,PSTR,c.POINTER(PVOID))
sidstr=api(ADV,'ConvertSidToStringSidW',t.BOOL,PVOID,c.POINTER(PSTR))
init=api(K32,'InitializeProcThreadAttributeList',t.BOOL,PVOID,DWORD,DWORD,c.POINTER(SZ))
update=api(K32,'UpdateProcThreadAttribute',t.BOOL,PVOID,DWORD,SZ,PVOID,SZ,PVOID,PVOID)
drop=api(K32,'DeleteProcThreadAttributeList',None,PVOID)
start=api(K32,'CreateProcessW',t.BOOL,PSTR,PSTR,PVOID,PVOID,t.BOOL,DWORD,PVOID,PSTR,c.POINTER(SI),c.POINTER(PI))
wait=api(K32,'WaitForSingleObject',DWORD,HANDLE,DWORD)
resume=api(K32,'ResumeThread',DWORD,HANDLE)
exitcode=api(K32,'GetExitCodeProcess',t.BOOL,HANDLE,c.POINTER(DWORD))
stop=api(K32,'TerminateProcess',t.BOOL,HANDLE,DWORD)
close=api(K32,'CloseHandle',t.BOOL,HANDLE)
token=api(ADV,'OpenProcessToken',t.BOOL,HANDLE,DWORD,c.POINTER(HANDLE))
query=api(ADV,'GetTokenInformation',t.BOOL,HANDLE,DWORD,PVOID,DWORD,c.POINTER(DWORD))
def is_ac(p):
    handle=HANDLE();require(token(p,8,c.byref(handle)))
    try:
        value=DWORD();length=DWORD()
        require(query(handle,29,c.byref(value),4,c.byref(length)))
        return value.value==1
    finally:close(handle)
def token_status(p):
    handle=HANDLE();require(token(p,8,c.byref(handle)))
    try:
        data={}
        for idx,name in [(29,'appcontainer'),(46,'lpac'),(30,'capabilities'),(31,'package')]:
            buf=c.create_string_buffer(4096);length=DWORD()
            if not query(handle,idx,buf,4 if idx in (29,46) else len(buf),c.byref(length)):
                if idx==46 and c.get_last_error()==87:
                    data[name]=None;data['lpac_class_error']=87
                    continue
                raise RuntimeError(('token class',idx,c.get_last_error(),length.value))
            if idx==31:
                sid=PSTR()
                require(sidstr(PVOID.from_buffer(buf),c.byref(sid)))
                data[name]=sid.value
            else:data[name]=DWORD.from_buffer(buf).value
        return data
    finally:close(handle)
class Container:
    def __init__(self, work, runtime, *, lpac=True):
        self.lpac=lpac
        self.regread=lpac
        if not __debug__: raise RuntimeError('AppContainer checks require normal Python, without -O')
        self.work=work.resolve()
        self.runtime=runtime
        self.ac='hsbench.core30.'+secrets.token_hex(12);self.sid=PVOID()
        create=api(U32,'CreateAppContainerProfile',c.c_long,PSTR,PSTR,PSTR,PVOID,DWORD,c.POINTER(PVOID))
        self._remove=api(U32,'DeleteAppContainerProfile',c.c_long,PSTR)
        status=create(self.ac,self.ac,'Temporary isolated blank-board evaluation',None,0,c.byref(self.sid))
        if status:raise OSError('CreateAppContainerProfile: '+hex(status&0xffffffff))
        import weakref
        self.release=weakref.finalize(self,self._remove,self.ac)
        s=PSTR();require(sidstr(self.sid,c.byref(s)))
        self.sidtext=s.value
        self.work.parent.mkdir(parents=True,exist_ok=True)
        (self.work.parent/'identity.json').write_text(json.dumps(dict(sid=self.sidtext,name=self.ac,created=datetime.now().isoformat(),optout=lpac,registry_read=self.regread)),encoding='utf8')
        class Sec(c.Structure):_fields_=[('n',DWORD),('sd',PVOID),('inherit',t.BOOL)]
        sd=PVOID()
        convert=api(ADV,'ConvertStringSecurityDescriptorToSecurityDescriptorW',t.BOOL,PSTR,DWORD,c.POINTER(PVOID),PVOID)
        tok=win32security.OpenProcessToken(win32api.GetCurrentProcess(),8)
        user=win32security.ConvertSidToStringSid(win32security.GetTokenInformation(tok,1)[0])
        require(convert('D:(A;OICI;FA;;;'+user+')(A;OICI;FA;;;SY)(A;OICI;0x1301bf;;;'+self.sidtext+')S:(ML;OICI;NW;;;LW)',1,c.byref(sd),None))
        attr=Sec(c.sizeof(Sec),sd,False)
        require(api(K32,'CreateDirectoryW',t.BOOL,PSTR,c.POINTER(Sec))(str(self.work),c.byref(attr)))
    def run(self,cmd,seconds,cores,variables=None):
        deadline=time.perf_counter()+seconds
        d=self.work
        D=self.runtime
        env={k:v for k,v in os.environ.items()if k.upper() in ('SYSTEMROOT','WINDIR','PATHEXT','PROCESSOR_ARCHITECTURE','SYSTEMDRIVE','COMSPEC')}
        env.update(PATH=';'.join([str(D/'bin'),str(D/'java/bin'),str(D),str(Path(os.environ['SYSTEMROOT'])/'System32')]),
                   USERPROFILE=str(d),HOMEDRIVE=d.drive,HOMEPATH=str(d)[2:],HOME=str(d),TEMP=str(d),TMP=str(d),TMPDIR=str(d),
                   LOCALAPPDATA=str(d/'local'),APPDATA=str(d/'roaming'),KICAD_CONFIG_HOME=str(d/'cfg'),
                   OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',PYTHONNOUSERSITE='1',PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',
                   PCBR_HUMAN_REF='0',PCBR_ROLE_HUMAN='0',PCBR_PAIR_HGEO='0',PCBR_ESC_A17='0',PCBR_KICAD_THREADS='1',RAYON_NUM_THREADS='2',
                   PCB_KICAD_ROOT=str(D),PCB_KICAD_CFGDIR='10.0',PCBR_DATA=str(d/'s0'),PCBR_S0_FILL1='1')
        env.update(variables or {})
        block=c.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items()))+'\0\0')
        job=J.CreateJobObject(None,'')
        cfg=J.QueryInformationJobObject(job,J.JobObjectExtendedLimitInformation)
        cfg['BasicLimitInformation'].update(LimitFlags=0x2000|0x200|0x10,Affinity=cores)
        cfg['JobMemoryLimit']=8192*1024**2
        J.SetInformationJobObject(job,J.JobObjectExtendedLimitInformation,cfg)
        count=2 if self.lpac else 1
        length=SZ();init(None,count,0,c.byref(length))
        attrs=c.create_string_buffer(length.value);require(init(attrs,count,0,c.byref(length)))
        cap=Cap(self.sid,None,0,0)
        if self.regread:
            assert self.lpac
            items=(CapItem*1)(CapItem(registry_read_sid(),4))
            cap=Cap(self.sid,c.cast(items,PVOID),1,0)
        require(update(attrs,0,0x20009,c.byref(cap),c.sizeof(cap),None,None))
        if self.lpac:
            optout=DWORD(1)
            require(update(attrs,0,0x2000f,c.byref(optout),c.sizeof(optout),None,None))
        si=SI();si.cb=c.sizeof(si);si.attrs=c.cast(attrs,PVOID);pi=PI()
        begin=time.monotonic();status='exit'
        try:
            line=c.create_unicode_buffer(subprocess.list2cmdline([str(k)for k in cmd]))
            require(start(str(cmd[0]),line,None,None,False,0x08000000|0x80000|0x400|4,block,str(d),c.byref(si),c.byref(pi)))
            try:
                J.AssignProcessToJobObject(job,int(pi.proc))
                verified=token_status(pi.proc)
                assert verified['appcontainer']==1 and verified['capabilities']==int(self.regread) and verified['package']==self.sidtext,verified
                verified['declared_capabilities']=['registryRead'] if self.regread else []
                assert verified['lpac'] in (None,int(self.lpac))
                verified['all_application_packages_optout']=self.lpac
                assert J.IsProcessInJob(int(pi.proc),job)
                assert resume(pi.thread)!=4294967295
            except BaseException:
                stop(pi.proc,1);raise
            q=wait(pi.proc,max(1,int(1000*(deadline-time.perf_counter()))))
            if q==258:
                status='timeout';J.TerminateJobObject(job,1460);wait(pi.proc,5000)
            elif q!=0:raise c.WinError(c.get_last_error())
            result=DWORD();require(exitcode(pi.proc,c.byref(result)))
            orphaned=J.QueryInformationJobObject(job,J.JobObjectBasicAccountingInformation)['ActiveProcesses']
            if orphaned:J.TerminateJobObject(job,1460)
            for _ in range(500):
                info=J.QueryInformationJobObject(job,J.JobObjectBasicAccountingInformation)
                if info['ActiveProcesses']==0:break
                time.sleep(.01)
            assert info['ActiveProcesses']==0,'job not drained'
            peak=J.QueryInformationJobObject(job,J.JobObjectExtendedLimitInformation)
            return dict(pid=pi.pid,sid=self.sidtext,appcontainer=True,token=verified,job_member=True,unreaped=orphaned,active_after=0,wall_s=time.monotonic()-begin,status=status,rc=result.value,
                        cpu_s=(info['TotalUserTime']+info['TotalKernelTime'])/1.e7,processes=info['TotalProcesses'],
                        peak_bytes=peak['PeakJobMemoryUsed'],cores=cores,job_limit=peak['JobMemoryLimit'])
        finally:
            if pi.thread:close(pi.thread)
            if pi.proc:close(pi.proc)
            drop(attrs);job.Close()
    def close(self):
        if self.release.alive:
            self.release_rc=self.release()
            assert self.release_rc==0,('profile release',self.release_rc)
        return self.release_rc


def allow_read(folder, sid):
    """Only for fresh copies. Never change access on source boards or binaries."""
    system_root = os.environ["SystemRoot"]
    subprocess.run(
        [str(Path(system_root) / "System32/icacls.exe"), str(folder),
         "/grant:r", "*" + sid + ":(OI)(CI)(RX)"],
        env={"SystemRoot": system_root, "WINDIR": system_root},
        check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )


@contextmanager
def _alias_lock():
    # DOS devices are shared across processes in the same login session.
    mutex = win32event.CreateMutex(None, False, r"Local\HSBenchCore30Aliases")
    try:
        if win32event.WaitForSingleObject(mutex, 5000) not in (0, 128):
            raise TimeoutError("drive alias lock")
        try:
            yield
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        mutex.Close()


@contextmanager
def short_path(path):
    """Java opens ancestors during path normalization. Expose only this directory."""
    define = api(K32, 'DefineDosDeviceW', t.BOOL, DWORD, PSTR, PSTR)
    query_dos = api(K32, 'QueryDosDeviceW', DWORD, PSTR, PSTR, DWORD)

    def mappings(device):
        buf = c.create_unicode_buffer(32768)
        count = query_dos(device, buf, len(buf))
        if count:
            return [x for x in buf[:count].split('\0') if x]
        if c.get_last_error() != 2:
            raise c.WinError(c.get_last_error())
        return []

    target = '\\??\\' + str(path.resolve(strict=True))
    with _alias_lock():
        device = next((x + ':' for x in 'ZYXWVUTSRQPONMLKJIHG'
                       if not mappings(x + ':') and not K32.GetLogicalDrives() & (1 << (ord(x)-65))), None)
        if not device:
            raise RuntimeError('No free temporary drive alias')
        require(define(1 | 8, device, target))
    try:
        if mappings(device) != [target] or not Path(device + '\\').samefile(path):
            raise RuntimeError('Invalid temporary drive alias')
        yield device + '\\'
    finally:
        with _alias_lock():
            require(define(1 | 2 | 4 | 8, device, target))
