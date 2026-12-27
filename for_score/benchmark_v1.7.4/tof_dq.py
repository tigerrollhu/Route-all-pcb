"""v1.7.3: design-frozen HS-Score DQ flight time. Distances in mm, times in ps."""
from common17 import require, positive, numeric, math, mean, defaultdict, jdump

TOF = 'TOF-Layer+Via'
FALLBACK = 'EQ-MM-FALLBACK'
NA = 'NOT_APPLICABLE'
PS_MM = 6.5
C = 0.299792458

def is_dq(rule):
    return rule['m']=='DQ-Mar' and rule['role']=='DQ' and not rule.get('diagnostic_reason')

def prepare_stack(stack, layers):
    require(isinstance(stack,dict) and stack.get('layers')==layers,'DQ layer order mismatch')
    n=len(layers)
    z,t,gaps=(stack.get(k) for k in ('centres_mm','copper_mm','gaps'))
    require(n>=2 and all(isinstance(x,list) for x in [z,t,gaps]) and len(z)==len(t)==n and len(gaps)==n-1,'DQ stack size')
    require(all(numeric(x)for x in z) and all(positive(x) for x in t),'DQ stack geometry')
    slab=[];vertical=[0.]
    for i,entry in enumerate(gaps):
        require(isinstance(entry,dict),'DQ dielectric gap missing')
        h=entry.get('height_mm');media=entry.get('media')
        require(positive(h) and isinstance(media,list) and media,'DQ dielectric gap')
        require(all(isinstance(v,list) and len(v)==2 and positive(v[0]) and positive(v[1]) and v[1]>1 for v in media),'DQ thickness or dielectric constant')
        dz=z[i+1]-z[i]
        require(dz>0 and abs(dz-h-(t[i]+t[i+1])*.5)<1.e-6 and abs(sum(d for d,_ in media)-h)<1.e-6,'inconsistent DQ stack dimensions')
        slab.append((h,h/sum(d/er for d,er in media)))
        vertical.append(vertical[-1]+dz*sum(d*math.sqrt(er) for d,er in media)/(h*C))
    model={}
    for j,name in enumerate(layers):
        side=slab[max(j-1,0):j+1]
        er=sum(d/h for h,d in side)/sum(1/h for h,d in side)
        model[name]=(mean(h for h,d in side),er,len(side)==1,vertical[j])
    return model

def bind(spec,stack=None):
    """Apply the ps conversion exactly once, after the existing mm feasibility check."""
    scored=[r for r in spec['B'] if is_dq(r)]
    if not scored:
        spec['dq_mar']={'method':NA}
        return
    if stack is None:
        spec['dq_mar']={'method':FALLBACK,'reason':'NO_QUALIFIED_NOMINAL_STACK'}
        return
    prepare_stack(stack,spec['scales']['layers'])
    spec['dq_mar']={'method':TOF,'ps_per_mm':PS_MM,'stack':stack}
    for r in scored:
        require(r['unit']=='mm' and r['definition']=='signed_equivalent_length','expected unconverted DQ rule')
        r.update(mm_B=r['B'],mm_k=r['k'],B=r['B']*PS_MM,k=r['k']*PS_MM,unit='ps',definition=TOF)

def validate_dq(spec):
    cfg=spec.get('dq_mar',{})
    rows=[r for r in spec['B'] if is_dq(r)]
    if not rows:
        require(cfg=={'method':NA},'unexpected DQ declaration')
        return
    if cfg.get('method')==TOF:
        require(cfg['ps_per_mm']==PS_MM,'changed DQ score scale')
        prepare_stack(cfg['stack'],spec['scales']['layers'])
        for r in rows:
            require(r['unit']=='ps' and r['definition']==TOF and positive(r['mm_B']) and positive(r['mm_k'])
                    and r['B']==r['mm_B']*PS_MM and r['k']==r['mm_k']*PS_MM,'DQ thresholds or unit mismatch')
    else:
        require(cfg=={'method':FALLBACK,'reason':'NO_QUALIFIED_NOMINAL_STACK'} and
                all(r['unit']=='mm' and r['definition']=='signed_equivalent_length' for r in rows),'unregistered DQ fallback')

def model_for(spec):
    opt=spec['dq_mar']
    return prepare_stack(opt['stack'],spec['scales']['layers']) if opt['method']==TOF else None

def time_per_mm(layer,width):
    h,er,outer,_=layer
    if outer:
        u=width/h
        a=1+math.log((u**4+(u/52)**2)/(u**4+.432))/49+math.log(1+(u/18.1)**3)/18.7
        b=.564*((er-.9)/(er+3))**.053
        er=(er+1)/2+(er-1)/2*(1+10/u)**(-a*b)
    return math.sqrt(er)/C

def leg(model,path):
    segments=path['dq_segments']
    require(segments,'missing DQ line segments')
    lengths=defaultdict(float);delays=[]
    for name,mm,width in segments:
        require(name in model and numeric(mm) and mm>=0 and positive(width),'invalid DQ line segment')
        lengths[name]+=mm
        if mm>0:delays.append(mm*time_per_mm(model[name],width))
    require(dict(lengths)==path['layers_mm'],'DQ segment totals mismatch')
    via=math.fsum(abs(model[a][3]-model[b][3]) for a,b,_ in path['transitions'])
    return math.fsum(delays),via

def measure(model,paths):
    parts=[leg(model,x)for x in paths]
    delays=[a+b for a,b in parts]
    signed=delays[0]-mean(delays[1:])
    return abs(signed),dict(signed=signed,legs=delays,role='DQ',unit='ps',model=TOF,
                            planar_ps=[a for a,b in parts],via_ps=[b for a,b in parts])

def verify(model,paths,value,details):
    if any(p['error'] or not p.get('dq_segments') for p in paths):
        require(value is None and bool(details.get('unknown')),'DQ path without usable geometry')
        return
    x,witness=measure(model,paths)
    require(numeric(value) and abs(value-x)<1e-8 and jdump(witness)==jdump(details),'DQ flight time or evidence drift')

