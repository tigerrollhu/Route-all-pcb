"""FreeRouting 2.6.0. Identical blank export and generic repairs for all FR arms."""
from public_geometry import *
from specctra_export import export
RUNTIME=Path(os.environ['B2_RUNTIME'])
JAR=RUNTIME/'freerouting-2.6.0.jar'
JAVA=RUNTIME/'java/bin/java.exe'
def edge_plane(raw,scene,net):
    # Only modify the solver's assumed contact area at unbonded through pads.
    # Keep the candidate task board and its actual zones fixed.
    board=scene.board
    zones=[z for z in board.Zones() if z.GetNetname()==net and not z.GetIsRuleArea()]
    cuts=[]
    if len(zones)!=1:return raw,cuts
    zone=zones[0];lid=zone.GetLayer();layer=board.GetLayerName(lid)
    pattern=r'\(plane '+re.escape(net)+r' \(polygon '+re.escape(layer)+r' 0\s+([- .0-9\n]+)\)\)'
    saved=re.search(pattern,raw)
    if not saved:return raw,cuts
    pts=list(map(float,saved[1].split()))
    poly=Polygon([(x/1000,-y/1000)for x,y in zip(pts[::2],pts[1::2])])
    assert poly.is_valid and abs(poly.area-polyset(zone.Outline()).area)<1e-4
    for pad in scene.pads[net]:
        if pad.GetDrillSize().x<=0 or not pad.IsOnLayer(lid):continue
        linked=[v for v in board.GetConnectivity().GetConnectedItems(pad) if isinstance(v,k.PAD) and v.m_Uuid.AsString()!=pad.m_Uuid.AsString() and v.GetNetname()==net]
        if linked:continue
        x,y,a,b=polyset(pad.GetEffectivePolygon(lid)).bounds
        step=(zone.GetThermalReliefGap()+2*zone.GetMinThickness())/1e6
        region=box(x-step,y-step,a+step,b+step)
        if not region.intersects(poly.exterior):continue
        poly=poly.difference(region)
        assert poly.geom_type=='Polygon' and not poly.interiors and poly.is_valid
        cuts.append(dict(pin=pad.GetParentFootprint().GetReference()+'.'+pad.GetNumber(),box=region.bounds))
    if not cuts:return raw,cuts
    coords='  '.join(f'{x*1000:.1f} {-y*1000:.1f}'for x,y in poly.exterior.coords)
    return raw[:saved.start(1)]+coords+raw[saved.end(1):],cuts
