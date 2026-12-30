"""Length that exists on paper only.

A track that wiggles or folds inside its own copper is longer as a drawing and not longer as a conductor. One rule covers this:

    A detour counts only where it leaves the copper of its own net. Where the straight line between two points of
    a route stays inside that copper, the straight line is the length. Slits narrower than SLIT_MM count as copper,
    because no ordinary factory can etch them.

The rule is used only where a detour of this kind is meant to add length:
  waves  at least WAVES swings of the direction inside the copper, or
  folds  the drawing is FOLD times longer than the straight line and turns by at least BACK in total.
Corners, arcs, jogs, single bumps and tuning patterns that really leave the track keep their CAD length to the last digit.
Lengths are corrected per graph edge, so every later step (six metrics, all routes of a loop, verification) sees the same number.
"""
from math import hypot, pi, radians

import numpy as np

SLIT_MM = .05          # narrowest gap that counts as a gap
TURN = radians(1)      # a swing of the direction smaller than this is rounding, not a turn
KEEP_MM = 1e-3         # a difference below 1 um is left alone
WAVES = 4
FOLD, BACK = 1.5, radians(240)


class Copper:
    """Tracks, vias and pads of one net on one layer, asked for the bare part of a straight line."""
    def __init__(self, tracks, discs, pads):
        rows = [(*a, *b, e.width / 2) for e in tracks for a, b in zip(e.geom.coords, list(e.geom.coords)[1:])]
        rows += [(x, y, x, y, r) for x, y, r in discs]
        self.a = np.array(rows, float).reshape(-1, 5)
        self.pads = [(p.bounds, p) for p in pads if not p.is_empty]
        self.tracks, self.discs = tracks, discs

    def buried(self, line, uids, width):
        """Does the route run about under copper that is not its own track: a pad, a via, a wide dead end?"""
        from shapely.geometry import Point
        other = [s for b, s in self.pads] + [Point(x, y).buffer(r) for x, y, r in self.discs]
        for shape in other:
            a, b, c, d = shape.bounds
            if line.intersects(shape) and line.intersection(shape).length > 1.5 * hypot(c - a, d - b):
                return True
        rest = [e.geom.buffer(e.width / 2) for e in self.tracks if e.uid not in uids]
        rest = [s for s in rest if line.intersects(s)]
        return sum(line.intersection(s).length for s in rest) > 4 * width

    def spans(self, p, q, length):
        """Where the line p-q runs inside copper, as (from, to) along it. Every piece is convex, so each gives one span."""
        ux, uy = (q[0] - p[0]) / length, (q[1] - p[1]) / length
        x, y = self.a[:, 0] - p[0], self.a[:, 1] - p[1]
        z, w = self.a[:, 2] - p[0], self.a[:, 3] - p[1]
        h = self.a[:, 4]
        sa, ta, sb, tb = x * ux + y * uy, y * ux - x * uy, z * ux + w * uy, w * ux - z * uy
        close = ((np.minimum(sa, sb) <= length + h) & (np.maximum(sa, sb) >= -h)
                 & (np.minimum(ta, tb) <= h) & (np.maximum(ta, tb) >= -h))
        sa, ta, sb, tb, h = (v[close] for v in (sa, ta, sb, tb, h))
        lo = np.full(len(h), np.inf)
        hi = np.full(len(h), -np.inf)
        for s, t in ((sa, ta), (sb, tb)):
            r = np.sqrt(np.maximum(h * h - t * t, 0))
            inside = np.abs(t) <= h
            lo = np.where(inside, np.minimum(lo, s - r), lo)
            hi = np.where(inside, np.maximum(hi, s + r), hi)
        ds, dt = sb - sa, tb - ta
        n = np.hypot(ds, dt)
        with np.errstate(divide='ignore', invalid='ignore'):
            es, et = ds / n, dt / n
            # Between the two ends of the track piece ...
            f0, f1 = sa + ta * et / es, sa + (n + ta * et) / es
            flat = np.abs(es) < 1e-12
            ok = (-ta * et >= 0) & (-ta * et <= n)
            f0, f1 = np.where(flat, np.where(ok, -np.inf, np.inf), f0), np.where(flat, np.where(ok, np.inf, -np.inf), f1)
            # ... and not further from it than half its width.
            g0, g1 = sa + (-h - ta * es) / et, sa + (h - ta * es) / et
            flat = np.abs(et) < 1e-12
            ok = np.abs(ta * es) <= h
            g0, g1 = np.where(flat, np.where(ok, -np.inf, np.inf), g0), np.where(flat, np.where(ok, np.inf, -np.inf), g1)
        a = np.maximum(np.where(f0 <= f1, f0, f1), np.where(g0 <= g1, g0, g1))
        b = np.minimum(np.where(f0 <= f1, f1, f0), np.where(g0 <= g1, g1, g0))
        body = (n > 1e-12) & (a <= b)
        lo, hi = np.where(body, np.minimum(lo, a), lo), np.where(body, np.maximum(hi, b), hi)
        use = lo <= hi
        out = list(zip(lo[use].tolist(), hi[use].tolist()))
        box = min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])
        near = [s for b, s in self.pads if b[0] <= box[2] and b[2] >= box[0] and b[1] <= box[3] and b[3] >= box[1]]
        if near:
            from shapely.geometry import LineString, Point
            line = LineString([p, q])
            for shape in near:
                cut = line.intersection(shape)
                for part in getattr(cut, 'geoms', [cut]):
                    if not part.is_empty:
                        s = [line.project(Point(c)) for c in part.coords]
                        out.append((min(s), max(s)))
        return sorted(out)

    def covers(self, p, q):
        length = hypot(q[0] - p[0], q[1] - p[1])
        if length < 1e-9:
            return True
        at = 0.
        for lo, hi in self.spans(p, q, length):
            if lo - at > SLIT_MM:
                return False
            at = max(at, hi)
            if at >= length:
                return True
        return length - at <= SLIT_MM


