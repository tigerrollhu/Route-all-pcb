"""Offline subscription boundary checks. No login or network access."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codex_transport as ct
from providers import ProviderError, Unavailable, validate_config


class SubscriptionTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(Path(ct.__file__).with_name('models.codex.example.json').read_text())[0]
        self.session = dict(model='example-model', reasoning='high', provider='openai',
                            tier=None, isolated=True, ephemeral=True, sandbox='readOnly',
                            network=False, approvals='never', inherited=0, prior_turns=0, roots=0)

    def test_isolation_and_target_are_required(self):
        ct.check_thread(self.session, self.cfg)
        for k, value in [('model','replacement'),('reasoning','medium'),('provider','other'),
                         ('isolated',False),('network',True),('prior_turns',1),('inherited',1),
                         ('roots',1),('ephemeral',False),('approvals','on-request')]:
            with self.subTest(k=k), self.assertRaises(ProviderError):
                ct.check_thread({**self.session, k:value}, self.cfg)

    def test_quota_check(self):
        quota = ct._limits({'ordinaryUsageAllowed':True, 'rateLimits':{
            'primary':{'usedPercent':42},'credits':{'secret':'never log'}}, 'accountId':'private'})
        self.assertNotIn('private',str(quota))
        self.assertNotIn('never log',str(quota))
        inv = dict(login='chatgpt', model='example-model', efforts=['high'], limits=quota)
        ct.allowed(inv, self.cfg)
        for change in (dict(login='api'), dict(efforts=['medium']), dict(limits={'included':None})):
            with self.assertRaises(ProviderError):
                ct.allowed({**inv, **change}, self.cfg)
        quota['windows']['codex']['primary']['usedPercent'] = 100
        with self.assertRaises(ProviderError):
            ct.allowed(inv, self.cfg)

    def test_context_and_schema(self):
        history = ct.context_items([dict(role='user',content='u'),dict(role='assistant',content='a')])
        self.assertEqual([item['content'][0]['type'] for item in history], ['input_text','output_text'])
        self.assertEqual(set(ct.ACTION_SCHEMA['properties']['action']['enum']),
                         {'python','freerouting','drc','submit'})
        validate_config(self.cfg)
        with self.assertRaises(ProviderError):
            validate_config(dict(self.cfg, connection={**self.cfg['connection'],'api_key':'dummy'}))

    def test_usage_attribution_and_deny_unregistered_actions(self):
        with patch.object(ct,'pin',return_value='test'):
            cli = ct.Codex(self.cfg)
        cli.proc, cli.tid = True, 'test-thread'
        cli.open_thread = lambda x: self.session
        cli.call = lambda *args: None
        cli.send = lambda x: None
        def event(name, **kwargs):
            return {'method':name, 'params':dict(threadId=cli.tid, **kwargs)}
        for item in ('agentMessage', 'commandExecution'):
            cli.events.put({'id':cli.seq+1, 'result':{'turn':{'id':'one'}}})
            cli.events.put(event('thread/tokenUsage/updated',tokenUsage={'total':{'inputTokens':100}}))
            cli.events.put(event('thread/tokenUsage/updated',tokenUsage={'total':{'inputTokens':120}}))
            cli.events.put(event('item/completed',item=dict(type=item,text='{}')))
            messages = [dict(role='system',content='s'),dict(role='user',content='u')]
            if item == 'commandExecution':
                with self.assertRaises(ProviderError):
                    cli.ask(messages, 1)
            else:
                cli.events.put(event('turn/completed',turn=dict(id='one',status='completed')))
                reply = cli.ask(messages, 1)
                self.assertEqual(reply['usage']['input_tokens'],120)
                self.assertIsNone(reply['usage']['output_tokens'])

    def test_lost_connection_is_opened_anew(self):
        with patch.object(ct,'pin',return_value='test'):
            cli = ct.Codex(self.cfg)
        starts = []
        def start():
            starts.append(1)
            cli.proc = True
        def close():
            cli.proc = None
        cli.start, cli.close, cli.inventory = start, close, lambda: {}
        cli.open_thread = lambda x: self.session
        cli.call = lambda *args: None
        cli.send = lambda x: None
        cli.tid = 'test-thread'
        messages = [dict(role='system',content='s'),dict(role='user',content='u')]
        with patch.object(ct,'allowed'):
            for _ in range(2):
                cli.events.put(None)
                with self.assertRaises(Unavailable):
                    cli.ask(messages, 1)
        self.assertEqual(len(starts), 2)

    def test_rerouting_refused(self):
        with patch.object(ct,'pin',return_value='test'):
            cli = ct.Codex(self.cfg)
        cli.events.put({'method':'model/rerouted', 'params':{}})
        with self.assertRaises(ProviderError):
            cli.recv()
