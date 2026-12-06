"""Power fan-in geometry and measured decoupling endpoints for v2.1."""
from collections import Counter
from heapq import heappush,heappop
from math import dist
import re
from shapely.geometry import Point
from shapely import STRtree
from shapely.ops import unary_union
from board import k,xy,Unverified


def chip(ref,spec):
    return bool(re.match(r"^(?:U|IC|CPU|FPGA|SOC)\d",ref,re.I) or ref in spec.get('auto_detection',{}).get('bga',{}))


def fanin_lines(engine,net,layer,edges,radius):
    if not edges:return []
    from metrics import lines
    lid=engine.b.layer_id[layer]
    disks=[Point(xy(p.GetPosition())).buffer(radius,quad_segs=64) for p in engine.b.pads[net]
           if p.IsOnLayer(lid) and (chip(p.GetParentFootprint().GetReference(),engine.spec) or
                                    re.fullmatch(r"C\d+[A-Z]?",p.GetParentFootprint().GetReference(),re.I))]
    if not disks:return edges
    tree=STRtree(disks)
    out=[]
    for edge in edges:
        near=tree.query(edge,predicate="intersects")
        out.extend(lines(edge.difference(unary_union([disks[i] for i in near]))) if len(near) else [edge])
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
    def landing(v,net,layer):
        key=v.m_Uuid.AsString(),layer
        if key not in landings:
            pt=Point(xy(v.GetPosition()))
            planes=[l for l,lid in b.layer_id.items() if l!=layer and v.IsOnLayer(lid) and
                    b.copper(net,l).distance(pt)<=v.GetWidth(lid)/2e6+1e-6]
            # A routed feeder on another layer is also an electrical via target.
            # Never count a barrel that has no exit connection.
            g=b.graph(net)
            exits=[node[0] for node,_ in g.adj[('via',key[0])] if node[0]!=layer and
                   any(g.edges[ix].geom is not None for _,ix in g.adj[node])]
            landings[key]=[(l,"plane") for l in planes] or [(l,"track") for l in exits]
        return landings[key]

    def endpoint(p):
        uid=p.m_Uuid.AsString();net=p.GetNetname()
        # PAD.GetLayer() can return F.Cu for B-side SMD pads. Its copper LSET
        # is authoritative; the footprint side disambiguates multilayer pads.
        lids=list(p.GetLayerSet().CuStack())
        side=p.GetParentFootprint().GetLayer()
        layer=b.board.GetLayerName(side if side in lids else lids[0])
        pin=p.GetParentFootprint().GetReference()+"."+p.GetNumber()
        base=dict(pin=pin,net=net,layer=layer,xy=xy(p.GetPosition()))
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
        degree.update(set(power.get("all_vias",[]))|set(ground.get("all_vias",[])))
        caps.append(dict(cap=cap,power=power,ground=ground))
    for cap in caps:
        p,g=cap['power'],cap['ground']
        status=[e['status'] for e in (p,g)]
        cap['status']='OPEN' if 'OPEN' in status else 'unverified' if 'unverified' in status else 'measured'
        if cap['status']=="measured":
            dedicated=lambda e:any(degree[v]==1 for v in e['via_choices'])
            cap['dedicated']=(p['has_direct'] or dedicated(p)) and dedicated(g)
    engine.cap_measurements=caps
    return caps


def dec_result(engine,m):
    caps=measure_caps(engine)
    opens=sum(c['status']=='OPEN' for c in caps);unknown=sum(c['status']=='unverified' for c in caps)
    counted=len(caps)-unknown
    lengths=[end['length_mm'] for c in caps for end in (c['power'],c['ground']) if end['status']=='measured']
    passes=sum(c.get('dedicated',False) for c in caps)
    details=dict(open_caps=opens,unknown_caps=unknown,measured_ends=len(lengths),coverage_units=[counted,len(caps)])
    if m=="Dec-L":
        details['capacitors']=caps
        return max(lengths,default=None),details
    engine.ratio_counts=(passes,counted)
    return (100*passes/counted if counted else None),details
