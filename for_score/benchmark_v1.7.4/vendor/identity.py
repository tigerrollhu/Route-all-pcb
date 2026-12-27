"""Static geometry and footprint comparison, adapted verbatim from frozen v1.6."""
import math
from collections import defaultdict
from board import k

def edge_primitives(model):
    """Exact Edge.Cuts primitives, independent of polygon tessellation seed."""
    from itertools import chain
    board=model.board
    items=chain(board.GetDrawings(),*(f.GraphicalItems() for f in board.GetFootprints()))
    def point(v):return (v.x,v.y)
    out=[]
    for item in items:
        if item.GetLayer()!=k.Edge_Cuts:continue
        if not isinstance(item,k.PCB_SHAPE):return None
        shape=item.GetShape()
        start,end=point(item.GetStart()),point(item.GetEnd())
        if shape==k.SHAPE_T_SEGMENT: data=tuple(sorted((start,end)))
        elif shape==k.SHAPE_T_ARC:data=(*sorted((start,end)),point(item.GetArcMid()))
        elif shape==k.SHAPE_T_CIRCLE:data=(point(item.GetCenter()),item.GetRadius())
        elif shape==k.SHAPE_T_RECT:data=(tuple(sorted(point(v) for v in item.GetRectCorners())),)
        elif shape==k.SHAPE_T_BEZIER:
            v=(start,point(item.GetBezierC1()),point(item.GetBezierC2()),end);data=min(v,v[::-1])
        elif shape==k.SHAPE_T_POLY:data=(item.GetPolyShape().Format(),)
        else:return None
        out.append((int(shape),item.GetWidth(),data))
    return sorted(out) or None


def same_design(a,b,tolerance=1e-4):
    from shapely import from_wkb,equals_exact
    if a.layers!=b.layers or a.placements.keys()!=b.placements.keys(): return False
    for ref in a.placements:
        pa=getattr(a,'placement_instances',{}).get(ref,[a.placements[ref]])
        pending=list(getattr(b,'placement_instances',{}).get(ref,[b.placements[ref]]))
        if len(pa)!=len(pending):return False
        for pt,angle,layer in pa:
            for i,(other,rot,side) in enumerate(pending):
                if layer==side and abs((angle-rot+180)%360-180)<=1e-7 and math.dist(pt,other)<=tolerance:
                    pending.pop(i)
                    break
            else:return False
    pads,others=defaultdict(list),defaultdict(list)
    for name,net,pos,shape,size in a.pad_ids.values():
        pads[name,net,shape].append((pos,size))
    for name,net,pos,shape,size in b.pad_ids.values():
        others[name,net,shape].append((pos,size))
    if pads.keys()!=others.keys():return False
    for key,group in pads.items():
        pending=others[key]
        if len(group)!=len(pending):return False
        for pos,size in group:
            for i,(other_pos,other_size) in enumerate(pending):
                if math.dist(pos,other_pos)<=tolerance and math.dist(size,other_size)<=tolerance:
                    pending.pop(i)
                    break
            else:return False
    outline,zones=a.fixed_regions()
    boundary,other=b.fixed_regions()
    def same_polygon(x,y):
        return x==y or equals_exact(from_wkb(x),from_wkb(y),tolerance,normalize=True)
    if len(zones)!=len(other): return False
    if not same_polygon(outline,boundary):
        edges=edge_primitives(a) if hasattr(a,'board') else None
        if edges is None or edges!=edge_primitives(b):return False
    for x,y in zip(zones,other):
        if x[:2]!=y[:2] or x[3:]!=y[3:] or not same_polygon(x[2],y[2]): return False
    return True


