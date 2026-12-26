"""Native board helpers for the public export and the local edit pass."""
from boardio import *
from shapely.geometry import box,Polygon,MultiPolygon
from shapely.ops import unary_union
def xy(v):return (v.x/1e6,v.y/1e6)
def polyset(s):
    def loop(line):return [xy(line.CPoint(j)) for j in range(line.PointCount())]
    result=[]
    for i in range(s.OutlineCount()):
        exterior=loop(s.COutline(i))
        holes=[loop(s.CHole(i,k0)) for k0 in range(s.HoleCount(i))]
        if len(exterior)>=3:
            p=Polygon(exterior,[q for q in holes if len(q)>=3])
            result.append(p if p.is_valid else p.buffer(0))
    return unary_union(result)
class Scene:
    def __init__(self,src):
        self.board=b=k.LoadBoard(str(src))
        fill(b)
        self.layer_id={b.GetLayerName(i):i for i in b.GetEnabledLayers().CuStack()}
        self.layers=list(self.layer_id)
        self.pads=defaultdict(list);self.tracks=defaultdict(list);self.vias=defaultdict(list)
        for f in b.GetFootprints():
            for p in f.Pads():self.pads[p.GetNetname()].append(p)
        for t in b.GetTracks():
            (self.vias if isinstance(t,k.PCB_VIA) else self.tracks)[t.GetNetname()].append(t)
def shields_for(spec):
    # Preserve the most frequently nominated inner planes, preferring ground.
    # At least three routing layers when available. No per-board exceptions.
    stack=spec['scales']['layers'];layers=stack[1:-1]
    refs=[z for z in spec['reference'].values() if z['layer'] in layers]
    score=Counter(q['layer']for q in refs)
    ground={q['layer'] for q in refs if q['net']in spec['ground']}
    selected=sorted(score,key=lambda l:(l not in ground,-score[l],stack.index(l)))[:max(0,len(stack)-3)]
    return [l for l in layers if l in selected]
