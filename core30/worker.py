"""Trusted v1.7.6 method entrypoint. Model actions can only reach ToolSession."""
import json
import os
import secrets
import sys
import time
from contextlib import contextmanager
from multiprocessing.shared_memory import SharedMemory
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from dialogue import ROOT, digest, encode, read_json, sha, solve, write_json
from providers import make_provider


def source_lock():
    from tools_env import dependencies
    files = [ROOT / name for name in ('run.py', 'worker.py', 'providers.py', 'codex_transport.py',
                                     'dialogue.py', 'tools_env.py')]
    files += list((ROOT / 'tool_runtime').rglob('*.py'))
    return {f.relative_to(ROOT.parent).as_posix(): sha(f) for f in sorted(files + dependencies())}


@contextmanager
def live_settings(folder, model, seed, board, seconds):
    """The tournament deliberately filters the child environment. Pass only this
    provider's named settings to the trusted worker via transient local memory.
    Never put credentials on the command line or in the saved run manifest.
    """
    conn = model.get('connection', {})
    names = list(conn.get('env_names', []))
    if 'api_key_env' in conn:
        names.append(conn['api_key_env'])
    data = encode(dict(model=model['id'], seed=seed, board=board,
                       expires=time.monotonic() + seconds,
                       env={k: os.environ[k] for k in names})).encode()
    locator = folder / 'active.json'
    mem = SharedMemory(name='c30_' + secrets.token_hex(24), create=True, size=len(data))
    try:
        mem.buf[:len(data)] = data
        write_json(locator, dict(name=mem.name, length=len(data)))
        yield
    finally:
        mem.buf[:len(data)] = b'\0' * len(data)
        mem.close()
        mem.unlink()
        locator.unlink(missing_ok=True)


def load_settings(folder, method, seed, board):
    link = read_json(folder / 'active.json')
    mem = SharedMemory(name=link['name'])
    try:
        obj = json.loads(bytes(mem.buf[:link['length']]))
    finally:
        mem.close()
    if (obj['model'], obj['seed'], obj['board']) != (method, seed, board):
        raise ValueError('Active attempt mismatch')
    return obj


class OfflineDemo:
    """Deterministic actions for the bundled two-connector exercise ONLY."""
    def __init__(self, check_fr):
        # The synthetic exercise has aligned matching pad pairs on F.Cu.
        self.actions = iter(([('freerouting', 'raw')] if check_fr else []) + [
            ('python', """import pcbnew as k
b = k.LoadBoard(str(PCB))
assert len(b.GetFootprints()) == 2
j1 = b.FindFootprintByReference('J1')
j2 = b.FindFootprintByReference('J2')
for a in j1.Pads():
    c = j2.FindPadByNumber(a.GetNumber())
    assert c.GetNetname() == a.GetNetname()
    tr = k.PCB_TRACK(b)
    tr.SetNet(a.GetNet())
    tr.SetStart(a.GetPosition())
    tr.SetEnd(c.GetPosition())
    tr.SetLayer(k.F_Cu)
    tr.SetWidth(k.FromMM(0.2))
    b.Add(tr)
k.SaveBoard(str(WORK/'demo.kicad_pcb'), b, True)
print('tracks', len(b.GetTracks()))"""),
            ('drc', 'demo.kicad_pcb'), ('submit', 'demo.kicad_pcb')])

    def ask(self, messages, timeout_s):
        op, arg = next(self.actions)
        return dict(text=encode(dict(action=op, purpose='offline exercise', argument=arg,
                                     timeout_s=25 if op == 'python' else 0)),
                    usage={}, model='offline')


class Connected:
    """Install provider environment variables only around trusted transport calls."""
    def __init__(self, model, env):
        self.model = model
        self.env = env
        self.client = None

    def close(self):
        if self.client and hasattr(self.client, 'close'):
            self.client.close()

    def ask(self, messages, timeout_s):
        saved = {k: os.environ.get(k) for k in self.env}
        try:
            os.environ.update(self.env)
            if self.client is None:
                self.client = make_provider(self.model)
            return self.client.ask(messages, timeout_s)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def main():
    from tools_env import ToolSession
    folder, lock, method, pcb, output, seed = sys.argv[1:]
    folder, exam, target, seed = Path(folder), Path(pcb).parent, Path(output), int(seed)
    plan = read_json(folder / 'experiment.json')
    if digest(plan) != lock or source_lock() != plan['code'] or sha(folder / 'prompt.txt') != plan['prompt_sha']:
        raise ValueError('Experiment or code changed after registration')
    spec = read_json(exam / 'challenge.json')
    settings = load_settings(folder, method, seed, spec['id'])
    # run_slot validates the whole frozen plan before its clock starts. On Windows
    # the worker directory is created just before the timed copy, so use
    # that point for advisory feedback. The outer Job is the hard deadline.
    created = getattr(target.parent.stat(), 'st_birthtime', None)
    deadline = (time.monotonic() + spec['budget_s'] - max(0, time.time() - created)
                if created is not None else settings['expires'])
    model = next(x for x in plan['models'] if x['id'] == method)
    if plan['demo']:
        if spec['id'] != 'unseen_demo' or method != 'demo':
            raise ValueError('Demo is restricted to the synthetic exercise')
        provider = OfflineDemo(plan['demo_fr'])
    else:
        provider = Connected(model, settings['env'])
    prompt = (folder / 'prompt.txt').read_text(encoding='utf-8')
    try:
        with ToolSession(exam, target.parent / 'lab', deadline, seed) as tools:
            status = solve(provider, tools, exam, target, deadline, prompt)
    finally:
        if isinstance(provider, Connected):
            provider.close()
    print(status, flush=True)
    return 0 if status == 'SUBMITTED' else 1


if __name__ == '__main__':
    sys.exit(main())
