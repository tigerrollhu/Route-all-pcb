"""BGA escape is existence of a legal same-net copper connection to the exterior."""
from collections import defaultdict
from shapely import STRtree
from shapely.geometry import Point,Polygon
from board import k,xy,polyset,track_line


def copper_fault(kind):
    if kind in {"unconnected_items","dangling_track","dangling_via","track_dangling","via_dangling"}:
        return False
    return not any(token in kind for token in ("silk","courtyard","solder_mask","lib_","text_","schematic","footprint_type"))


def legal_components(b,net,blocked):
    """Remove only DRC-implicated copper, retaining separate zone islands and plated contacts."""
    parent={}
    def root(key):
        parent.setdefault(key,key)
        while parent[key]!=key:
            parent[key]=parent[parent[key]];key=parent[key]
        return key
    witness={}
    for layer,lid in b.layer_id.items():
        keys=[];geom=[]
        def add(key,shape,center):
            if key in blocked or shape.is_empty:return
            root(key);keys.append(key);geom.append(shape);witness[key]=center
        for p in b.pads[net]:
            if p.IsOnLayer(lid):
                add(p.m_Uuid.AsString(),polyset(p.GetEffectivePolygon(lid)),Point(xy(p.GetPosition())))
        for e in b.tracks[net]:
            if e.layer==layer:add(e.uid,e.geom.buffer(e.width/2),e.geom)
        for v in b.vias[net]:
            if v.IsOnLayer(lid):
                pt=Point(xy(v.GetPosition()))
                add(v.m_Uuid.AsString(),pt.buffer((v.GetWidth(lid) if v.FlashLayer(lid) else v.GetDrillValue())/2e6),pt)
        for z in b.board.Zones():
            if z.GetNetname()!=net or z.m_Uuid.AsString() in blocked or not z.HasFilledPolysForLayer(lid):continue
            copper=polyset(z.GetFilledPolysList(lid))
            for i,g in enumerate(getattr(copper,"geoms",[copper])):
                add((z.m_Uuid.AsString(),lid,i),g,g)
        if keys:
            i,j=STRtree(geom).query(geom,predicate="intersects")
            for a,c in zip(i[i<j],j[i<j]):parent[root(keys[a])]=root(keys[c])
    components=defaultdict(list)
    for uid,w in witness.items():components[root(uid)].append(w)
    return {uid:components[root(uid)] for uid in witness}


def escape(engine,rule):
    b=engine.b
    boundary=Polygon(rule["boundary"])
    failed=[];assessed=[];internal=[]
    for pin in rule["pins"]:
        p=b.pin(pin)
        uid=p.m_Uuid.AsString()
        net=p.GetNetname()
        if rule.get("outside_pad_required") and not any(
                not boundary.covers(Point(xy(other.GetPosition()))) for other in b.pads[net]):
            internal.append(pin);continue
        assessed.append(pin)
        if uid in engine.fanout_excluded:
            failed.append(pin);continue
        escaped=False
        needs_geometry=True
        if k.GetMajorMinorVersion().split('.')[0]=='10':
            connected=[item for item in b.board.GetConnectivity().GetConnectedItems(p) if item.GetNetname()==net]
            if not any(item.m_Uuid.AsString() in engine.fanout_excluded for item in connected):
                for item in connected:
                    if isinstance(item,k.ZONE):continue
                    if not boundary.covers(Point(xy(item.GetPosition()))):
                        escaped=True;break
                    if isinstance(item,k.PCB_TRACK) and not isinstance(item,k.PCB_VIA) and not boundary.covers(track_line(item)):
                        escaped=True;break
                needs_geometry=not escaped and any(isinstance(it,k.ZONE) for it in connected)
        if needs_geometry and not escaped:
            if net not in engine.escape_components:
                engine.escape_components[net]=legal_components(b,net,engine.fanout_excluded)
            escaped=any(not boundary.covers(g) for g in engine.escape_components[net].get(uid,[]))
        if not escaped:failed.append(pin)
    engine.escape_detail=dict(failed_pins=failed,method="legal_copper_v1")
    if rule.get("outside_pad_required"):engine.escape_detail["internal_pins_excluded"]=internal
    return engine.ratio([pin not in set(failed) for pin in assessed])
