"""Direct KiCad measurements. The only numeric observations come from the current canonical copper."""
from common17 import *
import tof_dq
from board import k,xy,polyset,Unverified,CyclicPath
from copy import copy
from design17 import core_obj
import multipath
from coupling import ucl,exposures
from shapely import STRtree
from shapely.geometry import Point,LineString,Polygon
from micro_gaps import micro_measure
from escape_geometry import escape,copper_fault
from native17 import uncoupled_probe
class Measures:
    def __init__(self,b,spec,errors):
        self.b=b;self.spec=spec
        self.traces={};self.summary={};self.parts_cache={}
        self.ambiguous={};self.options={}
        self.micro_planes={};self.micro_cache={}
        self.fanout_excluded={u for issue,ids in errors if copper_fault(issue) for u in ids}
        self.escape_components={}
        self.layer_idx={ly:i for i,ly in enumerate(b.layers)}
        self.p0=spec['scales']['p0']
        self.byvia=defaultdict(set)
        self.dq_model=tof_dq.model_for(spec)
        self.dq_paths={pid for r in spec['B'] if self.dq_model and tof_dq.is_dq(r) for pid in r['paths']}
    def ratio(self,checks):
        return 100*sum(checks)/len(checks) if checks else None
    def path(self,pid):
        if pid not in self.traces:
            rec=self.spec['paths'][pid]
            a,z=[self.b.pin(i) for i in rec['pins']]
            net=rec['net'];g=self.b.graph(net)
            start,end=('pad',a.m_Uuid.AsString()),('pad',z.m_Uuid.AsString())
            try:
                ns,es=g.unique_path(start,end)
            except Unverified as exc:
                if isinstance(exc,CyclicPath):
                    self.ambiguous[pid]=g,start,end
                self.traces[pid]=str(exc)
                self.summary[pid]=dict(net=net,pins=rec['pins'],error=str(exc))
                raise
            route=self.oriented(g,ns,es)
            layers=defaultdict(float);transitions=[]
            for edge,_ in route:layers[edge.layer]+=edge.length
            for j,v in enumerate(ns):
                if v[0]=='via' and ns[j-1][0]!=ns[j+1][0]:
                    u,w=ns[j-1][0],ns[j+1][0]
                    transitions.append([u,w,v[1]])
                    self.byvia[net,v[1],*sorted([u,w])].add(pid)
            planar=math.fsum(layers.values())
            hops=sum(abs(self.layer_idx[u]-self.layer_idx[w]) for u,w,_ in transitions)
            length=planar+self.p0*hops/(len(self.b.layers)-1)
            self.traces[pid]=g,ns,es,route
            self.summary[pid]=dict(net=net,pins=rec['pins'],error=None,layers_mm=dict(layers),
                                  transitions=transitions,planar_mm=planar,eq_mm=length)
            trimmed=math.fsum(edge.trimmed for edge,_ in route)
            if trimmed:self.summary[pid]['own_copper_mm']=trimmed
            if pid in self.dq_paths:
                self.summary[pid]['dq_segments']=[[e.layer,e.length,e.width] for e,_ in route]
        result=self.traces[pid]
        if isinstance(result,str):raise Unverified(result)
        return result
    @staticmethod
    def oriented(g,ns,es):
        route=[]
        for node,idx in zip(ns,es):
            edge=g.edges[idx]
            if edge.geom is None:continue
            coords=list(edge.geom.coords)
            if math.dist(coords[-1],node[1:3])<math.dist(coords[0],node[1:3]):coords.reverse()
            route.append((edge,LineString(coords)))
        return route

    def choices(self,pid):
        if pid not in self.ambiguous:
            return [(self.path(pid),self.summary[pid])]
        if pid not in self.options:
            g,a,z=self.ambiguous[pid]
            proof=multipath.witness(g,a,z)
            rec=self.summary[pid]
            rec['route_graph']=proof
            try:
                ways=multipath.routes(proof)
            except multipath.Limit as exc:
                rec['limit']=str(exc)
                raise
            require(len(ways)>1,'cycle without alternatives')
            rec['route_count']=len(ways)
            self.options[pid]=[((g,ns,es,self.oriented(g,ns,es)),
                                multipath.path_summary(proof,ns,es,rec,self.spec['scales']))
                               for ns,es in ways]
        return self.options[pid]

    def measure_rule(self,track,r,readings):
        """Use the original metric on each combination, without changing the shared path cache."""
        ids=r['paths']
        if track!='B' or not core_obj(r) or r['m'] not in multipath.METRICS:
            return self.observe(track,r,readings)
        for pid in ids:
            if pid not in self.traces:
                try:self.path(pid)
                except Unverified:pass
        if not any(pid in self.ambiguous for pid in ids):
            return self.observe(track,r,readings)
        try:
            for pid in ids:
                if pid not in self.ambiguous:self.path(pid)
                elif 'limit' in self.summary[pid]:raise Unverified(self.summary[pid]['limit'])
            groups=[self.choices(pid) for pid in ids]
            counts=[len(g) for g in groups]
            cases=[]
            for selection in multipath.selections(counts):
                # The copper and plane indexes are immutable. Part and gap caches
                # are keyed by path ID and must never leak between alternatives.
                view=copy(self)
                view.traces={};view.summary={};view.parts_cache={};view.micro_cache={}
                for pid,group,i in zip(ids,groups,selection):
                    view.traces[pid],view.summary[pid]=group[i]
                value,details=view.observe(track,r,readings)
                cases.append(dict(value=value,details=details))
            return multipath.aggregate(r,counts,cases)
        except multipath.Limit as exc:
            raise Unverified(str(exc)) from exc
    def parts(self,pid):
        if pid in self.parts_cache:return self.parts_cache[pid]
        out=[];station=0.
        for e,line in self.path(pid)[3]:
            xy0=list(line.coords)
            if not line.length:continue
            for a,b in zip(xy0,xy0[1:]):
                length=math.dist(a,b)*e.length/line.length
                if length>1e-10:out.append((e.layer,a,b,e.width,station,length))
                station+=length
        self.parts_cache[pid]=out
        return out
    def eq(self,pid):
        self.path(pid)
        return self.summary[pid]['eq_mm']
    def neck(self,r):
        k=r['paths'][0]
        box=Polygon(self.spec['neck_regions'][r['start'].rsplit('.',1)[0]])
        backward=self.spec['paths'][k]['pins'][-1]==r['start']
        route=self.path(k)[3]
        deficit=length=current=worst=0.;prev=None
        for edge,seg in (reversed(route) if backward else route):
            if backward:seg=LineString(list(seg.coords)[::-1])
            if edge.layer!=prev:current=0.
            prev=edge.layer
            if not box.covers(Point(seg.coords[0])):break
            L=edge.length
            leaves=not box.covers(seg)
            if leaves and seg.length:
                from shapely import get_coordinates
                coords=get_coordinates(seg.difference(box))
                if len(coords):L*=min(seg.project(Point(q)) for q in coords)/seg.length
            target=r['width'][edge.layer] if type(r['width'])==dict else r['width']
            deficit+=L*max(0.,1-edge.width/target);length+=L
            current=current+L if edge.width<target-1e-9 else 0.
            worst=max(worst,current)
            if leaves:break
        if length<1e-9:raise Unverified('no planar fanout prefix')
        return dict(x=deficit,prefix_mm=length,longest_narrow_mm=worst)
    def timing(self,k,model):
        self.path(k)
        item=self.summary[k]
        profile=model['profiles'].get(model['nets'].get(item['net']))
        if not profile or not item['layers_mm']:raise Unverified('no approved propagation profile')
        if not set(item['layers_mm'])<=profile['layers'].keys():raise Unverified('missing layer rate')
        lines=math.fsum(v*profile['layers'][l] for l,v in item['layers_mm'].items())
        span=math.fsum(abs(model['z'][u]-model['z'][v]) for u,v,_ in item['transitions'])
        packages=[model['pkg_ps'][pin] for pin in item['pins'] if pin in model['pkg_ps']]
        if not packages:raise Unverified('package flight time unknown')
        return lines+profile['via']*span+sum(packages)
    def observe(self,track,r,readings):
        ids=r['paths'];metric=r['m']
        if track=='A':
            kind=r['definition']
            if kind=='native_KiCad10_context_max':
                vals=readings.get(r['net'])
                if not vals:raise Unverified('no native uncoupled witness')
                return max(vals),dict(contexts=vals,display_halfwidth=.00005)
            if kind=='project_total_ps':vals=[self.timing(k,self.spec['project_model']) for k in ids]
            else:
                for p in ids:self.path(p)
                vals=[self.summary[p]['planar_mm'] for p in ids]
            x=vals[0]-mean(vals[1:])
            return x,dict(signed=x,legs=vals)
        if self.dq_model and tof_dq.is_dq(r):
            for pid in ids:self.path(pid)
            paths=[self.summary[pid] for pid in ids]
            if any(not path['dq_segments'] for path in paths):raise Unverified('no planar DQ path')
            return tof_dq.measure(self.dq_model,paths)
        if metric in ('Pair-Skew','DQ-Mar','CA-Mar'):
            vals=[self.eq(p) for p in ids]
            x=vals[0]-mean(vals[1:])
            return abs(x),dict(signed=x,legs=vals,role=r['role'])
        if metric=='Ref-Max':
            for e,_ in self.path(ids[0])[3]:
                if e.layer not in self.spec['reference']:raise Unverified('layer without reference')
            n,length,rel=micro_measure(self,dict(path=ids[0],reference=self.spec['reference'],micro_gap_max_mm=self.spec['micro_gap_max_mm']))
            return length,dict(spc_diagnostic=n,**rel)
        if metric=='UCL-Max':
            z=ucl(self.parts(ids[0]),self.parts(ids[1]),r,explain=True)
            if z is None:raise Unverified('pair without two planar legs')
            return z['x'],z
        if metric=='Neck-L':
            z=self.neck(r);return z['x'],z
        raise ValueError('unknown observation '+metric)
    def switches(self):
        """One signal via and unordered transfer role. Do not credit unbound/other-net cases."""
        rad=self.spec['return_radius_mm'];refs=self.spec['reference'];b=self.b
        support={}
        def check(net,u,w):
            if (net,u,w) not in support:
                layers=[b.layer_id[q] for q in (u,w)]
                vv=[v for v in b.vias[net] if all(v.IsOnLayer(l) for l in layers)]
                tree=STRtree([Point(xy(v.GetPosition())) for v in vv])
                support[net,u,w]=vv,tree,{}
            return support[net,u,w]
        events=[];accounted=set()
        for (net,uid,a,z),observed in sorted(self.byvia.items()):
            g=b.graph(net);pos=g.vnodes['via',uid];accounted.add((net,uid))
            ra,rb=refs.get(a),refs.get(z)
            entry=dict(net=net,uid=uid,layers=[a,z],refs=[ra,rb],xy=pos,radius_mm=rad,paths=sorted(observed))
            state='UNASSIGNED'
            if ra and rb and ra!=rb:
                if ra['net']!=rb['net']:state='BRIDGE_REVIEW'
                else:
                    n0=ra['net'];u,w=sorted([ra['layer'],rb['layer']])
                    vv,tree,cache=check(n0,u,w);matches=[]
                    for j in tree.query(Point(pos),predicate='dwithin',distance=rad+1e-6):
                        v=vv[j];point=xy(v.GetPosition())
                        dsq=sum((round(p*1e6)-round(q*1e6))**2 for p,q in zip(pos,point))
                        if dsq>round(rad*1e6)**2:continue
                        if j not in cache:
                            def joined(ly):
                                lid=b.layer_id[ly]
                                return v.FlashLayer(lid) and b.copper(n0,ly).distance(Point(point))<=v.GetWidth(lid)/2e6+1e-6
                            cache[j]=all(joined(ly)for ly in (u,w))
                        if cache[j]:matches.append((dsq,v.m_Uuid.AsString()))
                    state='SERVICE_GEOMETRY' if matches else 'NO_LOCAL_SERVICE'
                    if matches:
                        dsq,entry['candidate_uid']=min(matches)
                        entry['distance_mm']=math.sqrt(dsq)/1e6
            events.append(dict(**entry,state=state))
        for n in sorted({v['net'] for v in self.spec['xt'].values()}):
            for via in b.vias[n]:
                uid=via.m_Uuid.AsString()
                if (n,uid) not in accounted:
                    events.append(dict(net=n,uid=uid,xy=xy(via.GetPosition()),state='UNRESOLVED_OR_UNUSED',paths=[]))
        return events
    def serial(self):
        out=[]
        for rule in self.spec['serial']:
            net=rule['net'];depth=rule['z_mm'];g=self.b.graph(net)
            holes=[]
            for v in self.b.vias[net]:
                if v.GetViaType()==k.VIATYPE_MICROVIA:continue
                uid=v.m_Uuid.AsString()
                layers={n[0] for n,_ in g.adj.get(('via',g.via_aliases[uid]),[]) if len(g.adj[n])>1 and n[0]in depth}
                h=dict(uid=uid,access=sorted(layers),state='UNKNOWN')
                a,z=[self.b.board.GetLayerName(ly) for ly in (v.TopLayer(),v.BottomLayer())]
                if len(layers)>=2 and a in depth and z in depth:
                    start,end=sorted((depth[a],depth[z]));zz=[depth[q]for q in layers]
                    if start<=min(zz)<=max(zz)<=end:h.update(state='CAD_ONLY',max_unused_mm=max(min(zz)-start,end-max(zz)))
                holes.append(h)
            out.append(dict(net=net,holes=holes,state='NO_NONMICRO_VIA' if not holes else 'REVIEW'))
        return out
    def escape_cases(self):
        out=[]
        for r in self.spec['escape']:
            try:
                val=escape(self,r)
                boundary=Polygon(r['boundary']);failed=[]
                for name in r['pins']:
                    if name in self.escape_detail.get('internal_pins_excluded',[]):continue
                    pin=self.b.pin(name)
                    connected=self.b.board.GetConnectivity().GetConnectedItems(pin)
                    if not any(isinstance(q,k.PAD) and q.GetNetname()==pin.GetNetname() and not boundary.covers(Point(xy(q.GetPosition()))) for q in connected):failed.append(name)
                out.append(dict(id=r['id'],escape_pct=val,no_native_landing=failed,**self.escape_detail))
            except Unverified as exc:out.append(dict(id=r['id'],unknown=str(exc)))
        return out
    def topology(self):
        out=[]
        for n in self.spec['topology_nets']:
            g=self.b.graph(n)
            # Centerline skeleton. Dead ends have no attached pad. Arms stop at a junction, not a chosen trunk.
            branches=[];opens=[];terminals=[];roles=self.spec.get('branch_roles',{})
            names={q.m_Uuid.AsString():q.GetParentFootprint().GetReference()+'.'+q.GetNumber() for q in self.b.pads[n]}
            for node,links in g.adj.items():
                if node[0]=='pad':terminals.append(names.get(node[1],node[1]))
                if len(links)!=1 or node[0]=='via':continue
                current=node;last=None;used=set();dist=0.
                while True:
                    choices=[(v,e) for v,e in g.adj[current] if e!=last]
                    if len(choices)!=1:break
                    nxt,i=choices[0]
                    if i in used:break
                    used.add(i);last=i;dist+=g.edges[i].length;current=nxt
                    if current[0]=='pad':break
                if node[0]!='pad':
                    if dist>1e-8:opens.append(dict(end=list(node),length_mm=dist))
                elif len(g.adj[current])>=3 and current[0]!='pad':
                    terminal=names.get(node[1],node[1])
                    branches.append(dict(pin=terminal,role=roles.get(terminal,'PAD_ROLE_UNCONFIRMED'),length_mm=dist))
            # Zero-length via contacts and thermal fanout do not by themselves establish a permitted graph.
            out.append(dict(net=n,terminals=sorted(terminals),branch_arms=branches if len(terminals)>2 else [],
                            open_tails=opens,state='REVIEW' if len(terminals)>2 or opens else 'NO_LOADED_BRANCH'))
        return out
