"""Certify whole submillimetre unsupported intervals against actual refilled copper holes."""
from shapely import STRtree
from shapely.geometry import Point,Polygon
from shapely.ops import substring,unary_union
from board import k,xy,polyset
from reference_geometry import Plane

EPS=1e-8


class Antipads:
    def __init__(self,b,mask,ref):
        self.b=b;self.ref=ref;self.lid=b.layer_id[ref['layer']]
        self.holes=[Polygon(ring) for poly in getattr(mask,"geoms",[mask]) if poly.geom_type=="Polygon" for ring in poly.interiors]
        self.tree=STRtree(self.holes);self.cert={}
        if not hasattr(b,"drill_centers"):
            items=list(v for v in b.board.GetTracks() if isinstance(v,k.PCB_VIA))
            items.extend(p for f in b.board.GetFootprints() for p in f.Pads() if p.GetAttribute()==k.PAD_ATTRIB_PTH and p.HasDrilledHole())
            b.drill_centers=(items,STRtree([Point(xy(i.GetPosition())) for i in items]))
            outline=k.SHAPE_POLY_SET()
            b.board.GetBoardPolygonOutlines(outline,False)
            b.board_outline=polyset(outline)
        self.board_edge=b.board_outline.boundary
        self.zones=[];self.keepouts=[]
        for z in b.board.Zones():
            if not z.IsOnLayer(self.lid):continue
            if z.GetIsRuleArea():
                if z.GetDoNotAllowZoneFills():self.keepouts.append(polyset(z.Outline()))
            elif z.GetNetname()==ref['net']:
                min_thick=(z.GetMinThickness() or 0)/1e6 if hasattr(z,'GetMinThickness') else 0.0
                self.zones.append((polyset(z.Outline()),(z.GetLocalClearance() or 0)/1e6,min_thick))

    def certify(self,i):
        if i in self.cert:return self.cert[i]
        self.cert[i]=None
        h=self.holes[i];items,index=self.b.drill_centers
        if (not self.b.board_outline.contains(h) or self.board_edge.distance(h)<=1e-6
                or any(g.intersects(h) for g in self.keepouts)):return None
        zones=[(c,mt) for g,c,mt in self.zones if g.contains(h) and g.boundary.distance(h)>1e-6]
        if not zones:return None
        zone_clearances=[c for c,_ in zones]
        min_thick_vals=[mt for _,mt in zones if mt>0]
        max_min_thick=min(min_thick_vals) if min_thick_vals else 0.0
        candidates=[items[j] for j in index.query(h,predicate="contains") if items[j].IsOnLayer(self.lid)]
        if not candidates:return None
        envelopes=[]
        metals=[]
        settings=self.b.board.GetDesignSettings()
        for item in candidates:
            copper_c=max(*zone_clearances,settings.m_MinClearance/1e6,item.GetOwnClearance(self.lid)/1e6)
            hole_c=settings.m_HoleClearance/1e6
            if isinstance(item,k.PCB_VIA):
                pt=Point(xy(item.GetPosition()))
                cu_r=(item.GetWidth(self.lid)/2e6) if item.FlashLayer(self.lid) else 0.0
                dr_r=item.GetDrillValue()/2e6
                metal=pt.buffer(max(cu_r,dr_r),quad_segs=32)
                max_env=pt.buffer(max(cu_r+copper_c if cu_r>0 else 0.0,dr_r+hole_c),quad_segs=32)
                limit=max(copper_c,hole_c)
            else:
                drill=k.SHAPE_POLY_SET()
                if not item.TransformHoleToPolygon(drill,0,500,k.ERROR_INSIDE):return None
                cu_poly=polyset(item.GetEffectivePolygon(self.lid))
                dr_poly=polyset(drill)
                metal=unary_union([cu_poly,dr_poly])
                parts_env=[]
                if not cu_poly.is_empty:
                    parts_env.append(cu_poly.buffer(copper_c,quad_segs=32) if copper_c else cu_poly)
                if not dr_poly.is_empty:
                    parts_env.append(dr_poly.buffer(hole_c,quad_segs=32) if hole_c else dr_poly)
                max_env=unary_union(parts_env) if parts_env else metal
                limit=max(copper_c,hole_c)
            if not h.buffer(.015).covers(metal):return None
            # For an isolated drill, reconstruct its exact concentric antipad at the
            # actual effective clearance (bounded by max_env) so an unexplained lobe
            # inside the max clearance envelope can NEVER pass.
            if len(candidates)==1:
                eff_c=min(limit,max(0.0,h.boundary.distance(metal)))
                expected=metal.buffer(eff_c,quad_segs=32) if eff_c>0 else metal
                if not max_env.buffer(.025).covers(h) or h.boundary.hausdorff_distance(expected.boundary)>.03:
                    return None
                envelope=expected
            else:
                envelope=max_env
            metals.append(metal)
            envelopes.append((envelope,dict(uuid=item.m_Uuid.AsString(),kind="via" if isinstance(item,k.PCB_VIA) else "PTH",
                              ref=self.ref,center=xy(item.GetPosition()))))
        union=unary_union([g for g,_ in envelopes])
        # KiCad's zone filler removes unetchable acute copper cusps between touching
        # circular antipads; strictly bound closing radius by min_thickness/2 (and <= 0.15 mm).
        fillet_r=min(0.15,max_min_thick/2.0) if (len(envelopes)>1 and max_min_thick>0) else 0.0
        closed=union.buffer(fillet_r,quad_segs=16).buffer(-fillet_r,quad_segs=16) if fillet_r>0 else union
        # Two-sided boundary match: reject any unexplained slot, lobe, or plane split
        # extending beyond drill antipads (whether outside or inside max clearance).
        if len(envelopes)==1:
            if closed.buffer(.025).covers(h) and h.buffer(.025).covers(closed):
                self.cert[i]=(closed,envelopes)
        else:
            if (closed.buffer(.025).covers(h) and h.buffer(.05).covers(unary_union(metals))
                    and h.boundary.hausdorff_distance(closed.boundary)<=.035):
                self.cert[i]=(closed,envelopes)
        return self.cert[i]

    def contains_run(self,pieces):
        first=pieces[0][0].interpolate(pieces[0][1])
        for i in self.tree.query(first.buffer(1e-7)):
            certified=self.certify(int(i))
            if certified:
                closed,evidence=certified
                segments=[substring(line,a,b) for line,a,b in pieces]
                if not all(self.holes[i].buffer(1e-7).covers(seg) for seg in segments):continue
                # First prefer a single drill envelope proof; else allow certified merged cluster
                # (total run length is already strictly capped at micro_gap_max_mm by micro_measure).
                for envelope,proof in evidence:
                    if all(envelope.buffer(.02).covers(seg) for seg in segments):return proof
                if all(closed.buffer(.025).covers(seg) for seg in segments):
                    primary=dict(evidence[0][1])
                    if len(evidence)>1:
                        primary["merged_drill_count"]=len(evidence)
                    return primary
        return None



