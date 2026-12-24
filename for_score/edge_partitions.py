"""Recover pad-edge findings beyond KiCad 10's 199-marker cap on private DRC copies."""
from collections import Counter
import json
import re
import subprocess


def edges(report):
    return [v for v in report['violations'] if v['type']=='copper_edge_clearance' and v['severity']=='error']


def expand_edges(report,board,pcb,command,out):
    seed=edges(report)
    if len(seed)<199:return
    pads={p.m_Uuid.AsString():(fp.GetReference(),p.GetNumber()) for fp in board.GetFootprints() for p in fp.Pads()}
    refs=sorted({pads[i['uuid']][0] for v in seed for i in v['items'] if i['uuid'] in pads})
    if not refs:return
    safe=lambda value:re.fullmatch(r'[A-Za-z0-9_+.\-]+',value)
    numbers={r:sorted({n for ref,n in pads.values() if ref==r}) for r in refs}
    if not all(safe(r) and all(not n or safe(n) for n in numbers[r]) for r in refs):return
    is_footprint=lambda ref:f"A.memberOfFootprint('{ref}')"
    footprint_group=' || '.join(map(is_footprint,refs))
    conditions=[(f"A.Type == 'Pad' && ({footprint_group})",None)]
    for ref in refs:
        values=numbers[ref]
        for i in range(0,len(values),48):
            selected=' || '.join(f"A.Pad_Number == '{v}'" for v in values[i:i+48])
            match=f"(A.Type == 'Pad' && {is_footprint(ref)} && ({selected}))"
            conditions.append((f"!({match} || {match.replace('A.', 'B.')})",
                               {(ref,n) for n in values[i:i+48]}))
    rulefile=pcb.with_suffix('.kicad_dru')
    original=rulefile.read_text(encoding='utf-8-sig') if rulefile.exists() else '(version 1)\n'
    merged=[];size=[]
    for i,(condition,selected) in enumerate(conditions):
        rulefile.write_text(original+f'\n(rule "Audit edge partition" (condition "{condition}") (constraint edge_clearance (min 0mm)))\n',encoding='utf8')
        dest=out/f'edge_partition_{i}.json'
        cmd=command.copy();cmd[cmd.index('--output')+1]=str(dest.resolve())
        subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=3600)
        part=edges(json.loads(dest.read_text(encoding='utf-8-sig')))
        if len(part)>=199:return
        for finding in part:
            group=[pads[x['uuid']] for x in finding['items'] if x['uuid'] in pads]
            if i==0 and any(ref in refs for ref,_ in group):return
            if i and (len(group)!=1 or group[0] not in selected):return
        merged.extend(part);size.append(len(part))
    def key(v):
        return (v['description'],tuple(sorted((i['uuid'],i['pos']['x'],i['pos']['y']) for i in v['items'])))
    if Counter(map(key,seed))-Counter(map(key,merged)):return
    (out/'edge_capped_original.json').write_text(json.dumps(report,ensure_ascii=False),encoding='utf8')
    report['violations']=[v for v in report['violations'] if v not in seed]+merged
    report['edge_partitions']=dict(complete=True,counts=size,footprints=refs)
