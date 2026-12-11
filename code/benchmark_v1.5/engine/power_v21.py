"""Power fan-in geometry and measured decoupling endpoints for v2.1."""
from collections import Counter, deque
from heapq import heappush,heappop
from math import dist
import re
from shapely.geometry import Point, LineString, box
from shapely import STRtree, prepare
from shapely.ops import unary_union, linemerge
from board import k,xy,polyset,Unverified


def chip(ref,spec):
    return bool(re.match(r"^(?:U|IC|CPU|FPGA|SOC)\d",ref,re.I) or ref in spec.get('auto_detection',{}).get('bga',{}))


def fanin_lines(engine,net,layer,edges,radius):
    """Exempt only the bounded pad_fanin_mm prefix of narrow runs that actually touch an eligible pad."""
    if not edges:return []
    from metrics import lines
    lid=engine.b.layer_id[layer]
    pad_items=[]
    for p in engine.b.pads[net]:
        if not p.IsOnLayer(lid):continue
        ref=p.GetParentFootprint().GetReference()
        if not (chip(ref,engine.spec) or re.fullmatch(r"C\d+[A-Z]?",ref,re.I)):continue
        poly=polyset(p.GetEffectivePolygon(lid)) if hasattr(p,'GetEffectivePolygon') else Point(xy(p.GetPosition())).buffer(.05)
        if poly.is_empty:poly=Point(xy(p.GetPosition())).buffer(.05)
        disk=Point(xy(p.GetPosition())).buffer(radius,quad_segs=64)
        pad_items.append((poly,disk))
    if not pad_items:return edges
    # Merge contiguous narrow track edges into physical runs so an unrelated
    # skinny through-route merely passing near a pad is NEVER exempted.
    merged_u=unary_union(edges)
    runs=lines(linemerge(merged_u) if merged_u.geom_type=='MultiLineString' else merged_u)
    poly_tree=STRtree([p for p,_ in pad_items])
    out=[]
    for run in runs:
        touching=poly_tree.query(run,predicate="dwithin",distance=1e-4)
        if len(touching):
            exempt=unary_union([pad_items[i][1] for i in touching])
            out.extend(lines(run.difference(exempt)))
        else:
            out.append(run)
    return out


def capacitor_scope(engine):
    b=engine.b;spec=engine.spec
    power=set(spec["auto_detection"]["power_nets"]);ground=set(spec["auto_detection"]["ground_nets"])
    fps=list(b.board.GetFootprints());boxes=[f.GetBoundingBox(False) for f in fps if chip(f.GetReference(),spec)]
    radius=spec.get("dec_ic_proximity_mm",5)*1e6
    for f in sorted(fps,key=lambda f:f.GetReference()):
        if not re.fullmatch(r"C\d+[A-Z]?",f.GetReference(),re.I):continue
        ps=list(f.Pads())
        if len(ps)!=2 or any(p.GetAttribute()!=k.PAD_ATTRIB_SMD for p in ps):continue
        a=[p for p in ps if p.GetNetname() in power];b0=[p for p in ps if p.GetNetname() in ground]
        if len(a)!=1 or len(b0)!=1:continue
        x=sum(p.GetPosition().x for p in ps)/2;y=sum(p.GetPosition().y for p in ps)/2
        if any(dist((x,y),(min(max(x,t.GetLeft()),t.GetRight()),min(max(y,t.GetTop()),t.GetBottom())))<=radius for t in boxes):
            yield f.GetReference(),a[0],b0[0]