def convert(d,exam,spec,mode):
    b=k.LoadBoard(str(exam));assert b is not None and not len(b.GetTracks())
    shields=shields_for(spec)
    facts=export(b,d/'export.dsn',dict(shields=shields,large_zone_fraction=.25),k)
    pro=read(exam.with_suffix('.kicad_pro'));rules=pro['board']['design_settings']['rules']
    old=next(c for c in pro['net_settings']['classes'] if c['name']=='Default')
    raw=(d/'export.dsn').read_text('utf8')
    layers=facts['layers']
    up=lambda x:math.ceil(1000*x-1e-7)
    hole=up(rules['min_through_hole_diameter']) or up(old['via_drill'])
    w=spec['scales']['manufacturing']['floor_nm']
    w=math.ceil(w/1000)
    via=max(up(rules['min_via_diameter']),hole+up(2*rules['min_via_annular_width']))
    first,tail=raw.split('  (network\n',1)
    first='(pcb local.dsn\n'+first.split('\n',1)[1]
    mapped=[]
    def layer(m):
        key=layers[len(mapped)]
        mapped.append(key)
        return m[1]+('power' if key in shields else 'signal')+m[4]
    first=re.sub(r'(\(layer\s+("(?:\\.|[^"])*"|[^\s()]+)\s+\(type\s+)(signal|power)(\))',layer,first)
    assert len(mapped)==len(layers)
    assert not re.search(r'(?m)^\s*\((wire|via)\s',tail.split('  (wiring\n',1)[1])
    ids=sorted(set(re.findall(r'Via\[0-\d+\]_[0-9.]+:[0-9.]+_um',first)));assert ids
    stacks={}
    for prev in ids:
        olddia,olddrill=[float(t)for t in prev.split('_')[1].split(':')]
        drill=hole if len(ids)==1 else max(hole,math.ceil(olddrill))
        diameter=via if len(ids)==1 else max(via,math.ceil(olddia),drill+up(2*rules['min_via_annular_width']))
        a=first.index('(padstack "'+prev+'"');z=first.index('\n    )',a)
        stack,n=re.subn(r'(\(circle [^()]* )[0-9.]+(\))',lambda m:m[1]+str(diameter)+m[2],first[a:z]);assert n==len(layers)
        first=first[:a]+stack+first[z:]
        new=f'Via[0-{len(layers)-1}]_{diameter}:{drill}_um'
        assert new not in stacks.values()
        stacks[prev]=new
        first=first.replace(prev,new);tail=tail.replace(prev,new)
    oldw=round(1000*old['track_width'],1)
    text=re.sub(r'\(width ([0-9.]+)\)',lambda m:f'(width {w})' if abs(float(m[1])-oldw)<.09 else f'(width {w})' if float(m[1])<w else m[0],
                first+'  (network\n'+tail)
    cuts=[]
    proj=Scene(exam)
    aligned=[]
    for net in sorted({z.GetNetname() for z in proj.board.Zones()if not z.GetIsRuleArea()and z.GetNetname()}):
        try:
            text,marks=edge_plane(text,proj,net)
            cuts.extend([dict(net=net,**c)for c in marks])
        except (AssertionError,ValueError) as err:
            aligned.append(dict(net=net,reason='unsupported contour kept intact'))
    (d/'ordinary.dsn').write_text(text,encoding='utf8')
    save('alignment.json',dict(skips=aligned,cuts=cuts,common_ordinary=sha(d/'ordinary.dsn')))
    if mode!='base':
        text,proof=rules_projection(text,spec)
    else:proof=dict(pairs=[],classes=0,reordered=0)
    save(d/'guidance.json',proof)
    (d/'local.dsn').write_text(text,encoding='utf8')
    save(d/'design.json',dict(case=spec['board_id'],original=sha(exam),tracks_before=0,mode=mode,width_um=w,via_um=via,drill_um=hole,
                            stacks=stacks,cuts=cuts,source=sha(d/'export.dsn'),projection=sha(d/'local.dsn'),export=facts))
    return w
