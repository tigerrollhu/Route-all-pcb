"""Coupling from submitted track copper. Millimetres throughout, 1 nm station joins.
No connectivity path is needed to enter the aggressor set. Victim net masks are fixed.
"""
from __future__ import annotations
import math
from collections import defaultdict,Counter
import numpy as np
from shapely import STRtree,linestrings,LineString,box
import g3l
from shapely.ops import unary_union
EPS=1e-9
def merged(ranges,tol=EPS):
    out=[]
    for a,b in sorted(ranges):
        if b-a<=EPS:continue
        if out and a<=out[-1][1]+tol:out[-1]=(out[-1][0],max(out[-1][1],b))
        else:out.append((a,b))
    return out
def gaps(intervals,total):
    z=merged(intervals)
    absent=[max(0,b-a) for (_,a),(b,_) in zip([(0,0)]+z,z+[(total,total)])]
    return max(absent),math.fsum(absent)
def ucl(parts1,parts2,spec,explain=False):
    """Project both members. Each part is (layer, start, end, width, station, length)."""
    if not parts1 or not parts2:return None
    cosine=math.cos(math.radians(spec['angle']))
    unions=[]
    def one(left,right):
        spans=[]
        for layer,a,b,w,s,L in left:
            ax,ay=a;dx,dy=b[0]-ax,b[1]-ay
            norm=math.hypot(dx,dy)
            if norm<EPS:continue
            dx/=norm;dy/=norm
            gap=spec['gap'][layer] if isinstance(spec['gap'],dict)else spec['gap']
            for ly,c,d,v,_,_ in right:
                if ly!=layer:continue
                vx,vy=d[0]-c[0],d[1]-c[1]
                proj=dx*vx+dy*vy
                if abs(proj)<=EPS or abs(proj)<cosine*math.hypot(vx,vy)-1e-12:continue
                h0=dx*(c[1]-ay)-dy*(c[0]-ax)
                t0=dx*(c[0]-ax)+dy*(c[1]-ay)
                slope=(dx*vy-dy*vx)/proj
                l=max(0,min(t0,t0+proj));h=min(norm,max(t0,t0+proj))
                if h<=l+EPS:continue
                mind=(w+v)/2+gap*(1-spec['tol'])
                maxd=(w+v)/2+gap*(1+spec['tol'])
                if abs(slope)<1e-12:
                    if mind-EPS<=abs(h0)<=maxd+EPS:spans.append((s+L*l/norm,s+L*h/norm))
                else:
                    for u,z in [(mind,maxd),(-maxd,-mind)]:
                        left1,right1=sorted((t0+(u-h0)/slope,t0+(z-h0)/slope))
                        if min(h,right1)>max(l,left1)+EPS:
                            spans.append((s+L*max(l,left1)/norm,s+L*min(h,right1)/norm))
        if explain:unions.append(merged(spans))
        return gaps(spans,math.fsum(q[-1] for q in left))
    a=one(parts1,parts2);b=one(parts2,parts1)
    U=max(a[0],b[0]);A=max(a[1],b[1])
    info=dict(positive_mm=a,negative_mm=b,continuous_mm=U,cumulative_mm=A,x=max(U,A/2))
    if explain:
        from disclosure import add_ucl
        add_ucl(info,(parts1,parts2),unions,spec)
    return info
def rounded(p):
    return (round(p[0]*1e6),round(p[1]*1e6))
