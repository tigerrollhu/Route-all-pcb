"""KiCad 9 copper, electrical connectivity and path extraction (mm)."""
from collections import defaultdict, deque
from dataclasses import dataclass
from math import atan2, ceil, cos, dist, pi, sin
from pathlib import Path
import tempfile
import shutil

import own_copper
import wx
wx.Log.SetActiveTarget(wx.LogStderr())
# A coordinate beyond KiCad's range opens a debug window that waits for a click. Nobody is there to click.
wx.DisableAsserts()
import pcbnew as k
from shapely import get_coordinates
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points, polygonize, substring, unary_union
from shapely.strtree import STRtree


class Unverified(ValueError):
    """The board/model cannot establish the requested measurement."""


class CyclicPath(Unverified):
    """An electrically connected endpoint pair has more than one simple path."""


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
    trimmed: float = 0.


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
        self.route_items = {}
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
                    self.route_items[p.m_Uuid.AsString()] = p
        for t in b.GetTracks():
            net = t.GetNetname()
            if net not in nets:
                continue
            self.route_items[t.m_Uuid.AsString()] = t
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

    def graph(self, net, recover=False):
        if net not in self.graphs:
            self.graphs[net] = Graph(self, net)
        return self.graphs[net]


# GEOS station arithmetic can differ from the integer KiCad grid by a few
# ulps. Keep this below the 1 nm design grid to preserve real short segments.
STATION_EPS = 1e-9
# Two diagonal CAD grid coordinates can differ by one nanometre on each axis.
OVERLAP_EPS = 1e-6 * 2**.5 + STATION_EPS
INTERSECTION_EPS = 1e-7
SLIVER_MM = 1e-5
VIA_QUADRANT_SEGMENTS = 32
VIA_SAGITTA_RATIO = 1 - cos(pi / (4 * VIA_QUADRANT_SEGMENTS))


class NativeComponents:
    def __init__(self, board):
        self.items = board.route_items
        self.conn = (board.board.GetConnectivity()
                     if int(k.GetMajorMinorVersion().split('.')[0]) >= 10 else None)
        self.labels = {}

    def label(self, uid):
        if uid not in self.labels:
            seed = self.items[uid]
            self.labels[uid] = uid
            for item in self.conn.GetConnectedItems(seed):
                if item.GetNetCode() == seed.GetNetCode():
                    self.labels[item.m_Uuid.AsString()] = uid
        return self.labels[uid]

    def same(self, a, b):
        return self.conn is None or a == b or self.label(a) == self.label(b)


class Components:
    def __init__(self):
        self.parents = {}

    def root(self, node):
        while node in self.parents:
            parent = self.parents[node]
            self.parents[node] = self.parents.get(parent, parent)
            node = self.parents[node]
        return node

    def join(self, a, b):
        a, b = self.root(a), self.root(b)
        if a == b:
            return False
        first, second = sorted((a, b))
        self.parents[second] = first
        return True


@dataclass
class Contact:
    terminal: tuple
    centre: Point
    shape: object
    radius: float = 0

    def distance(self, geom):
        if self.radius:
            return max(0, self.centre.distance(geom) - self.radius)
        return self.shape.distance(geom)

    @property
    def sagitta(self):
        return self.radius * VIA_SAGITTA_RATIO


def contact_groups(contacts, native):
    """Collect overlapping pad/annulus copper on one layer."""
    index = STRtree([c.shape for c in contacts])
    max_sagitta = max((c.sagitta for c in contacts), default=0)
    seen = set()
    for i in range(len(contacts)):
        if i in seen:
            continue
        seen.add(i)
        group = [contacts[i]]
        for c in group:
            for j in index.query(c.shape, predicate='dwithin',
                                 distance=c.sagitta + max_sagitta + STATION_EPS):
                if j in seen:
                    continue
                other = contacts[j]
                if c.radius and other.radius:
                    touching = c.centre.distance(other.centre) <= c.radius + other.radius + STATION_EPS
                else:
                    if other.radius:
                        touching = other.distance(c.shape) <= STATION_EPS
                    else:
                        touching = c.distance(other.shape) <= STATION_EPS
                if touching and native.same(c.terminal[1], other.terminal[1]):
                    seen.add(j)
                    group.append(other)
        yield group