def route(d,w):
    d=Path(os.environ['B2_TEMP'])
    assert RUNTIME.samefile(D) and d.samefile(WORK)
    assert sha(JAR)=='a2929fe37767a71d119f52ac99a1615a9aa2b0538742fa514ddafd72a7785729'
    assert sha(JAVA)=='5808527e3dfc4eb285c7664ba356bc267055ef906e83ed4660d9f7976da7349b'
    home=d/'offline';profile=home/'profile';profile.mkdir(parents=True)
    hosts=home/'hosts';hosts.write_text('127.0.0.1 localhost\n::1 localhost\n',encoding='ascii')
    config=dict(version='2.6.0',gui=dict(enabled=False),api_server=dict(enabled=False),mcp_server=dict(enabled=False,stdio=False),
        profile=dict(id='00000000-0000-0000-0000-000000000001',email='',allow_telemetry=False,allow_contact=False),
        usage_and_diagnostic_data=dict(disable_analytics=True,track_window_changed=False,track_button_clicked=False),
        feature_flags=dict(multi_threading=False,save_jobs=False),router=dict(fanout=dict(enabled=False),optimizer=dict(enabled=False),
        automatic_neckdown=False,neck_width_um=w,max_threads=1,job_timeout='00:20:00',
        autorouter=dict(ignore_net_classes=[],max_passes=999,max_threads=1,start_necked=False,fallback_strategies='')))
    save(profile/'freerouting.json',config);save(d/'settings.json',config)
    env={k:v for k,v in os.environ.items() if k.upper()in ['PATH','SYSTEMROOT','WINDIR','TMP','TEMP']}
    env.update({x:str(home) for x in ['USERPROFILE','HOME','APPDATA','LOCALAPPDATA','XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_CACHE_HOME']})
    env.update(FREEROUTING__PROFILE__ALLOW_TELEMETRY='false',FREEROUTING__USAGE_AND_DIAGNOSTIC_DATA__DISABLE_ANALYTICS='true')
    cmd=[str(JAVA),'-XX:-UsePerfData','-XX:ActiveProcessorCount=1','-Xmx1600m','-Djava.awt.headless=true','-Dfile.encoding=UTF-8','-Djava.home='+str(RUNTIME/'java'),'-Duser.dir='+str(d),
        '-Duser.home='+str(home),'-Djava.io.tmpdir='+str(d),'-Djava.net.useSystemProxies=false','-Djdk.net.hosts.file='+str(hosts),
        '-Dhttp.proxyHost=off.invalid','-Dhttp.proxyPort=1','-Dhttps.proxyHost=off.invalid','-Dhttps.proxyPort=1','-DsocksProxyHost=off.invalid','-DsocksProxyPort=1',
        '-jar',str(JAR),'-de','local.dsn','-do','result.ses','--user_data_path='+str(profile),'--gui.enabled=false',
        '--api_server.enabled=false','--mcp_server.enabled=false','--mcp_server.stdio=false','--profile.allow_telemetry=false',
        '--profile.allow_contact=false','--usage_and_diagnostic_data.disable_analytics=true','--feature_flags.save_jobs=false',
        '--router.max_threads=1','--router.autorouter.max_threads=1','--router.job_timeout=00:20:00','--router.autorouter.max_passes=999',
        '--router.fanout.enabled=false','--router.optimizer.enabled=false','--router.automatic_neckdown=false',
        '--router.neck_width_um='+str(w),'--router.autorouter.start_necked=false']
    ts=time.perf_counter()
    rc=run('freerouting',cmd,1245,env=env)
    elapsed=time.perf_counter()-ts
    assert (d/'result.ses').is_file()
    journal=(profile/'freerouting.log')if (profile/'freerouting.log').is_file()else d/'freerouting.log'
    notes=journal.read_text('utf8',errors='ignore')
    save('engine.json',dict(exit=rc,seconds=elapsed,jar=sha(JAR),java=sha(JAVA),analytics_disabled='analytics are disabled'in notes.lower(),ses=sha(d/'result.ses')))
