"""Run each child suspended until it is verified inside the slot job and pinned."""
import _winapi as w,os,sys,ctypes as c,msvcrt,subprocess
k=c.windll.kernel32
def affinity(h=-1):
    mask=c.c_size_t();all_cores=c.c_size_t()
    assert k.GetProcessAffinityMask(c.c_void_p(h),c.byref(mask),c.byref(all_cores))
    return mask.value
SLOT=affinity()
def constrain(p,mask):
    # Windows applies the job mask to child launches. To narrow it use a nested job.
    class Basic(c.Structure):
        _fields_=[('u',c.c_longlong),('j',c.c_longlong),('flags',c.c_uint),
                  ('lo',c.c_size_t),('hi',c.c_size_t),('count',c.c_uint),
                  ('affinity',c.c_size_t),('priority',c.c_uint),('scheduling',c.c_uint)]
    k.CreateJobObjectW.restype=c.c_void_p
    job=c.c_void_p(k.CreateJobObjectW(None,None))
    assert job.value,k.GetLastError()
    try:
        cap=Basic();cap.flags=16;cap.affinity=mask
        assert k.SetInformationJobObject(job,2,c.byref(cap),c.sizeof(cap)),k.GetLastError()
        assert k.AssignProcessToJobObject(job,p),k.GetLastError()
    finally:k.CloseHandle(job)
def invoke(cmd,cwd,env,timeout,streams,desired,observe):
    argv=list(map(str,cmd))
    start=subprocess.STARTUPINFO()
    inp=msvcrt.get_osfhandle(streams[0].fileno());out=msvcrt.get_osfhandle(streams[1].fileno())
    err=msvcrt.get_osfhandle(streams[2].fileno())
    start.dwFlags=subprocess.STARTF_USESTDHANDLES
    start.hStdInput=inp;start.hStdOutput=out;start.hStdError=err
    handles=list(dict.fromkeys([inp,out,err]));start.lpAttributeList={'handle_list':handles}
    for h in handles:os.set_handle_inheritable(h,True)
    try:
        process,thread,pid,tid=w.CreateProcess(argv[0],subprocess.list2cmdline(argv),None,None,True,0x08000000|4,env,str(cwd),start)
    finally:
        for h in handles:os.set_handle_inheritable(h,False)
    try:
        member=c.c_int();p=c.c_void_p(process)
        assert k.IsProcessInJob(p,None,c.byref(member))and member.value
        assert desired and (desired&SLOT)==desired
        startmask=affinity(process)
        if startmask!=desired:constrain(p,desired)
        success=k.SetProcessAffinityMask(p,c.c_size_t(desired))
        error=k.GetLastError()
        actual=affinity(process)
        assert success and actual==desired,(SLOT,startmask,success,error,desired,actual)
        observe(pid,process,desired)
        assert k.ResumeThread(c.c_void_p(thread))==1
        rc=w.WaitForSingleObject(process,max(1,int(timeout*1000)))
        if rc==258:raise subprocess.TimeoutExpired(argv,timeout)
        assert rc==0
        return w.GetExitCodeProcess(process)
    except BaseException:
        if w.GetExitCodeProcess(process)==259:w.TerminateProcess(process,1460)
        w.WaitForSingleObject(process,3000)
        raise
    finally:
        w.CloseHandle(thread);w.CloseHandle(process)
