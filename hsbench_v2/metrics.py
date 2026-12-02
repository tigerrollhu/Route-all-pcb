"""One measurement per rule instance. All planar dimensions are mm."""
from collections import Counter
from math import acos, degrees, dist
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree
from board import Unverified, xy


def intervals(ranges, tol=1e-8):
    merged=[]
    for a,b in sorted(ranges):
        if b-a<=tol:
            continue
        if merged and a<=merged[-1][1]+tol:
            merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else:
            merged.append((a,b))
    return merged


def lines(g):
    if g.is_empty:
        return []
    if g.geom_type=='LineString':
        return [g]
    return [l for part in getattr(g,'geoms',[]) for l in lines(part)]


def narrow_channels(copper, width):
    """Find sub-width throats bounded by opposing copper edges.

    Test transverse sections within the overlap of parallel-facing edges,
    including hole contours. Merge adjacent sections of one constriction.
    """
    from shapely.geometry.polygon import orient
    sections=[]
    polygons=[copper] if copper.geom_type=='Polygon' else list(getattr(copper,'geoms',[]))
    for poly in polygons:
        if poly.is_empty or poly.geom_type!='Polygon':
            continue
        poly=orient(poly,sign=1)
        edges=[]
        for ring in (poly.exterior,*poly.interiors):
            edges.extend(LineString([a,b]) for a,b in zip(ring.coords,list(ring.coords)[1:]) if a!=b)
        tree=STRtree(edges)
        for i,edge in enumerate(edges):
            (x,y),(xx,yy)=edge.coords
            dx,dy=(xx-x)/edge.length,(yy-y)/edge.length
            for j in tree.query(edge,predicate='dwithin',distance=width):
                if j<=i:
                    continue
                other=edges[j]
                p,q=other.coords
                dot=(dx*(q[0]-p[0])+dy*(q[1]-p[1]))/other.length
                if dot>-.85:
                    continue
                s,t=sorted((dx*(px-x)+dy*(py-y) for px,py in (p,q)))
                a,b=max(s,0),min(t,edge.length)
                if b<=a:
                    continue
                for fraction in (.02,.5,.98):
                    pos=a+(b-a)*fraction
                    start=Point(x+pos*dx,y+pos*dy)
                    end=other.interpolate(other.project(start))
                    gap=start.distance(end)
                    if 1e-8<gap<width-1e-8:
                        cut=LineString([start,end])
                        if poly.covers(cut.interpolate(.5,normalized=True)) and cut.difference(poly).length<1e-7:
                            sections.append((i,j))
                            break
        # One pair of continuous boundary runs can span many CAD edges.
        pairs=set(sections)
        count=0
        while pairs:
            pending=[pairs.pop()]
            count+=1
            while pending:
                i,j=pending.pop()
                near={(i+a,j+b) for a in (-1,0,1) for b in (-1,0,1)} & pairs
                pairs-=near
                pending.extend(near)
        yield count
        sections.clear()


