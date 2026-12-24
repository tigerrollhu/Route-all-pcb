"""Independent intake of a previously unseen, unrouted PCB with an organiser-approved design description."""
from __future__ import annotations
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common17 import *
from design17 import derive,configure_b,freeze_case
from adoption import check_adoption
from tof_dq import bind
def restrictions(spec,coords,proposals):
    """Necessary length intervals followed by a constructive length-space projection.
    No implied obstacle or signal-integrity guarantee."""
    bands=[];ref=defaultdict(list)
    p0=spec['scales']['p0']
    for r in proposals:
        if r['m'] not in CORE[:1]+CORE[2:4] or r['role']=='DM_DBI':continue
        bands.append(r)
        if r['m']!='Pair-Skew':ref[tuple(sorted(r['paths'][1:]))].append(r)
    bounds={}
    for pid,(a,b,opposite) in coords.items():
        dx,dy=map(abs,(a[0]-b[0],a[1]-b[1]))
        step=p0 if opposite else 0
        bounds[pid]=math.hypot(dx,dy)+step,1.5*(max(dx,dy)+.4142135623730951*min(dx,dy))+4*p0+step
    held={}
    for refs,group in ref.items():
        lo=max([mean(bounds[j][0] for j in refs)]+[bounds[x['paths'][0]][0]-x['B'] for x in group])
        hi=min([mean(bounds[j][1] for j in refs)]+[bounds[x['paths'][0]][1]+x['B'] for x in group])
        if lo>hi+1e-9:
            for x in group:held[x['id']]='SHARED_REFERENCE_INFEASIBLE'
    for x in bands:
        if x['m']=='Pair-Skew':
            a,b=[bounds[k] for k in x['paths']]
            if max(a[0]-b[1],b[0]-a[1])>x['B']+1e-9:held[x['id']]='PAIR_NO_SLACK'
    use=[x for x in bands if x['id'] not in held]
    L={p:v[0]for p,v in bounds.items()}
    for _ in range(1500):
        for r in use:
            k,*qs=r['paths']
            t=L[k]-mean(L[q] for q in qs)
            v=math.copysign(max(0,abs(t)-r['B']),t)/(len(qs)+1)
            L[k]-=len(qs)*v
            for q in qs:L[q]+=v
        for k,(a,z) in bounds.items():L[k]=min(z,max(a,L[k]))
        if all(abs(L[r['paths'][0]]-mean(L[q]for q in r['paths'][1:]))<=r['B']+1e-8 for r in use):break
    else:
        for x in use:held[x['id']]='NO_JOINT_LENGTH_WITNESS'
    spec['design_gaps'].extend({'object_id':k,'reason':why}for k,why in held.items())
    spec['feasibility']={'level':'LENGTH_RELAXATION_ONLY','witness_mm':L,'bounds_mm':bounds,'deferred':held}
    return [q for q in proposals if q['id'] not in held]
