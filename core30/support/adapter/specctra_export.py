"""Specctra export/import policy. Operate on disposable copies; restore zones from the frozen input."""
import re


def protect_layers(path,layers,shields):
    text=path.read_text(encoding="utf8")
    # KiCad exports layer declarations first, in copper stack order. Use their
    # actual DSN names (custom names and spaces are legal).
    header=re.search(r'(?m)^\s*\(structure\s*$',text)
    if not header:raise ValueError('missing DSN structure')
    boundary=re.search(r'(?m)^\s*\(boundary\b',text[header.end():])
    if not boundary:raise ValueError('missing DSN board boundary')
    end=header.end()+boundary.start()
    prefix=text[header.end():end]
    pattern=re.compile(r'(\(layer\s+("(?:\\.|[^"])*"|[^\s()]+)\s+\(type\s+)(signal|power)(\))')
    decl=list(pattern.finditer(prefix))
    if len(decl)!=len(layers) or set(shields)-set(layers):raise ValueError("DSN layer mapping incomplete")
    if '(autoroute_settings' in text:raise ValueError("unexpected pre-existing autoroute_settings")
    settings=[]
    it=iter(layers)
    def replace(m):
        name=next(it)
        if name not in shields:return m[0]
        settings.append('      (layer_rule '+m[2]+' (active off))')
        return m[1]+'power'+m[4]
    patched=pattern.sub(replace,prefix)
    if settings:patched+='\n    (autoroute_settings\n'+'\n'.join(settings)+'\n    )\n'
    path.write_text(text[:header.end()]+patched+text[end:],encoding="utf8")


def export(board,destination,policy,k):
    layers=[board.GetLayerName(l) for l in board.GetEnabledLayers().CuStack()]
    shields=set(policy['shields'])
    if shields & {layers[0],layers[-1]} or shields-set(layers):raise ValueError('invalid shield layers')
    bounds=board.GetBoardEdgesBoundingBox();area=bounds.GetWidth()*bounds.GetHeight()
    removed=[]
    for zone in list(board.Zones()):
        if zone.GetIsRuleArea():continue
        # Export from a copy. UnFill removes cached copper but keeps zone outlines.
        zone.UnFill()
        if abs(zone.Outline().Area())<policy['large_zone_fraction']*area:continue
        ids=zone.GetLayerSet()
        signal=[i for i in ids.CuStack() if board.GetLayerName(i) not in shields]
        if not signal:continue
        removed.append(dict(net=zone.GetNetname(),layers=[board.GetLayerName(i) for i in signal]))
        remaining=k.LSET()
        for i in ids.Seq():
            if i not in signal:remaining.AddLayer(i)
        if not list(remaining.CuStack()):board.RemoveNative(zone)
        else:zone.SetLayerSetAndRemoveUnusedFills(remaining)
    for lid in board.GetEnabledLayers().CuStack():
        if board.GetLayerName(lid) in shields:board.SetLayerType(lid,k.LT_POWER)
    if not k.ExportSpecctraDSN(board,str(destination)) or not destination.stat().st_size:
        raise RuntimeError("DSN export failed")
    protect_layers(destination,layers,shields)
    return dict(layers=layers,shields=sorted(shields),removed_signal_fills=removed)


