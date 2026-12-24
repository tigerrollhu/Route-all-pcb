"""Two deterministic test methods for the generated, empty two-connector exercise ONLY."""
import sys,uuid,math,re,json
from pathlib import Path
exam,output,seed,variant=sys.argv[1:]
body=Path(exam).read_text('utf-8-sig').rstrip()
assert body.endswith(')') and '(segment ' not in body and 'Demo:Ports' in body
pins={}
for block in body.split('(footprint ')[1:]:
    origin=[float(q)for q in re.search(r'\(at ([^)]+)\)',block)[1].split()]
    for pad in block.split('(pad "')[1:]:
        rel=[float(q)for q in re.search(r'\(at ([^)]+)\)',pad)[1].split()]
        name=json.loads(re.search(r'\(net ("[^"]+")\)',pad)[1])
        pins.setdefault(name,[]).append(tuple(round(x+y,6) for x,y in zip(origin,rel)))
items=[]
for n,pts in pins.items():
    if n=='AUX' and variant=='omit':continue
    a,b=sorted(pts)
    assert a[1]==b[1]
    points=[a,b]
    if n=='AUX' and variant=='spaced':points=[a,(a[0]+1,a[1]+1),(b[0]-1,b[1]+1),b]
    for j,((x,y),(u,v)) in enumerate(zip(points,points[1:])):
        uid=uuid.uuid5(uuid.NAMESPACE_URL,'exercise/'+n+str(j))
        items.append(f'(segment (start {x} {y})(end {u} {v})(width 0.2)(layer "F.Cu")(net "{n}")(uuid "{uid}"))')
Path(output).write_text(body[:-1]+'\n'+'\n'.join(items)+'\n)\n',encoding='utf8')
