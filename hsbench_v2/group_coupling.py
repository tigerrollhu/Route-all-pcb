"""V2 parallel-projection formula, broad-phase STRtree over all path pieces."""
from collections import defaultdict
from math import cos, radians
import numpy as np
from shapely.strtree import STRtree
from shapely import box
from board import Unverified
from metrics import intervals


def continuous_spans(spans):
    """Components must remain continuous on both members of the trace pair."""
    spans.sort()
    parent=list(range(len(spans)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    active=[]
    for j,(a,b,c,d) in enumerate(spans):
        active=[i for i in active if spans[i][1]>=a-1e-8]
        for i in active:
            if spans[i][3]>=c-1e-8 and spans[i][2]<=d+1e-8:
                parent[root(j)]=root(i)
        active.append(j)
    groups=defaultdict(list)
    for i,span in enumerate(spans):groups[root(i)].append(span[:2])
    return [v for group in groups.values() for v in intervals(group)]


def measure_group(engine,rule):
    ids=rule["paths"]
    names=sorted(ids)
    parts=[]
    owners=[]
    layers=[]
    widths=[]
    stations=[]
    missing={}
    for pi,name in enumerate(names):
        try:
            for line,edge,s in engine.route_pieces(name):
                if line.length>1e-10:
                    parts.append(line)
                    owners.append(pi)
                    layers.append(edge.layer)
                    widths.append(edge.width)
                    stations.append(s)
        except (KeyError,Unverified) as exc:
            missing[name]=str(exc)
    mode=rule["metric"]
    evidence=dict(eligible_paths=len(names),unverified_paths=missing)
    if not parts: return 0,evidence
    pts=np.array([list(l.coords) for l in parts])
    start=pts[:,0]
    v=pts[:,1]-start
    length=np.linalg.norm(v,axis=1)
    unit=v/length[:,None]
    layers=np.array(layers)
    owner=np.array(owners)
    widths=np.array(widths)
    stations=np.array(stations)
    netnames=[ids[n]["net"] for n in names]
    codes={net:i for i,net in enumerate(sorted(set(netnames)))}
    nets=np.array([codes[n] for n in netnames])
    mates=np.array([codes.get(ids[n].get("mate"),-1) for n in names])
    spacing=np.array([ids[n]["distance_mm"] for n in names])
    geoms=np.asarray(parts,dtype=object)
    same=mode=="XT-L"
    radius=float(spacing.max()+widths.max()) if same else rule["distance_mm"]
    pairs=([(l,l) for l in set(layers)] if same else
           [(a,b) for l,r in rule["layer_pairs"] for a,b in ((l,r),(r,l))])
    bins=defaultdict(list)
    dot=lambda a,b:np.einsum("ij,ij->i",a,b)
    cross=lambda a,b:a[:,0]*b[:,1]-a[:,1]*b[:,0]
    for la,lb in pairs:
        left=np.flatnonzero(layers==la)
        right=np.flatnonzero(layers==lb)
        if not len(left) or not len(right):continue
        tree=STRtree(geoms[right])
        for batch in range(0,len(left),192):
            sub=left[batch:batch+192]
            low=pts[sub].min(axis=1)-radius
            high=pts[sub].max(axis=1)+radius
            x,y=tree.query(box(low[:,0],low[:,1],high[:,0],high[:,1]))
            i,j=sub[x],right[y]
            p,q=owner[i],owner[j]
            use=(p<q)&(nets[p]!=nets[q])&(mates[p]!=nets[q])&(mates[q]!=nets[p])
            i,j=i[use],j[use]
            align=dot(unit[i],unit[j])
            use=(np.abs(align)>=cos(radians(rule["angle_deg"]))-1e-13)&(np.abs(align)>1e-10)
            i,j,align=i[use],j[use],align[use]
            if not len(i):continue
            delta=start[j]-start[i]
            s0=dot(unit[i],delta)
            s1=s0+length[j]*align
            a=np.maximum(0,np.minimum(s0,s1))
            b=np.minimum(length[i],np.maximum(s0,s1))
            slope=cross(unit[i],unit[j])/align
            h=cross(unit[i],delta)-slope*s0
            d=(np.maximum(spacing[owner[i]],spacing[owner[j]])+(widths[i]+widths[j])/2
               if same else np.full(len(i),radius))
            sloped=np.abs(slope)>1e-12
            divisor=np.where(sloped,slope,1)
            c=(-d-h)/divisor
            e=(d-h)/divisor
            a=np.where(sloped,np.maximum(a,np.minimum(c,e)),a)
            b=np.where(sloped,np.minimum(b,np.maximum(c,e)),b)
            use=(b-a>1e-8)&(sloped|(np.abs(h)<d-1e-10))
            i,j,align,s0,a,b=i[use],j[use],align[use],s0[use],a[use],b[use]
            c=stations[j]+(a-s0)/align
            e=stations[j]+(b-s0)/align
            for m,n,sign,lo,hi,lo2,hi2 in zip(owner[i],owner[j],align>0,stations[i]+a,stations[i]+b,np.minimum(c,e),np.maximum(c,e)):
                bins[int(m),int(n),(str(la),str(lb)),bool(sign)].append((lo,hi,lo2,hi2))
    worst=0.0
    for (p,q,ls,sign),spans in bins.items():
        for a,b in continuous_spans(spans):
            if b-a>worst:
                worst=float(b-a)
                evidence.update(worst_paths=[names[p],names[q]],worst_nets=[netnames[p],netnames[q]],
                                station_mm=[float(a),float(b)],layers=ls)
    evidence["pairs_with_overlap"]=len({key[:2] for key in bins})
    return worst,evidence
