"""Run with KiCad Python (-B -X utf8). All geometry is built in memory."""
from collections import defaultdict
from itertools import combinations, permutations, product
from math import hypot
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common17 import DEPS
sys.path.insert(0, str(DEPS))
_runtime = tempfile.TemporaryDirectory()
os.environ.update(KICAD_CONFIG_HOME=_runtime.name, OPENBLAS_NUM_THREADS='1')
from board import Copper, Edge, Graph, Unverified, k
from coupling import ucl
from diagnose_unknown import cycle, inspect_cause
from geometry import Measures


def vector(x, y):
    return k.VECTOR2I(round(x * 1e6), round(y * 1e6))


class Sample:
    def __init__(self, a=(1, 1), b=(8, 1), layer=k.F_Cu):
        self.board = k.BOARD()
        self.net = k.NETINFO_ITEM(self.board, 'S')
        self.board.Add(self.net)
        self.pad('A', a, k.F_Cu, self.net)
        self.pad('B', b, layer, self.net)

    def pad(self, ref, pos, side, net):
        fp = k.FOOTPRINT(self.board)
        fp.SetReference(ref)
        self.board.Add(fp)
        pad = k.PAD(fp)
        pad.SetNumber('1')
        pad.SetAttribute(k.PAD_ATTRIB_SMD)
        pad.SetShape(k.PAD_SHAPE_RECT)
        layers = k.LSET()
        layers.AddLayer(side)
        pad.SetLayerSet(layers)
        pad.SetSize(vector(.24, .24))
        pad.SetPosition(vector(*pos))
        pad.SetNet(net)
        fp.Add(pad)

    def line(self, a, b, layer=k.F_Cu, width=.16, mid=None, net=None):
        t = k.PCB_TRACK(self.board) if mid is None else k.PCB_ARC(self.board)
        t.SetStart(vector(*a))
        t.SetEnd(vector(*b))
        if mid:
            t.SetMid(vector(*mid))
        t.SetLayer(layer)
        t.SetWidth(round(width * 1e6))
        t.SetNet(net or self.net)
        self.board.Add(t)
        return t

    def via(self, x, y, width=.5, drill=.25):
        v = k.PCB_VIA(self.board)
        v.SetPosition(vector(x, y))
        v.SetWidth(round(width * 1e6))
        v.SetDrill(round(drill * 1e6))
        v.SetNet(self.net)
        self.board.Add(v)

    def measure(self):
        self.board.BuildConnectivity()
        b = Copper.from_board(self.board, {'S'})
        spec = dict(scales={'p0': .5}, dq_mar={'method': 'EQ-MM-FALLBACK'}, B=[],
                    paths={'p': dict(net='S', pins=['A.1', 'B.1'])})
        return Measures(b, spec, [])


def count_paths(g, u, end, visited):
    # Independent oracle for tiny multigraphs. Each adjacency entry is a distinct edge.
    if u == end:
        return 1
    return sum(count_paths(g, v, end, visited | {v}) for v, _ in g.adj[u] if v not in visited)


