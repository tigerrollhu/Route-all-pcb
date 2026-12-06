"""KiCad 9 copper, electrical connectivity and path extraction (mm)."""
from collections import defaultdict
from dataclasses import dataclass
from math import atan2, ceil, cos, dist, pi, sin
from pathlib import Path
import tempfile
import shutil

import wx
wx.Log.SetActiveTarget(wx.LogStderr())
import pcbnew as k
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree


class Unverified(ValueError):
    """The board/model cannot establish the requested measurement."""


def xy(p):
    return (p.x / 1e6, p.y / 1e6)


def polyset(ps):
    def ring(chain):
        return [xy(chain.CPoint(i)) for i in range(chain.PointCount())]
    parts = []
    for i in range(ps.OutlineCount()):
        shell = ring(ps.COutline(i))
        holes = [ring(ps.CHole(i, j)) for j in range(ps.HoleCount(i))]
        if len(shell) >= 3:
            g = Polygon(shell, holes)
            parts.append(g if g.is_valid else g.buffer(0))
    return unary_union(parts)


@dataclass
class Edge:
    geom: object
    layer: str
    width: float
    length: float
    uid: str


def track_line(t):
    a, b = xy(t.GetStart()), xy(t.GetEnd())
    if not isinstance(t, k.PCB_ARC):
        return LineString([a, b])
    c, m = xy(t.GetCenter()), xy(t.GetMid())
    ang = lambda p: atan2(p[1]-c[1], p[0]-c[0])
    start = ang(a)
    swing = (ang(b)-start) % (2*pi)
    if (ang(m)-start) % (2*pi) > swing:
        swing -= 2*pi
    radius = dist(a, c)
    # At most 1 degree per chord; WL and timing retain KiCad arc lengths.
    n = max(2, ceil(abs(swing)*180/pi))
    return LineString([a]+[(c[0]+radius*cos(start+swing*i/n),
                            c[1]+radius*sin(start+swing*i/n)) for i in range(1,n)]+[b])


