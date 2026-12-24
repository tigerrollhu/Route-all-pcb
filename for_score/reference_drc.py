"""Native KiCad DRC for Golden Reference. Cache is bound to PCB, rules and executable."""
import hashlib
import json
import shutil
import subprocess
import tempfile
import sys
import re
from uuid import uuid4
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def key(human,initial,cli):
    return {ext:sha(src) for ext,src in (("pcb",human),("pro",initial.with_suffix(".kicad_pro")),
                                         ("dru",initial.with_suffix(".kicad_dru")),("cli",Path(cli)))}


def ensure_report(human,initial,cli,dest):
    signature=dict(key(human,initial,cli),schema="unique-legacy-ids-v1")
    dest.mkdir(parents=True,exist_ok=True)
    report,meta=dest/"drc.json",dest/"drc-source.json"
    if meta.is_file() and report.is_file() and json.loads(meta.read_text())==signature:
        return report
    with tempfile.TemporaryDirectory() as tmp:
        board=Path(tmp)/"input.kicad_pcb"
        shutil.copyfile(human,board)
        for ext in (".kicad_pro",".kicad_dru"):
            if initial.with_suffix(ext).is_file():
                shutil.copyfile(initial.with_suffix(ext),board.with_suffix(ext))
        # The CLI frontend can block on the legacy-zone conversion warning.
        # Reserialize that private copy with headless wx logging first.
        subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),str(board)],check=True,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=120)
        tmpreport=dest/("drc."+uuid4().hex+".json")
        with (dest/"drc.log").open("wb") as log:
            subprocess.run([str(cli),"pcb","drc","--refill-zones","--format","json","--severity-error",
                            "--output",str(tmpreport.resolve()),str(board)],check=True,stdout=log,stderr=log,timeout=600)
        raw=json.loads(tmpreport.read_text(encoding="utf-8-sig"))
        if not all(isinstance(raw.get(k),list) for k in ("violations","unconnected_items","schematic_parity")):
            raise ValueError("incomplete DRC report")
        tmpreport.replace(report)
        meta.write_text(json.dumps(signature),encoding="ascii")
    return report


if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import wx
    wx.Log.SetActiveTarget(wx.LogStderr())
    import pcbnew as k
    b=k.LoadBoard(sys.argv[1])
    from legacy_ids import normalize
    if b is None:raise SystemExit(1)
    changed=normalize(b,k)
    if changed or b.GetFileFormatVersionAtLoad()<20240108:
        if not k.SaveBoard(sys.argv[1],b,True):raise SystemExit(1)