class LayerRoutes:
    def __init__(self, layer, traces, native):
        self.layer, self.traces, self.native = layer, traces, native
        self.index = STRtree([e.geom for e in traces])
        self.width = max((e.width for e in traces), default=0)
        self.ends = [tuple(self.node(p) for p in (e.geom.coords[0], e.geom.coords[-1])) for e in traces]
        self.short_joins = {frozenset(ends) for e, ends in zip(traces, self.ends) if e.geom.length <= SLIVER_MM}
        self.stations = [set(ends) for ends in self.ends]
        self.junctions = set()
        self.contacts = {}
        self.aliases = Components()
        self.overlaps = []
        self.trace_intersections()

    def node(self, pos):
        return (self.layer, round(float(pos[0]), 9), round(float(pos[1]), 9))

    def trace_intersections(self):
        for i, edge in enumerate(self.traces):
            for j in self.index.query(edge.geom, predicate='dwithin', distance=OVERLAP_EPS):
                if j <= i:
                    continue
                other = self.traces[j]
                # Overlapping centre lines must split at the overlap boundaries
                # before duplicate pieces can be discarded.
                hit = edge.geom.intersection(other.geom)
                ends = (*self.ends[i], *self.ends[j])
                # GEOS can report an empty intersection for overlapping CAD
                # lines after conversion from integer nanometres to mm.
                nodes = {n for n in self.ends[i] if other.geom.distance(Point(n[1:])) <= STATION_EPS}
                nodes.update(n for n in self.ends[j] if edge.geom.distance(Point(n[1:])) <= STATION_EPS)
                if len(edge.geom.coords) == len(other.geom.coords) == 2:
                    start, end = sorted(edge.geom.project(Point(n[1:])) for n in self.ends[j])
                    a, b = edge.geom.coords
                    c, d = other.geom.coords
                    cross = abs((b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0]))
                    distances = [other.geom.distance(edge.geom.interpolate(s)) for s in (start, end)]
                    if end - start > STATION_EPS and max(distances) <= STATION_EPS:
                        self.overlaps.append((i, j, STATION_EPS))
                    elif (end - start > 2 * OVERLAP_EPS
                            and cross <= OVERLAP_EPS * min(edge.geom.length, other.geom.length)
                            and max(distances) <= OVERLAP_EPS):
                        self.overlaps.append((i, j, OVERLAP_EPS))
                joins = []
                if len(edge.geom.coords) > 2 or len(other.geom.coords) > 2:
                    # An arc chord can cut across the other trace beside an
                    # explicit CAD splice. Keep the splice as the sole join.
                    joins = [(a, b) for a in self.ends[i] for b in self.ends[j]
                             if a != b and dist(a[1:], b[1:]) <= OVERLAP_EPS
                             and frozenset((a, b)) in self.short_joins]
                    for a, b in joins:
                        nodes.difference_update((a, b))
                for pos in get_coordinates(hit):
                    if any(max(dist(pos, a[1:]), dist(pos, b[1:])) <= OVERLAP_EPS for a, b in joins):
                        continue
                    node = self.node(pos)
                    if node in ends:
                        nodes.add(node)
                        continue
                    nearest = min(ends, key=lambda n: (dist(n[1:], pos), n))
                    # A tessellated arc can intersect beside the common CAD
                    # endpoint. Keep the station on the sub-nm shared endpoint.
                    nodes.add(nearest if dist(nearest[1:], pos) <= INTERSECTION_EPS else node)
                self.stations[i].update(nodes)
                self.stations[j].update(nodes)
                self.junctions.update(nodes)

    def capture(self, contact):
        """Use existing stations when possible, then project onto the track."""
        nodes = set()
        touching = []
        for i in self.index.query(contact.shape, predicate='dwithin',
                                  distance=self.width / 2 + contact.sagitta + STATION_EPS):
            edge = self.traces[i]
            distance = contact.distance(edge.geom)
            if distance > edge.width / 2 + STATION_EPS:
                continue
            close = {n for n in self.stations[i] if contact.distance(Point(n[1:])) <= STATION_EPS}
            if contact.radius and edge.geom.distance(contact.centre) <= STATION_EPS:
                close.add(self.node(contact.centre.coords[0]))
            if not close:
                if not self.native.same(contact.terminal[1], edge.uid):
                    continue
                ends = {n for n in self.ends[i]
                        if contact.distance(Point(n[1:])) <= edge.width / 2 + STATION_EPS}
                if ends and distance > STATION_EPS:
                    close = ends
                else:
                    station = edge.geom.interpolate(edge.geom.project(contact.centre))
                    if contact.distance(station) > edge.width / 2 + STATION_EPS:
                        station = nearest_points(contact.shape, edge.geom)[1]
                    close = {self.node(station.coords[0])}
            self.stations[i].update(close)
            touching.append(i)
            nodes.update(close)
            for node in close:
                self.contacts[node] = max(self.contacts.get(node, 0), edge.width / 2)
        if len(touching) > 1:
            self.through_contact(contact, touching, nodes)
        return nodes

    def through_contact(self, contact, indices, nodes):
        """Restore the unsplit projection on a straight run through a contact.

        Require the entire contact to be a single equal-width straight run.
        Keep every cut and exit. A branch, bend, gap or real end is not a seam.
        """
        width = self.traces[indices[0]].width
        spans = []
        for i in indices:
            edge = self.traces[i]
            if edge.width != width or len(edge.geom.coords) != 2:
                return
            spans.append((*sorted(self.ends[i]), i))
        spans.sort()
        left, right, _ = spans[0]
        # Exact cross products on the integer KiCad grid, not a distance threshold.
        x, y = (round(c * 1e6) for c in left[1:])
        dx, dy = round(right[1] * 1e6) - x, round(right[2] * 1e6) - y
        if not (dx or dy):
            return
        for a, b, _ in spans[1:]:
            if a > right or any((round(n[1]*1e6)-x)*dy != (round(n[2]*1e6)-y)*dx for n in (a, b)):
                return
            right = max(right, b)
        radius = width / 2
        if any(contact.distance(Point(n[1:])) <= radius + STATION_EPS for n in (left, right)):
            return
        line = LineString([left[1:], right[1:]])
        foot = line.interpolate(line.project(contact.centre))
        node = self.node(foot.coords[0])
        if node in nodes or contact.distance(foot) > radius + STATION_EPS:
            return
        # A slot or concave pad can intersect a line in disjoint contact areas.
        if not contact.radius and not contact.shape.equals(contact.shape.convex_hull):
            return
        if not all(self.native.same(contact.terminal[1], self.traces[i].uid) for i in indices):
            return
        for i in indices:
            if self.traces[i].geom.distance(foot) <= STATION_EPS:
                self.stations[i].add(node)
        self.contacts[node] = max(self.contacts.get(node, 0), radius)
        nodes.add(node)

    def copper_links(self):
        """Bridge a dangling track end to its nearest same-component copper."""
        links = set()
        for i, edge in enumerate(self.traces):
            for node in self.ends[i]:
                if node in self.junctions or node in self.contacts:
                    continue
                point = Point(node[1:])
                options = []
                for j in self.index.query(point, predicate='dwithin',
                                          distance=(edge.width + self.width) / 2 + STATION_EPS):
                    if j == i:
                        continue
                    other = self.traces[j]
                    gap = point.distance(other.geom)
                    reach = (edge.width + other.width) / 2
                    if gap > reach + STATION_EPS:
                        continue
                    if not self.native.same(edge.uid, other.uid):
                        continue
                    pos = other.geom.interpolate(other.geom.project(point))
                    target = self.node(pos.coords[0])
                    shared = self.stations[i] & self.stations[j]
                    if target != node and not any(
                            max(dist(node[1:], p[1:]), dist(target[1:], p[1:])) <= reach for p in shared):
                        options.append((gap, target, j))
                if options:
                    gap, target, j = min(options)
                    self.stations[j].add(target)
                    links.add((gap, *sorted((node, target))))
        return sorted(links)

    def pieces(self):
        pieces = defaultdict(list)
        segments = []
        # Share every cut across coincident straight traces, including those
        # introduced by a pad or a candidate copper bridge after intersection.
        overlap_nodes = defaultdict(set)
        changed = True
        while changed:
            changed = False
            for i, j, tolerance in self.overlaps:
                for source, target in ((i, j), (j, i)):
                    shared = {n for n in self.stations[source]
                              if self.traces[target].geom.distance(Point(n[1:])) <= tolerance}
                    if shared - self.stations[target]:
                        self.stations[target].update(shared)
                        changed = True
                    if tolerance > STATION_EPS:
                        overlap_nodes[source].update(shared)
                        overlap_nodes[target].update(shared)
        for i, (edge, nodes) in enumerate(zip(self.traces, self.stations)):
            length = edge.geom.length
            # End stations need no projection, including those of very short arcs.
            start, end = (self.node(p) for p in (edge.geom.coords[0], edge.geom.coords[-1]))
            cuts = sorted((0 if n == start else length if n == end else edge.geom.project(Point(n[1:])), n)
                          for n in nodes)
            for (s, a), (t, b) in zip(cuts, cuts[1:]):
                overlap = a in overlap_nodes[i] and b in overlap_nodes[i]
                if t - s <= STATION_EPS or (overlap and dist(a[1:], b[1:]) <= OVERLAP_EPS):
                    self.aliases.join(a, b)
                    continue
                geom = edge.geom if s == 0 and t == length else substring(edge.geom, s, t)
                segments.append((a, b, Edge(geom, edge.layer, edge.width, edge.length * (t - s) / length, edge.uid)))
        overlapping_pairs = {frozenset((self.traces[i].uid, self.traces[j].uid)): tol for i, j, tol in self.overlaps}
        for a, b, part in segments:
            a, b = self.aliases.root(a), self.aliases.root(b)
            if a == b:
                continue
            siblings = pieces[tuple(sorted((a, b)))]
            for i, existing in enumerate(siblings):
                tolerance = OVERLAP_EPS if max(part.length, existing.length) <= SLIVER_MM else STATION_EPS
                tolerance = max(tolerance, overlapping_pairs.get(frozenset((part.uid, existing.uid)), STATION_EPS))
                if part.geom.hausdorff_distance(existing.geom) <= tolerance:
                    if (part.width, part.uid) > (existing.width, existing.uid):
                        siblings[i] = part
                    break
            else:
                siblings.append(part)
        return pieces


