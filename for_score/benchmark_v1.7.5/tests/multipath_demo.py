"""Run python -B tests/multipath_demo.py checks/mp_demo on a fresh directory.

Build four isolated variants of the public two-connector example. No model is used.
"""
import json
from pathlib import Path
import subprocess
import sys
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common17 import BASE, dest, read, table, require
from evaluate17 import verify


def board(name):
    sample = (BASE/'examples/complete.kicad_pcb').read_text(encoding='utf-8-sig')
    old, = (s for s in sample.splitlines() if '(segment ' in s and '(net "CK_P")' in s)
    left, right = (38,36), (54,36)
    edges = [((30,36),left), (right,(64,36))]
    if name in ('straight','parallel','reverse'):
        edges.append((left,right))
    if name != 'straight':
        bend = [left,(38,33.3),(54,33.3),right]
        edges.extend(zip(bend,bend[1:]))
    if name == 'reverse':
        edges = [(b,a) for a,b in reversed(edges)]
    copper = []
    for i, ((x,y),(u,v)) in enumerate(edges):
        uid = uuid.uuid5(uuid.NAMESPACE_URL, f'v175/{name}/{i}')
        copper.append(f'(segment (start {x} {y})(end {u} {v})(width 0.2)(layer "F.Cu")(net "CK_P")(uuid "{uid}"))')
    return sample.replace(old, '\n'.join(copper))


def main():
    where = dest(sys.argv[1])
    where.mkdir(exist_ok=False)
    results = {}
    records = []
    for name in ('straight','detour','parallel','reverse'):
        pcb = where/(name+'.kicad_pcb')
        pcb.write_text(board(name), encoding='utf8')
        job = where/name
        with (where/(name+'.log')).open('wb') as log:
            subprocess.run([sys.executable,'-B','-X','utf8','bench.py','score','--case','examples/compiled',
                            '--pcb',str(pcb),'--out',str(job)], cwd=BASE, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        score, _ = verify(job, BASE/'examples/compiled')
        require(score['L1']['geometry_CP']==1 and score['L1']['CP'] is None, 'expected clean inspection')
        results[name] = score
        obs = {r['id']:r for r in score['objects'] if r['track']=='B' and r['scored']}
        p = obs['Pair-Skew:CK_P']
        records.append(dict(variant=name,score=score['HS-Score'],skew=p['value'],skew_state=p['state'],
                            ucl=obs['UCL-Max:CK_P']['value'],ca=obs['CA-Mar:CA0']['value'],
                            paths=p.get('multipath',{}).get('combinations',1),
                            unknown=score['tracks']['B']['unknown'],physical=score['L1']['geometry_CP']))
    for field in ('skew','ucl','ca'):
        require(abs(records[2][field]-max(r[field] for r in records[:2]))<1e-8, 'worst route '+field)
        require(abs(records[3][field]-records[2][field])<1e-8, 'ordering '+field)
    require(records[2]['skew_state']=='FAIL' and records[2]['paths']==2, 'adverse path hidden')
    require(records[2]['score']<=records[1]['score']+1e-8 and
            abs(records[2]['score']-records[3]['score'])<1e-8, 'shortcut bonus')
    require(all(r['unknown']==0 for r in records), 'incomplete geometry')
    table(where/'comparison.csv', records)
    print(json.dumps(records, ensure_ascii=False, indent=1))


if __name__=='__main__':
    main()
