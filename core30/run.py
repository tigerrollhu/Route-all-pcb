"""Core30 organiser. Registration, execution and read-only previews are separate."""
import argparse
from contextlib import contextmanager
import json
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dialogue import PROMPT, ROOT, board_summary, digest, encode, read_json, sha, write_json
from providers import validate_config
from worker import live_settings, source_lock

BENCH = ROOT.parent / 'for_score/benchmark_v1.7.6'
RUNS = BENCH / 'runs'
DEMO = 'unseen_demo'
# Started, but without a verdict: the scorer failed, or the PC stopped in between.
OPEN = ('NO_OUTCOME', 'INVALID_OR_EVALUATION_ERROR')


def check(test, message):
    if not test:
        raise ValueError(message)


def controller():
    sys.path.insert(0, str(BENCH))
    import tournament
    check(tournament.BASE == BENCH and tournament.VERSION == 'candidate_v1.7.6',
          '需要工作区原版 candidate_v1.7.6')
    return tournament


def run_dir(name):
    check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,23}', name),
          '批次名请用 1–24 个英文字母、数字、下划线或短横线，首字符为字母或数字')
    out = RUNS / ('c30_' + name)
    check(out.resolve() == out, '运行目录不能为符号链接或目录联接')
    return out


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError('次数必须为正整数')
    return n


def catalog():
    t = controller()
    manifest = BENCH / 'catalog/manifest.json'
    check(manifest.is_file(), '请先按 for_score/benchmark_v1.7.6/README.md 安装两个题库 ZIP')
    tasks = t.opened('catalog', t.read(manifest))
    check(len(tasks) == 127 and '59' not in tasks, '需要 v1.7.6 的 127 题计时目录')
    index = {}
    for board, info in tasks.items():
        folder = BENCH / 'catalog' / t.safe_id(board)
        record = t.opened('task', t.read(folder / 'identity.json'))
        challenge = folder / 'exam/challenge.json'
        check(t.digest(record) == info['task_sha'] and
              t.sha(challenge) == record['files']['exam/challenge.json'], '题面校验失败 ' + board)
        spec = read_json(challenge)
        check(spec['id'] == board and not spec['quarantine'], '题号或隔离状态异常 ' + board)
        index[board] = {'family_id': spec['family_id']}
    return index


def ids(value, valid):
    # Treat identifiers as strings. 03 and H03 are different boards.
    if value.startswith('@'):
        value = Path(value[1:]).read_text(encoding='utf-8-sig')
    result = [s for s in re.split(r'[\s,，、]+', value.strip()) if s]
    check(result, '请提供板号，保留前导零')
    invalid = sorted(set(result) - set(valid))
    duplicates = [s for s, n in Counter(result).items() if n > 1]
    check(not invalid, f'未知、被隔离或不在所选范围内的板号 {invalid}')
    check(not duplicates, f'重复板号 {duplicates}')
    return result


