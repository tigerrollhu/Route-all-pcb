"""Run with KiCad Python. No downloaded board, router or secret is needed."""
import copy
from itertools import combinations, product
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_path_graph import Sample, Unverified, Measures, k
from common17 import parse, jdump
from protocol import geometry_check, utility, intervals
from tournament import compare
import multipath as mp
import tof_dq


def example(branch=True, reference=False, open_reference=False, reverse=False, metric='Pair-Skew',
            delay=False, third=False):
    board = Sample()
    conductors = [((1, 1), (8, 1))]
    if branch:
        conductors.extend([((3, 1), (3, 2)), ((3, 2), (6, 2)), ((6, 2), (6, 1))])
    for a, b in reversed(conductors) if reverse else conductors:
        board.line(b, a) if reverse else board.line(a, b)
    paths = dict(s=dict(net='S', pins=['A.1', 'B.1']))
    for short, name, refs, y in [('r', 'R', 'CD', 4), ('t', 'T', 'EF', 9)][:2 if third else 1]:
        net = k.NETINFO_ITEM(board.board, name)
        board.board.Add(net)
        board.pad(refs[0], (1, y), k.F_Cu, net)
        board.pad(refs[1], (8, y), k.F_Cu, net)
        paths[short] = dict(net=name, pins=[f'{c}.1' for c in refs])
        if not open_reference:
            board.line((1, y), (8, y), net=net)
            if reference and short == 'r':
                for a, b in [((3, 4), (3, 6)), ((3, 6), (6, 6)), ((6, 6), (6, 4))]:
                    board.line(a, b, net=net)
    from board import Copper
    board.board.BuildConnectivity()
    b = Copper.from_board(board.board, {x['net'] for x in paths.values()})
    rule = dict(id='obj', m=metric, net='S', role='DQ' if metric == 'DQ-Mar' else 'test',
                paths=list(paths), unit='mm', B=1., k=2., definition='signed_equivalent_length',
                angle=15, tol=.15, gap=2.84)
    spec = dict(scales=dict(layers=b.layers, p0=.5), paths=paths, A=[], B=[rule], escape=[], serial=[])
    stack = dict(layers=b.layers, centres_mm=[.01,.21], copper_mm=[.02,.02],
                 gaps=[dict(height_mm=.18, media=[[.18,4.]])]) if delay else None
    tof_dq.bind(spec, stack)
    return Measures(b, spec, []), rule


def snapshot(m, rule):
    value, details = m.measure_rule('B', rule, {})
    obj = dict(id=rule['id'], track='B', metric=rule['m'], net='S', value=value, details=details)
    diag = {key:[] for key in ('Esc-k','BOL','V-Stub','RVR','Topo_Stub')}
    data = parse(jdump(dict(paths=m.summary, objects=[obj], diagnostics=diag, coverage={})))
    geometry_check(m.spec, data)
    return data


