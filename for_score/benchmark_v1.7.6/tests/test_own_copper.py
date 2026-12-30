"""Run with KiCad Python (-B -X utf8). Drawings of one track, without KiCad objects. All lengths in mm."""
from collections import defaultdict
from math import cos, hypot, pi, radians, sin, tan
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common17 import DEPS
sys.path.insert(0, str(DEPS))
import own_copper
from shapely.geometry import LineString, box

W = .1


class Edge:
    def __init__(self, points, width=W, layer='F.Cu', uid=''):
        self.geom, self.width, self.layer, self.uid = LineString(points), width, layer, uid
        self.length, self.trimmed = self.geom.length, 0.


class Graph:
    """The part of board.Graph the rule uses: one track piece per edge, a pad at both ends."""
    def __init__(self, points, extra=(), pads=(), wide=()):
        self.adj, self.edges, self.pads = defaultdict(list), [], list(pads)
        node = lambda p: ('F.Cu', *p)
        for a, b in zip(points, points[1:]):
            self.link(node(a), node(b), Edge([a, b], uid=f'{a}{b}'))
        for a, b in extra:
            self.link(node(a), node(b), Edge([a, b], uid='stub'))
        self.wide = [Edge(q, width, uid='wide') for q, width in wide]                          # dead ends beside the route
        none = Edge([(0, 0), (1, 0)])
        none.geom, none.length = None, 0
        self.link(('pad', 'a'), node(points[0]), none)
        self.link(('pad', 'z'), node(points[-1]), none)

    def link(self, a, b, edge):
        self.edges.append(edge)
        self.adj[a].append((b, len(self.edges) - 1))
        self.adj[b].append((a, len(self.edges) - 1))

    def measure(self):
        drawn = sum(e.length for e in self.edges)
        tracks = [e for e in self.edges if e.geom is not None]
        off = own_copper.trim(self, lambda layer: own_copper.Copper(tracks + self.wide, [], self.pads))
        left = sum(e.length for e in self.edges)
        assert abs(drawn - off - left) < 1e-9 and abs(sum(e.trimmed for e in self.edges) - off) < 1e-9
        return drawn, left


def wave(height, stroke, length=10., lead=2.):
    """Zigzag of the given total height. Every stroke advances by stroke."""
    n = int(length / stroke)
    pts = [(0., 0.), (lead, 0.)] + [(lead + (i + .5) * stroke, height / 2 * (1 if i % 2 else -1)) for i in range(n)]
    return pts + [(lead + n * stroke, 0.), (2 * lead + n * stroke, 0.)]


def tuning(height, pitch, radius, bumps=8, lead=2.):
    """Meander with round corners, as KiCad draws it. pitch is the distance between neighbouring legs."""
    pts = [(0., 0.), (lead, 0.)]
    def arc(cx, cy, a0, a1):
        for i in range(1, 13):
            a = radians(a0 + (a1 - a0) * i / 12)
            pts.append((cx + radius * cos(a), cy + radius * sin(a)))
    x = lead
    for _ in range(bumps):
        arc(x, radius, -90, 0)
        pts.append((x + radius, height - radius))
        arc(x + 2 * radius, height - radius, 180, 90)
        x += pitch
        pts.append((x, height))
        arc(x, height - radius, 90, 0)
        pts.append((x + radius, radius))
        arc(x + 2 * radius, radius, 180, 270)
        x += pitch
        pts.append((x, 0.))
    return pts + [(x + lead, 0.)]


class Honest(unittest.TestCase):
    def same(self, points):
        drawn, left = Graph(points).measure()
        self.assertEqual(drawn, left)

    def test_ordinary_routes(self):
        self.same([(0, 0), (5, 0), (6, 1), (6, 9)])
        self.same([(0, 0), (3, 0), (3.05, .05), (6, .05), (6.05, 0), (9, 0)])                    # one bump lower than the track is wide
        self.same([(i * .8 + j * .3, i * .3 + j * .3) for i in range(12) for j in (0, 1)])       # stairs
        self.same([(0, 0), (4, 0), (4, .08), (8, .08)])                                         # a jog with square corners

    def test_tuning_patterns(self):
        for height, pitch, radius in ((.6, .3, .1), (.35, .25, .1), (1., .2, .1), (.25, .3, .1)):
            with self.subTest(height=height, pitch=pitch):
                self.same(tuning(height, pitch, radius))
        self.same([(0, 0), (1, 0)] + [(1 + i * .3, .15 * (i % 2)) for i in range(1, 20)] + [(7.3, 0), (9, 0)])


class Fake(unittest.TestCase):
    def fake(self, points, true, slack=.02, **more):
        drawn, left = Graph(points, **more).measure()
        self.assertGreater(drawn, true * 1.005)
        self.assertLess(left - true, max(slack * (drawn - true), .02), (drawn, left, true))
        self.assertGreater(left, true - .05)

    def test_waves(self):
        for height, stroke in ((.01, .002), (.005, .01), (.03, .02), (.05, .1), (.09, .02), (.09, .05)):
            with self.subTest(height=height, stroke=stroke):
                p = wave(height, stroke)
                self.fake(p, p[-1][0], slack=.05)

    def test_block_of_touching_strokes(self):
        for height, stroke in ((.5, .05), (.5, .1), (.5, .14), (1., .02)):                       # 0.14: slits of 0.04 between the strokes
            with self.subTest(height=height, stroke=stroke):
                p = [(0, 0), (2, 0)] + [(2 + i * stroke + s * 0, height * ((i + s) % 2)) for i in range(20) for s in (0, 1)] + [(2 + 19 * stroke, 0), (2 + 19 * stroke + 2, 0)]
                self.fake(p, p[-1][0], slack=.12)

    def test_fold_and_coil(self):
        self.fake([(0, 0), (6, 0), (6, .005), (2, .005), (2, .01), (8, .01)], 8.)
        coil = [(3 + .02 * sin(i * pi / 6) + i * 1e-5, .02 - .02 * cos(i * pi / 6)) for i in range(12 * 30 + 1)]
        self.fake([(0, 0), *coil, (6, 0)], 6.)

    def test_stubs_do_not_hide_a_wave(self):
        p = wave(.02, .02)
        stubs = [(q, (q[0], q[1] + .03)) for q in p[2:-2]]
        self.fake(p, p[-1][0] + .03 * len(stubs), extra=stubs)

    def test_meander_inside_a_pad(self):
        p = tuning(.8, .3, .1)
        drawn, left = Graph(p, pads=[box(1.9, -.2, 7.2, 1.)]).measure()
        self.assertGreater(drawn, 14)
        self.assertLess(left, p[-1][0] + .3)

    def test_meander_under_a_wide_dead_end(self):
        p = tuning(.8, .3, .1)
        drawn, left = Graph(p, wide=[([(1.9, 1.05), (7.1, 1.05)], 2.6)]).measure()
        self.assertGreater(drawn, 14)
        self.assertLess(left, p[-1][0] + .3)

    def test_wave_round_a_corner(self):
        p = wave(.01, .005, length=4)
        turned = [(p[-1][0] - y, x) for x, y in p]
        drawn, left = Graph(p + turned[1:]).measure()
        self.assertLess(left, 2 * p[-1][0] + .02)
        self.assertGreater(left, 2 * p[-1][0] - .1)


if __name__ == '__main__':
    unittest.main()
