"""KiCad 10 physical evaluator. Never opens the original in pcbnew, imports routing only."""
from common17 import *
from board import Copper,k,xy,polyset,track_line,Unverified
from identity import same_design
from exam_native import native_report
from exam_waivers import classify,NON_COPPER
from shapely.geometry import Polygon
from shapely.ops import unary_union
import gc,subprocess,tempfile
from uuid import uuid5,NAMESPACE_URL
from itertools import chain
def region_exceptions(b,rule):
    regions=[]
    for entry in rule['exceptions']:
        if entry.get('zone_name'):
            found=[z for z in b.board.Zones() if z.GetZoneName()==entry['zone_name'] and z.GetIsRuleArea()]
            require(len(found)==1,'missing/ambiguous named rule area '+entry['zone_name'])
            region=polyset(found[0].Outline())
            layers=[ly for ly in entry['layers'] if found[0].IsOnLayer(b.layer_id[ly])]
        else:
            region=Polygon(entry['polygon']);layers=entry['layers']
        require(not region.is_empty and region.is_valid and layers,'invalid manufacturing region')
        regions.append((entry,region,set(layers)))
    return regions
def allowed_width(geom,layer,net,w,policy,regions):
    if w>=policy['floor_nm']:return True,[]
    valid=[(e,area) for e,area,layers in regions if layer in layers and
           (not e.get('nets') or net in e['nets']) and w>=e['min_nm'] and area.intersects(geom)]
    if valid and unary_union([a for e,a in valid]).covers(geom):
        return True,[e['evidence'] for e,g in valid]
    return False,[]
def manufacturing(b,policy):
    regions=region_exceptions(b,policy)
    ok=[];fail=[];total=0;minimum=None
    for t in b.board.GetTracks():
        if isinstance(t,k.PCB_VIA):continue
        total+=1;w=int(t.GetWidth());minimum=w if minimum is None else min(w,minimum)
        if w>=policy['floor_nm']:continue
        ly=t.GetLayerName();net=t.GetNetname()
        passed,evidence=allowed_width(track_line(t),ly,net,w,policy,regions)
        (ok if passed else fail).append(dict(uid=t.m_Uuid.AsString(),net=net,layer=ly,width_nm=w,start=xy(t.GetStart()),end=xy(t.GetEnd()),
                                            arc=isinstance(t,k.PCB_ARC),exception=evidence))
    return dict(inspected=total,minimum_nm=minimum,required_nm=policy['floor_nm'],violations=fail,exceptions=ok,status='FAIL' if fail else 'PASS')
def fingerprint(b):
    active=set(b.layer_id.values())
    def pad(p):
        layers=tuple(ly for ly in p.GetLayerSet().Seq() if not k.IsCopperLayer(ly) or ly in active)
        if (not p.GetNetname() and p.GetAttribute()==k.PAD_ATTRIB_NPTH
            and p.GetSize().x==p.GetDrillSize().x and p.GetSize().y==p.GetDrillSize().y):
            # KiCad's legacy import expands masks for purely mechanical non-plated holes.
            layers=()
        return (p.GetNumber(),p.GetNetname(),p.GetPosition().x,p.GetPosition().y,p.GetSize().x,p.GetSize().y,
                p.GetDrillSize().x,p.GetDrillSize().y,int(p.GetAttribute()),int(p.GetShape()),
                layers,round(p.GetOrientationDegrees()%360,6))
    return sorted((f.GetReference(),f.GetPosition().x,f.GetPosition().y,tuple(sorted(pad(p) for p in f.Pads()))) for f in b.board.GetFootprints())
def same(a,b):
    return same_design(a,b) and fingerprint(a)==fingerprint(b)