def chains(graph):
    """Unbranched stretches on one layer. Dead ends without a pad do not split a stretch, whoever drew them."""
    alive = [True] * len(graph.edges)
    degree = {n: len(links) for n, links in graph.adj.items()}
    todo = [n for n, d in degree.items() if d == 1 and n[0] != 'pad']
    while todo:
        n = todo.pop()
        if degree[n] != 1:
            continue
        for v, i in graph.adj[n]:
            if alive[i]:
                alive[i] = False
                degree[n] -= 1
                degree[v] -= 1
                if degree[v] == 1 and v[0] != 'pad':
                    todo.append(v)
    plain = lambda n: n[0] not in ('pad', 'via')
    used = set()
    for start in graph.adj:
        if not plain(start) or degree[start] == 0:
            continue
        links = [(v, i) for v, i in graph.adj[start] if alive[i] and plain(v)]
        if degree[start] == 2 and len(links) == 2:
            continue
        for v, i in links:
            if i in used:
                continue
            route, u = [], start
            while True:
                used.add(i)
                route.append((u, v, i))
                following = [(w, j) for w, j in graph.adj[v] if alive[j] and j != i]
                if degree[v] != 2 or len(following) != 1 or not plain(following[0][0]) or following[0][1] in used:
                    break
                u, (v, i) = v, following[0]
            yield route


def swings(x, y):
    """Direction along a polyline: where it stops turning one way and starts turning back, and the turning so far."""
    turn = np.diff(np.arctan2(np.diff(y), np.diff(x)))
    turn = (turn + pi) % (2 * pi) - pi
    heading = np.concatenate([[0], np.cumsum(turn)]).tolist()
    out, low, high, way = [], 0, 0, 0
    for i, h in enumerate(heading):
        if h > heading[high]:
            high = i
        if h < heading[low]:
            low = i
        if way >= 0 and heading[high] - h > TURN:
            if way:
                out.append(high)
            way, low = -1, i
        elif way <= 0 and h - heading[low] > TURN:
            if way:
                out.append(low)
            way, high = 1, i
    # turned[i]: total turning before point i
    return np.array(out, int), np.concatenate([[0], np.cumsum(np.abs(np.concatenate([[0], turn])))]), np.abs(turn)


def overlapping(x, y, turn, width):
    """Does the track lie on itself anywhere, beyond the inner side of ordinary corners? Only decides how hard to search."""
    from shapely.geometry import LineString
    w = width + SLIT_MM
    d = np.hypot(np.diff(x), np.diff(y))
    side = w / 2 * np.tan(np.minimum(turn, 1.75) / 2)
    corner = (turn <= 1.75) & (side <= np.minimum(d[:-1], d[1:]) * 2)
    expected = w * w * np.sum((np.tan(np.minimum(turn, 1.75) / 2) / 4 - turn / 8)[corner])
    area = LineString(np.column_stack([x, y])).buffer(w / 2, quad_segs=16).area
    return d.sum() * w + pi * w * w / 4 - area > expected + .2 * w * w


