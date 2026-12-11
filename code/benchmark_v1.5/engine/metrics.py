"""One measurement per rule instance. All planar dimensions are mm."""
from collections import Counter
from math import acos, degrees, dist
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree
from board import Unverified, polyset, xy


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


def narrow_channels(copper, width, return_geoms=False):
    """Find sub-width throats bounded by opposing copper edges.

    Test transverse sections within the overlap of parallel-facing edges,
    including hole contours. Merge adjacent sections of one constriction.
    When return_geoms=True, yield a list of (min_gap_mm, throat_geometry) per polygon.
    """
    from shapely.geometry.polygon import orient
    sections=[]
    section_info={}
    polygons=[copper] if copper.geom_type=='Polygon' else list(getattr(copper,'geoms',[]))
    for poly in polygons:
        if poly.is_empty or poly.geom_type!='Polygon':
            continue
        poly=orient(poly,sign=1)
        edges=[]
        for ring in (poly.exterior,*poly.interiors):
            edges.extend(LineString([a,b]) for a,b in zip(ring.coords,list(ring.coords)[1:]) if a!=b)
        if not edges:
            yield [] if return_geoms else 0
            continue
        import numpy as np
        from shapely import prepare, covers, linestrings
        prepare(poly)
        arr=np.asarray(edges,dtype=object)
        tree=STRtree(arr)
        points=np.asarray([x.coords[:] for x in edges])
        start=points[:,0]
        delta=points[:,1]-start
        length=np.linalg.norm(delta,axis=1)
        unit=delta/length[:,None]
        dot=lambda u,v:np.einsum("ij,ij->i",u,v)
        for offset in range(0,len(edges),256):
            i,j=tree.query(arr[offset:offset+256],predicate="dwithin",distance=width)
            i=i+offset
            keep=(j>i)&(dot(unit[i],unit[j])<=-.85)
            i,j=i[keep],j[keep]
            u,v=unit[i],unit[j]
            s=dot(start[j]-start[i],u)
            t=s+dot(delta[j],u)
            a=np.maximum(0,np.minimum(s,t))
            b=np.minimum(length[i],np.maximum(s,t))
            keep=b>a
            i,j,a,b=i[keep],j[keep],a[keep],b[keep]
            active=np.ones(len(i),dtype=bool)
            for fraction in (.02,.5,.98):
                at=start[i]+(a+(b-a)*fraction)[:,None]*unit[i]
                pos=np.clip(dot(at-start[j],unit[j]),0,length[j])
                end=start[j]+pos[:,None]*unit[j]
                gap=np.linalg.norm(at-end,axis=1)
                ids=np.flatnonzero(active & (gap>1e-8) & (gap<width-1e-8))
                if not len(ids): continue
                cuts=linestrings(np.stack([at[ids],end[ids]],axis=1))
                # Entire cross-section must be conductive (including internal holes).
                mask=covers(poly,cuts)
                accepted=ids[mask]
                if return_geoms:
                    acc_cuts=cuts[mask]
                    for idx_a,cut_g in zip(accepted,acc_cuts):
                        key=(int(i[idx_a]),int(j[idx_a]))
                        sections.append(key)
                        gval=float(gap[idx_a])
                        prev=section_info.get(key)
                        if prev is None:
                            section_info[key]=[gval,[cut_g]]
                        else:
                            if gval<prev[0]:prev[0]=gval
                            prev[1].append(cut_g)
                else:
                    sections.extend(zip(i[accepted].tolist(),j[accepted].tolist()))
                    active[accepted]=False
        # One pair of continuous boundary runs can span many CAD edges.
        pairs=set(sections)
        if return_geoms:
            clusters=[]
            while pairs:
                seed=pairs.pop()
                pending=[seed]
                members=[seed]
                while pending:
                    ci,cj=pending.pop()
                    near={(ci+da,cj+db) for da in (-1,0,1) for db in (-1,0,1)} & pairs
                    pairs-=near
                    pending.extend(near)
                    members.extend(near)
                min_w=min(section_info[k][0] for k in members)
                geom=unary_union([cg for k in members for cg in section_info[k][1]])
                clusters.append((min_w,geom))
            yield clusters
            section_info.clear()
        else:
            count=0
            while pairs:
                pending=[pairs.pop()]
                count+=1
                while pending:
                    ci,cj=pending.pop()
                    near={(ci+da,cj+db) for da in (-1,0,1) for db in (-1,0,1)} & pairs
                    pairs-=near
                    pending.extend(near)
            yield count
        sections.clear()