def redundant_disks(board,floor_nm):
    """Remove a zero-length end-cap only when two existing same-width ends each cover the entire disk.
    Under-width items always remain visible to the independent manufacturing scan.
    """
    zero={};endpoints=defaultdict(set)
    for t in board.GetTracks():
        if isinstance(t,(k.PCB_ARC,k.PCB_VIA)) or t.GetWidth()<floor_nm:continue
        meta=(t.GetNetname(),t.GetLayerName(),int(t.GetWidth()))
        uid=t.m_Uuid.AsString()
        a=(t.GetStart().x,t.GetStart().y);b=(t.GetEnd().x,t.GetEnd().y)
        if a==b:zero[uid]=meta+a
        else:
            endpoints[meta+a].add(uid);endpoints[meta+b].add(uid)
    return {uid:dict(net=q[0],layer=q[1],width_nm=q[2],center_nm=q[3:],covering=sorted(endpoints[q]))
            for uid,q in zero.items() if len(endpoints[q])>=2}
def restore(folder,src,out,spec,kind):
    full=folder/'fixed/input.kicad_pcb'
    target=set(spec['nets'])
    try:incoming=Copper(src,set(),full,refill=False)
    except MemoryError:raise
    except Exception as why:raise Rejected(f'KiCad cannot read the submitted board: {why}') from why
    if kind not in ('human','archive','automatic','width'):
        accept(not incoming.repaired_ids.get('trace'),'non-unique input routing identities')
    canonical=Copper(full,target,refill=True)
    require(not len(canonical.board.GetTracks()),'unrouted task blank required')
    where='fixed'
    if not same(canonical,incoming):
        exam=Copper(folder/'exam/input.kicad_pcb',set(),refill=False)
        accept(same(exam,incoming),'wrong PCB, zone, footprint, pad or outline')
        where='exam';del exam
    groups={n:canonical.groups(n) for n in spec['nets']}
    require(min(groups.values())>=1 and sum(groups.values())>len(groups),'no routing obligations')
    board=canonical.board
    # Never inherit a submitted (possibly disabled) ruleset, zone fill or netlist.
    fixed_ids={it.m_Uuid.AsString() for it in chain(board.GetFootprints(),board.Zones(),board.GetDrawings())}
    for f in board.GetFootprints():
        fixed_ids.update(it.m_Uuid.AsString() for it in chain(f.Pads(),f.GraphicalItems(),f.GetFields(),f.Zones()))
    editable=set(spec['editable'])
    collisions=0;received=set()
    covered=redundant_disks(incoming.board,spec['scales']['manufacturing']['floor_nm'])
    for item in incoming.board.GetTracks():
        net=item.GetNetname()
        accept(net in editable,('unexpected copper net',net))
        ni=board.FindNet(net) if net else board.FindNet(0)
        accept(ni is not None,'unbound copper')
        uid=item.m_Uuid.AsString()
        accept(uid not in received,'duplicate submitted conductor')
        received.add(uid)
        if uid in covered:continue
        original=uid
        if uid in fixed_ids:
            accept(kind in ('human','archive','automatic','width'),'reserved item identity')
            collisions+=1
            while uid in fixed_ids:uid=str(uuid5(NAMESPACE_URL,'restore17:'+uid))
        fixed_ids.add(uid)
        q=item.Duplicate()
        q.SetParent(board);q.SetUuidDirect(item.m_Uuid if uid==original else k.KIID(uid));q.SetNet(ni)
        board.Add(q)
    require(k.SaveBoard(str(out),board,True),'canonical write failed')
    return dict(view=where,groups=groups,normalized=dict(incoming.repaired_ids),uid_collisions=collisions,
                covered_disks=covered,submitted_tracks=len(received)-len(covered))