def shortcuts(x, y, station, width, copper, uids):
    """Pairs of points between which the drawing only wiggles or folds inside its own copper."""
    turns, turned, turn = swings(x, y)
    if len(turns) < WAVES and turned[-1] < BACK:
        return
    from shapely.geometry import LineString
    end = len(x) - 1
    if overlapping(x, y, turn, width) or copper.buried(LineString(np.column_stack([x, y])), uids, width):
        stops, last = [0], 0.
        for i in range(1, len(x)):
            if station[i] - last >= width / 4 or i == end:
                stops.append(i)
                last = station[i]
        folds = True
    else:
        if len(turns) < WAVES:
            return
        # A track that nowhere lies on itself can only run in waves. Look at three points of every stroke.
        marks = np.concatenate([[0], station[turns], [station[-1]]])
        steps = (marks[:-1, None] + np.diff(marks)[:, None] * np.array([.25, .5, .75])).ravel()
        stops = np.unique(np.concatenate([[0], np.searchsorted(station, steps), [end]]).clip(0, end))
        folds = False
    stops = np.asarray(stops)
    sx, sy, ss = x[stops], y[stops], station[stops]
    before = np.searchsorted(turns, stops, 'right')
    spin = turned[stops]
    n = 0
    while n < len(stops) - 1:
        gone = ss - ss[n]
        far = np.hypot(sx - sx[n], sy - sy[n])
        later = np.arange(len(stops)) > n
        wave = later & (before - before[n] >= WAVES) & (before - before[n] <= WAVES + 4)
        pick = list(np.flatnonzero(wave)[:12])
        if folds:
            fold = np.flatnonzero(later & (spin - spin[n] >= BACK) & (spin - spin[n] <= BACK + 4 * pi) & (gone >= FOLD * far))
            pick += list(fold[np.unique(np.linspace(0, len(fold) - 1, min(len(fold), 12)).astype(int))]) if len(fold) else []
        best = None
        for m in pick:
            if gone[m] - far[m] <= KEEP_MM:
                continue
            if not folds:
                a, b = stops[n], stops[m]
                off = np.abs((x[a:b + 1] - sx[n]) * (sy[m] - sy[n]) - (y[a:b + 1] - sy[n]) * (sx[m] - sx[n])) / max(far[m], 1e-9)
                if off.max() > width + SLIT_MM:
                    continue
            if copper.covers((sx[n], sy[n]), (sx[m], sy[m])):
                best = int(m)
                break
        if best is None:
            n += 1
            continue
        reach = lambda m: m < len(stops) and copper.covers((sx[n], sy[n]), (sx[m], sy[m]))
        jump = 1
        while reach(best + jump):
            best += jump
            jump *= 2
        while jump:
            if reach(best + jump):
                best += jump
            else:
                jump //= 2
        yield stops[n], stops[best]
        n = best


def trim(graph, copper_of):
    """Correct graph.edges in place. Returns the length removed, in mm."""
    removed = 0.
    for route in chains(graph):
        xs, ys, owner, step = [], [], [], []
        for u, v, i in route:
            edge = graph.edges[i]
            if edge.geom is None:
                continue
            pts = list(edge.geom.coords)
            if hypot(pts[-1][0] - u[1], pts[-1][1] - u[2]) < hypot(pts[0][0] - u[1], pts[0][1] - u[2]):
                pts.reverse()
            if not xs:
                xs, ys = [pts[0][0]], [pts[0][1]]
            rate = edge.length / edge.geom.length if edge.geom.length else 0
            for a, b in zip(pts, pts[1:]):
                d = hypot(b[0] - a[0], b[1] - a[1])
                if d < 1e-9:
                    continue
                xs += [(a[0] + b[0]) / 2, b[0]]
                ys += [(a[1] + b[1]) / 2, b[1]]
                owner += [i, i]
                step += [d * rate / 2] * 2
        if len(step) < 6:
            continue
        x, y = np.array(xs), np.array(ys)
        station = np.concatenate([[0], np.cumsum(step)])
        width = min(graph.edges[i].width for i in set(owner))
        new, before = np.array(step), removed
        copper = copper_of(route[0][0][0])
        for a, b in shortcuts(x, y, station, width, copper, {graph.edges[i].uid for i in set(owner)}):
            drawn = station[b] - station[a]
            straight = hypot(x[b] - x[a], y[b] - y[a])
            if drawn - straight > KEEP_MM:
                new[a:b] *= straight / drawn
                removed += drawn - straight
        if removed == before:
            continue
        total = {}
        for i, a, b in zip(owner, step, new.tolist()):
            old = total.get(i, (0., 0.))
            total[i] = old[0] + a, old[1] + b
        for i, (a, b) in total.items():
            if a - b > 1e-12:
                graph.edges[i].trimmed = a - b
                graph.edges[i].length -= a - b
    return removed