class Multipath(unittest.TestCase):
    def test_full_enumeration_versus_independent_oracle(self):
        pairs = list(combinations(range(4), 2))
        vertices = [('F.Cu', i, 0) for i in range(4)]
        for sizes in product(range(3), repeat=len(pairs)):
            edges = [[vertices[a],vertices[b],str(i),'F.Cu',1.,.15]
                     for (a,b), n in zip(pairs,sizes) for i in range(n)]
            def brute(u, end, used):
                if u == end:
                    yield ()
                    return
                for i, (a, z, *_) in enumerate(edges):
                    if u not in (a, z):
                        continue
                    other = a if u == z else z
                    if other not in used:
                        for rest in brute(other, end, used | {other}):
                            yield (i,) + rest
            for a, b in pairs:
                proof = dict(start=vertices[a], end=vertices[b], edges=edges)
                want = sorted(brute(vertices[a], vertices[b], {vertices[a]}))
                got = sorted(tuple(ids) for _, ids in mp.routes(proof))
                self.assertEqual(got, want)

    def test_old_route_cannot_be_hidden_by_an_extra_route(self):
        m, r = example(branch=False)
        unique = snapshot(m,r)['objects'][0]
        self.assertEqual(unique['value'],0)
        self.assertNotIn('multipath',unique['details'])
        for reverse in (False,True):
            m, r = example(reverse=reverse)
            d = snapshot(m,r)['objects'][0]
            self.assertEqual(d['value'],2)
            self.assertLess(utility(d['value'],r,'B'), utility(unique['value'],r,'B'))
            self.assertTrue(d['details']['multipath']['crosses_limit'])
            self.assertEqual(intervals(d['value'],r,'B')[0], 'FAIL')
            self.assertEqual(sorted(x['value'] for x in d['details']['candidates']),[0.,2.])
            with self.assertRaisesRegex(Unverified,'cyclic'):
                m.path('s')

    def test_joint_data_and_reference_paths(self):
        for metric in ('CA-Mar','DQ-Mar'):
            m,r = example(reference=True, metric=metric, third=True)
            d = snapshot(m,r)['objects'][0]
            self.assertEqual(d['details']['multipath']['counts'], [2,2,1])
            self.assertEqual(sorted(q['value']for q in d['details']['candidates']),[0.,0.,2.,2.])
            self.assertEqual(d['value'],2)
            original = copy.deepcopy(m.summary)
            self.assertEqual(snapshot(m,r)['objects'][0],d)
            self.assertEqual(m.summary,original)

    def test_tof_and_clock_only(self):
        m,r=example(branch=False,reference=True,metric='DQ-Mar',delay=True,third=True)
        d=snapshot(m,r)['objects'][0]
        self.assertEqual(d['details']['multipath']['counts'], [1,2,1])
        self.assertAlmostEqual(d['value'],2*tof_dq.time_per_mm(m.dq_model['F.Cu'],.16))
        self.assertEqual(d['details']['unit'],'ps')

    def test_ucl_candidate_caches_do_not_mix(self):
        m,r=example(metric='UCL-Max')
        d=snapshot(m,r)['objects'][0]
        self.assertEqual(d['details']['multipath']['minimum'],0.)
        self.assertGreater(d['value'],0)
        self.assertEqual(d['details']['x'], d['value'])

    def test_off_target_and_open_never_gain_credit(self):
        m,r=example(open_reference=True)
        with self.assertRaisesRegex(Unverified,'no centreline'):
            m.measure_rule('B',r,{})
        self.assertEqual(intervals(None,r,'B'),('UNKNOWN',0.,1.))
        m,r=example()
        with self.assertRaisesRegex(Unverified,'cyclic'):
            m.measure_rule('B',dict(r,diagnostic_reason='excluded'),{})
        with self.assertRaisesRegex(Unverified,'cyclic'):
            m.measure_rule('A',r,{})

    def test_limit_never_accepts_a_prefix(self):
        for bound in ('MAX_ROUTES','MAX_VISITS','MAX_ROUTE_EDGES','MAX_COMBINATIONS'):
            with self.subTest(bound=bound),patch.object(mp,bound,1):
                m,r=example()
                with self.assertRaisesRegex(Unverified,'multipath'):
                    m.measure_rule('B',r,{})
                with self.assertRaisesRegex(Unverified,'multipath'):
                    m.measure_rule('B',r,{})

    def test_verifier_rejects_optimistic_and_incomplete_evidence(self):
        m,r=example()
        good=snapshot(m,r)
        for what in ('take_best','omit','count','alter_leg','omit_graph','alter_summary'):
            f=copy.deepcopy(good)
            ob=f['objects'][0];d=ob['details']
            if what=='take_best':ob['value']=0.
            if what=='omit':d['candidates'].pop()
            if what=='count':f['paths']['s']['route_count']+=1
            if what=='alter_leg':d['candidates'][0]['details']['legs'][0]+=1
            if what=='omit_graph':del f['paths']['s']['route_graph']
            if what=='alter_summary':d['multipath']['crosses_limit']=False
            with self.subTest(what=what),self.assertRaises(ValueError):
                geometry_check(m.spec,f)

    def test_score_and_not_residual_upper_bound_orders_pairs(self):
        def row(lo,hi):
            return [dict(B_lo=lo,B_hi=hi,cp=1,family='a',seed=1,id='i',WL=1,Via=1,cost=.1)]
        self.assertEqual(compare(row(55,95),row(60,80),'B'),('B','RIGHT'))
        self.assertEqual(compare(row(55,95),row(55,55),'B'),('EXACT','TIE'))


if __name__=='__main__':
    unittest.main()
