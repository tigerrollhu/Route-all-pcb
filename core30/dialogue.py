"""Public input and provider-neutral, one-action-at-a-time model loop."""
import collections
import hashlib
import json
import math
import shutil
import time
from pathlib import Path

from providers import ProviderError, Unavailable
from tools_env import valid_pcb_name

ROOT = Path(__file__).resolve().parent
PROMPT = ROOT / 'prompt.txt'
METRICS = ('Pair-Skew', 'UCL-Max', 'DQ-Mar', 'CA-Mar', 'Ref-Max', 'XT-L')
USAGE = ('input_tokens', 'output_tokens', 'cached_input_tokens', 'reasoning_tokens')
MAX_FEEDBACK = 12000
HISTORY_CHARS = 64000
# Pauses before the same request is sent again. They run on the attempt's own clock.
RETRY_S = (2, 5, 15, 30, 60, 60)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, data):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + '\n',
                    encoding='utf-8')
    temp.replace(path)


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':'))


def digest(data):
    return hashlib.sha256(encode(data).encode('utf-8')).hexdigest()


def board_summary(spec):
    """Use only public challenge fields; mirror design17.core_obj exclusions."""
    rules = spec['scales']['manufacturing']
    counts = collections.Counter(r['m'] for r in spec['B'] if r['m'] in METRICS
                                 and r['role'] != 'DM_DBI' and not r.get('diagnostic_reason'))
    return {
        'id': spec['id'], 'ddr': spec.get('ddr'), 'copper_layers': spec['scales']['layers'],
        'required_nets': len(spec['nets']),
        'editable_named_nets': len({n for n in spec['editable'] if n}),
        'registered_paths': len(spec['paths']), 'min_width_nm': rules['floor_nm'],
        'width_exceptions': len(rules.get('exceptions', [])),
        'dq_method': spec['dq_mar']['method'],
        'scored_objects': {key: counts[key] for key in METRICS},
        'budget_s': spec['budget_s'], 'memory_mib': spec.get('memory_limit_mib', 8192)
    }


def _unique(pairs):
    if len(pairs) != len(dict(pairs)):
        raise ValueError('Duplicate action field.')
    return dict(pairs)


