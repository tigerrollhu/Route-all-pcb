"""Offline protocol and plan regression tests. No model, scoring or board runs."""
import json
import os
import sys
import tempfile
import time
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dialogue as d
import run
import worker
from providers import ProviderError, Unavailable


def act(op, arg):
    return d.encode(dict(action=op, purpose="unit", argument=arg, timeout_s=5 if op=="python" else 0))


class Scripted:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.sent = []

    def ask(self, messages, timeout_s):
        self.sent.append(list(messages))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return dict(text=reply, usage={'input_tokens':10, 'cached_input_tokens':6, 'output_tokens':4},
                    model='test')


class FakeTools:
    def __init__(self, folder):
        self.folder = folder
        self.calls = []
        (folder / 'valid.kicad_pcb').write_bytes(b'candidate')

    def execute(self, action):
        self.calls.append(action['action'])
        return {'ok': False}

    def submission(self, name):
        if not (self.folder / name).is_file():
            raise ValueError()
        return self.folder / name


class Protocol(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.tools = FakeTools(self.dir)
        self.output = self.dir / 'output.kicad_pcb'
        self.exam = run.BENCH / 'examples/compiled/exam'

    def solve(self, model, **kwargs):
        return d.solve(model, self.tools, self.exam, self.output,
                       kwargs.pop('deadline',time.monotonic()+5), 'fixed', **kwargs)

    def test_action_schema_and_feedback(self):
        for bad in ('not json', '{}', act('delete','foo'), act('submit','../x.kicad_pcb'),
                    act('freerouting','guided'), act('drc','X:/test.kicad_pcb'),
                    act('drc','p.kicad_pcb').replace('"timeout_s":0','"timeout_s":false'),
                    act('python','x').replace('{"action"', '{"action":"drc","action"')):
            with self.assertRaises(ValueError):
                d.parse_action(bad)
        model = Scripted('malformed', act('freerouting','raw'), act('freerouting','raw'),
                         act('drc','valid.kicad_pcb'), act('submit','valid.kicad_pcb'))
        self.assertEqual(self.solve(model), 'SUBMITTED')
        self.assertEqual(self.tools.calls, ['freerouting','drc'])
        self.assertEqual(self.output.read_bytes(), b'candidate')
        self.assertIn('already been used', model.sent[3][-1]['content'])
        summary = d.read_json(self.dir/'summary.json')
        self.assertEqual(summary['turns'], 5)
        self.assertEqual(summary['format_errors'], 1)
        self.assertEqual(summary['usage']['input_tokens'], 50)
        self.assertEqual(summary['usage']['cached_input_tokens'], 30)
        self.assertIsNone(summary['usage']['reasoning_tokens'])
        self.assertEqual(summary['submitted_sha256'], d.sha(self.output))

    def test_no_recovery_on_service_error(self):
        model = Scripted(act('python','pass'), ProviderError('offline outage'))
        self.assertEqual(self.solve(model), 'PROVIDER_ERROR')
        self.assertFalse(self.output.exists())
        self.assertTrue(d.read_json(self.dir/'summary.json')['usage_partial'])

    def test_short_outage_is_bridged(self):
        pauses = []
        model = Scripted(act('python','pass'), Unavailable('HTTP 429', 20), Unavailable('HTTP 502'), act('submit','valid.kicad_pcb'))
        self.assertEqual(self.solve(model, deadline=time.monotonic()+500, sleep=pauses.append), 'SUBMITTED')
        self.assertEqual(pauses, [20, 5])                       # the service's own waiting time wins when it is longer
        self.assertEqual(model.sent[1], model.sent[3])          # exactly the same request again
        summary = d.read_json(self.dir/'summary.json')
        self.assertEqual((summary['retries'], summary['turns'], summary['usage_partial']), (2, 2, True))

    def test_long_outage_ends_the_attempt(self):
        pauses = []
        model = Scripted(*[Unavailable('offline') for _ in range(9)])
        self.assertEqual(self.solve(model, deadline=time.monotonic()+5000, sleep=pauses.append), 'PROVIDER_ERROR')
        self.assertEqual(tuple(pauses), d.RETRY_S)
        # No pause may run past the deadline.
        model = Scripted(Unavailable('busy', 90), act('submit','valid.kicad_pcb'))
        self.assertEqual(self.solve(model, deadline=time.monotonic()+60, sleep=self.fail), 'PROVIDER_ERROR')

    def test_no_late_or_implicit_submission(self):
        model = Scripted(act('submit','valid.kicad_pcb'))
        self.assertEqual(self.solve(model, deadline=0), 'TIMEOUT')
        self.assertFalse(self.output.exists())
        self.assertFalse(model.sent)

    def test_internal_timeout_does_not_pause_batch(self):
        path = self.dir / 'worker'
        path.mkdir()
        d.write_json(path/'summary.json', {'status':'TIMEOUT'})
        self.assertFalse(run.should_pause('ROUTER_FAILURE', self.dir))
        d.write_json(path/'summary.json', {'status':'PROVIDER_ERROR'})
        self.assertTrue(run.should_pause('ROUTER_FAILURE', self.dir))
        self.assertFalse(run.should_pause('SCORED', self.dir))
        for name in ('终稿.kicad_pcb', 'a b.kicad_pcb', 'a'*80+'.kicad_pcb'):
            with self.assertRaises(ValueError):
                d.parse_action(act('submit',name))

    def test_clipping_keeps_fixed_prompt_summary_and_latest_pair(self):
        messages = [{'role':'system','content':'prompt'},{'role':'user','content':'board'}]
        for turn in range(10):
            d.feedback(messages, 'a'*16000, {'log':'x'*20000}, 300-turn, 1)
        self.assertEqual([m['content'] for m in messages[:2]], ['prompt','board'])
        self.assertEqual(json.loads(messages[-1]['content'])['remaining_s'],291)
        self.assertLessEqual(sum(len(m['content']) for m in messages), d.HISTORY_CHARS)

    def test_key_is_transient(self):
        cfg = {'id':'one','connection':{'api_key_env':'TEST_C30_KEY'}}
        with patch.dict(os.environ, TEST_C30_KEY='only_for_tests'):
            with worker.live_settings(self.dir, cfg, 2, '03', 30):
                obj = worker.load_settings(self.dir, 'one', 2, '03')
                self.assertEqual(obj['env']['TEST_C30_KEY'],'only_for_tests')
                self.assertNotIn('only_for_tests',(self.dir/'active.json').read_text())
                with self.assertRaises(ValueError):
                    worker.load_settings(self.dir,'other',2,'03')
        self.assertFalse((self.dir/'active.json').exists())


class Planner(unittest.TestCase):
    def setUp(self):
        self.args = Namespace(name='check',models=run.ROOT/'models.example.json',
                              boards='03，H03、01', repeats=2, retest='03', sample=None,
                              sample_seed=42, extra_repeats=3, dry_run=True)

    def test_two_plans_no_cartesian_missing(self):
        plan = run.design(self.args)
        self.assertEqual(plan['main'], dict(boards=['03','H03','01'],seeds=[1,2]))
        self.assertEqual(plan['repeat'], dict(boards=['03'],seeds=[3,4,5]))
        self.assertEqual(len(list(run.schedule(plan))), 9)
        self.args.retest = None
        self.args.extra_repeats = None
        self.args.repeats = 5
        self.assertEqual(len(list(run.schedule(run.design(self.args)))), 15)
        self.args.dry_run = False
        with self.assertRaisesRegex(ValueError,'controls_confirmed'):
            run.design(self.args)

    def test_sample_seed_and_catalog(self):
        idx = run.catalog()
        boards = list(idx)
        self.assertEqual(len(boards), 127)
        self.assertNotIn('59', idx)
        picked = run.sample(boards, 9, 42, idx)
        self.assertEqual(len(set(picked)), 9)
        self.assertEqual(run.sample(list(reversed(boards)), 9, 42, idx), picked)
        for value in ('59','3','03,03','../03',''):
            with self.assertRaises(ValueError):
                run.ids(value, idx)
        with self.assertRaises(ValueError):
            run.ids('H03',['03'])

    def test_summary_complete_for_all_public_inputs(self):
        for board in run.catalog():
            spec = d.read_json(run.BENCH / 'catalog' / board / 'exam/challenge.json')
            summary = d.board_summary(spec)
            self.assertEqual(summary['id'], board)
            self.assertEqual(summary['budget_s'], 3600)
            self.assertEqual(summary['memory_mib'], 8192)
            self.assertNotIn('family_id', summary)
            if board == '03':
                self.assertEqual(summary['required_nets'], 230)
                self.assertEqual(summary['editable_named_nets'], 466)
                self.assertEqual(summary['scored_objects']['DQ-Mar'], 16)
