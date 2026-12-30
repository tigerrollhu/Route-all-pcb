"""Build a native DRC JSON report with an inventory of the exact inspected objects."""
import hashlib
import json
import os
from pathlib import Path
EXTS=(".kicad_pro",".kicad_dru")
import shutil
import subprocess
import sys
import tempfile

def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,obj):
    tmp=p.with_suffix(p.suffix+".part");tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf8");os.replace(tmp,p)

def item_roles(board,k):
    roles={}
    def add(obj,role,identity):
        uid=obj.m_Uuid.AsString()
        item=[role,identity]
        roles[uid]=item if uid not in roles or roles[uid]==item else ["ambiguous",uid]
    def position(item):
        p=item.GetPosition();return f"{p.x},{p.y}"
    def graphic(item,parent):
        layer=board.GetLayerName(item.GetLayer())
        desc=item.GetClass()+"|"+layer+"|"+position(item)
        if hasattr(item,"GetText"):desc+="|"+item.GetText()
        if hasattr(item,"GetEnd"):desc+="|"+str(item.GetEnd())
        add(item,"edge" if item.GetLayer()==k.Edge_Cuts else "fixed_graphic",parent+"|"+desc)
    for fp in board.GetFootprints():
        ref=fp.GetReference()
        add(fp,"footprint",ref)
        for pad in fp.Pads():
            add(pad,"pad",ref+"."+pad.GetNumber()+"|"+pad.GetNetname()+"|"+position(pad))
        for it in fp.GraphicalItems():graphic(it,ref)
        for it in fp.GetFields():graphic(it,ref)
    for item in board.GetDrawings():graphic(item,"board")
    for t in board.GetTracks():add(t,"via" if isinstance(t,k.PCB_VIA) else "track",t.m_Uuid.AsString())
    for z in board.Zones():add(z,"zone",z.m_Uuid.AsString())
    return roles


def native_report(src,rulebase,out,cli=None,include_warnings=False):
    CLI=Path(cli or Path(sys.executable).with_name("kicad-cli.exe"))
    import pcbnew as k
    from legacy_ids import normalize
    out.mkdir(exist_ok=True,parents=True)
    sig=dict(pcb=digest(src),pro=digest(rulebase.with_suffix('.kicad_pro')),
             dru=digest(rulebase.with_suffix('.kicad_dru')) if rulebase.with_suffix('.kicad_dru').exists() else None,
             cli=digest(CLI),schema="freeze-v1-all-track-2"+("-blank-warnings" if include_warnings else ""))
    from edge_partitions import edges,expand_edges
    if (out/"drc.json").exists(): raise ValueError("new native directory required")
    with tempfile.TemporaryDirectory() as td:
        temp=Path(td)/"input.kicad_pcb";shutil.copyfile(src,temp)
        for ext in EXTS:
            if rulebase.with_suffix(ext).exists():shutil.copyfile(rulebase.with_suffix(ext),temp.with_suffix(ext))
        board=k.LoadBoard(str(temp))
        if board is None:raise ValueError(f"cannot load {src}")
        normalize(board,k)
        roles=item_roles(board,k)
        if not k.SaveBoard(str(temp),board,True):raise RuntimeError("cannot serialize private DRC copy")
        with (out/"drc.log").open("wb") as log:
            command=[str(CLI),"pcb","drc","--refill-zones","--all-track-errors","--format","json","--severity-error",
                            *(["--severity-warning"] if include_warnings else []),"--units","mm",
                            "--output",str((out/'drc.tmp.json').resolve()),str(temp)]
            subprocess.run(command,check=True,stdout=log,stderr=log,timeout=3600)
        report=read(out/"drc.tmp.json")
        gaps=[v["description"] for v in report.get("violations",[]) if v["type"]=="clearance"]
        if gaps and not any("actual" in d for d in gaps):raise ValueError("KiCad report is not in English, the waivers cannot be read")
        if len(edges(report))>=199:
            expand_edges(report,board,temp,command,out)
            report['edge_partition_attempted']=3
            save(out/'drc.tmp.json',report)
        if not all(isinstance(report.get(f),list) for f in ("violations","unconnected_items","schematic_parity")):raise ValueError("incomplete DRC report")
        ids={i.get("uuid") for f in ("violations","unconnected_items","schematic_parity") for v in report[f] for i in v.get("items",[])}
        save(out/"roles.json",{i:roles[i] for i in ids if i in roles})
        os.replace(out/"drc.tmp.json",out/"drc.json");save(out/"source.json",sig)


