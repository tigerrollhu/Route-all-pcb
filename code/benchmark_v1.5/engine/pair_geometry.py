"""Vectorized narrow-phase tests for the V2 SCV and UCL-Max definitions."""
import numpy as np
from shapely.strtree import STRtree
from shapely import box
from math import cos,radians
from collections import defaultdict
from metrics import intervals


def parts(engine,name):
    key=name
    if key not in engine.piece_cache:
        pts=list(engine.route_pieces(name))
        geoms=np.array([p[0] for p in pts],dtype=object)
        ab=np.array([g.coords[:] for g in geoms],dtype=float).reshape(-1,2,2)
        delta=ab[:,1]-ab[:,0]
        length=np.linalg.norm(delta,axis=1)
        engine.piece_cache[key]=(geoms,ab[:,0],delta/length[:,None],length,
            np.array([x[1].width for x in pts]),np.array([x[1].layer for x in pts]),
            np.array([x[2] for x in pts]))
    return engine.piece_cache[key]


def measure(engine,r,m):
    import math
    from board import Unverified
    scv=m=='SCV'
    A,a,u,al,aw,az,at=parts(engine,r['path'])
    B,b,v,bl,bw,bz,bt=(A,a,u,al,aw,az,at) if scv else parts(engine,r['other'])
    if not len(A):
        raise Unverified(f"empty route geometry for {m}")
    dist_cfg=r['distance_mm']
    tol_cfg=0.0 if scv else r['tolerance_mm']
    used_layers={str(l) for l in az} | (set() if scv else {str(l) for l in bz})
    per_layer=isinstance(dist_cfg,dict)
    def _valid_num(x, label):
        if type(x) not in (int,float) or not math.isfinite(x) or x<0:
            raise Unverified(f"invalid {label}: {x}")
        return float(x)
    if per_layer:
        missing_layers=sorted(used_layers - set(dist_cfg))
        if missing_layers:
            raise Unverified(f"missing per-layer pair gap for layers: {missing_layers}")
        for l in used_layers:
            _valid_num(dist_cfg[l], f"pair gap on {l}")
        if not scv and isinstance(tol_cfg,dict):
            missing_tol=sorted(used_layers - set(tol_cfg))
            if missing_tol:
                raise Unverified(f"missing per-layer pair tolerance for layers: {missing_tol}")
            for l in used_layers:
                _valid_num(tol_cfg[l], f"pair tolerance on {l}")
        elif not scv:
            _valid_num(tol_cfg, "pair tolerance")
        if not len(B):
            return float(sum(al))
        adist=np.array([float(dist_cfg[str(l)]) for l in az],dtype=float)
        atol=np.zeros(len(az),dtype=float) if scv else (
            np.array([float(tol_cfg[str(l)]) for l in az],dtype=float) if isinstance(tol_cfg,dict)
            else np.full(len(az),float(tol_cfg),dtype=float))
        radius=float(adist.max()+atol.max()+max(aw.max(),bw.max()))
    else:
        d_val=_valid_num(dist_cfg, "pair gap")
        if not scv and isinstance(tol_cfg,dict):
            missing_tol=sorted(used_layers - set(tol_cfg))
            if missing_tol:
                raise Unverified(f"missing per-layer pair tolerance for layers: {missing_tol}")
            for l in used_layers:
                _valid_num(tol_cfg[l], f"pair tolerance on {l}")
            if not len(B):
                return float(sum(al))
            adist=np.full(len(az),d_val,dtype=float)
            atol=np.array([float(tol_cfg[str(l)]) for l in az],dtype=float)
            per_layer=True
            radius=float(adist.max()+atol.max()+max(aw.max(),bw.max()))
        else:
            t_val=0.0 if scv else _valid_num(tol_cfg, "pair tolerance")
            if not len(B):
                return float(sum(al))
            adist=None
            atol=None
            radius=d_val+t_val+max(aw.max(),bw.max())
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
        d_i=adist[i] if per_layer else dist_cfg
        tol_i=atol[i] if per_layer else tol_cfg
        center=d_i+(aw[i]+bw[j])/2
        slope=cross(u[i],v[j])/align
        intercept=cross(u[i],delta)-s0*slope
        flat=np.abs(slope)<=1e-12
        # A paired band is the union of its positive and negative signed bands.
        bands=[(-center,center)] if scv else [
            (-center-tol_i,-np.maximum(0,center-tol_i)),(np.maximum(0,center-tol_i),center+tol_i)]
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
