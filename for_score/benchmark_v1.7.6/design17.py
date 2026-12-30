"""Design-side generation. No route measurements or outcome table may be passed here."""
from common17 import *
from tof_dq import validate_dq
def derive(profile,layer_order,pitches,forced_floor=None,exceptions=None):
    cfg=read(BASE/'config.json')
    rules=profile.get('board',{}).get('design_settings',{}).get('rules',{})
    default=next((x for x in profile.get('net_settings',{}).get('classes',[]) if x['name']=='Default'),{})
    declared=rules.get('min_track_width') or 0
    if forced_floor is not None:require(positive(forced_floor) and forced_floor>=declared,'invalid floor override')
    floor=forced_floor or declared or cfg['controlled_floor_mm']
    c=max(rules.get('min_clearance') or 0,default.get('clearance') or 0)
    w=declared or default.get('track_width') or floor
    require(positive(c) and positive(w) and positive(floor),'need drawing width and clearance')
    require(len(layer_order)>=2 and len(set(layer_order))==len(layer_order),'layer order')
    require(all(positive(v) and .15<=v<=2.54 for v in pitches.values()),'pitch outside supported range')
    g=round(w+c,6)
    p0=round(max(2*g,min(pitches.values(),default=4*g)),6)
    nominal=max(floor,default.get('track_width') or floor)
    width=dict(floor_nm=round(floor*1e6),origin='controlled_override' if forced_floor else ('project' if declared else 'controlled_fallback'),
               exceptions=exceptions or [])
    require(width['floor_nm']>0,'sub-nm floor')
    for ex in width['exceptions']:
        require(type(ex['min_nm']) is int and 0<ex['min_nm']<width['floor_nm'] and ex.get('evidence') and
                bool(ex.get('zone_name'))!=bool(ex.get('polygon')),'local minimum needs a unique region and source')
        require(ex.get('layers') and set(ex['layers'])<=set(layer_order),'exception layer scope')
    return dict(g=g,p0=p0,pitches=pitches,layers=layer_order,manufacturing=width,xt_nominal_mm=nominal,
                xt_edge_floor_mm=round(max(3*nominal,c),9),config=cfg)
def preset(board,metric,paths,role=None):
    h=board['scales']
    refs={pin.rsplit('.',1)[0] for pid in paths for pin in board['paths'][pid]['pins']}
    pitches=[h['pitches'][r] for r in refs if r in h['pitches']]
    p=h['p0'] if metric=='XT-L' or not pitches else round(max(2*h['g'],min(pitches)),6)
    a,b=h['config']['b_coefficients'][metric]
    return dict(p=p,B=round(p*a,6),k=round(h['g']*b,6))
def configure_b(spec,records):
    result=[]
    for q in records:
        x={k:v for k,v in q.items() if k not in ('pins','bounds','nets','relaxed_min','feasibility')}
        m=x['m']
        if m not in CORE+('Neck-L','RVR'):raise ValueError('unsupported object '+m)
        if m!='RVR':
            z=preset(spec,m,x['paths'])
            for k in ('B','k','p'):
                if k in x:require(abs(x[k]-z[k])<1e-7,('inconsistent preset',spec['board_id'],x['id'],k,x[k],z[k]))
            x.update(z)
        result.append(x)
    return result
def core_obj(r):
    return r['m'] in CORE and r['role']!='DM_DBI' and not r.get('diagnostic_reason')
def scored_a(r):
    return not r.get('cp_overlap') and r['role']!='DM_DBI' and not r.get('required')
def validate(spec):
    require(spec.get('version')==VERSION and positive(spec['budget_s']) and spec['budget_s']<=BUDGET_S and spec.get('memory_limit_mib',MEMORY_MIB)==MEMORY_MIB,'unsupported version or budget')
    require(spec['nets'] and len(spec['nets'])==len(set(spec['nets'])) and all(type(x)==str and x for x in spec['nets']),'empty/duplicate target net')
    require(spec['paths'] and spec['B'] and any(core_obj(x) for x in spec['B']),'empty scope')
    require(not set(spec['nets'])-set(spec['editable']),'required nets not editable')
    require(spec['scales']['config']==read(BASE/'config.json'),'changed configuration')
    require(spec['scales']['manufacturing']['floor_nm']>0,'manufacturing floor not specified')
    for key,p in spec['paths'].items():
        require(len(p['pins'])==len(set(p['pins']))==2 and p['net'] and p['net'] in spec['editable'],'unbound endpoint '+key)
    for track in ['A','B']:
        unique=index(spec[track],'id')
        for key,a in unique.items():
            require(a['paths'] and len(set(a['paths']))==len(a['paths']) and set(a['paths'])<=spec['paths'].keys(),'bad paths '+key)
            require(positive(a['k']) and (positive(a['B']) or (a['B']==0 and a['m']=='RVR')),'invalid threshold '+key)
            if track=='A':
                require(a.get('source') and a.get('interval') in ['[]','()','(]','[)'] and numeric(a.get('lo')) and a['lo']<a['B'],'unknown A window')
                require(a['m'] in CORE and a['definition'] in ['native_KiCad10_context_max','project_total_ps','declared_pcb_length_difference'],'unsupported A measurement')
                if a.get('required'):require(a.get('approval') and a.get('condition') and a.get('reference_plane') and not a['cp_overlap'],'no independent obligation')
            else:
                require(a['m'] in CORE+('RVR','Neck-L'),'metric not accepted')
            if a['m']=='XT-L':
                require(set(a['paths'])==spec['xt'].keys() and all(spec['xt'][p]['net']==spec['paths'][p]['net'] for p in a['paths']),'XT scope')
            elif a['m'] in ['Pair-Skew','DQ-Mar','CA-Mar']:require(len(a['paths']) in [2,3],'timing endpoint references')
            elif a['m']=='UCL-Max' and track=='B':
                require(len(a['paths'])==2 and positive(a['tol']) and a['tol']<1 and 0<a['angle']<=45,'coupling config')
                gap=a['gap']
                require(positive(gap) or (isinstance(gap,dict) and all(positive(gap.get(k)) for k in spec['scales']['layers'])),'gap on each layer')
    validate_dq(spec)
    return spec
def freeze_case(root,spec,source_hash=None):
    validate(spec)
    dump(root/'exam/challenge.json',spec)
    return freeze_task(root,spec['board_id'],source_hash,spec['quarantine'])