class Measurements:
    def __init__(self, board, board_spec, drc_errors=()):
        self.b=board
        self.spec=board_spec
        self.cache={}
        self.fanout_excluded={uid for kind,ids in drc_errors
                              if kind not in ('unconnected_items','dangling_track','dangling_via')
                              for uid in ids}
        self.ratio_counts=None

    def ratio(self,checks):
        self.ratio_counts=(sum(checks),len(checks))
        return 100*sum(checks)/len(checks) if checks else None

    def path(self,name):
        if name not in self.cache:
            p,q=self.spec['paths'][name]
            a,b=self.b.pin(p),self.b.pin(q)
            if a.GetNetname()!=b.GetNetname():
                raise Unverified(f"endpoints on different nets: {name}")
            g=self.b.graph(a.GetNetname())
            ns,es=g.path(('pad',a.m_Uuid.AsString()),('pad',b.m_Uuid.AsString()))
            # A unique electrical track path is required. Cycles give ambiguous delay.
            comp=g.component(ns[0])
            if sum(len(g.adj[n]) for n in comp)//2>=len(comp):
                raise Unverified(f"cyclic track graph: {name}")
            route=[]
            for u,i in zip(ns,es):
                e=g.edges[i]
                if e.geom is not None:
                    coords=list(e.geom.coords)
                    if dist(coords[-1],u[1:]) < dist(coords[0],u[1:]):
                        coords.reverse()
                    route.append((e,LineString(coords)))
            self.cache[name]=(g,ns,es,route)
        return self.cache[name]

    def delay(self,name):
        _,ns,_,route=self.path(name)
        m=self.spec['timing']
        speeds=m['mm_per_ps']
        if any(speeds[e.layer]<=0 for e,_ in route):
            raise ValueError('propagation speed must be positive')
        t=sum(e.length/speeds[e.layer] for e,_ in route)
        for i,n in enumerate(ns):
            if n[0]=='via':
                layers=[ns[i-1][0],ns[i+1][0]]
                t+=m['via_ps']['/'.join(sorted(layers))]
        if m['include_package']:
            t+=m['package_ps'][name]
        return t

    def reference_delay(self,names):
        if isinstance(names,str):
            return self.delay(names)
        if len(names)!=2:
            raise ValueError("differential reference requires two paths")
        return sum(self.delay(s) for s in names)/2

    def route_pieces(self,name):
        offset=0
        for e,l in self.path(name)[3]:
            for a,b in zip(l.coords,list(l.coords)[1:]):
                seg=LineString([a,b])
                if seg.length:
                    yield seg,e,offset
                    offset+=seg.length

    def parallel(self,r,mode):
        if mode in ('XT-L','BOL') and r['path']==r['other']:
            raise ValueError('inter-net coupling needs two distinct paths')
        src=list(self.route_pieces(r['path']))
        dst=list(self.route_pieces(r.get('other',r['path'])))
        tree=STRtree([seg for seg,_,_ in dst])
        spans=[]
        arm_pairs={}
        radius=r['distance_mm']+max((e.width for _,e,_ in src+dst),default=0)
        # UCL integrates the union of valid matched intervals along the P trace.
        if mode=='UCL-Max':
            radius+=r['tolerance_mm']
        for i,(a,ea,sa) in enumerate(src):
            for j in tree.query(a,predicate='dwithin',distance=radius):
                b,eb,sb=dst[j]
                if mode=='BOL':
                    if {ea.layer,eb.layer}!=set(r['layers']):
                        continue
                elif ea.layer!=eb.layer:
                    continue
                if mode=='SCV' and j<=i:
                    continue
                x,y=a.coords[0]
                dx,dy=(a.coords[-1][0]-x)/a.length,(a.coords[-1][1]-y)/a.length
                p,q=b.coords
                dot=(dx*(q[0]-p[0])+dy*(q[1]-p[1]))/b.length
                if mode=='SCV' and dot>=0:
                    continue
                if degrees(acos(min(1,abs(dot))))>r['angle_deg']:
                    continue
                lo,hi=sorted((dx*(px-x)+dy*(py-y) for px,py in b.coords))
                lo,hi=max(0,lo),min(a.length,hi)
                if hi<=lo:
                    continue
                # Signed lateral separation is affine over the projected interval.
                s0=dx*(p[0]-x)+dy*(p[1]-y)
                h0=dx*(p[1]-y)-dy*(p[0]-x)
                slope=(dx*(q[1]-p[1])-dy*(q[0]-p[0]))/(dot*b.length)
                mid=(ea.width+eb.width)/2 if mode!='BOL' else 0
                upper=r['distance_mm']+mid
                lower=0
                if mode=='UCL-Max':
                    lower=max(0,upper-r['tolerance_mm'])
                    upper+=r['tolerance_mm']
                cuts=[lo,hi]
                if abs(slope)>1e-12:
                    cuts+= [v for h in (-upper,-lower,lower,upper)
                            if lo<(v:=s0+(h-h0)/slope)<hi]
                for left,right in zip(sorted(cuts),sorted(cuts)[1:]):
                    h=abs(h0+slope*((left+right)/2-s0))
                    if lower<=h<=upper and (mode=='UCL-Max' or h<upper):
                        spans.append((sa+left,sa+right))
                        if mode=='SCV':
                            arm_pairs.setdefault((i,j),[]).append((sa+left,sa+right))
        merged=intervals(spans)
        if mode=='SCV':
            # Physical arm ids merge adjacent collinear CAD segments.
            arms=[]
            last=None
            for seg,e,s in src:
                a,b=seg.coords
                direction=((b[0]-a[0])/seg.length,(b[1]-a[1])/seg.length)
                key=(e.layer,round(direction[0],7),round(direction[1],7))
                arms.append((arms[-1] if arms else 0) + int(last!=key))
                last=key
            by_pair={}
            for (i,j),v in arm_pairs.items():
                by_pair.setdefault((arms[i],arms[j]),[]).extend(v)
            return sum(b-a>r['min_parallel_mm'] for v in by_pair.values() for a,b in intervals(v))
        if mode=='UCL-Max':
            total=sum(s.length for s,_,_ in src)
            gaps=[(a,b) for (_,a),(b,_) in zip([(0,0)]+merged,merged+[(total,total)])]
            return max((b-a for a,b in gaps),default=0)
        return max((b-a for a,b in merged),default=0)

    def measure(self,m,r):
        if 'net' in r and r['net'] not in self.b.measured_nets:
            raise Unverified(f"net outside extraction scope: {r['net']}")
        if m=='Esc-k':
            area=Polygon(r['boundary'])
            vals=[]
            for id in r['pins']:
                p=self.b.pin(id)
                g=self.b.graph(p.GetNetname())
                start=('pad',p.m_Uuid.AsString())
                seen={start}
                todo=[start]
                escaped=False
                while todo and not escaped:
                    for v,i in g.adj[todo.pop()]:
                        edge=g.edges[i]
                        if edge.uid in self.fanout_excluded:
                            continue
                        if edge.geom is not None and not area.covers(edge.geom):
                            escaped=True
                            break
                        if v not in seen:
                            seen.add(v)
                            todo.append(v)
                vals.append(escaped)
            return self.ratio(vals)
        if m=='Neck-L':
            longest=current=0
            prev=None
            for e,l in self.path(r['path'])[3]:
                if e.layer!=prev:
                    current=0
                prev=e.layer
                if e.width<r['nominal_mm'][e.layer]-1e-9:
                    if not Polygon(r['region']).covers(l):
                        raise InvalidRoute("narrow trace outside permitted region")
                    current+=e.length
                else:
                    current=0
                longest=max(longest,current)
            return longest
        if m in ('SPC','Ref-Max'):
            spans=[]
            for seg,e,s in self.route_pieces(r['path']):
                ref=r['reference'][e.layer]
                mask=self.b.copper(ref['net'],ref['layer'])
                if ref.get('allow'):
                    mask=mask.union(unary_union([Polygon(a) for a in ref['allow']]))
                for l in lines(seg.difference(mask)):
                    spans.append((e.layer,s+seg.project(Point(l.coords[0])),s+seg.project(Point(l.coords[-1]))))
            runs=[(a,b) for layer in {x[0] for x in spans} for a,b in intervals(
                [(min(lo,hi),max(lo,hi)) for ly,lo,hi in spans if ly==layer])]
            return len(runs) if m=='SPC' else max((b-a for a,b in runs),default=0)
        if m=='RVR':
            g,ns,_,_=self.path(r['path'])
            vals=[]
            for i,n in enumerate(ns):
                if n[0]!='via':
                    continue
                pair='/'.join(sorted([ns[i-1][0],ns[i+1][0]]))
                policy=r['transitions'][pair]
                if policy is None:
                    continue
                pos=g.vnodes[n]
                refs=policy['refs']
                if refs[0]['net']==refs[1]['net'] and refs[0]['net'] not in self.b.measured_nets:
                    raise Unverified(f"include {refs[0]['net']} in support_nets")
                def bonded(point,ref):
                    return self.b.copper(ref['net'],ref['layer']).covers(Point(point))
                candidates=[]
                if refs[0]['net']==refs[1]['net']:
                    for v in self.b.vias[refs[0]['net']]:
                        pt=xy(v.GetPosition())
                        if all(v.IsOnLayer(self.b.layer_id[z['layer']]) and bonded(pt,z) for z in refs):
                            candidates.append(pt)
                for pin1,pin2 in policy.get('capacitors',[]):
                    pads=[self.b.pin(pin1),self.b.pin(pin2)]
                    if all(p.GetNetname()==z['net'] and ((p.IsOnLayer(self.b.layer_id[z['layer']]) and bonded(xy(p.GetPosition()),z))
                           or any(v.IsOnLayer(self.b.layer_id[z['layer']]) and bonded(xy(v.GetPosition()),z)
                                  for v,_ in self.local_vias(p))) for p,z in zip(pads,refs)):
                        # Both terminals of the bridge must be local.
                        if max(dist(pos,xy(p.GetPosition())) for p in pads)<=r['radius_mm']:
                            candidates.append(pos)
                vals.append(any(dist(pos,pt)<=r['radius_mm'] for pt in candidates))
            return self.ratio(vals)
        if m in ('XT-L','BOL','UCL-Max','SCV'):
            return self.parallel(r,m)
        if m=='Pair-Skew':
            return abs(self.delay(r['path'])-self.delay(r['other']))
        if m in ('DQ-Mar','CA-Mar'):
            d=self.delay(r['path'])-self.reference_delay(r['ref'])
            lo,hi=r['window_ps']
            return min(d-lo,hi-d)
        if m in ('Topo-Pass','Stub-L'):
            return self.topology(r,m)
        if m=='V-Stub':
            values=[]
            for v in self.b.vias[r['net']]:
                uid=v.m_Uuid.AsString()
                g=self.b.graph(r['net'])
                ns=[a for a,_ in g.adj[('via',uid)] if len(g.adj[a])>1]
                if len(ns)<2:
                    raise Unverified(f"cannot identify signal layers for via {uid}")
                z=[r['z_mm'][a[0]] for a in ns]
                top,bot=r['z_mm'][self.b.board.GetLayerName(v.TopLayer())],r['z_mm'][self.b.board.GetLayerName(v.BottomLayer())]
                top,bot=r.get('barrel_mm',{}).get(uid,[top,bot])
                if not top<=min(z)<=max(z)<=bot:
                    raise ValueError('invalid conductive barrel or z coordinates')
                values.append(max(min(z)-top,bot-max(z)))
            return max(values,default=0)
        if m in ('Dec-L','Dec-Via'):
            return self.decoupling(r,m)
        if m=='Pwr-W':
            # Group physically contiguous narrow lines; zone widths are sampled
            # at the task's declared supply cross-sections (including voids).
            bad=[]
            for layer in self.b.layers:
                es=[e.geom for e in self.b.tracks[r['net']] if e.layer==layer and e.width<r['min_mm']]
                from shapely.ops import linemerge
                if es:
                    u=unary_union(es)
                    bad.extend(lines(linemerge(u) if u.geom_type=='MultiLineString' else u))
            count=len(bad)
            for q in r.get('cuts',[]):
                width=self.b.copper(r['net'],q['layer']).intersection(LineString(q['xy'])).length
                count+=width<q.get('min_mm',r['min_mm'])
            default_layers=[] if 'cuts' in r else self.b.layers
            for layer in r.get('scan_layers',default_layers):
                count+=sum(narrow_channels(self.b.copper(r['net'],layer),r['min_mm']))
            return count
        raise ValueError(f"unknown rule {m}")

    def topology(self,r,m):
        g,ns,es,_=self.path(r['backbone'])
        backbone={n:i for i,n in enumerate(ns)}
        indices=[]
        lengths=[]
        used=set(es)
        for pin in r['loads']:
            p=self.b.pin(pin)
            target=('pad',p.m_Uuid.AsString())
            branch,edges=g.path(target,ns[0])
            k=next(i for i,n in enumerate(branch) if n in backbone)
            indices.append(backbone[branch[k]])
            lengths.append(sum(g.edges[i].length for i in edges[:k]))
            used.update(edges[:k])
        if m=='Stub-L':
            return max(lengths,default=0)
        # Ignore zero-length contacts, but reject unused tracks / unexpected pads.
        comp=g.component(ns[0])
        pins=set(self.spec['paths'][r['backbone']])|set(r['loads'])
        allowed={self.b.pin(p).m_Uuid.AsString() for p in pins}
        ok=all(n[1] in allowed for n in comp if n[0]=='pad')
        ok &= all(i in used or g.edges[i].geom is None for n in comp for _,i in g.adj[n])
        if r['type']=='point':
            ok &= not r['loads']
        elif r['type']=='flyby':
            ok &= indices==sorted(set(indices))
        else:
            raise ValueError("topology type must be point or flyby")
        return 100*int(ok)

    def local_vias(self,p):
        import heapq
        g=self.b.graph(p.GetNetname())
        first=('pad',p.m_Uuid.AsString())
        best={first:0}
        q=[(0,first)]
        result={}
        while q:
            d,n=heapq.heappop(q)
            if d!=best[n]:
                continue
            for v,i in g.adj[n]:
                if v[0]=='pad' and v!=first:
                    continue
                nd=d+g.edges[i].length
                if v[0]=='via':
                    result[v[1]]=min(result.get(v[1],float('inf')),nd)
                elif nd<best.get(v,float('inf')):
                    best[v]=nd
                    heapq.heappush(q,(nd,v))
        return [(v,d) for v in self.b.vias[p.GetNetname()] if (d:=result.get(v.m_Uuid.AsString())) is not None]

    def decoupling(self,r,m):
        usage=Counter()
        selected=[]
        for cap in r['caps']:
            endpoints=[]
            for name in cap:
                if isinstance(name,dict) and m=='Dec-L':
                    length=sum(e.length for e,_ in self.path(name['path'])[3])
                    endpoints.append((length,set()))
                    continue
                pin=self.b.pin(name)
                candidates=self.local_vias(pin)
                required=r['planes'][pin.GetNetname()]
                candidates={v.m_Uuid.AsString():d for v,d in candidates
                            if v.IsOnLayer(self.b.layer_id[required]) and
                            self.b.copper(pin.GetNetname(),required).covers(Point(xy(v.GetPosition())))}
                if not candidates:
                    if m=='Dec-L':
                        raise InvalidRoute(f"{name}: no connected local via to required plane")
                    endpoints.append((0,set()))
                    continue
                d=min(candidates.values())
                ids={uid for uid,x in candidates.items() if abs(x-d)<1e-8}
                endpoints.append((d,ids))
            if endpoints:
                usage.update(set.union(*(ids for _,ids in endpoints)))
                selected.append(endpoints)
        if m=='Dec-L':
            return max((d for ends in selected for d,_ in ends),default=None)
        return self.ratio([all(any(usage[v]==1 for v in ids) for _,ids in ends) for ends in selected])


class InvalidRoute(ValueError):
    pass