def calculate(b,spec,l1,errors,folder,job):
    meas=Measures(b,spec,errors)
    # The planar sweep is intentionally independent of successful path extraction.
    lines=[]
    for net,traces in b.tracks.items():
        for edge in traces:
            coords=list(edge.geom.coords)
            for a,z in zip(coords,coords[1:]):lines.append((net,edge.layer,a,z,edge.width,edge.uid))
    targets={p['net'] for p in spec['xt'].values()}
    mates={p['net']:p['mate']for p in spec['xt'].values() if p.get('mate')}
    h=spec['scales'];cfg=h['config']['xt_guard']
    diagnostic={x['net']for x in spec['xt'].values() if x.get('diagnostic_reason')}
    xt,bol,coverage=exposures(lines,targets,mates,h['xt_edge_floor_mm'],h['xt_nominal_mm'],spec['bol'],cfg['angle_deg'],cfg['merge_nm'],diagnostic,pitch=h['p0'])
    coverage.update(tracks_scanned=sum(len(l) for l in b.tracks.values()),via_bodies=sum(len(l) for l in b.vias.values()),
                    xt_guard_mm=h['xt_edge_floor_mm'],nominal_mm=h['xt_nominal_mm'],scope=cfg['scope'])
    require(coverage['tracks_scanned']==l1['manufacturing']['inspected'],'track exclusion')
    print('planar geometry',coverage['tracks_scanned'],flush=True)
    native=uncoupled_probe(folder,job,spec,b)
    for pid in spec['paths']:
        try:meas.path(pid)
        except Unverified:pass
    objects=[]
    for t in ['A','B']:
        for r in spec[t]:
            m=r['m']
            if m=='RVR':continue
            if m=='XT-L':
                for net in sorted(targets):
                    report=xt.get(net)
                    if report is None and b.groups(net)==1 and len(b.pads[net])>=2:
                        report=dict(x=0.,C_mm=0.,union_mm=0.,g3l_union_mm=0.,directed_mm=0.,g3l_witness=None,opponents=0,reason='connected without planar trace')
                    objects.append(dict(track=t,id='XT-L:'+net,net=net,metric=m,value=report['x'] if report else None,
                                        details=report or dict(unknown='no routed planar copper')))
                continue
            try:v,details=meas.measure_rule(t,r,native)
            except Unverified as exc:v,details=None,dict(unknown=str(exc))
            objects.append(dict(track=t,id=r['id'],net=r['net'],metric=m,value=v,details=details))
    print('path metrics',len(meas.summary),flush=True)
    diag={'RVR':meas.switches(),'Esc-k':meas.escape_cases(),'BOL':bol,'V-Stub':meas.serial(),'Topo_Stub':meas.topology()}
    return dict(paths=meas.summary,objects=objects,diagnostics=diag,coverage=coverage)