class Copper:
    def __init__(self, path, nets, project=None, refill=True):
        # pcbnew can write project-local settings. Only open private copies.
        path=Path(path)
        project=Path(project or path)
        self.work=tempfile.TemporaryDirectory(prefix='hsbench-load-')
        copy=Path(self.work.name)/project.name
        shutil.copyfile(path,copy)
        for ext in ('.kicad_pro','.kicad_dru'):
            source=project.with_suffix(ext)
            if source.is_file():
                shutil.copyfile(source,copy.with_suffix(ext))
        self.board = b = k.LoadBoard(str(copy))
        if b is None:
            raise Unverified(f"Cannot load {path}")
        from legacy_ids import normalize
        self.repaired_ids=normalize(b,k)
        if self.repaired_ids:b.BuildConnectivity()
        if refill and len(b.Zones()) and not k.ZONE_FILLER(b).Fill(b.Zones()):
            raise Unverified("zone refill failed")
        b.BuildConnectivity()
        self._index(b,nets)

    @classmethod
    def from_board(cls,b,nets):
        view=cls.__new__(cls)
        view.board=b
        from legacy_ids import normalize
        view.repaired_ids=normalize(b,k)
        if view.repaired_ids:b.BuildConnectivity()
        view._index(b,nets)
        return view

    def _index(self,b,nets):
        self.layers = [b.GetLayerName(i) for i in b.GetEnabledLayers().CuStack()]
        self.measured_nets=set(nets)
        nets=self.measured_nets
        self.layer_id = {b.GetLayerName(i):i for i in b.GetEnabledLayers().CuStack()}
        self.pads, self.tracks, self.vias = (defaultdict(list) for _ in range(3))
        self.pad_ids = {}
        self.pins = defaultdict(list)
        self.placements = {}
        self.placement_instances = defaultdict(list)
        for f in b.GetFootprints():
            ref = f.GetReference()
            position=(xy(f.GetPosition()), f.GetOrientationDegrees(), f.GetLayerName())
            self.placements[ref] = position
            self.placement_instances[ref].append(position)
            for p in f.Pads():
                name = f"{ref}.{p.GetNumber()}"
                self.pins[name].append(p)
                self.pad_ids[p.m_Uuid.AsString()] = (name,p.GetNetname(),xy(p.GetPosition()),str(p.GetShape()),xy(p.GetSize()))
                if p.GetNetname() in nets:
                    self.pads[p.GetNetname()].append(p)
        for t in b.GetTracks():
            net = t.GetNetname()
            if net not in nets:
                continue
            if isinstance(t,k.PCB_VIA):
                self.vias[net].append(t)
            else:
                self.tracks[net].append(Edge(track_line(t),t.GetLayerName(),t.GetWidth()/1e6,
                                             t.GetLength()/1e6,t.m_Uuid.AsString()))
        self.zones = {}
        self.graphs = {}

    def fixed_regions(self):
        outline=k.SHAPE_POLY_SET()
        if int(k.GetMajorMinorVersion().split('.')[0])>=10:
            self.board.GetBoardPolygonOutlines(outline,False)
        else:
            self.board.GetBoardPolygonOutlines(outline)
        boundary=polyset(outline).normalize().wkb
        zones=[]
        for z in self.board.Zones():
            zones.append((z.GetNetname(), tuple(z.GetLayerSet().Seq()),polyset(z.Outline()).normalize().wkb,
                          z.GetAssignedPriority(),z.GetLocalClearance(),z.GetMinThickness(),z.GetPadConnection(),
                          z.GetThermalReliefGap(),z.GetThermalReliefSpokeWidth(),z.GetIsRuleArea(),
                          z.GetDoNotAllowTracks(),z.GetDoNotAllowVias(),
                          z.GetDoNotAllowZoneFills() if hasattr(z,'GetDoNotAllowZoneFills') else z.GetDoNotAllowCopperPour()))
        return boundary,sorted(zones)

    def fixed_copper(self, editable, locked, honor_board_locks=True):
        items=[]
        for t in self.board.GetTracks():
            if t.GetNetname() in editable and t.m_Uuid.AsString() not in locked and not (honor_board_locks and t.IsLocked()):
                continue
            if isinstance(t,k.PCB_VIA):
                layers=[lid for lid in self.layer_id.values() if t.IsOnLayer(lid)]
                shape=('via',xy(t.GetPosition()),t.GetDrillValue(),tuple((lid,t.GetWidth(lid)) for lid in layers))
            else:
                shape=('arc' if isinstance(t,k.PCB_ARC) else 'line',
                       tuple(sorted([xy(t.GetStart()),xy(t.GetEnd())])),t.GetWidth(),
                       xy(t.GetMid()) if isinstance(t,k.PCB_ARC) else (),t.GetLayer())
            items.append((t.GetNetname(),shape))
        return sorted(items)

    def copper(self, net, layer):
        key = net, layer
        if key not in self.zones:
            lid = self.layer_id[layer]
            self.zones[key] = unary_union([polyset(z.GetFilledPolysList(lid)) for z in self.board.Zones()
                                           if z.GetNetname()==net and z.HasFilledPolysForLayer(lid)])
        return self.zones[key]

    def groups(self, net):
        # Native electrically connected items traverse tracks/vias/PTH and
        # individual zone islands. GetConnectedPads alone is direct adjacency.
        if int(k.GetMajorMinorVersion().split('.')[0])<10:
            return self.geometric_groups(net)
        pads={p.m_Uuid.AsString():p for p in self.pads[net]}
        count=0
        conn=self.board.GetConnectivity()
        while pads:
            _,p=pads.popitem()
            count+=1
            for item in conn.GetConnectedItems(p):
                if isinstance(item,k.PAD) and item.GetNetCode()==p.GetNetCode():
                    pads.pop(item.m_Uuid.AsString(),None)
        return count

    def geometric_groups(self, net):
        parents={}
        def root(key):
            parents.setdefault(key,key)
            while parents[key]!=key:
                parents[key]=parents[parents[key]]
                key=parents[key]
            return key
        for layer in self.layers:
            lid=self.layer_id[layer]
            shapes=[]
            def push(key,shape):
                if not shape.is_empty:
                    shapes.append((key,shape))
            for pad in self.pads[net]:
                if pad.IsOnLayer(lid):
                    push(pad.m_Uuid.AsString(),polyset(pad.GetEffectivePolygon(lid)))
            for e in self.tracks[net]:
                if e.layer==layer:
                    push(e.uid,e.geom.buffer(e.width/2))
            for v in self.vias[net]:
                if v.IsOnLayer(lid):
                    diameter=v.GetWidth(lid) if v.FlashLayer(lid) else v.GetDrillValue()
                    push(v.m_Uuid.AsString(),Point(xy(v.GetPosition())).buffer(diameter/2e6))
            zone=self.copper(net,layer)
            for i,g in enumerate(getattr(zone,'geoms',[zone])):
                push((layer,i),g)
            tree=STRtree([s for _,s in shapes])
            for i,(key,shape) in enumerate(shapes):
                for j in tree.query(shape,predicate='intersects'):
                    if j>i:
                        parents[root(shapes[j][0])]=root(key)
        return len({root(p.m_Uuid.AsString()) for p in self.pads[net]})

    def pin(self, name):
        if len(self.pins[name]) != 1:
            raise Unverified(f"missing or ambiguous pin {name}")
        return self.pins[name][0]

    def graph(self, net):
        if net not in self.graphs:
            self.graphs[net] = Graph(self,net)
        return self.graphs[net]


