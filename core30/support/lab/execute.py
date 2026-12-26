"""Entrypoint running ONLY in the solver's restricted Windows job. No host IPC."""
import sys,os,traceback,json,ctypes,contextlib
from pathlib import Path
def main():
    work=Path.cwd()
    request=Path(sys.argv[1])
    reply=work/sys.argv[2]
    d=Path(os.environ['B2_RUNTIME'])
    sys.path[:0]=[str(d/'deps')]
    ctypes.windll.kernel32.SetErrorMode(1|2|0x8000)
    with reply.open('x',encoding='utf8',buffering=1,errors='replace') as out,contextlib.redirect_stdout(out),contextlib.redirect_stderr(out):
        try:
            # Initializing a wx GUI in LPAC needs additional capabilities. Headless
            # wx logging works without granting COM or showing modal dialogs.
            import wx
            wx.Log.SetActiveTarget(wx.LogStderr())
            wx.Log.SetLogLevel(wx.LOG_Warning)
            os.environ.update(KICAD_THREADS='1',NUMBER_OF_PROCESSORS='1')
            ctx={'__name__':'__main__','WORK':work,'EXAM':work.parent/'exam','Path':Path,
                 'PCB':work.parent/'exam/input.kicad_pcb','json':json}
            sys.path.append(str(work))
            code=request.read_text('utf8')
            sys.argv=[request.name]
            exec(compile(code,request.name,'exec'),ctx)
        except SystemExit as e:
            if e.code:print('Python exited:',e.code);return 1
        except BaseException:
            traceback.print_exc();return 1
    return 0
if __name__=='__main__':sys.exit(main())