def sample(boards, n, seed, index):
    """Proportional by difficulty, largest remainders. Never inspect scores."""
    check(1 <= n <= len(boards), '复测数量不能超过首测板数')
    by = defaultdict(list)
    for b in sorted(boards):
        spec = read_json(BENCH / 'catalog' / b / 'exam/challenge.json')
        by[spec.get('difficulty', 'unknown')].append(b)
    rng = random.Random(seed)
    quotas = {k: n * len(v) // len(boards) for k, v in by.items()}
    order = sorted(by)
    rng.shuffle(order)
    order.sort(key=lambda k: (n * len(by[k])) % len(boards), reverse=True)
    for k in order[:n - sum(quotas.values())]:
        quotas[k] += 1
    chosen, families = [], set()
    for k in order:
        rng.shuffle(by[k])
        for _ in range(quotas[k]):
            b = min(by[k], key=lambda i: index[i]['family_id'] in families)
            by[k].remove(b)
            chosen.append(b)
            families.add(index[b]['family_id'])
    return sorted(chosen)


def design(args, demo=False):
    exercise = not demo and args.boards == DEMO
    if demo:
        models = [dict(id='demo', model='offline', channel='offline', reasoning='none')]
        boards, retest, families = [DEMO], [DEMO] if args.retest else [], {DEMO: 'example'}
    else:
        index = {DEMO: {'family_id':'example'}} if exercise else catalog()
        check(not (exercise and (args.retest or args.sample or args.repeats != 1)),
              '接入验证仅运行每模型一次')
        boards = ids(args.boards, index)
        families = {i: index[i]['family_id'] for i in boards}
        retest = ids(args.retest, boards) if args.retest else []
        if args.sample:
            retest = sample(boards, args.sample, args.sample_seed, index)
        models = read_json(args.models)
        check(isinstance(models, list) and models, '模型文件应为非空 JSON 数组')
        for config in models:
            validate_config(config)
            check(set(config) <= {'id','model','channel','reasoning','connection','controls_confirmed'},
                  '模型配置含未知字段。密钥只允许存入环境变量')
            check(type(config.get('controls_confirmed', False)) is bool, 'controls_confirmed 请填 true 或 false')
            if not args.dry_run:
                check(config.get('controls_confirmed') is True,
                      '请先核实模型身份、指令和工具权限，再把模型条目的 controls_confirmed 设为 true')
            check(len(config['id']) <= 20, '请使用不超过 20 字符的模型短名')
        check(len({x['id'].casefold() for x in models}) == len(models), '模型短名重复')
    check(not args.extra_repeats or retest, '额外次数需要复测名单或抽样数量')
    extra = (args.extra_repeats or 2) if retest else 0
    check(args.repeats + extra < 2**31, '重复编号超出评分器范围')
    seeds = list(range(1, args.repeats + extra + 1))
    main = dict(boards=boards, seeds=seeds[:args.repeats])
    repeat = dict(boards=retest, seeds=seeds[args.repeats:]) if retest else None
    return dict(name=args.name, models=models, families=families, main=main, repeat=repeat,
                demo=demo, exercise=exercise, demo_fr=bool(getattr(args, 'with_fr', False)),
                sample_seed=args.sample_seed if getattr(args, 'sample', None) else None,
                registered_at=datetime.now().astimezone().isoformat(timespec='seconds'),
                prompt_sha=sha(PROMPT), code=source_lock())


def phases(plan):
    return [(p, plan[p]) for p in ('main', 'repeat') if plan[p]]


def schedule(plan):
    for phase, group in phases(plan):
        for seed in group['seeds']:
            for b, board in enumerate(group['boards']):
                # Rotate the first model so the same service does not always run first.
                models = plan['models']
                off = (seed-1+b) % len(models)
                for model in models[off:] + models[:off]:
                    yield phase, model, board, seed


def register(args, demo=False):
    folder = run_dir(args.name)
    plan = design(args, demo)
    if not demo and args.dry_run:
        for key, group in phases(plan):
            print(f"{key}: {len(group['boards'])} 板 × {len(plan['models'])} 模型 × "
                  f"{len(group['seeds'])} 次  {', '.join(group['boards'])}")
        print('仅预览计划结构，未签发、未联网。总次数', sum(1 for _ in schedule(plan)))
        return
    check(not folder.exists(), '批次已存在。请换名，或用 start 继续原批次')
    t = controller()
    methods = [dict(name=m['id'], command=[sys.executable, '-I', '-B', '-X', 'utf8', '-u',
               str(ROOT / 'worker.py'), str(folder), digest(plan), m['id'],
               '{exam}', '{output}', '{seed}']) for m in plan['models']]
    for key, group in phases(plan):
        for b in group['boards']:
            spec, _, _ = t.verify_task(BENCH / 'examples/compiled' if b == DEMO else BENCH / 'catalog' / b)
            check(spec['id'] == b and spec['family_id'] == plan['families'][b]
                  and not spec['quarantine'], '签名题目与目录不一致')
            if b != DEMO:
                check(spec['budget_s'] == 3600 and spec['memory_limit_mib'] == 8192, '正式题预算不一致')
            board_summary(spec)
    folder.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(PROMPT, folder / 'prompt.txt')
    write_json(folder / 'experiment.json', plan)
    for key, group in phases(plan):
        cases = ['examples/compiled' if b == DEMO else 'catalog/' + b for b in group['boards']]
        t.create_plan(dict(cases=cases, seeds=group['seeds'], methods=methods), folder / key)
        print(f"{key}: {len(cases)} 板 × {len(plan['models'])} 模型 × "
              f"{len(group['seeds'])} 次  {', '.join(group['boards'])}")
    print('已登记，未请求模型。', folder, flush=True)
    return folder


def load_plan(t, folder):
    plan = read_json(folder / 'experiment.json')
    check(sha(folder / 'prompt.txt') == plan['prompt_sha'], '登记的提示词已变动')
    for key, group in phases(plan):
        signed = t.plan_data(folder / key)
        check([c['id'] for c in signed['cases']] == group['boards']
              and signed['seeds'] == group['seeds']
              and [m['name'] for m in signed['methods']] == [m['id'] for m in plan['models']]
              and all(digest(plan) in m['command'] for m in signed['methods']),
              '当前配置与冻结计划不符')
    return plan


def status_of(path):
    if not path.exists():
        return 'NOT_STARTED'
    if not (path / 'outcome.json').is_file():
        return 'NO_OUTCOME'
    return read_json(path / 'outcome.json')['record']['state']


def should_pause(result, where):
    if result == 'ROUTER_FAILURE':
        # An inner time limit may end just before the outer Windows Job.
        # Preserve the official failure state, but keep the rest of the batch running.
        summary = where / 'worker/summary.json'
        if summary.is_file() and read_json(summary).get('status') == 'TIMEOUT':
            return False
    return result in ('ROUTER_FAILURE', 'EXECUTION_ERROR')


def report(t, folder, plan):
    from report import write_report
    for phase, group in phases(plan):
        where = folder / phase
        states = Counter(status_of(t.slot(where, m['id'], b, s))
                         for p, m, b, s in schedule(plan) if p == phase)
        print(phase, dict(states), flush=True)
        if not any(states[k] for k in ('NOT_STARTED', *OPEN)):
            t.rank(where)
    return write_report(folder, plan)


@contextmanager
def awake():
    # Keep the PC awake only during a running batch. Display sleep is unaffected.
    import ctypes
    kernel = ctypes.windll.kernel32
    previous = kernel.SetThreadExecutionState(0x80000001)
    try:
        yield
    finally:
        if previous:
            kernel.SetThreadExecutionState(previous)


@contextmanager
def only_writer(folder):
    # Keep one writer per experiment. OS releases the lock even on interruption.
    import msvcrt
    with (folder / 'run.lock').open('a+b') as f:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        yield


def settle(folder, close=None):
    """Judge the received files of open slots again. Never asks a model and never replaces a final state."""
    t = controller()
    plan = load_plan(t, folder)
    with only_writer(folder), awake():
        left = 0
        for phase, model, b, seed in schedule(plan):
            where = t.slot(folder / phase, model['id'], b, seed)
            if status_of(where) not in OPEN:
                continue
            tag = f"{phase} {model['id']} {b} #{seed}"
            received = (where / 'clock.json').is_file()
            if close is None and not received:
                print(tag, '没有收到答卷，无法重判。确认后可用 --close 记为未完成', flush=True)
                left += 1
                continue
            try:
                result = t.rescore(folder / phase, model['id'], b, seed, close)
            except ValueError as exc:
                result = f'未处理：{exc}'
            print(tag, result, flush=True)
            left += status_of(where) in OPEN
        print(report(t, folder, plan))
        check(not left, f'还有 {left} 个位置没有判完，排名暂不生成')


def execute(folder, *, limit=None):
    t = controller()
    plan = load_plan(t, folder)
    check(plan['code'] == source_lock(), '框架或工具源码变化，请新建批次')
    from tools_env import check_runtime
    check_runtime()
    if not plan['demo']:
        for m in plan['models']:
            validate_config(m, require_ready=True)
    with only_writer(folder), awake():
        count = 0
        paused = False
        for phase, model, b, seed in schedule(plan):
            dest = folder / phase
            where = t.slot(dest, model['id'], b, seed)
            state = status_of(where)
            if state in OPEN:
                print(f"{phase} {model['id']} {b} #{seed} 尚未判完（{state}），先跑后面的。事后用 rescore 处理", flush=True)
            if state != 'NOT_STARTED':
                continue
            if limit is not None and count >= limit:
                break
            seconds = 60 if b == DEMO else 3600
            if model.get('connection', {}).get('type') == 'codex_app_server':
                # Check included quota outside the timed slot. No model inference here.
                from codex_transport import Codex, allowed
                cli = Codex(model)
                try:
                    cli.start()
                    inv = cli.inventory()
                    allowed(inv, model)
                finally:
                    cli.close()
                print('Subscription preflight:', model['model'], model['reasoning'], flush=True)
            print(f"{phase} {model['id']} {b} #{seed}", flush=True)
            with live_settings(folder, model, seed, b, seconds):
                result = t.run_slot(dest, model['id'], b, seed)
            count += 1
            print('  ' + result, flush=True)
            if not plan['demo']:
                from report import write_report
                write_report(folder, plan)
            if should_pause(result, where):
                print('本次已计入，暂停后续任务，请查看', where / 'router.log', flush=True)
                paused = True
                break
        print(report(t, folder, plan))
        check(not paused, '本次执行发生异常。修复接入或环境后可继续尚未启动的位置。')
        if plan['demo']:
            for phase, group in phases(plan):
                for seed in group['seeds']:
                    where = t.slot(folder / phase, 'demo', DEMO, seed)
                    check(status_of(where) == 'SCORED', f'合成演示未完成，检查 {where}')
                    stats = read_json(where / 'worker/summary.json')
                    check(not plan['demo_fr'] or stats['fr_returned'], '演示 FR 未成功返回原稿')
                    trace = (where / 'worker/trace.jsonl').read_text(encoding='utf-8').splitlines()
                    check(any(x.get('event') == 'result' and x.get('action') == 'drc'
                              and x['result'].get('ok') and x['result']['pcb_sha256'] == stats['submitted_sha256']
                              for x in map(json.loads, trace)), '演示的 DRC 证据不匹配')
                    check(read_json(where / 'score/result.json')['L1']['CP'] == 1,
                          '合成板未达到 CP=1')


def main():
    parser = argparse.ArgumentParser(description='Core30 大模型 PCB 评测，默认不联网')
    cmds = parser.add_subparsers(dest='cmd', required=True)
    cmd = cmds.add_parser('preview', help='查看公开摘要和固定提示词')
    cmd.add_argument('board')
    for op, help_text in [('plan','冻结板单、提示词和模型配置，不调用模型'),
                          ('demo','离线合成板，走真实的隔离与判卷流程')]:
        cmd = cmds.add_parser(op, help=help_text)
        cmd.add_argument('--name', required=op=='plan', default='demo_' + datetime.now().strftime('%m%d_%H%M%S'))
        cmd.add_argument('--repeats', type=positive, default=1, help='每块主测板的独立次数，默认 1')
        cmd.add_argument('--extra-repeats', type=positive, help='复测子集的追加次数，默认 2')
        if op == 'plan':
            cmd.add_argument('--boards', required=True, help='逗号分隔的板号，或 @清单文件')
            cmd.add_argument('--models', type=Path, default=ROOT / 'models.json')
            cmd.add_argument('--dry-run', action='store_true', help='仅预览板单、次数和配置结构，不签发、不联网')
            sub = cmd.add_mutually_exclusive_group()
            sub.add_argument('--retest', help='追加复测板号或 @文件')
            sub.add_argument('--sample', type=positive, help='按难度分层抽取 K 块复测板')
            cmd.add_argument('--sample-seed', type=int, default=42)
        else:
            cmd.add_argument('--retest', action='store_true', help='在合成板上验证复测分组')
            cmd.add_argument('--with-fr', action='store_true', help='额外检查 Freerouting 原稿交接')
    cmd = cmds.add_parser('start', help='启动或继续指定计划，会实际调用模型')
    cmd.add_argument('name')
    cmd.add_argument('--limit', type=positive, help='本次最多新启动多少次独立运行')
    cmd = cmds.add_parser('rescore', help='重判裁判中断或出错的位置，不请求模型')
    cmd.add_argument('name')
    cmd.add_argument('--close', metavar='原因', help='把没收到答卷、或重判仍失败的位置记为未完成（0 分）')
    cmd = cmds.add_parser('report', help='核对结果并重新汇总，不请求模型')
    cmd.add_argument('name')
    cmd = cmds.add_parser('analyze', help='读取已保存的阶段证据，不请求模型')
    cmd.add_argument('name')
    cmd.add_argument('--rescore', action='store_true', help='另行复核中间稿，只用于诊断')
    args = parser.parse_args()
    if args.cmd == 'preview':
        b = ids(args.board, catalog())
        check(len(b)==1, '一次查看一块板')
        print(PROMPT.read_text(encoding='utf8'))
        print(encode(board_summary(read_json(BENCH / 'catalog' / b[0] / 'exam/challenge.json'))))
    elif args.cmd == 'plan':
        register(args)
    elif args.cmd == 'demo':
        execute(register(args, demo=True))
    elif args.cmd == 'start':
        execute(run_dir(args.name), limit=args.limit)
    elif args.cmd == 'rescore':
        settle(run_dir(args.name), args.close)
    elif args.cmd == 'report':
        folder, t = run_dir(args.name), controller()
        print(report(t, folder, load_plan(t, folder)))
    elif args.cmd == 'analyze':
        from diagnostics import analyze
        folder, t = run_dir(args.name), controller()
        print(analyze(folder, load_plan(t, folder), rescore=args.rescore))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError) as exc:
        sys.exit(f'Core30 执行中止：{exc}')