class Graph:
    """Track-centre graph. Vias and pad contacts keep their identities."""
    def __init__(self, board, net, recover=False):
        self.adj = defaultdict(list)
        self.edges = []
        self.term = {}
        self.vnodes = {}
        components = Components()
        bridges = []
        self.native = NativeComponents(board)
        self.via_aliases = {}
        via_groups = defaultdict(list)
        for via in board.vias[net]:
            span = tuple(lid for lid in board.layer_id.values() if via.IsOnLayer(lid))
            via_groups[xy(via.GetPosition()), span].append(via)
        for (pos, _), vias in sorted(via_groups.items()):
            uid = min(v.m_Uuid.AsString() for v in vias)
            self.vnodes['via', uid] = pos
            for v in vias:
                self.via_aliases[v.m_Uuid.AsString()] = uid
        # Reversed copies of the same arc can tessellate with different roundoff.
        # Deduplicate by the original CAD definition before intersecting chords.
        # Keep the raw copper inventory intact for DRC, XT-L and resource counts.
        by_layer = defaultdict(dict)
        for edge in board.tracks[net]:
            if len(edge.geom.coords) == 2:
                by_layer[edge.layer][edge.uid] = edge
                continue
            item = board.route_items[edge.uid]
            ends = tuple(sorted((xy(item.GetStart()), xy(item.GetEnd()))))
            key = edge.width, ends, xy(item.GetMid()), xy(item.GetCenter()), edge.length
            layer_edges = by_layer[edge.layer]
            if key not in layer_edges or edge.uid < layer_edges[key].uid:
                layer_edges[key] = edge
        for layer in board.layers:
            lid = board.layer_id[layer]
            routes = LayerRoutes(layer, list(by_layer[layer].values()), self.native)
            contacts = []
            for (pos, span), vias in sorted(via_groups.items()):
                if lid not in span:
                    continue
                uid = self.via_aliases[vias[0].m_Uuid.AsString()]
                radius = max(v.GetWidth(lid) if v.FlashLayer(lid) else v.GetDrillValue() for v in vias) / 2e6
                centre = Point(pos)
                shape = centre.buffer(radius, quad_segs=VIA_QUADRANT_SEGMENTS)
                contacts.append(Contact(('via', uid), centre, shape, radius))
            for p in board.pads[net]:
                if p.IsOnLayer(lid):
                    uid = p.m_Uuid.AsString()
                    terminal = self.term[uid] = ('pad', uid)
                    shape = polyset(p.GetEffectivePolygon(lid))
                    if not shape.is_empty:
                        contacts.append(Contact(terminal, Point(xy(p.GetPosition())), shape))
            groups = [(group, set().union(*(routes.capture(c) for c in group)))
                      for group in contact_groups(contacts, self.native)]
            candidates = routes.copper_links()
            for (a, b), pieces in routes.pieces().items():
                for edge in pieces:
                    self.link(a, b, edge)
            root = routes.aliases.root
            bridges.extend((gap, root(a), root(b)) for gap, a, b in candidates)
            for node, width in list(routes.contacts.items()):
                canonical = root(node)
                routes.contacts[canonical] = max(routes.contacts.get(canonical, 0), width)
            for group, nodes in groups:
                self.attach(layer, routes, group, {root(n) for n in nodes})
        for a, neighbors in self.adj.items():
            for b, _ in neighbors:
                components.join(a, b)
        for _, a, b in sorted(bridges):
            if components.join(a, b):
                self.link(a, b, Edge(None, a[0], 0, 0, ''))
        self.trimmed_mm = own_copper.trim(self, lambda layer: self.net_copper(board, net, layer))

    @staticmethod
    def net_copper(board, net, layer):
        lid = board.layer_id[layer]
        return own_copper.Copper([e for e in board.tracks[net] if e.layer == layer],
                                 [(*xy(v.GetPosition()), (v.GetWidth(lid) if v.FlashLayer(lid) else v.GetDrillValue()) / 2e6)
                                  for v in board.vias[net] if v.IsOnLayer(lid)],
                                 [polyset(p.GetEffectivePolygon(lid)) for p in board.pads[net] if p.IsOnLayer(lid)])

    def link(self, a, b, edge):
        if a != b:
            i = len(self.edges)
            self.edges.append(edge)
            self.adj[a].append((b, i))
            self.adj[b].append((a, i))

    def attach(self, layer, routes, group, nodes):
        # Connected centreline portions within the same copper pad/annulus
        # need just one terminal attachment. Preserve separate exits from it.
        shape = group[0].shape if len(group) == 1 else unary_union([c.shape for c in group])
        centre = group[0].centre
        anchors = []
        seen = set()
        envelope = shape.buffer(max((routes.contacts[n] for n in nodes), default=0)
                                + max(c.sagitta for c in group) + STATION_EPS)
        while nodes:
            start = nodes.pop()
            queue = [start]
            seen.add(start)
            nearest = start
            while queue:
                for node, i in self.adj[queue.pop()]:
                    edge = self.edges[i]
                    if node in seen or edge.geom is None:
                        continue
                    if not envelope.covers(edge.geom):
                        continue
                    seen.add(node)
                    queue.append(node)
                    if node in nodes:
                        nodes.remove(node)
                        nearest = min(nearest, node, key=lambda n: (dist(n[1:3], centre.coords[0]), n))
            anchors.append(nearest)
        preferred = []
        for anchor in sorted(anchors, key=lambda n: (dist(n[1:3], centre.coords[0]), n)):
            if not any(self.same_contact_patch(anchor, other, shape) for other in preferred):
                preferred.append(anchor)
        anchors = preferred
        if len(group) == 1 and group[0].terminal[0] == 'pad':
            terminal = group[0].terminal
            for anchor in sorted(anchors):
                self.link(terminal, anchor, Edge(None, layer, 0, 0, terminal[1]))
            return
        # All via edges meet a layer node, including a direct via-in-pad.
        pos = centre.coords[0]
        if len(anchors) == 1:
            hub = anchors[0]
        elif not anchors:
            hub = routes.node(pos)
        else:
            hub = (layer, *pos, group[0].terminal[1])
            for anchor in sorted(anchors):
                self.link(hub, anchor, Edge(None, layer, 0, 0, ''))
        for contact in group:
            terminal = contact.terminal
            self.link(hub, terminal, Edge(None, layer, 0, 0, terminal[1]))

    def same_contact_patch(self, a, b, shape):
        # A redundant attachment encloses only copper. Keep a second anchor
        # when the centreline goes around an actual gap or uses another layer.
        parents = {a: None}
        queue = deque([a])
        while queue and b not in parents:
            u = queue.popleft()
            for v, i in self.adj[u]:
                if v not in parents and self.edges[i].geom is not None:
                    parents[v] = u, i
                    queue.append(v)
        if b not in parents:
            return False
        coords = [b[1:3]]
        copper = [shape]
        u = b
        while u != a:
            v, i = parents[u]
            edge = self.edges[i]
            points = list(edge.geom.coords)
            if dist(points[-1], u[1:3]) < dist(points[0], u[1:3]):
                points.reverse()
            coords.extend(points[1:-1])
            coords.append(v[1:3])
            copper.append(edge.geom.buffer(edge.width / 2, quad_segs=VIA_QUADRANT_SEGMENTS))
            u = v
        coords.append(b[1:3])
        closure = LineString(coords)
        regions = list(polygonize(unary_union(closure)))
        patch = unary_union(copper).buffer(STATION_EPS)
        return patch.covers(LineString([a[1:3], b[1:3]])) and all(patch.covers(p) for p in regions)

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
            raise CyclicPath(f"cyclic track graph on requested path {a} to {b}")
        return ns,es

    def path(self,a,b):
        if (hasattr(self, 'native') and a[0] == b[0] == 'pad'
                and not self.native.same(a[1], b[1])):
            raise Unverified(f"no centreline path between {a} and {b}")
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

