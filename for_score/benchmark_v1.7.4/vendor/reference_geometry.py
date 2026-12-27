"""Reference-plane difference intervals against an indexed polygon boundary."""
import numpy as np
from shapely import STRtree, get_coordinates, intersection, intersects_xy, linestrings, prepare
from shapely.geometry import Polygon
from shapely.ops import unary_union


def clip_disks(line,gaps,disks):
    """Subtract closed circles in centreline station coordinates."""
    if not disks:return list(gaps)
    xy=np.asarray(line.coords)
    v=np.diff(xy,axis=0);length=np.linalg.norm(v,axis=1)
    good=length>0
    starts=xy[:-1][good];offset=np.r_[0,np.cumsum(length)[:-1]][good]
    length=length[good];unit=v[good]/length[:,None]
    clips=[]
    for center,radius in disks:
        d=np.asarray(center)-starts
        t=(d*unit).sum(axis=1)
        perp=d[:,0]*unit[:,1]-d[:,1]*unit[:,0]
        half=np.sqrt(np.maximum(0,radius**2-perp**2))
        a=np.maximum(0,t-half);b=np.minimum(length,t+half)
        sel=(abs(perp)<=radius)&(b>=a)
        clips.extend(zip((offset+a)[sel],(offset+b)[sel]))
    clips.sort()
    out=[]
    for a,b,covered in gaps:
        for lo,hi in clips:
            if hi<a:continue
            if lo>b:break
            if lo>a+1e-9:out.append((a,lo,covered))
            a=max(a,hi);covered=True
            if a>=b:break
        if b>a+1e-9:out.append((a,b,covered))
    return out


def via_disks(engine,name,refs,extra):
    from board import xy
    g,ns,edges,_=engine.path(name)
    net=engine.b.pin(engine.spec["paths"][name][0]).GetNetname()
    vias={v.m_Uuid.AsString():v for v in engine.b.vias[net]}
    disks={}
    settings=engine.b.board.GetDesignSettings()
    transitions=set()
    for i,node in enumerate(ns):
        if node[0]=="via" and 0<i<len(ns)-1 and ns[i-1][0]!=ns[i+1][0]:
            transitions.update((node[1],ns[j][0]) for j in (i-1,i+1))
        elif node[0] in refs and any(g.edges[edges[j]].geom is not None for j in (i-1,i) if 0<=j<len(edges)):
            # A source-to-load path can stop at a via-in-pad while the same net
            # continues on another layer. Require actual incidence and an exit.
            for via,_ in g.adj[node]:
                if via[0]!="via":continue
                if any(other[0]!=node[0] and any(g.edges[j].geom is not None for _,j in g.adj[other])
                       for other,_ in g.adj[via]):
                    transitions.add((via[1],node[0]))
    if not hasattr(engine,'disk_radii'):engine.disk_radii={}
    for uid,layer in sorted(transitions):
        if layer not in refs:continue
        v=vias[uid];ref=refs[layer];lid=engine.b.layer_id[ref['layer']]
        if not v.IsOnLayer(lid):continue
        key=(uid,lid,ref['net'],extra)
        if key not in engine.disk_radii:
            pos=v.GetPosition()
            zone_clear=max((z.GetLocalClearance() for z in engine.b.board.Zones()
                            if z.GetNetname()==ref['net'] and z.IsOnLayer(lid) and z.Outline().Contains(pos)),default=0)
            clearance=max(settings.m_MinClearance,v.GetOwnClearance(lid),zone_clear,0)/1e6
            drill=v.GetDrillValue()/2e6
            radius=max((v.GetWidth(lid)/2e6 if v.FlashLayer(lid) else drill)+clearance,
                       drill+settings.m_HoleClearance/1e6)+extra
            engine.disk_radii[key]=(xy(pos),radius)
        disks.setdefault(layer,[]).append(engine.disk_radii[key])
    return disks


class Plane:
    def __init__(self,mask):
        self.mask=mask
        prepare(mask)
        pairs=[]
        for poly in getattr(mask,"geoms",[mask]):
            if poly.geom_type!="Polygon" or poly.is_empty:continue
            for ring in (poly.exterior,*poly.interiors):
                xy=np.asarray(ring.coords)
                pairs.append(np.stack((xy[:-1],xy[1:]),axis=1))
        self.edges=linestrings(np.concatenate(pairs)) if pairs else np.array([],dtype=object)
        self.index=STRtree(self.edges)

    def gaps(self,line):
        coords=np.asarray(line.coords)
        starts,ends=coords[:-1],coords[1:]
        lengths=np.linalg.norm(ends-starts,axis=1)
        geoms=linestrings(np.stack((starts,ends),axis=1))
        at,edge=self.index.query(geoms,predicate="intersects")
        cuts={}
        if len(at):
            pts,ids=get_coordinates(intersection(geoms[at],self.edges[edge]),return_index=True)
            for i,pt in zip(at[ids],pts):
                if lengths[i]>0:
                    frac=np.dot(pt-starts[i],ends[i]-starts[i])/lengths[i]**2
                    cuts.setdefault(i,[]).append(float(np.clip(frac,0,1)))
        start_inside=intersects_xy(self.mask,starts[:,0],starts[:,1])
        mids=(starts+ends)/2
        mid_inside=intersects_xy(self.mask,mids[:,0],mids[:,1])
        offset=0
        for i,length in enumerate(lengths):
            if i not in cuts:
                if length and not mid_inside[i]:
                    yield offset,offset+length,bool(start_inside[i])
            else:
                values=sorted({0.,1.,*cuts[i]})
                for a,b in zip(values,values[1:]):
                    if (b-a)*length<=1e-9:continue
                    pt=starts[i]+((a+b)/2)*(ends[i]-starts[i])
                    if not intersects_xy(self.mask,*pt):
                        yield offset+a*length,offset+b*length,(a>0 or bool(start_inside[i]))
            offset+=length


def reference_measure(engine,r):
    extra=r.get('antipad_extra_mm')
    key=(r['path'],repr(r['reference']),extra)
    if key in engine.ref_cache:return engine.ref_cache[key]
    pos=0
    runs=[]
    disks=via_disks(engine,r['path'],r['reference'],extra) if extra is not None else {}
    for edge,line in engine.path(r['path'])[3]:
        ref=r['reference'][edge.layer]
        maskkey=repr(ref)
        if maskkey not in engine.zone_masks:
            mask=engine.b.copper(ref['net'],ref['layer'])
            if ref.get('allow'):mask=unary_union([mask,*map(Polygon,ref['allow'])])
            engine.zone_masks[maskkey]=Plane(mask)
        scale=edge.length/line.length if line.length else 0
        for a,b,covered_start in clip_disks(line,engine.zone_masks[maskkey].gaps(line),disks.get(edge.layer,())):
            lo,hi=pos+a*scale,pos+b*scale
            if runs and not covered_start and runs[-1][0]==edge.layer and abs(lo-runs[-1][2])<1e-8:
                runs[-1][2]=hi
            else:runs.append([edge.layer,lo,hi])
        pos+=edge.length
    answer=(len(runs),max((b-a for _,a,b in runs),default=0))
    engine.ref_cache[key]=answer
    return answer