def rules_projection(text,spec):
    """Expose partner groups, guarded minimum clearance and public bus-first order to DSN.
    These directives express neither simultaneous pair routing nor length windows.
    """
    import collections
    ranks={};mates=[];data=spec['paths'];units={}
    for r in spec['B']:
        if r['m']not in ('Pair-Skew','UCL-Max','DQ-Mar','CA-Mar','XT-L','Ref-Max')or r.get('diagnostic_reason')or r.get('role')=='DM_DBI':continue
        m=r['m']
        for pid in r.get('paths',[]):
            n=data[pid]['net']
            rank={'Pair-Skew':1,'DQ-Mar':2,'CA-Mar':3,'XT-L':4}.get(m,5)
            ranks[n]=min(rank,ranks.get(n,8))
        if m=='UCL-Max':
            a,b=[data[v]['net']for v in r['paths']]
            nominal=min(r['gap'].values()) if isinstance(r['gap'],dict)else r['gap']
            fail=1000*nominal*(1-r['tol'])
            names=tuple(sorted([a,b]))
            if names not in units:units[names]=fail
    head,body=text.split('  (network\n',1)
    body,tail=body.split('  (wiring\n',1)
    network,cls=body.split('    (class ',1);cls='    (class '+cls
    tok=r'"(?:\\.|[^"])*"|[^\s()]+'
    netre=re.compile(r'(?ms)^    \(net ('+tok+r').*?^    \)\s*?(?:\r?\n|$)')
    def decode(t):return json.loads(t)if t.startswith('"')else t
    sections=netre.findall(network)
    blocks=[m.group(0) for m in netre.finditer(network)]
    pairs=[(decode(token),block)for token,block in zip(sections,blocks)]
    ordered=0
    if blocks and ''.join(blocks).strip()==network.strip():
        order=sorted(enumerate(pairs),key=lambda q:(ranks.get(q[1][0],8),q[0]))
        ordered=sum(j!=p[0] for j,p in enumerate(order))
        network=''.join(q[1]for _,q in order)
    # A class-level guard affects unrelated conductors too. Require a visible pad escape margin.
    # Only translate when the conservative escape test allows the lower band.
    d=Path.cwd();board=k.LoadBoard(str(SRC))
    pads=collections.defaultdict(list)
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname():pads[p.GetNetname()].append(p)
    token_pattern=re.compile(tok)
    shapes={}
    def contact(p,l):
        key=(p.m_Uuid.AsString(),l)
        if key not in shapes:shapes[key]=polyset(p.GetEffectivePolygon(l))
        return shapes[key]
    all_layers=list(board.GetEnabledLayers().CuStack())
    class_regex=re.compile(r'(?ms)^    \(class ('+tok+r')\s+(.*?)^      \(circuit\n(.*?)^    \)\n')
    memberships={}
    for record in class_regex.finditer(cls):
        for name in token_pattern.findall(record[2]):memberships[decode(name)]=record[1]
    for seq,(nets,need) in enumerate(units.items()):
        first=memberships.get(nets[0]);second=memberships.get(nets[1])
        if first is None or first!=second:
            mates.append(dict(nets=nets,required_um=need,projection='UNSUPPORTED_MULTI_CLASS'));continue
        # Test actual shared copper layers and pad shapes, including rotated pads.
        dmin=1.e6
        for n in nets:
            for p in pads[n]:
                cen=p.GetPosition();u=p.GetSize()
                for name,others in pads.items():
                    if n==name:continue
                    for q in others:
                        cp=q.GetPosition()
                        if abs(cen.x-cp.x)>3e6 or abs(cen.y-cp.y)>3e6:continue
                        for lid in all_layers:
                            if p.IsOnLayer(lid) and q.IsOnLayer(lid):
                                a0,a1=contact(p,lid),contact(q,lid)
                                if a0.is_empty or a1.is_empty:continue
                                dmin=min(dmin,1000*a0.distance(a1))
        ok=dmin>=need-1.e-6
        mates.append(dict(nets=nets,required_um=need,original_class=first,pad_proxy_um=dmin if dmin<1.e6 else None,projection='DSN_CLASS_LOWER'if ok else 'ORDER_ONLY_ESCAPE_LIMIT'))
    inserted=[]
    def replace(m):
        entries=token_pattern.findall(m[2]);bucket={decode(t):t for t in entries}
        mapped=set()
        for j,p in enumerate(mates):
            if p['projection']!='DSN_CLASS_LOWER' or p['original_class']!=m[1] or not all(v in bucket for v in p['nets']):continue
            tokens=[bucket[n]for n in p['nets']]
            cn='HS_G'+str(j+1);fields=m[3]
            ca=re.search(r'\(clearance\s+([\d.]+)\)',fields)
            if not ca:
                p['projection']='ORDER_ONLY_NO_RULE';continue
            value=max(float(ca[1]),math.ceil(p['required_um']*10-1e-8)/10)
            fields=fields[:ca.start(1)]+str(value)+fields[ca.end(1):]
            inserted.append('    (class '+cn+' '+' '.join(tokens)+'\n      (circuit\n'+fields+'    )\n')
            mapped.update(tokens);p['class_name']=cn;p['projected_um']=value
        if not mapped:return m[0]
        rem=[n for n in entries if n not in mapped]
        return ('    (class '+m[1]+' '+' '.join(rem)+'\n      (circuit\n'+m[3]+'    )\n') if rem else ''
    updated=class_regex.sub(replace,cls)
    for r in mates:
        if r['projection']=='DSN_CLASS_LOWER' and 'class_name'not in r:r['projection']='ORDER_ONLY_NO_CLASS'
    cls=''.join(inserted)+updated
    output=head+'  (network\n'+network+cls+'  (wiring\n'+tail
    assert output.count('(net ')==text.count('(net ')
    proof=dict(pairs=mates,classes=len(inserted),reordered=ordered,requested_nets=len(ranks),
        layer_policy=shields_for(spec),net_priority='pair, DQ, CA, fixed targets, others',paired_routing=False,
        clearance_scope='Lower projection to net classes with pad proxy check, not an upper band or a native coupled pair.')
    return output,proof