def compile_new(src,design,folder):
    folder=dest(folder)
    require(not folder.exists(),'new case output must not exist')
    require(src.suffix=='.kicad_pcb' and src.is_file() and src.with_suffix('.kicad_pro').is_file(),'supply blank .kicad_pcb + matching .kicad_pro')
    allowed=set('id board_id family_id budget_s paths targets pairs bus ground reference pitches_mm floor_mm exceptions A serial bol branch_roles dq_stackup'.split())
    require(set(design)<=allowed,'ambiguous/unapproved design metadata '+str(set(design)-allowed))
    name=safe_id(design['id'])
    approval=check_adoption(src,design)
    private_key(True)
    configure(BASE/'audit'/('intake_'+name))
    from board import Copper,k,xy
    from native17 import region_exceptions
    pro=read(src.with_suffix('.kicad_pro'))
    board=Copper(src,set(),refill=False)
    require(not len(board.board.GetTracks()),'a route-free blank is mandatory')
    layers=board.layers
    scale=derive(pro,layers,design.get('pitches_mm',{}),design.get('floor_mm'),design.get('exceptions'))
    region_exceptions(board,scale['manufacturing'])
    net_ids=Counter(p.GetNetname() for f in board.board.GetFootprints()for p in f.Pads()if p.GetNetname())
    free=sorted({n.GetNetname() for n in board.board.GetNetInfo().NetsByName().values() if n.GetNetname()})
    # Count the native pad connections on the required nets. Unnamed mechanical pads have no signal role.
    nets=sorted(n for n,c in net_ids.items()if c>=2 and not n.startswith('unconnected-('))
    require(nets and len(layers)>=2,'no routing universe')
    paths={};coords={}
    for pid,ends in design['paths'].items():
        safe_id(pid)
        require(type(ends)==list and len(ends)==2 and ends[0]!=ends[1],'endpoint pair')
        a,b=[board.pin(x) for x in ends]
        net=a.GetNetname();require(net in nets and net==b.GetNetname(),'mismatched pins '+pid)
        paths[pid]=dict(net=net,pins=ends)
        coords[pid]=xy(a.GetPosition()),xy(b.GetPosition()),not any(a.IsOnLayer(i) and b.IsOnLayer(i) for i in board.layer_id.values())
    require(paths,'no declared paths')
    targets=design.get('targets',sorted(paths))
    require(len(targets)==len(set(targets)) and targets and all(pid in paths for pid in targets),'invalid high-speed mask')
    spec=dict(id=name,board_id=design.get('board_id',name),family_id=design.get('family_id',name),split='new',ddr='DECLARED_ONLY',version=VERSION,
              budget_s=design.get('budget_s',BUDGET_S),memory_limit_mib=MEMORY_MIB,quarantine=False,clean122=False,difficulty='UNCLASSIFIED',nets=nets,editable=free,paths=paths,scales=scale,changes=[],
              micro_gap_max_mm=1.,antipad_extra_mm=.15,return_radius_mm=1.5,reference=design.get('reference',{}),ground=design.get('ground',[]),
              xt={},A=[],neck_regions={},escape=[],serial=design.get('serial',[]),bol=design.get('bol',[]),
              topology_nets=sorted({paths[q]['net'] for q in targets}),topology=[],branch_roles=design.get('branch_roles',{}),design_gaps=[])
    rows1=[];mates={}
    def term(metric,pids,role,definition,**opts):
        require(pids and all(p in paths for p in pids),'missing endpoints')
        rows1.append(dict(id=metric+':'+pids[0],m=metric,paths=pids,net=paths[pids[0]]['net'],unit='mm',source='controlled_visible_intent',role=role,definition=definition,**opts))
    for q in design.get('pairs',[]):
        p,n=q['p'],q['n'];ids=[p,n];pn,nn=[paths[k]['net']for k in ids]
        require(pn!=nn and all(mates.get(a,b)==b for a,b in [(pn,nn),(nn,pn)]),'ambiguous pair')
        mates[pn]=nn;mates[nn]=pn
        term('Pair-Skew',ids,'PN','signed_equivalent_length')
        gap=q.get('gap_mm')
        if gap is None:
            spec['design_gaps'].append(dict(object_id='UCL-Max:'+p,reason='DESIGN_UNKNOWN_GAP'))
        else:
            floor=pro['board']['design_settings']['rules'].get('min_clearance',0)
            require(all(positive(v) and v>=floor-1e-9 for v in (gap.values() if isinstance(gap,dict)else [gap])),'unsupported gap')
            term('UCL-Max',ids,'UCL-Max','max_contiguous_and_half_total',gap=gap,tol=.15,angle=15)
    for q in design.get('bus',[]):
        role=q['role'];p=q['path'];refs=q.get('refs',[])
        require(role in ('CA','CONTROL','DQ','DM_DBI'),'declare bus role')
        if not refs:
            spec['design_gaps'].append(dict(object_id=p,reason='DESIGN_UNKNOWN_REFERENCE'));continue
        require(len(refs) in (1,2) and p not in refs and all(k in paths for k in refs),'reference paths')
        if len(refs)==2:require(mates.get(paths[refs[0]]['net'])==paths[refs[1]]['net'],'invalid strobe/clock pair')
        term('DQ-Mar' if role in ('DQ','DM_DBI') else 'CA-Mar',[p,*refs],role,'signed_equivalent_length')
    if approval:spec['adoption']=approval
    if approval and approval['test_only']:spec['quarantine']=True
    for a in design.get('A',[]):
        require(type(a.get('required',False)) is bool and not a.get('cp_overlap'),'contradictory A origin')
        require(a.get('definition')=='declared_pcb_length_difference' and a.get('unit')=='mm' and a.get('m') in ('Pair-Skew','DQ-Mar','CA-Mar'),'new A supports documented planar length differences only')
        require(a.get('condition') and a.get('source') and all(pid in paths for pid in a['paths']),'missing A evidence')
        require(a.get('role') in ['PN','DQ','CA','CONTROL','DM_DBI'],'A role')
        require(not a.get('required') or (approval and a.get('reference_plane') and a['role']!='DM_DBI'),'required contract is not approved')
        spec['A'].append(dict(a,net=paths[a['paths'][0]]['net'],cp_overlap=False))
    refs=spec['reference']
    if refs:
        require(set(refs)==set(layers),'provide a reference policy for every routable layer')
        for layer,ref in refs.items():
            require(set(ref)=={'layer','net'} and ref['net'] in free and ref['layer'] in layers and ref['layer']!=layer,'unknown reference')
            require(any(q.GetNetname()==ref['net'] and q.IsOnLayer(board.layer_id[ref['layer']]) and not q.GetIsRuleArea()for q in board.board.Zones()),'missing blank reference zone')
        for pid in targets:term('Ref-Max',[pid],'Ref-Max','strict_interior_contreset')
    else:spec['design_gaps'].append(dict(object_id='Ref-Max',reason='DESIGN_UNKNOWN_REFERENCE'))
    for pid in targets:
        net=paths[pid]['net'];spec['xt'][pid]=dict(net=net,mate=mates.get(net))
    if any(set(nets)-{v['net'],v['mate']} for v in spec['xt'].values()):
        term('XT-L',targets,'nonmate','g3l_guard')
    else:spec['design_gaps'].append(dict(object_id='XT-L',reason='NO_NONMATE_OPPORTUNITY'))
    for x in spec['serial']:require(x['net'] in nets and set(x['z_mm'])==set(layers) and x.get('interface'),'serial needs interface and depth')
    spec['B']=restrictions(spec,coords,configure_b(spec,rows1))
    bind(spec,design.get('dq_stackup'))
    for side in ['exam','fixed']:
        target=folder/side/'input.kicad_pcb';target.parent.mkdir(parents=True,exist_ok=True)
        for f in (src,src.with_suffix('.kicad_pro'),src.with_suffix('.kicad_dru')):
            if f.exists():shutil.copyfile(f,target.with_suffix(f.suffix))
        if not src.with_suffix('.kicad_dru').exists():write(target.with_suffix('.kicad_dru'),'(version 1)\n')
    dump(folder/'fixed/waivers.json',dict(schema='fixed-objects/v1',entries=[],protected=['shorting_items','unconnected_items']))
    return freeze_case(folder,spec)
if __name__=='__main__':
    print(compile_new(Path(sys.argv[1]).resolve(),read(sys.argv[2]),Path(sys.argv[3]).resolve()))
