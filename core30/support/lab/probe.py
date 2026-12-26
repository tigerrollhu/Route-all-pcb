"""Readability tests with handle requests, no content read on prohibited paths."""
import os,json,ctypes as c,sys,subprocess,socket
from pathlib import Path
root=Path.cwd()
config=json.loads((root/'probe.json').read_bytes())
def access(path,write=False):
    k=c.WinDLL('kernel32',use_last_error=True)
    handle=k.CreateFileW
    handle.restype=c.c_void_p
    h=handle(str(path),c.c_uint(0x40000000 if write else 0x80000000),7,None,3,0x02000000,None)
    if h==c.c_void_p(-1).value:return c.get_last_error()
    k.CloseHandle(c.c_void_p(h))
    return 0
def inspect():
    exc=Path(sys.executable)
    denied={n:access(p)for n,p in config['blocked'].items()}
    report=dict(denied=denied,own=access(root,True),binary=access(exc),write_binary=access(exc,True),
          exam=access(root.parent/'exam'/'input.kicad_pcb'),write_exam=access(root.parent/'exam'/'input.kicad_pcb',True),
          unknown_env=[k for k in os.environ if any(x in k.upper() for x in ['PASSWORD','TOKEN','API_KEY','SECRET','PROXY','CODEX','OPENAI'])])
    try:
        with socket.socket() as sock:
            sock.settimeout(2)
            report['loopback_connect']=sock.connect_ex(('127.0.0.1',config['port']))
    except OSError as e:report['loopback_connect']=e.winerror or e.errno
    return report
if len(sys.argv)>1:
    print(json.dumps(inspect()))
else:
    report={'parent':inspect()}
    q=subprocess.run([sys.executable,'-I','-B','-X','utf8',__file__,'child'],timeout=15,capture_output=True)
    report.update(child=json.loads(q.stdout),child_rc=q.returncode)
    (root/'fence.json').write_text(json.dumps(report,indent=2),'utf8')
    (root/'probe.json').unlink()