class GraphTests(unittest.TestCase):
    def test_all_four_vertex_multigraphs(self):
        pairs = list(combinations(range(4), 2))
        for multiplicities in product(range(3), repeat=len(pairs)):
            g = Graph.__new__(Graph)
            g.adj, g.edges = defaultdict(list), []
            for (u, v), n in zip(pairs, multiplicities):
                for _ in range(n):
                    g.link(u, v, Edge(None, 'F.Cu', 0, 0, ''))
            for a, b in pairs:
                count = count_paths(g, a, b, {a})
                if count == 1:
                    ns, es = g.unique_path(a, b)
                    self.assertEqual((ns[0], ns[-1], len(ns)), (a, b, len(es) + 1))
                elif count == 0:
                    with self.assertRaisesRegex(Unverified, 'no centreline'):
                        g.unique_path(a, b)
                else:
                    with self.assertRaisesRegex(Unverified, 'cyclic'):
                        g.unique_path(a, b)
                    (u, v, i), alt = cycle(g, a, b)
                    self.assertEqual((u, v), (alt[0][0], alt[-1][1]))
                    self.assertNotIn(i, [x[2] for x in alt])

    def check_route(self, sample, lengths, hops=()):
        m = sample.measure()
        m.path('p')
        p = m.summary['p']
        self.assertEqual(p['layers_mm'].keys(), lengths.keys())
        for layer, length in lengths.items():
            self.assertAlmostEqual(p['layers_mm'][layer], length, delta=1e-8)
        self.assertEqual([(a, b) for a, b, _ in p['transitions']], list(hops))
        return m

    def test_collinear_splits_duplicates_and_reversals(self):
        for segments in [[(1, 8)], [(1, 4), (8, 4)], [(8, 3), (7, 1), (2, 7), (8, 3)],
                         [(1, 4), (4, 5), (4, 1), (8, 1)], [(8, 6), (4, 6), (1, 5)]]:
            s = Sample()
            for a, b in segments:
                s.line((a, 1), (b, 1))
            m = self.check_route(s, {'F.Cu': 7})
            self.assertAlmostEqual(m.eq('p'), 7)
            other = [('F.Cu', (1, 1.36), (6, 1.36), .16, 0, 5)]
            self.assertAlmostEqual(ucl(m.parts('p'), other, dict(angle=15, gap=.2, tol=.15))['x'], 2)

    def test_tree_and_loop_off_path(self):
        s = Sample()
        for a, b in [((1, 1), (8, 1)), ((3, 1), (3, 2)), ((4, 1), (5, 2)),
                     ((5, 2), (4, 2)), ((4, 2), (4, 1))]:
            s.line(a, b)
        self.check_route(s, {'F.Cu': 7})

    def test_pad_interior_and_edge_contact_split_invariance(self):
        for y in (1, 1.17):
            for x in (3.94, 4, 4.06):
                with self.subTest(y=y, split=x):
                    s = Sample(b=(4, y))
                    s.line((8, 1), (x, 1))
                    s.line((1, 1), (x, 1))
                    self.check_route(s, {'F.Cu': 3})

    def test_through_contact_with_partial_overlaps(self):
        for kind, y in [('pad', 1), ('pad', 1.17), ('via', 1.17), ('via', 1.30)]:
            for lines in [[(1, 8)], [(1, 4.06), (3.94, 8)], [(8, 4.06), (3.94, 4.06), (1, 3.94)],
                          [(1, 8), (3.94, 4.06)]]:
                with self.subTest(kind=kind, y=y, segments=lines):
                    s = Sample(b=(4, y)) if kind == 'pad' else Sample(b=(8, y), layer=k.B_Cu)
                    for a, b in lines:
                        s.line((a, 1), (b, 1))
                    if kind == 'pad':
                        self.check_route(s, {'F.Cu': 3})
                    else:
                        s.via(4, y)
                        s.line((4, y), (8, y), k.B_Cu)
                        self.check_route(s, {'F.Cu': 3, 'B.Cu': 4}, [('F.Cu', 'B.Cu')])

    def test_duplicate_reverse_arc_has_one_geometric_path(self):
        for directions in [(0,), (1, 0), (1, 0, 1), (0, 1, 0)]:
            with self.subTest(directions=directions):
                s = Sample()
                for reverse in directions:
                    ends = [(1, 1), (8, 1)]
                    if reverse:
                        ends.reverse()
                    arc = s.line(*ends, mid=(4.5, 1.1))
                m = self.check_route(s, {'F.Cu': arc.GetLength() / 1e6})
                self.assertEqual(len(m.b.tracks['S']), len(directions))

    def test_distinct_arcs_are_not_duplicates(self):
        s = Sample()
        s.line((1, 1), (8, 1), mid=(4.5, 1.1))
        s.line((1, 1), (8, 1), mid=(4.5, .9))
        with self.assertRaisesRegex(Unverified, 'cyclic'):
            s.measure().path('p')

    def test_via_anchor_and_layer_pair(self):
        for x in (3.8, 4, 4.2):
            s = Sample(layer=k.B_Cu)
            s.line((1, 1), (x, 1))
            s.line((5, 1), (x, 1))
            s.line((8, 1), (4, 1), k.B_Cu)
            s.via(4, 1)
            s.via(4, 1)
            self.check_route(s, {'F.Cu': 3, 'B.Cu': 4}, [('F.Cu', 'B.Cu')])

    def test_diagonal_and_vertical_splits_in_any_order(self):
        for dx, dy in ((0, 1), (1, 1), (-1, 1), (1, -1)):
            def at(t):
                return (8 + t*dx, 8 + t*dy)
            for order in permutations([(-3, -.04), (.05, -.04), (.05, 2)]):
                s = Sample(a=at(-3), b=at(0))
                for u, v in order:
                    s.line(at(u), at(v))
                self.check_route(s, {'F.Cu': 3*hypot(dx, dy)})

    def test_inside_pad_t_junction_148_is_not_a_seam(self):
        for split in (False, True):
            s = Sample(b=(4, 1.05))
            if split:
                s.line((1, 1), (3.99, 1))
                s.line((3.99, 1), (6, 1))
            else:
                s.line((1, 1), (6, 1))
            s.line((3.99, 1), (3.99, .5))
            self.check_route(s, {'F.Cu': 2.99})

    def test_via_in_pad_and_pure_vertical(self):
        s = Sample(a=(4.12, 1), layer=k.B_Cu)
        s.via(4, 1)
        s.line((4, 1), (8, 1), k.B_Cu)
        self.check_route(s, {'B.Cu': 4}, [('F.Cu', 'B.Cu')])
        s = Sample(b=(1, 1), layer=k.B_Cu)
        s.via(1, 1)
        m = self.check_route(s, {}, [('F.Cu', 'B.Cu')])
        self.assertEqual(m.parts('p'), [])
        arm = [('F.Cu', (1, 1), (8, 1), .16, 0, 7)]
        for left, right in [(arm, []), ([], arm), ([], [])]:
            self.assertIsNone(ucl(left, right, dict(angle=15, gap=.2, tol=.15)))

    def test_gap_foreign_net_and_missing_via(self):
        for kind in ('gap', 'foreign', 'layer'):
            s = Sample(layer=k.B_Cu if kind == 'layer' else k.F_Cu)
            s.line((1, 1), (4, 1))
            if kind == 'layer':
                s.line((4, 1), (8, 1), k.B_Cu)
            elif kind == 'gap':
                s.line((4.160001, 1), (8, 1))
            else:
                other = k.NETINFO_ITEM(s.board, 'OTHER')
                s.board.Add(other)
                # Without a pad KiCad reassigns the floating track to S on BuildConnectivity.
                s.pad('C', (5, 1), k.F_Cu, other)
                s.line((4, 1), (6, 1), net=other)
                s.line((6, 1), (8, 1))
            m = s.measure()
            if kind == 'foreign':
                self.assertEqual(len(m.b.tracks['S']), 2)
            self.assertEqual(m.b.groups('S'), 2)
            with self.assertRaisesRegex(Unverified, 'no centreline'):
                m.path('p')

    def test_real_track_and_cross_layer_cycles(self):
        for kind in ('branch', 'via', 'arc', 'small_triangle'):
            s = Sample()
            s.line((1, 1), (8, 1))
            if kind == 'via':
                s.via(3, 1)
                s.via(6, 1)
                s.line((3, 1), (6, 1), k.B_Cu)
            elif kind == 'arc':
                s.line((3, 1), (6, 1), mid=(4.5, 1.6))
            else:
                c = (3.14, 1.14) if kind == 'small_triangle' else (4, 2)
                s.line((3, 1), c)
                s.line(c, (c[0], 1))
            with self.assertRaisesRegex(Unverified, 'cyclic'):
                s.measure().path('p')

    def test_overlapping_via_edge_with_distinct_exit_28(self):
        s = Sample(a=(2.2, 1.5), layer=k.B_Cu)
        s.line((2.2, 1.5), (2.7, 2), width=.075)
        s.line((2.7, 2), (3.6, 2.9), width=.075)
        s.line((3, 2), (2.7, 2), width=.075)
        s.via(3, 2, .36, .3)
        s.line((3, 2), (8, 1), k.B_Cu)
        m = s.measure()
        with self.assertRaisesRegex(Unverified, 'cyclic'):
            m.path('p')
        cause = dict(m.summary['p'], cause_id='p', path_id='p')
        detail = inspect_cause(m.b, cause)
        self.assertEqual(cause['category'], 'cycle')
        self.assertTrue(any(v['edge_only'] and v['position'] == 'projection' for v in detail['contacts']))
        self.assertTrue(any(not v['edge_only'] and v['position'] == 'end' for v in detail['contacts']))

    def test_detour_back_to_via(self):
        s = Sample(layer=k.B_Cu)
        points = [(1, 1), (3.9, 1.2), (4.5, 1.2), (4.5, 1), (4, 1)]
        for a, b in zip(points, points[1:]):
            s.line(a, b, width=.1)
        s.via(4, 1)
        s.line((4, 1), (8, 1), k.B_Cu)
        with self.assertRaisesRegex(Unverified, 'cyclic'):
            s.measure().path('p')


if __name__ == '__main__':
    unittest.main()
