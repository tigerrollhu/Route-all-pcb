"""Non-scoring UCL explanatory lengths over the exact complement of the scoring union."""
import math
LABEL='差分目标几何带偏离长度'
REASONS=('gap_small','gap_large','direction','different_layer','no_projection','unresolved')
def explain(arm,other,spans,spec):
    import numpy as np
    length=math.fsum(q[-1] for q in arm)
    intervals=[(a,b) for (_,a),(b,_) in zip([(0.,0.)]+spans,spans+[(length,length)])if b>a]
    loss=dict.fromkeys(REASONS,0.)
    if not intervals:return loss
    def arrays(items):
        start=np.array([r[1] for r in items],float)
        vec=np.array([r[2]for r in items],float)-start
        norm=np.hypot(vec[:,0],vec[:,1])
        return start,vec/np.maximum(norm,1e-30)[:,None],norm,np.array([r[0]for r in items]),np.array([r[3]for r in items])
    A,U,L,layer,w=arrays(arm);B,W,H,olevel,v=arrays(other)
    st=np.array([a[4]for a in arm]);ll=np.array([a[5] for a in arm])
    tol=spec['tol'];g=spec['gap']
    target=np.array([g[l] if isinstance(g,dict)else g for l in layer])
    cos=math.cos(math.radians(spec['angle']))
    # No quadrature cell crosses an exact band-hit boundary. XY nearest only labels missed spans.
    begin,end=np.array(intervals).T
    count=np.ceil((end-begin)/.02).astype(int)
    starts=np.r_[0,count.cumsum()[:-1]];indices=np.repeat(np.arange(len(count)),count)
    ds=((end-begin)/count)[indices]
    station=begin[indices]+(np.arange(len(ds))-starts[indices]+.5)*ds
    N=max(1,min(512,180000//len(other)))
    for offset in range(0,len(ds),N):
        sl=slice(offset,offset+N)
        p=station[sl];j=np.searchsorted(st,p,'right')-1
        du=U[j];point=A[j]+du*((p-st[j])*L[j]/ll[j])[:,None]
        x=point[:,0,None]-B[:,0];y=point[:,1,None]-B[:,1]
        pos=np.clip(x*W[:,0]+y*W[:,1],0.,H)
        dist=(x-pos*W[:,0])**2+(y-pos*W[:,1])**2
        dist+=(layer[j,None]!=olevel)*1.e-13
        dist+=1.e-14*(1-np.abs(du[:,0,None]*W[:,0]+du[:,1,None]*W[:,1]))
        k=dist.argmin(axis=1)
        same=layer[j]==olevel[k]
        proj=(du*W[k]).sum(1)
        parallel=np.abs(proj)>=cos-1.e-12
        at=((point-B[k])*du).sum(1)/np.where(np.abs(proj)<1.e-12,1.,proj)
        inside=(at>=-1.e-9)&(at<=H[k]+1.e-9)
        rel=B[k]+W[k]*at[:,None]-point
        gap=np.abs(du[:,0]*rel[:,1]-du[:,1]*rel[:,0])-(w[j]+v[k])/2
        code=np.select([~same,~parallel,~inside,gap<target[j]*(1-tol),gap>target[j]*(1+tol)],[3,2,4,0,1],default=5)
        qty=np.bincount(code,weights=ds[sl],minlength=len(loss))
        for name,value in zip(REASONS,qty):loss[name]+=float(value)
    return loss
def add_ucl(info,arms,unions,spec):
    sides=[explain(arms[j],arms[1-j],unions[j],spec)for j in range(2)]
    info.update(label=LABEL,C_mm=info['continuous_mm'],half_A_mm=info['cumulative_mm']/2,
        cause_mm={name:math.fsum(row[name]for row in sides)for name in REASONS},arm_cause_mm=sides,step_max_mm=.02)
    return info
def inspect_ucl(d):
    if d.get('label')!=LABEL or d['C_mm']!=d['continuous_mm'] or d['half_A_mm']!=d['cumulative_mm']/2:return False
    if d['C_mm']!=max(d['positive_mm'][0],d['negative_mm'][0])or d['cumulative_mm']!=max(d['positive_mm'][1],d['negative_mm'][1]):return False
    def valid(vals):return set(vals)==set(REASONS) and all(type(x)in(int,float)and math.isfinite(x) and x>=0 for x in vals.values())
    if len(d['arm_cause_mm'])!=2 or not valid(d['cause_mm']):return False
    for side,label in zip(d['arm_cause_mm'],['positive_mm','negative_mm']):
        if not valid(side)or abs(sum(side.values())-d[label][1])>1.e-7:return False
    return all(abs(v-sum(side[k]for side in d['arm_cause_mm']))<1.e-7 for k,v in d['cause_mm'].items())
