"""Read-only Track B diagnostics. Run separately from scoring on a verified job."""
import argparse
from collections import deque
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from common17 import BASE, KPY, dump, read, require, table
from protocol import expectations

IDENTITY = ('version', 'board', 'task_sha', 'submission_sha', 'kind', 'CP', 'geometry_CP')
OBJECT = (*IDENTITY, 'metric', 'object_id', 'net', 'role', 'unit', 'state', 'error',
          'paths', 'dependencies', 'failure_role', 'cause_ids')
CAUSE = (*IDENTITY, 'cause_id', 'path_id', 'net', 'pins', 'error', 'category',
         'objects', 'native_connected', 'decision', 'evidence')


def dependencies(row, rule, paths):
    """Use every registered dependency, including those after the first exception."""
    if row['metric'] == 'XT-L':
        # The template lists all targets. The measurement itself scans one net's copper.
        return
    timing = row['metric'] in ('DQ-Mar', 'CA-Mar')
    for j, pid in enumerate(rule.get('paths', ())):
        p = paths[pid]
        role = ('signal' if not j else 'reference') if timing else ('arm' if len(rule['paths']) > 1 else 'target')
        yield dict(path_id=pid, role=role, net=p['net'], pins=p['pins'], error=p['error'],
                   planar_mm=p.get('planar_mm'), transitions=p.get('transitions'))


def collect(spec, result, geometry, resolved=False):
    ident = dict(version=result['version'], board=result['id'], task_sha=result['task_sha'],
                 submission_sha=result['submitted_sha'], kind=result['kind'],
                 CP=result['L1']['CP'], geometry_CP=result['L1']['geometry_CP'])
    rows, causes = [], {}
    for row, obs, (track, key, net, rule) in zip(result['objects'], geometry['objects'], expectations(spec), strict=True):
        require((row['track'], row['id'], row['net']) == (obs['track'], obs['id'], obs['net']) == (track, key, net),
                'diagnostic object mismatch')
        wanted = 'multipath' in row if resolved else row['state'] == 'UNKNOWN'
        if track != 'B' or not row['scored'] or not wanted:
            continue
        error = '' if resolved else obs['details'].get('unknown', 'review measurement interval')
        deps = list(dependencies(row, rule, geometry['paths']))
        failed = [p for p in deps if p['error']]
        if not failed and error in ('pair without two planar legs', 'no planar DQ path'):
            failed = [p for p in deps if not p['planar_mm']]
        roles = {p['role'] for p in failed}
        role = 'both' if len(roles) > 1 else next(iter(roles), 'measurement')
        cause_ids = []
        for p in failed or [None]:
            pid = p['path_id'] if p else None
            cid = pid or ('net:' + net if row['metric'] == 'XT-L' else 'object:' + key)
            if cid in cause_ids:
                continue
            cause_ids.append(cid)
            cause = causes.setdefault(cid, dict(**ident, cause_id=cid, path_id=pid, net=p['net'] if p else net,
                                                pins=p['pins'] if p else [], error=(p and p['error']) or error,
                                                objects=[], category='review', native_connected=None,
                                                decision='review', evidence=None))
            cause['objects'].append(key)
        rows.append(dict(**ident, metric=row['metric'], object_id=key, net=net, role=row['role'],
                         unit=row['unit'], state=row['state'], error=error, paths=[p['path_id'] for p in deps],
                         dependencies=deps, failure_role=role, cause_ids=cause_ids))
    expected = result['multipath']['objects'] if resolved else result['tracks']['B']['unknown']
    require(len(rows) == expected, 'diagnostic denominator mismatch')
    return rows, list(causes.values())


def alternate(g, start, end, excluded):
    """Find a witness between the two ends of a non-bridge, excluding that edge by ID."""
    prev = {start: None}
    todo = deque([start])
    while todo and end not in prev:
        u = todo.popleft()
        for v, i in g.adj[u]:
            if i != excluded and v not in prev:
                prev[v] = u, i
                todo.append(v)
    if end not in prev:
        return []
    path = []
    while end != start:
        u, i = prev[end]
        path.append((u, end, i))
        end = u
    return path[::-1]