def measure_caps(engine):
    if hasattr(engine,"cap_measurements"):return engine.cap_measurements
    b=engine.b;via_maps={};landings={};native={};target_exists={}
    prep_copper={}
    def copper_prep(net,layer):
        ck=(net,layer)
        if ck not in prep_copper:
            cu=b.copper(net,layer)
            if not cu.is_empty:
                prepare(cu)
            prep_copper[ck]=cu
        return prep_copper[ck]

    def landing(v,net,layer):
        key=v.m_Uuid.AsString(),layer
        if key not in landings:
            pt=Point(xy(v.GetPosition()))
            planes=[l for l,lid in b.layer_id.items() if l!=layer and v.IsOnLayer(lid) and
                    copper_prep(net,l).distance(pt)<=(v.GetWidth(lid) if v.FlashLayer(lid) else v.GetDrillValue())/2e6+1e-6]
            if planes:
                landings[key]=[(l,"plane") for l in planes]
                return landings[key]
            # A routed feeder on another layer qualifies ONLY if it reaches a verified
            # rail target (plane or chip/power terminal), never a dangling stub track.
            g=b.graph(net)
            canonical=g.via_aliases.get(key[0],key[0])
            if net not in via_maps:via_maps[net]={vi.m_Uuid.AsString():vi for vi in b.vias[net]}
            exits=[]
            for node,_ in g.adj[('via',canonical)]:
                if node[0]==layer:continue
                other_edges=[g.edges[ix] for _,ix in g.adj[node] if g.edges[ix].geom is not None]
                if not other_edges:continue
                # BFS from this other-layer exit without returning through start via or start layer.
                seen={('via',canonical),node}
                q=deque([node])
                reached=False
                while q and not reached:
                    cur=q.popleft()
                    if cur[0]=='pad':
                        pname=b.pad_ids[cur[1]][0]
                        pref=pname.rsplit('.',1)[0]
                        if chip(pref,engine.spec) or not re.fullmatch(r"C\d+[A-Z]?",pref,re.I):
                            reached=True
                            break
                    elif cur[0]=='via':
                        vv=via_maps[net].get(cur[1])
                        if vv is not None:
                            vpt=Point(xy(vv.GetPosition()))
                            for ll,llid in b.layer_id.items():
                                if ll!=layer and vv.IsOnLayer(llid):
                                    vrad=(vv.GetWidth(llid) if vv.FlashLayer(llid) else vv.GetDrillValue())/2e6
                                    if copper_prep(net,ll).distance(vpt)<=vrad+1e-6:
                                        reached=True
                                        break
                    elif cur[0] in b.layer_id and cur[0]!=layer:
                        if copper_prep(net,cur[0]).distance(Point(cur[1:3]))<=1e-4:
                            reached=True
                            break
                    for nxt,ix in g.adj[cur]:
                        if nxt in seen or nxt[0]==layer:continue
                        seen.add(nxt)
                        q.append(nxt)
                if reached:
                    exits.append(node[0])
            landings[key]=[(l,"track") for l in exits]
        return landings[key]

    def pour_path_distance(island, island_buf, a_xy, a_poly, b_xy, b_poly, max_bound=float('inf')):
        """Return exact copper-covered shortest path distance inside island (never cutting across a void)."""
        euclid=dist(a_xy,b_xy)
        if euclid>max_bound+1e-6:
            return None
        chord=LineString([a_xy,b_xy])
        if island_buf.covers(chord):
            return euclid
        # Clip island to local window FIRST before union/buffer so huge board pours stay <1ms.
        minx=min(a_xy[0],b_xy[0])-3.0;miny=min(a_xy[1],b_xy[1])-3.0
        maxx=max(a_xy[0],b_xy[0])+3.0;maxy=max(a_xy[1],b_xy[1])+3.0
        win=box(minx,miny,maxx,maxy)
        local_isl=island.intersection(win)
        if local_isl.is_empty:return None
        cu=unary_union([local_isl,a_poly,b_poly]).buffer(1e-4)
        prepare(cu)
        if cu.covers(chord):
            return euclid
        # Straight chord crosses a void (e.g. U-shaped slot): compute shortest in-island path
        # via visibility graph on polygon boundary vertices within the local window.
        clipped=cu
        if clipped.is_empty:return None
        polys=[clipped] if clipped.geom_type=='Polygon' else [g for g in getattr(clipped,'geoms',[]) if g.geom_type=='Polygon']
        # Find the single connected component containing both endpoints.
        pa,pb=Point(a_xy),Point(b_xy)
        comp=next((pg for pg in polys if pg.covers(pa) and pg.covers(pb)),None)
        if comp is None:return None
        verts=[a_xy,b_xy]
        raw_pts=[]
        for ring in [comp.exterior,*comp.interiors]:
            for pt in list(ring.coords)[:-1]:
                raw_pts.append((float(pt[0]),float(pt[1])))
        if len(raw_pts)>64:
            simp=comp.simplify(0.05,preserve_topology=True)
            raw_pts=[]
            for ring in [simp.exterior,*simp.interiors]:
                for pt in list(ring.coords)[:-1]:
                    raw_pts.append((float(pt[0]),float(pt[1])))
        if len(raw_pts)>80:
            return None
        prepare(comp)
        verts.extend(raw_pts)
        n=len(verts)
        pq=[(0.0,0)]
        best_d={0:0.0}
        while pq:
            cd,u=heappop(pq)
            if cd!=best_d.get(u):continue
            if cd>max_bound+1e-6:return None
            if u==1:return cd
            ux,uy=verts[u]
            for v in range(n):
                if v==u:continue
                nd=cd+dist((ux,uy),verts[v])
                if nd>=best_d.get(v,float('inf')) or nd>max_bound+1e-6:continue
                if comp.covers(LineString([(ux,uy),verts[v]])):
                    best_d[v]=nd
                    heappush(pq,(nd,v))
        return None

    pour_islands={}
    def zone_island_for(net,layer,pad_poly):
        zkey=(net,layer)
        if zkey not in pour_islands:
            cu=b.copper(net,layer)
            polys=[cu] if cu.geom_type=='Polygon' and not cu.is_empty else [
                g for g in getattr(cu,'geoms',[]) if g.geom_type=='Polygon' and not g.is_empty]
            out=[]
            for pg in polys:
                buf=pg.buffer(1e-4)
                prepare(pg);prepare(buf)
                out.append((pg,buf))
            pour_islands[zkey]=out
        for poly,buf in pour_islands[zkey]:
            if poly.distance(pad_poly)<=1e-4:
                return poly,buf
        return None,None

    def endpoint(p):
        uid=p.m_Uuid.AsString();net=p.GetNetname()
        # PAD.GetLayer() can return F.Cu for B-side SMD pads. Its copper LSET
        # is authoritative; the footprint side disambiguates multilayer pads.
        lids=list(p.GetLayerSet().CuStack())
        pin=p.GetParentFootprint().GetReference()+"."+p.GetNumber()
        if not lids:
            return dict(pin=pin,net=net,layer=None,xy=xy(p.GetPosition()),
                        status="unverified",reason="pad has no copper layers")
        side=p.GetParentFootprint().GetLayer()
        layer=b.board.GetLayerName(side if side in lids else lids[0])
        lid=b.layer_id[layer]
        pad_xy=xy(p.GetPosition())
        base=dict(pin=pin,net=net,layer=layer,xy=pad_xy)
        g=b.graph(net);start=('pad',uid);queue=[(0.,start)];best={start:0.}
        vias={};direct=[]
        if net not in via_maps:via_maps[net]={v.m_Uuid.AsString():v for v in b.vias[net]}
        while queue:
            d,u=heappop(queue)
            if d!=best[u]:continue
            for nxt,ix in g.adj[u]:
                nd=d+g.edges[ix].length
                if nd>=best.get(nxt,float("inf")):continue
                best[nxt]=nd
                if nxt[0]=='via':
                    v=via_maps[net][nxt[1]]
                    ls=landing(v,net,layer)
                    if ls:vias[nxt[1]]=(nd,ls)
                elif nxt[0]=='pad':
                    name=b.pad_ids[nxt[1]][0]
                    if chip(name.rsplit('.',1)[0],engine.spec):direct.append((nd,name))
                elif nxt[0]==layer:
                    heappush(queue,(nd,nxt))
        # Also credit genuine post-fill same-layer copper pour connectivity:
        # measure actual physical distance within the connected pour island to
        # the nearest valid landing via or same-layer IC pad (NEVER automatic 0 mm).
        pad_poly=polyset(p.GetEffectivePolygon(lid)) if hasattr(p,'GetEffectivePolygon') else Point(pad_xy)
        if pad_poly.is_empty:pad_poly=Point(pad_xy)
        island,island_buf=zone_island_for(net,layer,pad_poly)
        if island is not None:
            # Sort candidates by Euclidean distance ascending and early-break once
            # Euclidean distance exceeds the best verified via/direct distance (triangle inequality).
            best_via_d=min((vd for vd,_ in vias.values()),default=float('inf'))
            via_cands=[]
            for v in b.vias[net]:
                if not v.IsOnLayer(lid):continue
                vpos=xy(v.GetPosition())
                via_cands.append((dist(pad_xy,vpos),vpos,v))
            via_cands.sort(key=lambda t:t[0])
            for euclid,vpos,v in via_cands:
                if euclid>best_via_d+1e-6:break
                vr=(v.GetWidth(lid) if v.FlashLayer(lid) else v.GetDrillValue())/2e6
                if island.distance(Point(vpos))<=vr+1e-4:
                    ls=landing(v,net,layer)
                    if ls:
                        vpoly=Point(vpos).buffer(max(vr,1e-4),quad_segs=16)
                        d_pour=pour_path_distance(island,island_buf,pad_xy,pad_poly,vpos,vpoly,max_bound=best_via_d)
                        if d_pour is not None:
                            vid=g.via_aliases.get(v.m_Uuid.AsString(),v.m_Uuid.AsString())
                            if vid not in vias or d_pour<vias[vid][0]:
                                vias[vid]=(d_pour,ls)
                            if d_pour<best_via_d:
                                best_via_d=d_pour
            best_dir_d=min([d for d,_ in direct]+[best_via_d],default=float('inf'))
            pad_cands=[]
            for q in b.pads[net]:
                if q.m_Uuid.AsString()==uid or not q.IsOnLayer(lid):continue
                qref=q.GetParentFootprint().GetReference()
                if not chip(qref,engine.spec):continue
                qxy=xy(q.GetPosition())
                pad_cands.append((dist(pad_xy,qxy),qxy,qref,q))
            pad_cands.sort(key=lambda t:t[0])
            for euclid,qxy,qref,q in pad_cands:
                if euclid>best_dir_d+1e-6:break
                qpoly=polyset(q.GetEffectivePolygon(lid)) if hasattr(q,'GetEffectivePolygon') else Point(qxy)
                if not qpoly.is_empty and island.distance(qpoly)<=1e-4:
                    d_pour=pour_path_distance(island,island_buf,pad_xy,pad_poly,qxy,qpoly,max_bound=best_dir_d)
                    if d_pour is not None:
                        direct.append((d_pour,qref+"."+q.GetNumber()))
                        if d_pour<best_dir_d:
                            best_dir_d=d_pour
        choices=[(d,"direct",name,None) for d,name in direct]+[(d,"via_"+ls[0][1],vid,ls[0][0]) for vid,(d,ls) in vias.items()]
        if choices:
            d,method,to,plane=min(choices)
            nearest=min((x[0] for x in vias.values()),default=None)
            return dict(base,status="measured",length_mm=d,method=method,target=to,plane=plane,
                        has_direct=bool(direct),
                        via_choices=sorted(v for v,(vd,_) in vias.items() if abs(vd-nearest)<1e-8),
                        all_vias=sorted(vias))
        # A missing centreline is not proof of an open. KiCad can also connect
        # a pad through a pour, an offset contact, or a chain of other terminals.
        if int(k.GetMajorMinorVersion().split('.')[0])<10:
            return dict(base,status="unverified",reason="native component check requires KiCad 10")
        if (uid,layer) not in native:
            items=[i for i in b.board.GetConnectivity().GetConnectedItems(p) if i.GetNetCode()==p.GetNetCode()]
            reachable=any(isinstance(i,k.ZONE) or (isinstance(i,k.PAD) and chip(i.GetParentFootprint().GetReference(),engine.spec))
                          or (isinstance(i,k.PCB_VIA) and bool(landing(i,net,layer))) for i in items)
            for i in items:
                if isinstance(i,k.PAD):native[i.m_Uuid.AsString(),layer]=reachable
        if (net,layer) not in target_exists:
            target_exists[net,layer]=(any(chip(q.GetParentFootprint().GetReference(),engine.spec) for q in b.pads[net])
                                      or any(landing(v,net,layer) for v in b.vias[net]))
        if not target_exists[net,layer]:return dict(base,status="unverified",reason="no identifiable terminal on rail")
        if native.get((uid,layer),False):return dict(base,status="unverified",reason="electrically connected; local centreline undetermined")
        return dict(base,status="OPEN",reason="native component disconnected from the identified target")
    caps=[]
    degree=Counter()
    for cap,a,g in capacitor_scope(engine):
        power,ground=endpoint(a),endpoint(g)
        used_vias=set()
        if power.get("status")=="measured" and power.get("method")!="direct":
            used_vias.update(power.get("via_choices",[]))
        if ground.get("status")=="measured":
            used_vias.update(ground.get("via_choices",[]))
        degree.update(used_vias)
        caps.append(dict(cap=cap,power=power,ground=ground))
    for cap in caps:
        p,g=cap['power'],cap['ground']
        status=[e['status'] for e in (p,g)]
        cap['status']='OPEN' if 'OPEN' in status else 'unverified' if 'unverified' in status else 'measured'
        if cap['status']=="measured":
            dedicated=lambda e:any(degree[v]==1 for v in e['via_choices'])
            cap['dedicated']=(p.get('method')=='direct' or dedicated(p)) and dedicated(g)
    engine.cap_measurements=caps
    return caps


def dec_result(engine,m,limit=None):
    caps=measure_caps(engine)
    opens=sum(c['status']=='OPEN' for c in caps);unknown=sum(c['status']=='unverified' for c in caps)
    counted=len(caps)-unknown
    total=len(caps)
    lengths=[end['length_mm'] for c in caps for end in (c['power'],c['ground']) if end['status']=='measured']
    passes=sum(c.get('dedicated',False) for c in caps)
    details=dict(open_caps=opens,unknown_caps=unknown,measured_ends=len(lengths),
                 total_caps=total,coverage_units=[counted,total])
    if m=="Dec-L":
        lim=limit if limit is not None else 1.5
        caps_passing=sum(1 for c in caps if c['status']=='measured'
                         and c['power']['length_mm']<=lim+1e-9 and c['ground']['length_mm']<=lim+1e-9)
        details['caps_passing']=caps_passing
        details['capacitors']=caps
        return max(lengths,default=None),details
    # Frozen denominator: NEVER drop unverified/open caps from Dec-Via %, so turning
    # a shared-via failure into unverified cannot improve the score.
    engine.ratio_counts=(passes,total)
    return (100*passes/total if total else None),details