class Graph:
    """Track-centre graph. Vias and pad contacts keep their identities."""
    def __init__(self, board, net):
        self.adj = defaultdict(list)
        self.edges = []
        self.term = {}
        self.vnodes = {}
        def link(a,b,e):
            i = len(self.edges)
            self.edges.append(e)
            self.adj[a].append((b,i))
            self.adj[b].append((a,i))
        def node(layer, pos):
            return (layer,round(pos[0],6),round(pos[1],6))
        for layer in board.layers:
            traces = [e for e in board.tracks[net] if e.layer==layer]
            nodes = set()
            for e in traces:
                nodes.update([node(layer,e.geom.coords[0]),node(layer,e.geom.coords[-1])])
            vias = [v for v in board.vias[net] if v.IsOnLayer(board.layer_id[layer])]
            for v in vias:
                pos = xy(v.GetPosition())
                n = node(layer,pos)
                nodes.add(n)
                vn = ('via',v.m_Uuid.AsString())
                self.vnodes[vn] = pos
                link(n,vn,Edge(None,layer,0,0,vn[1]))
            points = [Point(n[1:]) for n in nodes]
            index = STRtree(points)
            for e in traces:
                positions = [(0,node(layer,e.geom.coords[0])),(e.geom.length,node(layer,e.geom.coords[-1]))]
                for idx in index.query(e.geom,predicate='dwithin',distance=0.000002):
                    p = points[idx]
                    s = e.geom.project(p)
                    if 0.000002<s<e.geom.length-0.000002:
                        positions.append((s,node(layer,p.coords[0])))
                from shapely.ops import substring
                positions.sort()
                for (s,a),(t,b) in zip(positions,positions[1:]):
                    if t>s:
                        geom=e.geom if s==0 and t==e.geom.length else substring(e.geom,s,t)
                        link(a,b,Edge(geom,layer,e.width,e.length*(t-s)/e.geom.length,e.uid))
            for p in board.pads[net]:
                if not p.IsOnLayer(board.layer_id[layer]):
                    continue
                pn = ('pad',p.m_Uuid.AsString())
                self.term[pn[1]]=pn
                shape = polyset(p.GetEffectivePolygon(board.layer_id[layer]))
                contacts={node(layer,points[idx].coords[0]) for idx in index.query(shape,predicate='intersects')}
                while contacts:
                    start=contacts.pop()
                    local={start}
                    queue=[start]
                    while queue:
                        for v,i in self.adj[queue.pop()]:
                            geom=self.edges[i].geom
                            if v in contacts and geom is not None and shape.covers(geom):
                                contacts.remove(v)
                                local.add(v)
                                queue.append(v)
                    # Consecutive segments inside one pad form a single terminal.
                    nearest=min(local,key=lambda n:(dist(n[1:],xy(p.GetPosition())),n))
                    link(pn,nearest,Edge(None,layer,0,0,pn[1]))

    def component(self, start):
        seen={start}
        queue=[start]
        while queue:
            for v,_ in self.adj[queue.pop()]:
                if v not in seen:
                    seen.add(v)
                    queue.append(v)
        return seen

    def unique_path(self,a,b):
        ns,es=self.path(a,b)
        if not hasattr(self,'bridges'):
            self.bridges=set()
            order={}
            low={}
            for root in list(self.adj):
                if root in order:continue
                order[root]=low[root]=len(order)
                stack=[(root,None,None,iter(self.adj[root]))]
                while stack:
                    u,parent,entry,it=stack[-1]
                    nxt=next(it,None)
                    if nxt is None:
                        stack.pop()
                        if parent is not None:
                            if low[u]>order[parent]:self.bridges.add(entry)
                            low[parent]=min(low[parent],low[u])
                        continue
                    v,i=nxt
                    if i==entry:continue
                    if v in order:low[u]=min(low[u],order[v])
                    else:
                        order[v]=low[v]=len(order)
                        stack.append((v,u,i,iter(self.adj[v])))
        if any(i not in self.bridges for i in es):
            raise Unverified(f"cyclic track graph on requested path {a} to {b}")
        return ns,es

    def path(self,a,b):
        from collections import deque
        parents={a:None}
        todo=deque([a])
        while todo and b not in parents:
            u=todo.popleft()
            for v,i in self.adj[u]:
                if v not in parents:
                    parents[v]=(u,i)
                    todo.append(v)
        if b not in parents:
            raise Unverified(f"no centreline path between {a} and {b}")
        ns,es=[b],[]
        while ns[-1]!=a:
            u,i=parents[ns[-1]]
            ns.append(u)
            es.append(i)
        return ns[::-1],es[::-1]