def cycle(g, a, z):
    # unique_path has already populated the bridge set. This walk never supplies a score.
    ns, es = g.path(a, z)
    for u, v, i in zip(ns, ns[1:], es):
        if i not in g.bridges:
            return (u, v, i), alternate(g, u, v, i)
    return None, []


def edge_record(b, g, u, v, i):
    from board import k, xy
    e = g.edges[i]
    def node(n):
        if n[0] == 'pad':
            return dict(type='pad', uid=n[1], pin=b.pad_ids[n[1]][0], xy=b.pad_ids[n[1]][2])
        if n[0] == 'via':
            return dict(type='via', uid=n[1], xy=g.vnodes[n])
        return dict(type='hub' if len(n) > 3 else 'station', uid=n[3] if len(n) > 3 else None, xy=n[1:3])
    item = b.route_items.get(e.uid)
    data = dict(edge=i, layer=e.layer, uid=e.uid, start=node(u), end=node(v),
                width_mm=e.width, length_mm=e.length)
    if e.geom is not None:
        data.update(type='arc' if isinstance(item, k.PCB_ARC) else 'track', coords=list(e.geom.coords),
                    original_ends=[xy(item.GetStart()), xy(item.GetEnd())])
    else:
        data.update(type='via' if 'via' in (u[0], v[0]) else 'pad' if 'pad' in (u[0], v[0])
                    else 'contact' if max(len(u), len(v)) > 3 else 'copper_link')
    return data


def contacts(b, net, records):
    """Report local pad/via intersections with the actual source traces (mm)."""
    from board import STATION_EPS, k, xy, polyset, track_line
    from shapely.geometry import Point, LineString
    result = []
    for piece in records:
        if 'coords' not in piece:
            continue
        layer = b.layer_id[piece['layer']]
        line = LineString(piece['coords'])
        original = track_line(b.route_items[piece['uid']])
        for item in [*b.vias[net], *b.pads[net]]:
            if not item.IsOnLayer(layer):
                continue
            via = isinstance(item, k.PCB_VIA)
            uid = item.m_Uuid.AsString()
            centre = Point(xy(item.GetPosition()))
            if via:
                radius = (item.GetWidth(layer) if item.FlashLayer(layer) else item.GetDrillValue()) / 2e6
                gap = centre.distance(line) - radius
            else:
                shape = polyset(item.GetEffectivePolygon(layer))
                if shape.is_empty:
                    continue
                gap = shape.distance(line)
            if gap > piece['width_mm'] / 2 + STATION_EPS:
                continue
            foot = line.interpolate(line.project(centre))
            at_end = min(foot.distance(Point(p)) for p in piece['original_ends']) <= STATION_EPS
            item_data = dict(edge=piece['edge'], layer=piece['layer'], uid=uid, centre=centre.coords[0],
                             type='via' if via else 'pad', centreline_gap_mm=gap,
                             nearest_centre_projection=foot.coords[0], edge_only=gap > STATION_EPS,
                             position='end' if at_end else 'projection' if foot.distance(
                                 original.interpolate(original.project(centre))) <= STATION_EPS else 'station')
            if via:
                item_data.update(radius_mm=radius, drill_mm=item.GetDrillValue()/1e6,
                                 span=[b.board.GetLayerName(j) for j in (item.TopLayer(), item.BottomLayer())])
            else:
                item_data.update(pin=b.pad_ids[uid][0], shape_wkt=shape.wkt)
            result.append(item_data)
    return result


