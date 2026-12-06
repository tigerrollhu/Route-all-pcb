"""Vectorized narrow-phase tests for the V2 SCV and UCL-Max definitions."""
import numpy as np
from shapely.strtree import STRtree
from shapely import box
from math import cos,radians
from collections import defaultdict
from metrics import intervals


def parts(engine,name):
    if name not in engine.piece_cache:
        pts=list(engine.route_pieces(name))
        geoms=np.array([p[0] for p in pts],dtype=object)
        ab=np.array([g.coords[:] for g in geoms],dtype=float).reshape(-1,2,2)
        delta=ab[:,1]-ab[:,0]
        length=np.linalg.norm(delta,axis=1)
        engine.piece_cache[name]=(geoms,ab[:,0],delta/length[:,None],length,
            np.array([x[1].width for x in pts]),np.array([x[1].layer for x in pts]),
            np.array([x[2] for x in pts]))
    return engine.piece_cache[name]


def measure(engine,r,m):
    scv=m=='SCV'
    A,a,u,al,aw,az,at=parts(engine,r['path'])
    B,b,v,bl,bw,bz,bt=parts(engine,r['path'] if scv else r['other'])
    if not len(A) or not len(B):return 0 if scv else sum(al)
    tol=0 if scv else r['tolerance_mm']
    radius=r['distance_mm']+tol+max(aw.max(),bw.max())
    tree=STRtree(B)
    dot=lambda a,b:np.einsum('ij,ij->i',a,b)
    cross=lambda a,b:a[:,0]*b[:,1]-a[:,1]*b[:,0]
    bins=defaultdict(list)
    if scv:
        dirs=u.round(7)
        arms=np.cumsum(np.r_[True,(az[1:]!=az[:-1]) | (dirs[1:]!=dirs[:-1]).any(axis=1)])
    for offset in range(0,len(A),128):
        starts=a[offset:offset+128]
        ends=starts+al[offset:offset+128,None]*u[offset:offset+128]
        low=np.minimum(starts,ends)-radius
        high=np.maximum(starts,ends)+radius
        i,j=tree.query(box(low[:,0],low[:,1],high[:,0],high[:,1]))
        i=i+offset
        align=dot(u[i],v[j])
        valid=(az[i]==bz[j])&(np.abs(align)>=cos(radians(r['angle_deg']))-1e-13)&(np.abs(align)>1e-10)
        if scv:valid&=(j>i)&(align<0)
        i,j,align=i[valid],j[valid],align[valid]
        if not len(i):continue
        delta=b[j]-a[i]
        s0=dot(delta,u[i])
        s1=s0+bl[j]*align
        lo=np.maximum(0,np.minimum(s0,s1))
        hi=np.minimum(al[i],np.maximum(s0,s1))
        center=r['distance_mm']+(aw[i]+bw[j])/2
        slope=cross(u[i],v[j])/align
        intercept=cross(u[i],delta)-s0*slope
        flat=np.abs(slope)<=1e-12
        # A paired band is the union of its positive and negative signed bands.
        bands=[(-center,center)] if scv else [
            (-center-tol,-np.maximum(0,center-tol)),(np.maximum(0,center-tol),center+tol)]
        for low,high in bands:
            d=np.where(flat,1,slope)
            left=(low-intercept)/d
            right=(high-intercept)/d
            x=np.where(flat,lo,np.maximum(lo,np.minimum(left,right)))
            y=np.where(flat,hi,np.minimum(hi,np.maximum(left,right)))
            within=(intercept>low+1e-10)&(intercept<high-1e-10) if scv else (intercept>=low-1e-12)&(intercept<=high+1e-12)
            ok=(y-x>1e-8)&(~flat|within)
            ids=i[ok]
            spans=zip((at[ids]+x[ok]).tolist(),(at[ids]+y[ok]).tolist())
            if scv:
                for k,span in zip(zip(arms[ids],arms[j[ok]]),spans):bins[k].append(span)
            else:bins[None].extend(spans)
    if scv:return sum(y-x>r['min_parallel_mm'] for rows in bins.values() for x,y in intervals(rows))
    spans=intervals(bins[None])
    return max([right-left for (_,left),(right,_) in zip([(0,0)]+spans,spans+[(float(sum(al)),0)])])