def parse_action(text):
    if not isinstance(text, str) or len(text) > 160000:
        raise ValueError('Return one short JSON object.')
    try:
        act = json.loads(text, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError('Expected exactly one valid JSON action, no markdown.') from None
    if not isinstance(act, dict) or set(act) != {'action', 'purpose', 'argument', 'timeout_s'}:
        raise ValueError('Supply exactly action, purpose, argument, timeout_s.')
    op, arg, timeout = act['action'], act['argument'], act['timeout_s']
    if op not in ('python', 'freerouting', 'drc', 'submit'):
        raise ValueError('Unknown action. Use python, freerouting, drc or submit.')
    if not isinstance(act['purpose'], str) or not act['purpose'].strip() or len(act['purpose']) > 500:
        raise ValueError('Supply a short purpose.')
    if not isinstance(arg, str) or not arg.strip() or '\x00' in arg or len(arg) > 100000:
        raise ValueError('Supply a nonempty string argument of at most 100000 characters.')
    try:
        (arg + act['purpose']).encode('utf-8')
    except UnicodeError:
        raise ValueError('Action must contain valid Unicode.') from None
    if type(timeout) is not int or not (2 <= timeout <= 600 if op == 'python' else timeout == 0):
        raise ValueError('timeout_s must be 2..600 for python, otherwise 0.')
    if op == 'freerouting' and arg != 'raw':
        raise ValueError('Only the raw Freerouting import is available.')
    if op in ('drc', 'submit') and not valid_pcb_name(arg):
        raise ValueError('Use a simple ASCII .kicad_pcb filename in WORK, e.g. result.kicad_pcb.')
    return act


def clip(text, limit):
    if len(text) <= limit:
        return text
    return text[:limit * 3 // 4] + '\n[clipped]\n' + text[-limit // 4:]


def feedback(messages, answer, result, left, fr_left):
    content = encode(result)
    if len(content) > MAX_FEEDBACK:
        result = {'truncated': True, 'excerpt': clip(content, MAX_FEEDBACK)}
    messages.extend([{'role': 'assistant', 'content': clip(answer, MAX_FEEDBACK)},
                     {'role': 'user', 'content': encode(dict(result=result,
                      remaining_s=max(0, math.floor(left)), freerouting_calls_left=fr_left))}])
    # Always keep the task, summary and the latest complete interaction.
    while len(messages) > 4 and sum(len(m['content']) for m in messages) > HISTORY_CHARS:
        del messages[2:4]


def solve(provider, tools, exam, output, deadline, prompt, *, clock=time.monotonic, sleep=time.sleep):
    """Only the trusted caller can transfer an explicitly selected file to the judge."""
    worker = output.parent
    start = clock()
    summary = board_summary(read_json(exam / 'challenge.json'))
    initial = dict(board=summary, remaining_s=max(0, int(deadline - start)), freerouting_calls_left=1)
    messages = [{'role': 'system', 'content': prompt}, {'role': 'user', 'content': encode(initial)}]
    write_json(worker / 'board_summary.json', summary)
    stats = dict(status='RUNNING', turns=0, tool_calls=0, model_s=0., tools_s=0.,
                 python_calls=0, drc_calls=0, fr_calls=0, fr_returned=False, retries=0,
                 usage={k: None for k in USAGE}, usage_partial=False, format_errors=0,
                 prompt_sha256=hashlib.sha256(prompt.encode('utf-8')).hexdigest())

    def save(status):
        stats['status'] = status
        write_json(worker / 'summary.json', stats)
        return status

    def record(**fields):
        with (worker / 'trace.jsonl').open('a', encoding='utf-8') as f:
            f.write(encode(dict(turn=stats['turns'], elapsed_s=round(clock()-start, 4), **fields)) + '\n')

    save('RUNNING')
    while clock() < deadline:
        stats['turns'] += 1
        t = clock()
        record(event='request', messages_sha256=digest(messages))
        try:
            for pause in (*RETRY_S, None):
                try:
                    response = provider.ask(messages, max(0.01, deadline - clock()))
                    break
                except Unavailable as exc:
                    pause = pause and max(pause, exc.wait_s)
                    if pause is None or clock() + pause >= deadline:
                        raise
                    # The lost answer may have been charged, so the token count is a lower bound from here on.
                    stats['retries'] += 1
                    stats['usage_partial'] = True
                    record(event='request_retry', error=str(exc), pause_s=pause)
                    print('Model request failed, trying again:', exc, flush=True)
                    sleep(pause)
        except ProviderError as exc:
            stats['model_s'] += clock() - t
            stats['usage_partial'] = True
            # ProviderError only carries sanitized errors, never response bodies.
            stats['provider_error'] = str(exc)
            record(event='request_failed', error=str(exc))
            print('Model request failed:', exc, flush=True)
            return save('TIMEOUT' if clock() >= deadline else 'PROVIDER_ERROR')
        stats['model_s'] += clock() - t
        if response.get('transport'):
            record(event='transport', **response['transport'])
        usage = response.get('usage') or {}
        for k in USAGE:
            value = usage.get(k)
            if type(value) is int and value >= 0:
                stats['usage'][k] = (stats['usage'][k] or 0) + value
            elif k in ('input_tokens', 'output_tokens'):
                stats['usage_partial'] = True
        if clock() >= deadline:
            return save('TIMEOUT')
        text = response.get('text') or ''
        try:
            a = parse_action(text)
        except ValueError as exc:
            stats['format_errors'] += 1
            info = dict(ok=False, error=str(exc))
            record(event='invalid_action', result=info, usage=usage)
            feedback(messages, '[invalid response]', info, deadline-clock(), 1-stats['fr_calls'])
            save('RUNNING')
            continue
        op = a['action']
        record(event='action', action=a, model=response.get('model'), usage=usage,
               model_s=round(clock() - t, 4))
        t = clock()
        if op == 'submit':
            try:
                src = tools.submission(a['argument'])
            except (ValueError, FileNotFoundError):
                result = dict(ok=False, error='Cannot submit that file. Check the filename and file type.')
            else:
                # No implicit fallback. Only the outer timed controller can issue a receipt.
                stage = output.with_suffix('.pending')
                shutil.copyfile(src, stage)
                stats['submitted_sha256'] = sha(stage)
                if stats['submitted_sha256'] != sha(src):
                    return save('SUBMISSION_ERROR')
                if clock() > deadline:
                    return save('TIMEOUT')
                stage.replace(output)
                record(event='submit', sha256=stats['submitted_sha256'])
                return save('SUBMITTED')
        elif op == 'freerouting' and stats['fr_calls']:
            result = dict(ok=False, error='Freerouting has already been used.')
        else:
            stats['tool_calls'] += 1
            stats[('fr' if op == 'freerouting' else op) + '_calls'] += 1
            try:
                result = tools.execute(a)
            except (ValueError, FileNotFoundError, TimeoutError) as exc:
                result = dict(ok=False, error=type(exc).__name__ + ': check action and remaining time.')
            if op == 'freerouting':
                stats['fr_returned'] = result.get('ok') is True
        elapsed = clock()-t
        stats['tools_s'] += elapsed
        record(event='result', action=op, tool_s=round(elapsed, 4), result=result)
        feedback(messages, text, result, deadline-clock(), 1-stats['fr_calls'])
        save('RUNNING')
    return save('TIMEOUT')
