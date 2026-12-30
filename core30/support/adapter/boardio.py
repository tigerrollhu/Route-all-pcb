"""Public-input import and native measurements. No benchmark or score dependencies."""
from entry import *
import kquiet
import pcbnew as k
def fill(board):
    from kboard import dedupe_zone_uuids
    changes=dedupe_zone_uuids(list(board.Zones()))
    if changes:log('duplicate_zone_ids',count=len(changes))
    if board.Zones() and not k.ZONE_FILLER(board).Fill(board.Zones()):raise RuntimeError('native fill failed')
    board.BuildConnectivity()
def stats(board,spec):
    fill(board)
    nets=set(spec['editable'])-{''};by=defaultdict(dict);pads=0
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            n=pad.GetNetname()
            if n in nets:by[n][pad.m_Uuid.AsString()]=pad;pads+=1
    nets=set(by);con=board.GetConnectivity();opens={}
    for n in sorted(nets):
        left=by[n].copy();groups=[]
        while left:
            key,p=left.popitem();keys=[key]
            for q in con.GetConnectedItems(p):
                if isinstance(q,k.PAD)and q.GetNetname()==n:
                    h=q.m_Uuid.AsString()
                    if h in left:keys.append(h);left.pop(h)
            groups.append(sorted(keys))
        if len(groups)>1:opens[n]=groups
    tracks=0;vias=0;geometry=[];length=defaultdict(float);per=defaultdict(list)
    for t in board.GetTracks():
        n=t.GetNetname()
        if isinstance(t,k.PCB_VIA):
            vias+=1;row=(n,'v',t.GetPosition().x,t.GetPosition().y,t.TopLayer(),t.BottomLayer(),t.GetDrillValue(),t.GetWidth(t.TopLayer()))
        else:
            tracks+=1;length[n]+=t.GetLength()/1e6
            a,b=sorted([(t.GetStart().x,t.GetStart().y),(t.GetEnd().x,t.GetEnd().y)])
            row=(n,'t',t.GetLayer(),a,b,t.GetWidth())
        geometry.append(row);per[n].append(row)
    miss=sum(len(g)-1 for g in opens.values())
    return dict(tracks=tracks,vias=vias,unmet=miss,open_nets=sorted(opens),net_count=len(nets),pad_count=pads,link_progress=(1-miss/(pads-len(nets)))if pads>len(nets)else None,
        geometry=digest(sorted(geometry)),net_geometry={n:digest(sorted(q)) for n,q in per.items()},planar_mm=dict(length),WL_mm=sum(length.values()))
# The largest finished boards need 150 to 300 s on one core. This limit only ends a KiCad that hangs. tools_env allows 1200 s for the whole call.
DRC_S=900
REQ=0
def check(board,spec,name):
    global REQ
    n=REQ;REQ+=1
    with one_core():
        z=stats(board,spec)
        tag='native_'+str(n)
        material=dump_pcb(board,tag)
        root=Path(os.environ['B2_RUNTIME']);temp=Path(os.environ['B2_TEMP'])
        assert root.samefile(D)and temp.samefile(WORK) and ac()
        for name0 in ['tmp','home']:(WORK/name0).mkdir(exist_ok=True)
        # The model reads this report. Same language on every PC.
        conf=WORK/'cfg/10.0/kicad_common.json';conf.parent.mkdir(parents=True,exist_ok=True)
        settings=read(conf) if conf.exists() else {};settings.setdefault('system',{})['language']='English';save(conf,settings)
        env=dict(os.environ)
        env.update(PATH=';'.join([str(root/'bin'),str(Path(os.environ['SystemRoot'])/'System32')]),TEMP=str(temp/'tmp'),TMP=str(temp/'tmp'),TMPDIR=str(temp/'tmp'),
           KICAD_CONFIG_HOME=str(temp/'cfg'),HOME=str(temp/'home'),HOMEDRIVE=temp.drive,HOMEPATH='\\home',
           USERPROFILE=str(temp/'home'),APPDATA=str(temp/'roaming'),LOCALAPPDATA=str(temp/'local'),KICAD_THREADS='1',NUMBER_OF_PROCESSORS='1')
        start=time.monotonic();out=WORK/(tag+'.drc.json')
        log('native_start',index=n,name=name,submitted=sha(material))
        run(tag,[root/'bin/kicad-cli.exe','pcb','drc','--refill-zones','--severity-all','--format','json','--units','mm','-o',out.name,material.name],DRC_S,env,crash_retry=True,cwd=temp)
        report=read(out);zz=report['violations'];missing=len(report['unconnected_items'])
        z.update(issues=dict(Counter(q['type']for q in zz)),error_types=dict(Counter(q['type']for q in zz if q['severity']=='error')),
          report_sha=sha(out),native_count=len(zz),native_open=missing,query=n,check_s=time.monotonic()-start)
        log('native_end',index=n,name=name,issues=len(zz),disconnected=missing,seconds=z['check_s'])
        save(name+'.json',z);return z
def apply(source,board,model,tag):
    import pcbr_io
    v=pcbr_io.routes_to_apply_json(source,model)
    layer={board.GetLayerName(i):i for i in board.GetEnabledLayers().CuStack()}
    seq=0
    def add(x,n):
        nonlocal seq
        net=board.FindNet(n)
        assert net is not None
        x.SetParent(board);x.SetNet(net)
        x.SetUuidDirect(k.KIID(str(uuid.uuid5(uuid.NAMESPACE_URL,'B2/'+tag+'/'+str(seq)))))
        seq+=1
        board.Add(x)
    for t in v['tracks']:
        a,z=t['pts'];x=k.PCB_TRACK(board);x.SetStart(k.VECTOR2I(*a));x.SetEnd(k.VECTOR2I(*z))
        x.SetLayer(layer[t['layer']]);x.SetWidth(t['width']);add(x,t['net'])
    for t in v['vias']:
        x=k.PCB_VIA(board)
        kind=k.VIATYPE_BLIND if {layer[t['top']],layer[t['bot']]}&{k.F_Cu,k.B_Cu}else k.VIATYPE_BURIED
        x.SetViaType({'through':k.VIATYPE_THROUGH,'blind':kind,'micro':k.VIATYPE_MICROVIA}[t['type']])
        x.SetPosition(k.VECTOR2I(t['x'],t['y']));x.SetWidth(t['dia']);x.SetDrill(t['drill']);x.SetLayerPair(layer[t['top']],layer[t['bot']]);add(x,t['net'])
    return board
def dump_pcb(board,name):
    p=WORK/(name+'.kicad_pcb')
    assert k.SaveBoard(str(p),board,True)
    for ext in ('.kicad_pro','.kicad_dru'):shutil.copyfile(SRC.with_suffix(ext),p.with_suffix(ext))
    return p
