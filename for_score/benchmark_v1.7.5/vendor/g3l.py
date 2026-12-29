"""Single production XT-L policy. Local/whole chords, same-opponent guard bridging."""
import math
from collections import defaultdict
import numpy as np
EPS=1e-9
def capsule(A,U,L,i,j,limit):
    """Exact intersection of a directed segment with the open radius tube of a finite segment.
    The strip interior is clipped by the opponent station. Each endpoint disk is added separately.
    No polygonal approximation of circles is used.
    """
    rel=A[i]-A[j];d=U[i];e=U[j];length=L[i];M=L[j]
    along=(rel*e).sum(1);slope=(d*e).sum(1)
    normal=rel[:,0]*e[:,1]-rel[:,1]*e[:,0]
    cross=d[:,0]*e[:,1]-d[:,1]*e[:,0]
    lo=np.zeros(len(i));hi=length.copy()
    for offset,rate,left,right,strict in [(along,slope,0.,M,False),(normal,cross,-limit,limit,True)]:
        flat=np.abs(rate)<=1e-12
        safe=np.where(flat,1.,rate)
        a=(left-offset)/safe;b=(right-offset)/safe
        keep=((offset>left+EPS)&(offset<right-EPS)) if strict else ((offset>=left)&(offset<=right))
        lo=np.where(flat,lo,np.maximum(lo,np.minimum(a,b)))
        hi=np.where(flat,np.where(keep,hi,-1.),np.minimum(hi,np.maximum(a,b)))
    valid=hi>lo+EPS
    lo=np.where(valid,lo,np.inf);hi=np.where(valid,hi,-np.inf)
    for q in (rel,rel-e*M[:,None]):
        center=-(q*d).sum(1)
        perp=q[:,0]*d[:,1]-q[:,1]*d[:,0]
        rad=np.sqrt(np.maximum(0.,(limit-perp)*(limit+perp)))
        left=np.maximum(0.,center-rad);right=np.minimum(length,center+rad)
        ok=(np.abs(perp)<limit-EPS)&(right>left+EPS)
        lo=np.where(ok,np.minimum(lo,left),lo);hi=np.where(ok,np.maximum(hi,right),hi)
    ok=hi>lo+EPS
    return i[ok],j[ok],lo[ok],hi[ok],limit[ok],np.abs(slope[ok])
def foot(r,t):
    a,b=r[2:4];dx=b[0]-a[0];dy=b[1]-a[1]
    f=max(0.,min(1.,((t[0]-a[0])*dx+(t[1]-a[1])*dy)/(dx*dx+dy*dy)))
    return (a[0]+f*dx,a[1]+f*dy)
def at(r,t):
    a,b=r[2:4];d=(t-r[7])/math.dist(a,b)
    return (a[0]+d*(b[0]-a[0]),a[1]+d*(b[1]-a[1]))
def cut(spans,start,end):
    return [(max(a,start),min(b,end))for a,b in spans if min(b,end)>max(a,start)+EPS]
def summed(spans):return math.fsum(b-a for a,b in spans)
def chains(spans,L,loop,reset):
    clusters=[]
    for a,b in spans:
        if clusters and a-clusters[-1][-1][1]+EPS<reset:clusters[-1].append((a,b))
        else:clusters.append([(a,b)])
    if loop and len(clusters)>1 and clusters[0][0][0]+L-clusters[-1][-1][1]+EPS<reset:
        clusters[-1].extend((a+L,b+L) for a,b in clusters[0]);clusters=clusters[1:]
    return clusters
def directed(raw,proj,chain,rows,L,loop,pitch,cos):
    """G2 trims first/last unanchored tails. G3 also accepts macro-aligned advancement
    against one continuous opponent run, without using a local tooth as a direction estimate."""
    start=chain[0][0];end=chain[-1][1]
    if loop and end>L+EPS:
        proj=proj+[(a+L,b+L)for a,b in proj]
    seed=cut(proj,start,end)
    g2=cut(chain,seed[0][0],seed[-1][1]) if seed else []
    if loop and len(chain)==1 and start<=EPS and end>=L-EPS and seed:g2=chain
    # For a pair of overlapping runs, the two support points are the closest points on
    # the opposing axis corresponding to this event's first and last in-band stations.
    left=raw[0][start]
    zend=end-L if end>L+EPS else end
    last=raw[1]
    right=last[zend] if zend in last else last[min(last,key=lambda t:abs(t-zend))]
    assert abs(right[1]-zend)<EPS
    if left is None or right is None:raise ValueError(('no extreme witness',start,end,L))
    a=at(rows[left[2]],start);b=at(rows[right[2]],zend)
    f=foot(rows[left[3]],a);h=foot(rows[right[3]],b)
    v=math.dist(a,b);u=math.dist(f,h)
    cosine=abs((b[0]-a[0])*(h[0]-f[0])+(b[1]-a[1])*(h[1]-f[1]))/(u*v)if u*v>0 else 0.
    same_run=rows[left[3]][6]==rows[right[3]][6]
    macro=same_run and min(u,v)>=pitch-EPS and cosine>=cos-1e-12
    return chain if macro else g2,dict(a=a,b=b,ag_start=f,ag_end=h,delta_mm=v,opp_delta_mm=u,macro_deg=math.degrees(math.acos(min(1.,cosine))),
        macro=macro,one_run=same_run,parallel_mm=summed(seed),anchored_mm=summed(g2),local_first_deg=math.degrees(math.acos(min(1.,left[5]))),
        first_uid=rows[left[2]][5],other_uid=rows[left[3]][5],limit_mm=left[4])