def inspect_cause(b, cause):
    """Rebuild witnesses from canonical copper. A mismatch stays explicitly unresolved."""
    from board import Unverified
    net = cause['net']
    info = dict(net=net, pins=cause['pins'], error=cause['error'], tracks=len(b.tracks[net]),
                vias=len(b.vias[net]), cause_id=cause['cause_id'])
    if not cause['path_id']:
        info.update(native_groups=b.groups(net), pads=len(b.pads[net]))
        if cause['error'] == 'no routed planar copper' and not b.tracks[net]:
            cause.update(category='no_planar_copper', decision='retain_unknown')
            cause['native_connected'] = info['native_groups'] == 1 and info['pads'] >= 2
        return info
    g = b.graph(net)
    a, z = [('pad', b.pin(pin).m_Uuid.AsString()) for pin in cause['pins']]
    info['endpoints'] = [dict(uid=t[1], pin=b.pad_ids[t[1]][0], xy=b.pad_ids[t[1]][2]) for t in (a, z)]
    cause['native_connected'] = g.native.same(a[1], z[1]) if g.native.conn is not None else None
    try:
        ns, es = g.unique_path(a, z)
    except Unverified as exc:
        info['replayed_error'] = str(exc)
        if str(exc) != cause['error']:
            return info
        if str(exc).startswith('no centreline path'):
            info.update(component_sizes=[len(g.component(t)) for t in (a, z)])
            cause.update(category='native_open' if cause['native_connected'] is False else 'no_centreline',
                         decision='retain_unknown')
        elif str(exc).startswith('cyclic track graph'):
            first, rest = cycle(g, a, z)
            if rest:
                edges = [edge_record(b, g, *edge) for edge in [first, *rest]]
                info.update(first_nonbridge=edges[0], alternate=edges[1:], contacts=contacts(b, net, edges))
                cause.update(category='cycle', decision='retain_unknown')
        return info
    edges = [edge_record(b, g, *e) for e in zip(ns, ns[1:], es)]
    info.update(route=edges, planar_mm=sum(e['length_mm'] for e in edges),
                transitions=[[ns[j-1][0], ns[j+1][0], n[1]] for j, n in enumerate(ns)
                             if n[0] == 'via' and ns[j-1][0] != ns[j+1][0]])
    if not info['planar_mm'] and cause['error'] in ('pair without two planar legs', 'no planar DQ path'):
        cause.update(category='vertical_only' if info['transitions'] else 'direct_contact', decision='retain_unknown')
    return info


def diagnose(spec, result, geometry, pcb, project):
    rows, causes = collect(spec, result, geometry)
    _, scored = collect(spec, result, geometry, resolved=True)
    evidence = {}
    if causes or scored:
        from board import Copper
        b = Copper(pcb, {c['net'] for c in causes + scored}, project, refill=True)
        for cause in causes + scored:
            info = inspect_cause(b, cause)
            info.update(category=cause['category'], native_connected=cause['native_connected'])
            evidence[cause['cause_id']] = info
            cause['evidence'] = 'evidence.json#' + cause['cause_id']
        for cause in scored:
            if cause['category'] == 'cycle':
                cause['decision'] = 'scored_worst'
                evidence[cause['cause_id']]['route_count'] = geometry['paths'][cause['path_id']]['route_count']
    return rows, causes, scored, evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', required=True)
    parser.add_argument('--job', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if Path(sys.executable).resolve() != KPY.resolve():
        return subprocess.call([str(KPY), '-B', '-X', 'utf8', __file__, *sys.argv[1:]])
    from bench import folder_for
    from evaluate17 import verify
    from common17 import configure, dest
    folder = folder_for(args.case)
    job = args.job.resolve()
    result, _ = verify(job, folder)
    out = args.out.resolve()
    require(not any(out.is_relative_to(p) for p in (folder, job, BASE/'catalog', BASE/'private')),
            'diagnostics must be outside the case and job')
    dest(out).mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        configure(tmp)
        rows, causes, scored, evidence = diagnose(read(folder/'exam/challenge.json'), result, read(job/'geometry.json'),
                                           job/'measured.kicad_pcb', folder/'fixed/input.kicad_pcb')
        table(out/'unknown_baseline.csv', rows, OBJECT)
        table(out/'path_causes.csv', causes, CAUSE)
        table(out/'scored_paths.csv', scored, CAUSE)
        dump(out/'evidence.json', evidence)
    print(f'{len(rows)} unknown objects, {len(causes)} causes, {len(scored)} scored paths in {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