def trace_runs(lines):
    """Join equal physical endpoints. Continue straight at T junctions and either way at degree two."""
    adj=defaultdict(list);edges=[];dedup={}
    for net,ly,a,b,w,uid in lines:
        a=rounded(a);b=rounded(b)
        if a==b:continue
        left,right=sorted((a,b))
        key=(net,ly,left,right)
        if key not in dedup or (w,uid)>dedup[key]:dedup[key]=(w,uid)
    for (net,ly,a,b),(w,uid) in sorted(dedup.items()):
        j=len(edges)
        edges.append((net,ly,a,b,w,uid))
        adj[net,ly,a].append((j,b));adj[net,ly,b].append((j,a))
    join={}
    for (net,ly,p),edges1 in adj.items():
        if len(edges1)<2:continue
        for i,a in edges1:
            dx=a[0]-p[0];dy=a[1]-p[1]
            options=[]
            for j,b in edges1:
                if j==i:continue
                vx=b[0]-p[0];vy=b[1]-p[1]
                if len(edges1)==2 or (dx*vx+dy*vy<0 and abs(dx*vy-dy*vx)<=max(math.hypot(dx,dy),math.hypot(vx,vy))):
                    options.append(j)
            if len(options)==1:join[i,p]=options[0]
    # Enforce undirected joins. A split collinear line has the same station coordinate.
    join={(i,p):j for (i,p),j in join.items() if join.get((j,p))==i}
    used=set();paths={};out=[]
    for endpoints_only in (True,False):
        for i,(_,_,a,b,_,_) in enumerate(edges):
            if i in used:continue
            if endpoints_only and (i,a) in join and (i,b) in join:continue
            start=b if (i,a) in join else a
            cur=start;t=0.;rid=len(paths);idx=i;coords=[]
            while idx is not None and idx not in used:
                used.add(idx)
                n,l,p,q,w,uid=edges[idx]
                nxt=p if q==cur else q
                x,y=(cur[0]/1e6,cur[1]/1e6),(nxt[0]/1e6,nxt[1]/1e6)
                length=math.dist(x,y)
                out.append((n,l,x,y,w,uid,rid,t))
                coords.append(x)
                t+=length
                cur=nxt;idx=join.get((idx,nxt))
            coords.append(y)
            paths[rid]=(t,cur==start,coords)
    return out,paths
def projection(A,U,L,first,second,cutoff,cosine):
    """Vectorized directed orthogonal clip. Use a loose search outside and an exact final threshold."""
    a=U[first];b=U[second]
    dot=(a*b).sum(axis=1)
    keep=np.abs(dot)>=cosine-1e-12
    if not keep.any():return None
    i,j=first[keep],second[keep]
    dot=dot[keep];a,b=a[keep],b[keep];lim=cutoff[keep]
    rel=A[j]-A[i]
    along=(rel*a).sum(axis=1)
    lateral=a[:,0]*rel[:,1]-a[:,1]*rel[:,0]
    slope=(a[:,0]*b[:,1]-a[:,1]*b[:,0])/dot
    end=along+dot*L[j]
    lo=np.maximum(0.,np.minimum(along,end));hi=np.minimum(L[i],np.maximum(along,end))
    flat=np.abs(slope)<1e-12
    safe=np.where(flat,1.,slope)
    l1=along+(-lim-lateral)/safe;h1=along+(lim-lateral)/safe
    lo=np.where(flat,lo,np.maximum(lo,np.minimum(l1,h1)))
    hi=np.where(flat,hi,np.minimum(hi,np.maximum(l1,h1)))
    good=(hi-lo>EPS)&(~flat | (np.abs(lateral)<lim-EPS))
    if not good.any():return None
    h0=lateral+(lo-along)*slope;h2=lateral+(hi-along)*slope
    nearest=np.where(h0*h2<=0,0.,np.minimum(abs(h0),abs(h2)))
    return tuple(q[good] for q in (i,j,lo,hi,nearest,lim))