def local_proof(chain,hits,rows,L,p,cos):
    """One radius-p chord on a contiguous interval, anchored from both ends.
    A single proof cannot span a leave-and-return gap. The two opposite footpoints
    must be on the same physical run, with at least p of advance on each axis.
    """
    def near(t):
        if t>L+EPS:t-=L
        options=[]
        for lo,hi,u,v,lim,dot in hits:
            if lo-EPS<=t<=hi+EPS:
                a=at(rows[u],t)
                f=foot(rows[v],a)
                options.append((math.dist(a,f),u,v,a,f,rows[v][6]))
        return min(options) if options else None
    for a,b in chain:
        if b-a<p-EPS:continue
        size=min(b-a,2*p)
        span=max(b-a-size,0.)
        ends={a+j*p for j in range(int(span/p)+1)}
        ends.update(b-size-j*p for j in range(int(span/p)+1))
        for t in sorted(ends):
            first=near(t);last=near(t+size)
            if not first or not last or first[-1]!=last[-1]:continue
            u,v=first[3:5];x,y=last[3:5]
            d=math.dist(u,x);e=math.dist(v,y)
            if min(d,e)<p-EPS:continue
            dot=abs((x[0]-u[0])*(y[0]-v[0])+(x[1]-u[1])*(y[1]-v[1]))/(d*e)
            if dot>=cos-1.e-12:
                return dict(window=[t,t+size],target=[u,x],opponent=[v,y],angle=math.degrees(math.acos(min(1.,dot))),advance=[d,e])
    return None

def add_capsules(storage,rows,hit):
    # Against the same opponent the same exact span has one deterministic witness.
    compact={}
    for u,v,x,z,limit,dot in zip(*(t.tolist() for t in hit)):
        r=rows[u];k=(r[6],rows[v][0]);off=r[7]
        code=(k,x+off,z+off)
        if code not in compact or (u,v)<compact[code][:2]:compact[code]=(u,v,limit,dot)
    for (k,x,z),aux in compact.items():storage[k].append((x,z,*aux))

def finalize(result,rows,paths,raw,anchor,guard,pitch,cos,tol,merged):
    net={q[6]:q[0]for q in rows}
    for q in result.values():
        q.update(C_mm=q['x'],directed_mm=0.,g3l_union_mm=0.,g3l_witness=None)
    unions=defaultdict(list)
    for (rid,ag),hits in raw.items():
        victim=net[rid];L,loop,_=paths[rid]
        band=merged([(a,b)for a,b,*_ in hits],tol=tol)
        proj=merged(anchor.get((rid,ag),[]),tol=tol)
        left={};right={}
        for hit in hits:
            a,b=hit[:2]
            if a not in left or hit[2:4]<left[a][2:4]:left[a]=hit
            if b not in right or hit[2:4]<right[b][2:4]:right[b]=hit
        for spans in chains(band,L,loop,guard):
            arr,wit=directed((left,right),proj,spans,rows,L,loop,pitch,cos)
            local=local_proof(spans,hits,rows,L,pitch,cos) if arr!=spans else None
            if local:arr=spans
            if not arr:continue
            for lo,hi in arr:
                if hi<=L+EPS:unions[rid].append((lo,min(L,hi)))
                else:unions[rid].append((lo-L,hi-L))
            val=summed(arr);rec=result[victim]
            if val>rec['directed_mm']+EPS:
                rec['directed_mm']=val
                rec['g3l_witness']=dict(**wit,aggressor=ag,layer=rows[hits[0][2]][1],run=rid,in_mm=summed(spans),
                     paid_mm=val,off_mm=max(0.,spans[-1][1]-spans[0][0]-summed(spans)),stations=spans,charged=arr,local_proof=local)
    for rid,intervals in unions.items():
        result[net[rid]]['g3l_union_mm']+=summed(merged(intervals,tol=tol))
    for rec in result.values():
        rec['x']=max(rec['C_mm'],rec['directed_mm'])