class Measurements:
    def __init__(self, board, board_spec, drc_errors=(), initial=None):
        self.b=board
        self.initial=initial
        self.spec=board_spec
        self.cache={}
        self.via_cache={}
        self.ref_cache={}
        self.zone_masks={}
        self.piece_cache={}
        self.init_zone_channels={}
        from escape_geometry import copper_fault
        self.escape_components={}
        self.escape_detail={}
        self.fanout_excluded={uid for kind,ids in drc_errors
                              if copper_fault(kind)
                              for uid in ids}
        self.ratio_counts=None

    def ratio(self,checks):
        self.ratio_counts=(sum(checks),len(checks))
        return 100*sum(checks)/len(checks) if checks else None

    def path(self,name,recover=False):
        key=name
        if key not in self.cache:
            p,q=self.spec['paths'][name]
            a,b=self.b.pin(p),self.b.pin(q)
            if a.GetNetname()!=b.GetNetname():
                raise Unverified(f"endpoints on different nets: {name}")
            g=self.b.graph(a.GetNetname())
            try:
                ns,es=g.unique_path(('pad',a.m_Uuid.AsString()),('pad',b.m_Uuid.AsString()))
            except Unverified as exc:
                self.cache[key]=str(exc)
                raise
            route=[]
            for u,i in zip(ns,es):
                e=g.edges[i]
                if e.geom is not None:
                    coords=list(e.geom.coords)
                    if dist(coords[-1],u[1:3]) < dist(coords[0],u[1:3]):
                        coords.reverse()
                    route.append((e,LineString(coords)))
            self.cache[key]=(g,ns,es,route)
        result=self.cache[key]
        if isinstance(result,str):
            raise Unverified(result)
        return result

    def delay(self,name):
        model=self.spec['timing']
        series=model.get('series_paths',{}).get(name)
        if series is not None:
            segments=series.get('segments') if isinstance(series,dict) else None
            if (not isinstance(segments,(list,tuple)) or len(segments)!=2
                    or not all(isinstance(s,str) and s for s in segments)):
                raise Unverified(f"invalid composite timing path segments: {name}")
        else:
            segments=(name,)
        delay=sum(self.copper_delay(segment) for segment in segments)
        return delay+model['package_ps'][name] if model['include_package'] else delay

    def copper_delay(self,name):
        _,ns,_,route=self.path(name)
        m=self.spec['timing']
        speeds=m['mm_per_ps']
        if any(speeds[e.layer]<=0 for e,_ in route):
            raise ValueError('propagation speed must be positive')
        t=sum(e.length/speeds[e.layer] for e,_ in route)
        for i,n in enumerate(ns):
            if n[0]=='via':
                if ns[i-1][0]==ns[i+1][0]:
                    continue
                layers=[ns[i-1][0],ns[i+1][0]]
                t+=m['via_ps']['/'.join(sorted(layers))]
        return t

    def reference_delay(self,names):
        if isinstance(names,str):
            return self.delay(names)
        if len(names)!=2:
            raise ValueError("differential reference requires two paths")
        return sum(self.delay(s) for s in names)/2

    def route_pieces(self,name,recover=False):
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
            from escape_geometry import escape
            return escape(self,r)
        if m=='Neck-L':
            longest=current=0
            prev=None
            area=Polygon(r['region'])
            route=self.path(r['path'])[3]
            if r.get('start_pin'):
                pins=self.spec['paths'][r['path']]
                if pins[-1]==r['start_pin']:
                    route=[(e,LineString(list(l.coords)[::-1])) for e,l in reversed(route)]
                elif pins[0]!=r['start_pin']:
                    raise Unverified('fanout ball not an endpoint')
            for e,l in route:
                if e.layer!=prev:
                    current=0
                prev=e.layer
                length=e.length
                exits=not area.covers(l)
                if r.get('start_pin') and exits:
                    # Only the contiguous in-courtyard prefix from this ball.
                    if not area.covers(Point(l.coords[0])):break
                    outside=lines(l.difference(area))
                    first=min((min(l.project(Point(s.coords[0])),l.project(Point(s.coords[-1])))
                               for s in outside),default=l.length)
                    length*=first/l.length
                if e.width<r['nominal_mm'][e.layer]-1e-9:
                    if not r.get('start_pin') and exits:
                        raise InvalidRoute("narrow trace outside permitted region")
                    current+=length
                else:
                    current=0
                longest=max(longest,current)
                if r.get('start_pin') and exits:break
            return longest
        if m in ('SPC','Ref-Max'):
            from reference_geometry import reference_measure
            return reference_measure(self,r)[int(m=='Ref-Max')]
        if m=='RVR':
            g,ns,_,_=self.path(r['path'])
            vals=[]
            for i,n in enumerate(ns):
                if n[0]!='via':
                    continue
                if ns[i-1][0]==ns[i+1][0]:
                    continue
                pair='/'.join(sorted([ns[i-1][0],ns[i+1][0]]))
                policy=r['transitions'][pair]
                if policy is None:
                    continue
                pos=g.vnodes[n]
                refs=policy['refs']
                for z in refs:
                    if z['net'] not in self.b.measured_nets:
                        raise Unverified(f"include {z['net']} in support_nets")
                def via_bonded(v,ref):
                    lid=self.b.layer_id[ref['layer']]
                    return (v.IsOnLayer(lid) and
                            self.b.copper(ref['net'],ref['layer']).distance(Point(xy(v.GetPosition())))
                            <= (v.GetWidth(lid) if v.FlashLayer(lid) else v.GetDrillValue())/2e6+1e-6)
                def pad_bonded(p,ref):
                    lid=self.b.layer_id[ref['layer']]
                    return (p.IsOnLayer(lid) and
                            self.b.copper(ref['net'],ref['layer']).intersects(polyset(p.GetEffectivePolygon(lid))))
                candidates=[]
                if refs[0]['net']==refs[1]['net']:
                    for v in self.b.vias[refs[0]['net']]:
                        pt=xy(v.GetPosition())
                        if dist(pos,pt)<=r['radius_mm'] and all(via_bonded(v,z) for z in refs):
                            candidates.append(pt)
                for pin1,pin2 in policy.get('capacitors',[]):
                    pads=[self.b.pin(pin1),self.b.pin(pin2)]
                    if max(dist(pos,xy(p.GetPosition())) for p in pads)>r['radius_mm']:
                        continue
                    if all(p.GetNetname()==z['net'] and (pad_bonded(p,z)
                           or any(via_bonded(v,z) for v,d in self.local_vias(p) if d<=r['radius_mm']))
                           for p,z in zip(pads,refs)):
                        candidates.append(pos)
                vals.append(any(dist(pos,pt)<=r['radius_mm'] for pt in candidates))
            return self.ratio(vals)
        if m in ('XT-L','BOL','UCL-Max','SCV'):
            if m in ('SCV','UCL-Max'):
                from pair_geometry import measure
                return measure(self,r,m)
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
            from board import k
            values=[]
            for v in self.b.vias[r['net']]:
                if v.GetViaType()==k.VIATYPE_MICROVIA:continue
                uid=v.m_Uuid.AsString()
                g=self.b.graph(r['net'])
                ns=[a for a,_ in g.adj[('via',g.via_aliases[uid])] if len(g.adj[a])>1]
                if len(ns)<2:
                    raise Unverified(f"cannot identify signal layers for via {uid}")
                z=[r['z_mm'][a[0]] for a in ns]
                top,bot=r['z_mm'][self.b.board.GetLayerName(v.TopLayer())],r['z_mm'][self.b.board.GetLayerName(v.BottomLayer())]
                top,bot=sorted((top,bot))
                top,bot=r.get('barrel_mm',{}).get(uid,[top,bot])
                if not top<=min(z)<=max(z)<=bot:
                    raise ValueError('invalid conductive barrel or z coordinates')
                values.append(max(min(z)-top,bot-max(z)))
            return max(values,default=None)
        if m in ('Dec-L','Dec-Via'):
            return self.decoupling(r,m)
        if m=='Pwr-W':
            # Group physically contiguous narrow lines; zone widths are sampled
            # at the task's declared supply cross-sections (including voids).
            bad=[]
            for layer in self.b.layers:
                es=[e.geom for e in self.b.tracks[r['net']] if e.layer==layer and e.width<r['min_mm']-1e-9]
                if r.get('pad_fanin_mm'):
                    from power_v21 import fanin_lines
                    es=fanin_lines(self,r['net'],layer,es,r['pad_fanin_mm'])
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
                sub_cu=self.b.copper(r['net'],layer)
                if self.initial is None:
                    count+=sum(narrow_channels(sub_cu,r['min_mm']))
                else:
                    # Spatially match full throat spans one-to-one against the frozen refilled
                    # blank board so pre-existing fixed thermal spokes are not blamed on the
                    # router, while any new, extended, narrowed, split, or deleted island fails.
                    key=(r['net'],layer,r['min_mm'])
                    if key not in self.init_zone_channels:
                        init_cu=self.initial.copper(r['net'],layer)
                        init_list=[item for group in narrow_channels(init_cu,r['min_mm'],return_geoms=True) for item in group]
                        init_polys=[g for g in ([init_cu] if init_cu.geom_type=='Polygon' else getattr(init_cu,'geoms',[]))
                                    if g.geom_type=='Polygon' and not g.is_empty]
                        self.init_zone_channels[key]=(init_list,init_polys)
                    init_list,init_polys=self.init_zone_channels[key]
                    sub_list=[item for group in narrow_channels(sub_cu,r['min_mm'],return_geoms=True) for item in group]
                    sub_polys=[g for g in ([sub_cu] if sub_cu.geom_type=='Polygon' else getattr(sub_cu,'geoms',[]))
                               if g.geom_type=='Polygon' and not g.is_empty]
                    if len(sub_polys)>len(init_polys):
                        count+=(len(sub_polys)-len(init_polys))
                    for ipoly in init_polys:
                        if sub_cu.is_empty or not sub_cu.intersects(ipoly):
                            count+=1
                    if not init_list:
                        count+=len(sub_list)
                    else:
                        init_tree=STRtree([g for _,g in init_list])
                        used_init=set()
                        for w_sub,g_sub in sub_list:
                            near=init_tree.query(g_sub,predicate='dwithin',distance=0.06)
                            matched_idx=None
                            for idx in near:
                                idx=int(idx)
                                if idx in used_init:continue
                                w_init,g_init=init_list[idx]
                                if w_sub>=w_init-1e-4 and g_init.buffer(0.06).covers(g_sub):
                                    matched_idx=idx
                                    break
                            if matched_idx is not None:
                                used_init.add(matched_idx)
                            else:
                                count+=1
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
            branch,edges=g.unique_path(target,ns[0])
            k=next(i for i,n in enumerate(branch) if n in backbone)
            indices.append(backbone[branch[k]])
            lengths.append(sum(g.edges[i].length for i in edges[:k]))
            used.update(edges[:k])
        if m=='Stub-L':
            return max(lengths,default=0)
        # Ignore zero-length contacts and dead-end track tails whose FULL copper
        # geometry is strictly contained inside an allowed pad or traversed via copper
        # on the same layer; reject any protruding stub or unexpected pad.
        comp=g.component(ns[0])
        pins=set(self.spec['paths'][r['backbone']])|set(r['loads'])
        allowed={self.b.pin(p).m_Uuid.AsString() for p in pins}
        ok=all(n[1] in allowed for n in comp if n[0]=='pad')
        unused={i for n in comp for _,i in g.adj[n] if i not in used and g.edges[i].geom is not None}
        if unused:
            net_name=self.b.pin(next(iter(pins))).GetNetname()
            used_nodes=set(ns)
            for pin in r['loads']:
                p_obj=self.b.pin(pin)
                br,_=g.unique_path(('pad',p_obj.m_Uuid.AsString()),ns[0])
                kk=next(idx for idx,node in enumerate(br) if node in backbone)
                used_nodes.update(br[:kk+1])
            used_vias={n[1] for n in used_nodes if n[0]=='via'}
            via_by_alias={}
            for v in self.b.vias[net_name]:
                via_by_alias.setdefault(g.via_aliases.get(v.m_Uuid.AsString(),v.m_Uuid.AsString()),[]).append(v)
            copper_by_layer={}
            for i in unused:
                edge=g.edges[i]
                layer=edge.layer
                if layer not in copper_by_layer:
                    lid=self.b.layer_id[layer]
                    shapes=[]
                    for pid in allowed:
                        p_obj=self.b.route_items.get(pid)
                        if p_obj is not None and p_obj.IsOnLayer(lid):
                            sh=polyset(p_obj.GetEffectivePolygon(lid))
                            if not sh.is_empty:shapes.append(sh)
                    for vid in used_vias:
                        for v in via_by_alias.get(vid,()):
                            if v.IsOnLayer(lid) and v.FlashLayer(lid):
                                rad=v.GetWidth(lid)/2e6
                                if rad>0:
                                    shapes.append(Point(xy(v.GetPosition())).buffer(rad,quad_segs=32))
                    # Keep individual pad/via shapes separate (never unioned) with only fp tolerance
                    # so an unused track bridging pad+via or protruding even slightly is rejected.
                    copper_by_layer[layer]=[sh.buffer(1e-7) for sh in shapes]
                edge_cu=edge.geom.buffer(edge.width/2,quad_segs=16)
                if not any(sh.covers(edge_cu) for sh in copper_by_layer[layer]):
                    ok=False
                    break
        if r['type']=='point':
            ok &= not r['loads']
        elif r['type']=='flyby':
            ok &= indices==sorted(set(indices))
        else:
            raise ValueError("topology type must be point or flyby")
        return 100*int(ok)

    def local_vias(self,p):
        import heapq
        uid=p.m_Uuid.AsString()
        if uid in self.via_cache: return self.via_cache[uid]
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
        self.via_cache[uid]=[(v,d) for v in self.b.vias[p.GetNetname()]
                             if (d:=result.get(g.via_aliases.get(v.m_Uuid.AsString(),v.m_Uuid.AsString()))) is not None]

        return self.via_cache[uid]

    def decoupling(self,r,m):
        usage=Counter()
        selected=[]
        for cap in r['caps']:
            endpoints=[]
            for name in cap:
                plane=None
                if isinstance(name,dict) and 'pin' in name:
                    if 'direct_path' in name:
                        _,nodes,_,route=self.path(name['direct_path'])
                        if any(n[0]=='via' for n in nodes):
                            raise InvalidRoute("direct chip connection uses a via")
                        endpoints.append((sum(e.length for e,_ in route),None))
                        continue
                    plane=name['plane']
                    name=name['pin']
                if isinstance(name,dict) and m=='Dec-L':
                    length=sum(e.length for e,_ in self.path(name['path'])[3])
                    endpoints.append((length,set()))
                    continue
                pin=self.b.pin(name)
                candidates=self.local_vias(pin)
                required=plane or r['planes'][pin.GetNetname()]
                candidates={v.m_Uuid.AsString():d for v,d in candidates
                            if v.IsOnLayer(self.b.layer_id[required]) and
                            self.b.copper(pin.GetNetname(),required).distance(Point(xy(v.GetPosition())))<=v.GetWidth(self.b.layer_id[required])/2e6+1e-6}
                if not candidates:
                    if m=='Dec-L':
                        raise InvalidRoute(f"{name}: no connected local via to required plane")
                    endpoints.append((0,set()))
                    continue
                d=min(candidates.values())
                ids={uid for uid,x in candidates.items() if abs(x-d)<1e-8}
                endpoints.append((d,ids))
            if endpoints:
                usage.update(set().union(*(ids for _,ids in endpoints if ids is not None)))
                selected.append(endpoints)
        if m=='Dec-L':
            return max((d for ends in selected for d,_ in ends),default=None)
        return self.ratio([all(ids is None or any(usage[v]==1 for v in ids) for _,ids in ends) for ends in selected])


class InvalidRoute(ValueError):
    pass