from collections import defaultdict
from shapely import get_coordinates,intersection,contains_xy,linestrings
from continuous_ref import continuous
import numpy as np

def pieces(index,line):
    # Partition each directed chord at every exact crossing, including both ends
    # of each overlapping boundary. Open intervals have constant membership.
    xy=np.array(line.coords);lens=np.linalg.norm(np.diff(xy,axis=0),axis=1)
    parts=linestrings(np.stack((xy[:-1],xy[1:]),axis=1))
    k,h=index.index.query(parts,predicate='intersects')
    cuts=defaultdict(list)
    if len(k):
        coords,idx=get_coordinates(intersection(parts[k],index.edges[h]),return_index=True)
        for j,point in zip(k[idx],coords):
            if lens[j]>0:
                t=np.dot(point-xy[j],xy[j+1]-xy[j])/lens[j]**2
                cuts[j].append(max(0.,min(1.,float(t))))
    stations=[];sample=[];base=0.
    for j,L in enumerate(lens):
        vv=sorted(set([0.,1.]+cuts.get(j,[])))
        for x,y in zip(vv,vv[1:]):
            if y<=x or L<=0:continue
            stations.append((base+x*L,base+y*L));sample.append(xy[j]+(xy[j+1]-xy[j])*((x+y)*.5))
        base+=L
    if not sample:return []
    test=np.asarray(sample)
    interior=contains_xy(index.mask,test[:,0],test[:,1])
    return [(float(a),float(b),bool(inner))for (a,b),inner in zip(stations,interior)]

def micro_measure(engine,r):
    if not hasattr(engine,'micro_cache'):
        engine.micro_cache={};engine.micro_planes={}
    key=(r['path'],repr(r['reference']),r['micro_gap_max_mm'])
    if key in engine.micro_cache:return engine.micro_cache[key]
    blocks=[];runs=[];pos=0.;current=None
    for edge,line in engine.path(r['path'])[3]:
        if edge.length<=0 or line.length<=0:continue
        layer=edge.layer;ref=r['reference'][layer];mk=repr(ref)
        if mk not in engine.micro_planes:
            mask=engine.b.copper(ref['net'],ref['layer'])
            valid=unary_union([mask,*map(Polygon,ref['allow'])]) if ref.get('allow') else mask
            engine.micro_planes[mk]=Plane(valid),Antipads(engine.b,mask,ref)
        if not blocks or blocks[-1]['layer']!=layer:
            blocks.append(dict(layer=layer,station_mm=[pos,pos]));current=None
        scale=edge.length/line.length
        for a,b,inside in pieces(engine.micro_planes[mk][0],line):
            lo,hi=pos+a*scale,pos+b*scale
            if hi<=lo:continue
            if inside:
                current=None
            else:
                if current is None:
                    current=[len(blocks)-1,layer,mk,lo,hi,[]]
                    runs.append(current)
                current[4]=hi;current[5].append((line,a,b))
        pos+=edge.length;blocks[-1]['station_mm'][1]=pos
    events=[];exempt=[]
    for j,layer,mk,a,b,parts in runs:
        length=b-a
        proof=engine.micro_planes[mk][1].contains_run(parts) if length<=r['micro_gap_max_mm']+1e-9 else None
        base=dict(block=j,layer=layer,station_mm=[a,b],length_mm=length)
        if proof:exempt.append(dict(**base,**proof))
        else:
            start=parts[0][0].interpolate(parts[0][1])
            end=parts[-1][0].interpolate(parts[-1][2])
            events.append(dict(**base,reference=r['reference'][layer],start_mm=list(start.coords[0]),end_mm=list(end.coords[0])))
    w=engine.spec['scales']['xt_nominal_mm']
    peaks=continuous(blocks,events,exempt,w,r['reference'],r['micro_gap_max_mm'])
    detail=dict(raw_spc=len(runs),raw_ref_max_mm=max((q[4]-q[3]for q in runs),default=0.),
        excluded_microgaps=exempt,unexempted=events,blocks=blocks,w_mm=w,forward_mm=peaks[0],backward_mm=peaks[1])
    result=(len(events),max(peaks),detail)
    engine.micro_cache[key]=result
    return result