def native(d,exam,spec,mode):
    assert mode=='base'
    b=k.LoadBoard(str(exam))
    assert not len(b.GetTracks())
    assert k.ExportSpecctraDSN(b,str(d/'export.dsn'))
    raw=(d/'export.dsn').read_text('utf8')
    raw='(pcb local.dsn\n'+raw.split('\n',1)[1]
    raw=raw.replace('(type jumper)','(type signal)')
    (d/'local.dsn').write_text(raw,encoding='utf8')
    shutil.copyfile(d/'local.dsn',d/'ordinary.dsn')
    return math.ceil(spec['scales']['manufacturing']['floor_nm']/1000)

def execute(spec,method):
    assert method in ('FR_base','FR_guided','FR_post')
    mode=method.split('_')[1];d=WORK
    save('empty.json',stats(k.LoadBoard(str(SRC)),spec))
    log('convert_start')
    try:w=convert(d,SRC,spec,mode)
    except (AssertionError,ValueError) as exc:
        log('native_dsn_fallback',error=str(exc))
        w=native(d,SRC,spec,mode)
    log('export',dsn=sha(d/'local.dsn'),ordinary=sha(d/'ordinary.dsn'))
    route(d,w)
    b=k.LoadBoard(str(SRC))
    assert not len(b.GetTracks())
    ses=d/'result.ses'
    assert k.ImportSpecctraSES(b,str(ses))
    sig=sha(ses);n=0;nv=0
    for ix,obj in enumerate(b.GetTracks()):
        assert obj.GetNetname() in spec['editable'],obj.GetNetname()
        if isinstance(obj,k.PCB_VIA):nv+=1
        else:n+=1
        obj.SetUuidDirect(k.KIID(str(uuid.uuid5(uuid.NAMESPACE_URL,'B2:'+sig+':'+str(ix)))))
    assert n>0
    fixed=k.LoadBoard(str(SRC))
    for obj in b.GetTracks():
        net=fixed.FindNet(obj.GetNetname()) if obj.GetNetname() else fixed.FindNet(0)
        assert net is not None
        item=obj.Duplicate()
        item.SetParent(fixed);item.SetUuidDirect(obj.m_Uuid);item.SetNet(net);fixed.Add(item)
    assert len(fixed.GetTracks())==len(b.GetTracks())
    b=fixed
    b.BuildConnectivity()
    raw=dump_pcb(b,'raw')
    save('import.json',dict(segments=n,vias=nv,seed_label=sys.argv[2],sha256=sha(raw),after_ses_edit='NONE'))
    original=check(b,spec,'native')
    result=original
    zero=[t for t in b.GetTracks()if not isinstance(t,(k.PCB_VIA,k.PCB_ARC))and t.GetStart()==t.GetEnd()]
    if zero:
        for t in zero:b.RemoveNative(t)
        alt=dump_pcb(b,'normal')
        follow=check(b,spec,'normalcheck')
        from edits import nonworse
        ok=nonworse(follow,original)
        if ok:raw=alt;result=follow
        log('zero_length_import',count=len(zero),accepted=ok)
    from edits import finish
    finish(raw,spec,result,mode=='post')
