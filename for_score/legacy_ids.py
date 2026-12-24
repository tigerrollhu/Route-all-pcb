"""Normalize duplicate legacy item UUIDs in an in-memory scoring copy only."""
from collections import Counter
from uuid import NAMESPACE_URL, uuid5


def normalize(board,k):
    objects=[]
    for z in board.Zones():
        layers=tuple(z.GetLayerSet().CuStack())
        objects.append((z,("zone",z.GetNetname(),layers,z.GetAssignedPriority(),z.Outline().Format())))
    for fp in board.GetFootprints():
        objects.append((fp,("footprint",fp.GetReference())))
        for p in fp.Pads():
            xy=p.GetPosition()
            objects.append((p,("pad",fp.GetReference(),p.GetNumber(),xy.x,xy.y,p.GetNetname())))
    for t in board.GetTracks():
        a,b=t.GetStart(),t.GetEnd()
        objects.append((t,("trace",t.GetClass(),t.GetNetname(),t.GetLayer(),a.x,a.y,b.x,b.y,t.GetLength())))
    counts=Counter(obj.m_Uuid.AsString() for obj,_ in objects)
    occurrence=Counter()
    changed=Counter()
    for obj,signature in objects:
        old=obj.m_Uuid.AsString()
        if counts[old]==1 and old!="00000000-0000-0000-0000-000000000000":continue
        occurrence[signature]+=1
        new=k.KIID(str(uuid5(NAMESPACE_URL,repr((signature,occurrence[signature])))))
        if hasattr(obj,"SetUuidDirect"):obj.SetUuidDirect(new)
        else:obj.m_Uuid=new
        changed[signature[0]]+=1
    return dict(changed)
