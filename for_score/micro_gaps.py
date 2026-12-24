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
                self.zones.append((polyset(z.Outline()),(z.GetLocalClearance() or 0)/1e6))

    def certify(self,i):
        if i in self.cert:return self.cert[i]
        self.cert[i]=None
        h=self.holes[i];items,index=self.b.drill_centers
        if (not self.b.board_outline.contains(h) or self.board_edge.distance(h)<=1e-6
                or any(g.intersects(h) for g in self.keepouts)):return None
        zones=[c for g,c in self.zones if g.contains(h) and g.boundary.distance(h)>1e-6]
        if not zones:return None
        candidates=[items[j] for j in index.query(h,predicate="contains") if items[j].IsOnLayer(self.lid)]
        if not candidates:return None
        envelopes=[]
        for item in candidates:
            if isinstance(item,k.PCB_VIA):
                radius=max(item.GetWidth(self.lid) if item.FlashLayer(self.lid) else 0,item.GetDrillValue())/2e6
                metal=Point(xy(item.GetPosition())).buffer(radius,quad_segs=32)
            else:
                drill=k.SHAPE_POLY_SET()
                if not item.TransformHoleToPolygon(drill,0,500,k.ERROR_INSIDE):return None
                metal=unary_union([polyset(item.GetEffectivePolygon(self.lid)),polyset(drill)])
            settings=self.b.board.GetDesignSettings()
            limit=max(*zones,settings.m_HoleClearance/1e6,settings.m_MinClearance/1e6,item.GetOwnClearance(self.lid)/1e6)
            if not h.buffer(.015).covers(metal):return None
            # The nearest intact boundary gives the local physical clearance even when
            # several antipads share one enclosed void. Reject unexplained lobes/slots.
            width=h.exterior.distance(metal)
            if width>limit+.015:return None
            envelope=metal.buffer(width,quad_segs=32) if width else metal
            envelopes.append((envelope,dict(uuid=item.m_Uuid.AsString(),kind="via" if isinstance(item,k.PCB_VIA) else "PTH",
                              ref=self.ref,center=xy(item.GetPosition()))))
        union=unary_union([g for g,_ in envelopes])
        if h.boundary.hausdorff_distance(union.boundary)<=.015:
            self.cert[i]=envelopes
        return self.cert[i]

    def contains_run(self,pieces):
        first=pieces[0][0].interpolate(pieces[0][1])
        for i in self.tree.query(first.buffer(1e-7)):
            evidence=self.certify(int(i))
            if evidence:
                segments=[substring(line,a,b) for line,a,b in pieces]
                if not all(self.holes[i].buffer(1e-7).covers(seg) for seg in segments):continue
                for envelope,proof in evidence:
                    if all(envelope.buffer(.015).covers(seg) for seg in segments):return proof
        return None


def micro_measure(engine,r):
    if not hasattr(engine,"micro_cache"):engine.micro_cache={};engine.micro_planes={}
    key=(r["path"],repr(r["reference"]),r["micro_gap_max_mm"])
    if key in engine.micro_cache:return engine.micro_cache[key]
    runs=[];pos=0.
    for edge,line in engine.path(r["path"])[3]:
        ref=r['reference'][edge.layer];mk=repr(ref)
        if mk not in engine.micro_planes:
            mask=engine.b.copper(ref['net'],ref['layer'])
            gapmask=unary_union([mask,*map(Polygon,ref.get('allow',[]))]) if ref.get('allow') else mask
            engine.micro_planes[mk]=Plane(gapmask),Antipads(engine.b,mask,ref)
        plane,_=engine.micro_planes[mk];scale=edge.length/line.length if line.length else 0
        for a,b,covered in plane.gaps(line):
            lo,hi=pos+a*scale,pos+b*scale
            if runs and not covered and runs[-1][0]==edge.layer and abs(runs[-1][3]-lo)<EPS:
                runs[-1][3]=hi;runs[-1][4].append((line,a,b))
            else:runs.append([edge.layer,mk,lo,hi,[(line,a,b)]])
        pos+=edge.length
    kept=[];exempt=[]
    for layer,mk,a,b,pieces in runs:
        length=b-a
        proof=engine.micro_planes[mk][1].contains_run(pieces) if length<=r['micro_gap_max_mm']+1e-9 else None
        if proof:exempt.append(dict(layer=layer,station_mm=[a,b],length_mm=length,**proof))
        else:kept.append(length)
    result=(len(kept),max(kept,default=0.),dict(raw_spc=len(runs),raw_ref_max_mm=max((b-a for _,_,a,b,_ in runs),default=0.),
                                               excluded_microgaps=exempt))
    engine.micro_cache[key]=result
    return result