def exposures(lines,targets,mates,guard,nominal,bol_layers=(),angle=15,merge_nm=1.,diagnostic=(),*,pitch):
    """One fixed victim net per denominator slot. Sweep against all submitted planar copper,
    including support nets, rails, cyclic routes and same-side branches not in the path list.
    Pads, filled areas and holes have no routed axis. They enter clearance/return and DRC only.
    """
    rows,paths=trace_runs(lines)
    if not rows:return {},{},dict(planar_pieces=0,planar_nets=0,paired_checks=0,unique_exposure_pairs=0,unique_net_pairs=0,unique_layer_net_pairs=0,all_pairs_including_diagnostic=0,scored_target_nets=0)
    names=sorted({r[0] for r in rows}|set(targets));ix={n:i for i,n in enumerate(names)}
    n=np.array([ix[r[0]] for r in rows],dtype=np.int64)
    mate=np.array([ix.get(mates.get(q),-1) for q in names],dtype=np.int64)
    active=np.array([q in targets for q in names])
    A=np.asarray([r[2] for r in rows]);E=np.asarray([r[3] for r in rows])
    l2=E-A;L=np.linalg.norm(l2,axis=1);U=l2/L[:,None]
    W=np.array([r[4] for r in rows]);rid=np.array([r[6] for r in rows]);station=np.array([r[7] for r in rows])
    vec=linestrings(np.stack((A,E),axis=1))
    layers=defaultdict(list)
    for i,row in enumerate(rows):layers[row[1]].append(i)
    layers={k:np.array(v)for k,v in layers.items()}
    cosine=math.cos(math.radians(angle))
    stats=dict(planar_pieces=len(rows),planar_nets=len(set(n)),planar_target_nets=len(set(n[active[n]])),
               support_nets=len({r[0] for r in rows if r[0] not in targets}),paired_checks=0)
    def sweep(layer_pairs,bol):
        inband=defaultdict(list);anchor=defaultdict(list)
        physical=set();links=set();by_layer=set();all_hits=set()
        # Each unordered conductor pair enters once. Both directed projections are retained.
        per_pair=defaultdict(list);union=defaultdict(list);examples={};g_min={};affected=defaultdict(set)
        present={names[int(j)] for j in set(n)}
        for la,lb in layer_pairs:
            if la not in layers or lb not in layers:continue
            left=layers[la];right=layers[lb]
            if la==lb:left=left[active[n[left]]]
            if not len(left):continue
            # Width bins prevent one large power rail from forcing a board-wide query.
            bins=np.floor(np.log2(np.maximum(.025,W[right]))).astype(int)
            for bucket in sorted(set(bins.tolist())):
                R=right[bins==bucket];tree=STRtree(vec[R]);other=W[R].max()
                for p in range(0,len(left),256):
                    ids=left[p:p+256]
                    radius=.5*(W[ids]+other) if bol else .5*(np.maximum(W[ids],nominal)+max(nominal,other))+np.maximum(guard,3*np.maximum(W[ids],other))
                    if bol:
                        a,b=tree.query(vec[ids],predicate='dwithin',distance=radius+2e-6)
                    else:
                        lo=np.minimum(A[ids],E[ids])-(radius+2e-6)[:,None]
                        hi=np.maximum(A[ids],E[ids])+(radius+2e-6)[:,None]
                        a,b=tree.query(box(lo[:,0],lo[:,1],hi[:,0],hi[:,1]))
                    i,j=ids[a],R[b]
                    vi=n[i];vj=n[j]
                    allow=(vi!=vj)&(mate[vi]!=vj)&(mate[vj]!=vi)
                    if la==lb:
                        x,y=i[allow],j[allow]
                        if len(x):
                            limit=np.maximum(.5*(W[x]+W[y])+3*np.maximum(W[x],W[y]),
                                .5*(np.maximum(W[x],nominal)+np.maximum(W[y],nominal))+guard)
                            g3l.add_capsules(inband,rows,g3l.capsule(A,U,L,x,y,limit))
                        allow&=(~active[vj])|(i<j)
                    else:allow&=(active[vi]|active[vj])
                    i=i[allow];j=j[allow]
                    if not len(i):continue
                    w=.5*(W[i]+W[j])
                    limit=w if bol else np.maximum(w+3*np.maximum(W[i],W[j]),.5*(np.maximum(W[i],nominal)+np.maximum(W[j],nominal))+guard)
                    stats['paired_checks']+=len(i)
                    for x,y in [(i,j),(j,i)]:
                        clipped=projection(A,U,L,x,y,limit,cosine)
                        if clipped is None:continue
                        for u,v,lo,hi,dist,band in zip(*(z.tolist() for z in clipped)):
                            nu=int(n[u]);nv=int(n[v])
                            p0=int(rid[u]);p1=int(rid[v])
                            begin=float(station[u]+lo);end=float(station[u]+hi)
                            pair=(p0,p1)
                            per_pair[pair].append((begin,end))
                            gap=float(dist-.5*(W[u]+W[v]))
                            if pair not in examples or gap<examples[pair][0]:
                                examples[pair]=(gap,u,v,float(band),lo,hi)
                            if active[nu]:
                                union[nu,p0].append((begin,end))
                                if not bol:anchor[p0,names[nv]].append((begin,end))
                                g_min[nu]=min(g_min.get(nu,math.inf),gap)
                            if active[nv]:g_min[nv]=min(g_min.get(nv,math.inf),gap)
        result={q:dict(x=0.,union_mm=0.,opponents=0,closest_projected_gap_mm=None,witness=None) for q in targets if q in present}
        for (p0,p1),raw in per_pair.items():
            spans=merged(raw,tol=merge_nm/1e6+EPS)
            if not spans:continue
            length,closed,_=paths[p0]
            if closed and len(spans)>1 and spans[0][0]<=EPS and spans[-1][1]>=length-EPS:
                spans=[(spans[-1][0],spans[0][1]+length)]+spans[1:-1]
            first,last=max(spans,key=lambda z:z[1]-z[0])
            x=last-first
            gap,u,v,band,ilo,ihi=examples[p0,p1]
            if not bol:
                key=tuple(sorted((p0,p1)))
                all_hits.add(key)
                names1=tuple(sorted((names[int(n[u])],names[int(n[v])])))
                if any(net in targets and net not in diagnostic for net in names1):
                    physical.add(key);links.add(names1);by_layer.add((rows[u][1],*names1))
            for i,j in ((u,v),(v,u)):
                a=int(n[i]);b=int(n[j])
                if not active[a]:continue
                target=names[a];r=result[target]
                affected[a].add(b)
                if x>r['x']+EPS:
                    r['x']=x
                    r['witness']=dict(aggressor=names[b],target_uid=rows[i][5],other_uid=rows[j][5],layer=rows[i][1],
                            opponent_layer=rows[j][1],projection_axis=names[int(n[u])],span_mm=[first,last],
                            closest_in_run_mm=gap,center_band_mm=band,point_mm=(A[u]+U[u]*ilo).tolist())
        # No repeated credit for adding copper. Merge all attacking projections on the victim only.
        for (nu,run),x in union.items():
            result[names[nu]]['union_mm']+=math.fsum(h-l for l,h in merged(x,tol=merge_nm/1e6+EPS))
        for net,r in result.items():
            i=ix[net];r['opponents']=len(affected[i]);r['closest_projected_gap_mm']=g_min.get(i)
            r['opponents_outside_targets']=sum(not active[j]for j in affected[i])
        if not bol:
            g3l.finalize(result,rows,paths,inband,anchor,guard,pitch,cosine,merge_nm/1e6+EPS,merged)
            stats.update(unique_exposure_pairs=len(physical),unique_net_pairs=len(links),unique_layer_net_pairs=len(by_layer),
                 all_pairs_including_diagnostic=len(all_hits),scored_target_nets=len((set(targets)-set(diagnostic))&present))
        return result
    xt=sweep([(ly,ly)for ly in sorted(layers)],False)
    bol=sweep(sorted(set(tuple(sorted(p)) for p in bol_layers)),True) if bol_layers else {}
    return xt,bol,stats