def drc_and_board(folder,src,job,spec,kind):
    require(k.GetBuildVersion().startswith('10.0.6'),'this package was validated against KiCad 10.0.6')
    template=folder/'fixed/input.kicad_pcb'
    copper=job/'measured.kicad_pcb'
    start=time.monotonic()
    view=restore(folder,src,copper,spec,kind)
    gc.collect()
    print('restored',spec['id'],round(time.monotonic()-start,2),flush=True)
    native=job/'native'
    native_report(copper,template,native,include_warnings=True)
    flags=read(native/'drc.json')
    stat,errors=classify(flags,read(native/'roles.json'),read(folder/'fixed/waivers.json'))
    actual=Counter(x['type'] for x in flags['violations'] if x['severity']=='error')
    stat['warnings']=Counter(x['type'] for x in flags['violations'] if x['severity']=='warning')
    stat['error_caps']=sorted(k for k,v in actual.items() if v>=199 and k not in NON_COPPER and not (k=='copper_edge_clearance' and flags.get('edge_partition_attempted')==3))
    stat['warning_caps']=sorted(k for k,v in stat['warnings'].items() if v>=199)
    print('native',len(errors),round(time.monotonic()-start,2),flush=True)
    complete=Copper(copper,set(spec['editable']),template,refill=True)
    require(len(complete.board.GetTracks())==view['submitted_tracks'],'routed item loss')
    require(complete.layers==spec['scales']['layers'],'layer order mismatch')
    for key,x in spec['paths'].items():
        require(all(complete.pin(pin).GetNetname()==x['net'] for pin in x['pins']),'endpoint drift '+key)
    count={n:complete.groups(n) for n in spec['nets']}
    total=sum(v-1 for v in view['groups'].values());left=sum(v-1 for v in count.values())
    require(total>0 and min(count.values())>=1,'no routing opportunity')
    tech=manufacturing(complete,spec['scales']['manufacturing'])
    ok=not (left or errors or stat['error_caps'] or tech['violations'])
    l1=dict(layout=True,identity=True,view=view['view'],initial=view['groups'],final=count,required_links=total,unmet_links=left,
        Rout=100*(total-left)/total,Copper_DRV=len(errors),native=stat,manufacturing=tech,geometry_CP=int(ok),
        WL=math.fsum(t.GetLength()/1e6 for t in complete.board.GetTracks() if not isinstance(t,k.PCB_VIA)),
        Via=sum(isinstance(t,k.PCB_VIA) for t in complete.board.GetTracks()),
        target_WL=math.fsum(e.length for n in spec['nets'] for e in complete.tracks[n]),target_Via=sum(len(complete.vias[n])for n in spec['nets']),
        manifest_view=view['view'],normalized=view['normalized'],uid_collisions=view['uid_collisions'],covered_disks=view['covered_disks'])
    return complete,l1,errors
def uncoupled_probe(folder,job,spec,b):
    if not any(r['definition']=='native_KiCad10_context_max' for r in spec['A']):return {}
    src=job/'measured.kicad_pcb';pro=folder/'fixed/input.kicad_pro'
    rules=pro.with_suffix('.kicad_dru').read_text('utf-8-sig')
    pattern=r'(?m)^([ \t]*\(constraint\s+diff_pair_uncoupled\s+\(max\s+)([\d.]+)mm(\))'
    changed,n=re.subn(pattern,lambda m:m[1]+'0.000001mm'+m[3],rules)
    require(n>0,'no applicable native probe contexts')
    dest=job/'native/uncoupled.json'
    with tempfile.TemporaryDirectory() as td:
        temp=Path(td)/'input.kicad_pcb'
        shutil.copyfile(src,temp);shutil.copyfile(pro,temp.with_suffix('.kicad_pro'))
        temp.with_suffix('.kicad_dru').write_text(changed,encoding='utf-8')
        cli=Path(sys.executable).with_name('kicad-cli.exe')
        with (job/'native/uncoupled.log').open('wb') as log:
            subprocess.run([str(cli),'pcb','drc','--refill-zones','--format','json','--severity-all','--units','mm','-o',str(dest),str(temp)],
                           cwd=td,check=True,stdout=log,stderr=log,timeout=3600)
    uid={t.m_Uuid.AsString():t.GetNetname() for t in b.board.GetTracks()}
    result=defaultdict(list)
    for v in read(dest)['violations']:
        if v['type']!='diff_pair_uncoupled_length_too_long':continue
        ns={uid.get(i.get('uuid')) for i in v['items']}-{None}
        if len(ns)<2:
            ns.update(n for n in spec['nets'] if any('['+n+']' in it['description'] for it in v['items']))
        vals=re.findall(r'([-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)\s*mm',v['description'])
        if len(ns)==2 and len(vals)>=2:result['|'.join(sorted(ns))].append(float(vals[-1]))
    return dict(result)
