"""Run with python -B tests/test_diagnose_unknown.py. No KiCad or archive required."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diagnose_unknown import collect


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.task = dict(A=[], B=[], xt={})
        self.result = dict(id='example', task_sha='task', submitted_sha='answer', kind='inspection',
                           version='test', L1=dict(CP=None, geometry_CP=1), objects=[],
                           tracks={'B': dict(unknown=0)})
        self.geom = dict(objects=[], paths={})

    def add(self, key, metric, net, pids, error, scored=True):
        self.task['B'].append(dict(m=metric, id=key, net=net, paths=pids))
        row = dict(id=key, track='B', metric=metric, net=net)
        self.result['objects'].append(dict(**row, scored=scored, state='UNKNOWN', unit='mm', role='test'))
        self.geom['objects'].append(dict(**row, details=dict(unknown=error)))
        self.result['tracks']['B']['unknown'] += int(scored)

    def read_only(self):
        data = self.task, self.result, self.geom
        before = copy.deepcopy(data)
        rows, causes = collect(*data)
        self.assertEqual(before, data)
        return rows, {c['cause_id']: c for c in causes}

    def test_all_dependencies_and_shared_reference(self):
        for p in ('signal1', 'signal2', 'clock+', 'clock-'):
            self.geom['paths'][p] = dict(pins=['X', 'Y'], net=p, error='cyclic' if p in ('signal1', 'clock-') else None)
        for p in ('signal1', 'signal2'):
            self.add('CA-Mar:' + p, 'CA-Mar', p, [p, 'clock+', 'clock-'], 'cyclic')
        self.add('skip', 'DQ-Mar', 'signal1', ['signal1'], 'cyclic', scored=False)
        rows, causes = self.read_only()
        self.assertEqual([r['failure_role'] for r in rows], ['both', 'reference'])
        self.assertEqual(len(rows[0]['dependencies']), 3)
        self.assertEqual(set(causes), {'signal1', 'clock-'})
        self.assertEqual(causes['clock-']['objects'], ['CA-Mar:signal1', 'CA-Mar:signal2'])
        self.assertEqual(causes['signal1']['objects'], ['CA-Mar:signal1'])

    def test_planar_leg_and_native_open_are_separate(self):
        for arm in ('a', 'b'):
            self.geom['paths'][arm] = dict(pins=['X', 'Y'], net=arm, error=None,
                                           planar_mm=0 if arm == 'a' else 4, transitions=[])
        self.add('pair', 'UCL-Max', 'a', ['a', 'b'], 'pair without two planar legs')
        self.geom['paths']['c'] = dict(pins=['U', 'V'], net='c', error='no centreline path')
        self.add('clock', 'DQ-Mar', 'c', ['c', 'a', 'b'], 'no centreline path')
        rows, causes = self.read_only()
        self.assertEqual(rows[1]['failure_role'], 'signal')
        self.assertEqual(causes['a']['objects'], ['pair'])
        self.assertEqual(causes['c']['objects'], ['clock'])
        self.assertNotIn('b', causes)

    def test_xt_group_template_does_not_imply_path_dependencies(self):
        self.geom['paths']['p'] = dict(pins=['X', 'Y'], net='other', error='cyclic')
        self.task['xt'] = {'target': dict(net='unrouted')}
        self.add('XT-L:unrouted', 'XT-L', 'unrouted', ['p'], 'no routed planar copper')
        rows, causes = self.read_only()
        self.assertEqual(rows[0]['paths'], [])
        self.assertEqual(set(causes), {'net:unrouted'})

    def test_no_unknown_and_bad_alignment(self):
        self.assertEqual(self.read_only(), ([], {}))
        self.add('a', 'Pair-Skew', 's', [], 'missing')
        self.geom['objects'][0]['id'] = 'other'
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            self.read_only()


if __name__ == '__main__':
    unittest.main()
