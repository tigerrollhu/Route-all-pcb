"""Official ChatGPT subscription transport, with no built-in model tools.

The official local client keeps its own login. Never read, print or forward
account tokens, account identifiers, protocol dumps or model reasoning.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import tomllib

from providers import ProviderError, Unavailable

ACTION_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'properties': {
        'action': {'type':'string', 'enum':['python', 'drc', 'freerouting', 'submit']},
        'purpose': {'type':'string'}, 'argument': {'type':'string'}, 'timeout_s': {'type':'integer'}
    },
    'required':['action','purpose','argument','timeout_s']
}


def allowed(inv, config):
    require(inv['login'] == 'chatgpt' and inv['model'] == config['model'] and
            config['reasoning'] in inv['efforts'], 'Pinned subscription model/effort unavailable')
    quota = inv['limits']
    require(quota['included'] is True and quota['windows'], 'Included subscription quota not confirmed')
    for name, window in quota['windows'].items():
        if name != 'codex' and config['model'] not in (name, window['normalModelSlug']):
            continue
        require(not window['rateLimitReachedType'] and not window['spendControlReached'],
                'Subscription usage limit reached')
        for k in ('primary','secondary'):
            require(not window[k] or window[k]['usedPercent'] < 100, 'Subscription quota exhausted')


def check_thread(s, config):
    require(s['model'] == config['model'] and s['provider'] == 'openai'
            and s['reasoning'] == config['reasoning'] and s['tier'] in (None, 'default'),
            'Actual model, provider or effort mismatch')
    require(s['isolated'] is True and s['ephemeral'] is True and s['sandbox'] == 'readOnly'
            and s['network'] is False and s['approvals'] == 'never'
            and s['inherited'] == s['prior_turns'] == s['roots'] == 0,
            'Codex thread not isolated')


def context_items(messages):
    # Recreate only the public, bounded transcript supplied by dialogue.feedback.
    return [dict(type='message', role=m['role'],
                 content=[dict(type='output_text' if m['role']=='assistant' else 'input_text',
                               text=m['content'])]) for m in messages]


def require(condition, message):
    if not condition:
        raise ProviderError(message)


def pin(conn):
    exe = Path(conn['exe'])
    require(exe.is_file(), 'Pinned Codex binary missing. Recheck installed client version.')
    with exe.open('rb') as f:
        require(hashlib.file_digest(f, 'sha256').hexdigest() == conn['sha256'],
                'Codex executable differs from the registered version.')
    return str(exe)


def _options(home, model):
    # Disable configured integrations at startup as well as on the thread.
    options = dict(model=model['model'], model_provider='openai',
                   model_reasoning_effort=model['reasoning'], sandbox_mode='read-only',
                   approval_policy='never', web_search='disabled', notify=[],
                   project_doc_max_bytes=0, check_for_update_on_startup=False,
                   service_tier='default')
    options.update({'memories.generate_memories': False, 'memories.use_memories': False,
                    'analytics.enabled': False, 'history.persistence': 'none',
                    'feedback.enabled': False, 'shell_environment_policy.inherit': 'none',
                    'features.skip_host_skill_discovery': True})
    for feature in ('shell_tool shell_snapshot view_image computer_use code_mode code_mode_host '
                    'multi_agent multi_agent_v2 apps plugins remote_plugin memories hooks '
                    'image_generation browser_use browser_use_external in_app_browser fast_mode '
                    'agent_message_board external_agent_memory_import standalone_web_search '
                    'mcp_connection_sharing daemon_auto_start').split():
        options['features.' + feature] = False
    config = home / 'config.toml'
    if config.is_file():
        for key in tomllib.loads(config.read_text(encoding='utf-8-sig')).get('mcp_servers', {}):
            require(re.fullmatch(r'[a-zA-Z0-9_-]+', key), 'Unexpected registered MCP name')
            options[f'mcp_servers.{key}.enabled'] = False
    return options


def _client_env(root, home):
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        'SYSTEMROOT', 'WINDIR', 'PATHEXT', 'SYSTEMDRIVE', 'COMSPEC',
        'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS'}}
    for name in ('local', 'roam', 'temp', 'blank', 'logs'):
        (root / name).mkdir()
    env.update(PATH=str(Path(os.environ['SYSTEMROOT']) / 'System32'),
               USERPROFILE=str(root), HOME=str(root), LOCALAPPDATA=str(root / 'local'),
               APPDATA=str(root / 'roam'), TEMP=str(root / 'temp'), TMP=str(root / 'temp'),
               CODEX_HOME=str(home), CODEX_LOG_DIR=str(root / 'logs'), NO_COLOR='1')
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Internet Settings') as k:
            if (winreg.QueryValueEx(k, 'ProxyEnable')[0] and
                    winreg.QueryValueEx(k, 'ProxyServer')[0] == '127.0.0.1:7890'):
                env.update(HTTPS_PROXY='http://127.0.0.1:7890', HTTP_PROXY='http://127.0.0.1:7890',
                           NO_PROXY='localhost,127.0.0.1')
    except FileNotFoundError:
        pass
    return env


def _limits(result):
    limits = result.get('rateLimitsByLimitId') or {'codex': result.get('rateLimits')}
    out = {}
    for name, data in limits.items():
        if not data:
            continue
        out[name] = {k: data.get(k) for k in
                     ['primary', 'secondary', 'rateLimitReachedType', 'spendControlReached', 'normalModelSlug']}
    return {'included': result.get('ordinaryUsageAllowed'), 'windows': out}


class Codex:
    def __init__(self, config):
        self.config = config
        self.exe = pin(config['connection'])
        self.events = queue.Queue()
        self.seq = 0
        self.proc = self.temp = None
        self.until = time.monotonic() + 100
        self.inventory_record = None

    def start(self):
        self.temp = tempfile.TemporaryDirectory(prefix='c30_', ignore_cleanup_errors=True)
        self.root = Path(self.temp.name)
        events = self.events = queue.Queue()
        home = Path(os.environ['USERPROFILE']) / '.codex'
        env = _client_env(self.root, home)
        cmd = [self.exe, 'app-server', '--stdio', '--forced-login-method', 'chatgpt',
               '--log-dir', str(self.root / 'logs')]
        for k, v in _options(home, self.config).items():
            cmd.extend(['-c', k + '=' + json.dumps(v)])
        self.proc = subprocess.Popen(cmd, env=env, cwd=self.root / 'blank',
                                     creationflags=subprocess.CREATE_NO_WINDOW,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)
        def read():
            try:
                for line in self.proc.stdout:
                    events.put(json.loads(line))
            except (OSError, ValueError):
                pass
            finally:
                events.put(None)
        threading.Thread(target=read, daemon=True).start()
        self.call('initialize', dict(clientInfo=dict(name='core30_pcb', title='Core30 PCB', version='1.0'),
                                     capabilities={'experimentalApi': True}))
        self.send({'method':'initialized', 'params': {}})

    def close(self):
        if self.proc:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait(timeout=3)
            self.proc.stdout.close()
        if self.temp:
            self.temp.cleanup()
        self.proc = self.temp = None

    def send(self, obj):
        try:
            self.proc.stdin.write((json.dumps(obj, ensure_ascii=False) + '\n').encode('utf8'))
            self.proc.stdin.flush()
        except OSError:
            raise Unavailable('Codex client disconnected') from None

    def recv(self):
        require(time.monotonic() < self.until, 'Codex deadline reached')
        try:
            event = self.events.get(timeout=max(0, self.until - time.monotonic()))
        except queue.Empty:
            raise ProviderError('Codex response timed out') from None
        if event is None:
            raise Unavailable('Codex closed its protocol stream')
        require('method' not in event or 'id' not in event, 'Codex requested a host action')
        require(event.get('method') != 'model/rerouted', 'Model reroute refused')
        if event.get('method') == 'thread/settings/updated':
            s = event['params'].get('threadSettings', {})
            require(s.get('model', self.config['model']) == self.config['model'] and
                    s.get('reasoningEffort', self.config['reasoning']) == self.config['reasoning'],
                    'Unexpected model or reasoning change')
        return event

    def call(self, method, params):
        self.seq += 1
        self.send({'id':self.seq, 'method':method, 'params':params})
        while True:
            event = self.recv()
            if 'id' not in event:
                continue
            require(event['id'] == self.seq, 'Out-of-order Codex response')
            if 'error' in event:
                code = event['error'].get('code')
                if method == 'thread/start' and code in (-32600, -32602):
                    msg = str(event['error'].get('message', '')).splitlines()[0][:350]
                    if not re.search(r'(?i)token|bearer|secret|api.?key|authorization|cookie|sk-', msg):
                        raise ProviderError(f'Codex thread/start {code}: {msg}')
                raise ProviderError(f'Codex {method} failed, RPC {code}')
            return event['result']

    def inventory(self):
        account = self.call('account/read', {'refreshToken':False}).get('account') or {}
        require(account.get('type') == 'chatgpt', 'No active ChatGPT login')
        models = self.call('model/list', {'limit':100, 'includeHidden':False})['data']
        match = next((m for m in models if m['model'] == self.config['model']), None)
        efforts = [e['reasoningEffort'] for e in match['supportedReasoningEfforts']] if match else []
        return dict(login='chatgpt', model=match['model'] if match else None, efforts=efforts,
                    limits=_limits(self.call('account/rateLimits/read', {})))

    def open_thread(self, prompt):
        c = self.config
        info = self.call('thread/start', dict(model=c['model'], modelProvider='openai',
            allowProviderModelFallback=False, cwd=str(self.root / 'blank'), ephemeral=True,
            sandbox='read-only', approvalPolicy='never', environments=[], runtimeWorkspaceRoots=[],
            isolatedDynamicTools=True, dynamicTools=[], baseInstructions=prompt,
            developerInstructions='Use the supplied action format. Return only a single JSON object.',
            useSearchMcp=False, config={'model_reasoning_effort':c['reasoning']}))
        self.tid = info['thread']['id']
        return dict(model=info['model'], reasoning=info['reasoningEffort'], provider=info['modelProvider'],
                    isolated=info.get('isolatedDynamicTools'), ephemeral=info['thread']['ephemeral'],
                    inherited=len(info.get('instructionSources') or []),
                    prior_turns=len(info['thread']['turns']), roots=len(info.get('runtimeWorkspaceRoots') or []),
                    sandbox=info['sandbox']['type'], network=info['sandbox'].get('networkAccess'),
                    approvals=info['approvalPolicy'], tier=info.get('serviceTier'))

    def ask(self, messages, timeout_s):
        try:
            return self._ask(messages, timeout_s)
        except Unavailable:
            # The next request starts a new client and checks login, model and quota again.
            self.close()
            raise

    def _ask(self, messages, timeout_s):
        self.until = time.monotonic() + timeout_s
        if self.proc is None:
            self.start()
            self.inventory_record = self.inventory()
            allowed(self.inventory_record, self.config)
        require(messages[0]['role'] == 'system' and messages[-1]['role'] == 'user',
                'Unexpected dialogue format')
        info = self.open_thread(messages[0]['content'])
        check_thread(info, self.config)
        if len(messages) > 2:
            self.call('thread/inject_items', {'threadId':self.tid, 'items':context_items(messages[1:-1])})
        self.seq += 1
        self.send(dict(id=self.seq, method='turn/start', params=dict(
            threadId=self.tid, model=self.config['model'], effort=self.config['reasoning'],
            environments=[], approvalPolicy='never', outputSchema=ACTION_SCHEMA,
            input=[dict(type='text', text=messages[-1]['content'])])))
        answer, counts, turn_id, warnings = [], {}, None, 0
        while True:
            ev = self.recv()
            name = ev.get('method')
            if not name:
                require(ev['id'] == self.seq and 'result' in ev, 'Codex rejected turn/start')
                turn_id = ev['result']['turn']['id']
                continue
            p = ev.get('params') or {}
            if name in ('thread/closed','thread/status/changed','thread/started'):
                continue
            if name in ('item/started','item/completed','turn/completed','thread/tokenUsage/updated'):
                require(p.get('threadId') == self.tid, 'Unrelated Codex event')
            if name in ('item/started','item/completed'):
                item = p['item']
                require(item['type'] in ('userMessage', 'agentMessage', 'reasoning', 'plan'),
                        'Unexpected tool or compaction event')
                if (name == 'item/completed' and item['type'] == 'agentMessage'
                        and item.get('phase') != 'commentary'):
                    answer.append(item.get('text',''))
            elif name == 'thread/tokenUsage/updated':
                counts = p['tokenUsage']['total']
            elif name == 'error':
                warnings += 1
            elif name == 'turn/completed':
                require(turn_id and p['turn']['id'] == turn_id, 'Unexpected Codex completion')
                if p['turn']['status'] != 'completed':
                    raise Unavailable('Codex model request did not complete')
                break
        require(bool(answer), 'Codex did not return an action')
        self.call('thread/unsubscribe', {'threadId': self.tid})
        return dict(text=''.join(answer), model=info['model'], usage=dict(
            input_tokens=counts.get('inputTokens'), cached_input_tokens=counts.get('cachedInputTokens'),
            output_tokens=counts.get('outputTokens'), reasoning_tokens=counts.get('reasoningOutputTokens')),
            transport=dict(**info, notices=warnings, turn_id=turn_id,
                           client=self.config['connection']['sha256']))


def probe(config, smoke=False):
    cli = Codex(config)
    try:
        cli.start()
        inv = cli.inventory()
        print(json.dumps(inv), flush=True)
        allowed(inv, config)
        if smoke:
            reply = cli.ask([
                dict(role='system', content='Only return the requested JSON action. No other operations.'),
                dict(role='user', content='Remember this test string: q73p16.'),
                dict(role='assistant', content='Noted.'),
                dict(role='user', content='Return action python, purpose probe, timeout_s 4, argument containing only the remembered string. The action will not execute.')
                ], 150)
            require(json.loads(reply['text'])['argument'] == 'q73p16', 'History test failed')
            print(json.dumps({'smoke': 'OK','usage':reply['usage'],'verified':reply['transport']}))
        else:
            info = cli.open_thread('Report only the requested structured response.')
            print(json.dumps(info), flush=True)
            check_thread(info,config)
    finally:
        cli.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--smoke', action='store_true', help='Send one synthetic model request')
    args = parser.parse_args()
    try:
        probe(json.loads(Path(__file__).with_name('models.codex.json').read_text('utf8'))[0],
              args.smoke)
    except ProviderError as exc:
        sys.exit(str(exc))
