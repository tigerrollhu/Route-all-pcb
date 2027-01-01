"""Run fresh, serial organizer slots through Harbor's single-step and separate verifier API."""
import argparse
import asyncio
from importlib.metadata import version
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import suppress

from harbor.models.trial.config import TrialConfig
from harbor.trial.trial import Trial

from agents.pcb_pi import FLAGS
from agents.sandbox import BASE, CURRENT, MEMORY, docker, trusted_mounts
from attempt import c, load_receipt, publish
from build_tasks import AGENT, VERIFIER, HERE, RUNS, EXAMS, FIXED, PUBLIC, SUBSETS, build, catalog, frozen
from gateway import server as gateway
from intake import server as intake
from reconcile import check_calls, reconcile

PLANNER = """
from tournament import *
from init_cases import verify_engine, register
verify_engine()
private_key(init=True)
tasks = read('run/registration.json')
if tasks:
    for case, info in tasks.items():
        register(CAT / safe_id(case), info['human_sha'], info['task_sha'])
else:
    freeze_task(CAT / 'unseen_demo', 'unseen_demo')
create_plan(read('run/design.json'), BASE / 'run/plan')
"""


def initialize(root, args):
    gateway.validate_context(args.context)
    c.require(version("harbor") == "0.32.0", "use the pinned Harbor tool Python")
    c.require(root.is_relative_to(RUNS.resolve()) and root != RUNS.resolve(), "choose a new .runs subdirectory")
    root.mkdir(mode=0o700, parents=True)
    cases = build(root / "tasks", args.subset, args.exams, args.case)
    tasks = catalog(root, cases, args.fixed)
    publish(root / "registration.json", tasks)
    images = c.read(HERE / "docker/images.json")
    for name in (AGENT, VERIFIER):
        c.require(docker("image", "inspect", "-f", "{{.Id}}", name) == images[name]["image_id"],
                  "image digest mismatch")
    files = {p.relative_to(root).as_posix(): c.sha(p) for p in (root / "tasks").rglob("*") if p.is_file()}
    cfg = dict(harbor="0.32.0", pi="1.3.0", flags=FLAGS, tools=list(gateway.TOOLS), mode=args.mode,
               model=args.model, snapshots=args.snapshot, aliases=args.alias, effort=args.effort, context=args.context,
               max_output=16384, images=images, files=files, budget_s=3600, memory=MEMORY, swap=0,
               network="none", retry=False, compaction=gateway.COMPACTION.copy(), subset=args.subset,
               system_sha256=gateway.AGENT_SHA, compaction_system_sha256=gateway.SUMMARY_SHA,
               archives=[frozen.EXAMS, frozen.FIXED] if tasks else [])
    publish(root / "frozen.json", cfg)
    design = dict(cases=["catalog/" + i for i in cases], seeds=[args.seed],
                  methods=[dict(name="pi", command=["pi", "{exam}", "{output}"], config_sha=c.digest(cfg))])
    publish(root / "design.json", design)
    c.DB = root / "private"
    c.DB.mkdir(mode=0o700)
    docker("run", "--rm", "--network=none", "--user", f"{os.getuid()}:{os.getgid()}",
           "-v", f"{root}:{BASE}/run", "-v", f"{root}/private:{BASE}/private",
           "-v", f"{root}/catalog:{BASE}/catalog", images[VERIFIER]["image_id"], "python", "-c", PLANNER)
    c.opened("tournament", c.read(root / "plan/plan.json"))
    return cases, cfg


class Slot:
    def __init__(self, root, config, case, seed, ipc, upstream):
        self.root, self.config, self.case, self.seed = root, config, case, seed
        self.ipc = ipc
        self.folder = root / "control" / case
        self.public = self.folder / "public"
        self.public.mkdir(parents=True)
        self.gateway = gateway.Gateway(config, self.folder / "gateway_audit.jsonl", upstream)
        self.gateway.audit.touch(exist_ok=False)
        self.intake_token = secrets.token_urlsafe(32)
        self.intake = None
        self.finished = False
        self.observed = {}
        self.exit_code = None
        self.done = threading.Event()

    def revoke(self, receipt=None):
        self.intake.token = secrets.token_urlsafe(32)  # revoke /time as well as /submit
        self.done.set()
        with suppress(OSError):
            self.gateway.revoke()

    def begin(self):
        self.intake = intake.Intake(self.root / "plan", "pi", self.case, self.seed,
                                    token=self.intake_token, on_submitted=self.revoke)
        self.gateway.deadline = self.intake.deadline
        self.receiver.intake = self.intake
        for server in (self.receiver, self.proxy):
            threading.Thread(target=server.serve_forever, args=(0.025,), daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()
        exam = self.root / "tasks" / self.case / "environment/exam"
        for name in PUBLIC:
            path = exam / name
            c.require(path.is_file() and not path.is_symlink(), "unexpected exam member")
            shutil.copyfile(path, self.public / name)
            c.require(c.sha(self.public / name) == self.config["files"][path.relative_to(self.root).as_posix()],
                      "public files changed")

    def watch(self):
        while not self.done.is_set():
            remaining = (self.intake.deadline - time.perf_counter_ns()) / 1e9
            if remaining < 0:
                self.revoke()
                break
            self.done.wait(remaining)
        if not self.finished:
            # The receipt has already revoked both services. Allow session IO to flush,
            # then terminate any remaining contestant children, retaining logs for Harbor.
            if self.intake.receipt:
                time.sleep(2)
            if not self.finished:
                subprocess.run(["docker", "exec", "-u", "root", self.container, "python", "-c",
                                "import os,signal; os.kill(-1,signal.SIGKILL)"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def end(self):
        if self.finished or not self.intake:
            return
        self.finished = True
        self.revoke()
        self.intake.closed = True
        self.elapsed = self.intake.status()["elapsed_s"]
        for server in (self.receiver, self.proxy):
            server.shutdown()
        with self.intake.lock:
            load_receipt(self.intake.slot, self.intake.start)
        self.failure = ("TIMEOUT" if self.elapsed > 3600 else
                        "ROUTER_FAILURE" if self.exit_code else "MISSING")

    async def run(self):
        name = "pcb-" + self.case
        config = TrialConfig.model_validate(dict(
            task={"path": self.root / "tasks" / self.case}, trials_dir=self.root / "trials",
            trial_name=name, atif_versions=["1"],
            agent=dict(import_path="agents.pcb_pi:PcbPi", model_name="harbor-endpoint/" + self.config["model"],
                       kwargs=dict(version="1.3.0", reasoning_effort=self.config["effort"])),
            environment=dict(import_path="agents.sandbox:Sandbox"),
            verifier=dict(import_path="agents.pcb_pi:PcbVerifier", kwargs={"skip_tests_upload": True})))
        token = CURRENT.set(self)
        with intake.listen(None, self.ipc / "intake.sock") as self.receiver, \
                gateway.listen(self.gateway, self.ipc / "gateway.sock") as self.proxy:
            try:
                trial = await Trial.create(config)
                result = await trial.run()
            finally:
                self.end()
                CURRENT.reset(token)
        if self.intake:
            publish(self.folder / "runtime.json", c.seal("runtime", dict(
                attempt_id=self.intake.start["attempt_id"], exit_code=self.exit_code, images=self.observed,
                revoked=self.gateway.revoked.is_set(), audit_sha=c.sha(self.gateway.audit))))
        if result.exception_info:
            raise RuntimeError("Harbor trial failed: " + result.exception_info.exception_type)
        c.require(result.verifier_result is not None, "missing verifier result")
        return self.root / "trials" / name


async def run(args):
    root = args.run.resolve()
    print("Evidence", root, flush=True)
    cases, cfg = initialize(root, args)
    for case in cases:
        print("Starting", case, flush=True)
        # DrvFS cannot bind Unix sockets. Only transient IPC in private Linux RAM.
        with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="pcb-") as ipc:
            upstream = gateway.Upstream(cfg["mode"], cfg["model"])
            slot = Slot(root, cfg, case, args.seed, Path(ipc), upstream)
            trial = await slot.run()
        print(c.jdump(c.read(trial / "verifier/reward.json")), flush=True)
        check_calls(root, case, cfg, submitted=bool(slot.intake.receipt))
    docker("run", "--rm", "--network=none", *trusted_mounts(root), "-v", f"{root}/plan:{BASE}/plan",
           cfg["images"][VERIFIER]["image_id"], "python", "bench.py", "rank", "--plan", "plan")
    print(c.jdump(reconcile(root)))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--subset", required=True, choices=SUBSETS)
    parser.add_argument("--case")
    parser.add_argument("--exams", type=Path, default=EXAMS)
    parser.add_argument("--fixed", type=Path, default=FIXED)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--mode", choices=gateway.ROUTES, default="openai-codex")
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--snapshot", action="append", default=[])
    parser.add_argument("--alias", action="append", default=[])
    parser.add_argument("--effort", choices=["medium", "high"], default="medium")
    parser.add_argument("--context", type=int, required=True,
                        help="Native model context window in tokens (minimum 40960)")
    args = parser.parse_args(argv)
    try:
        gateway.validate_context(args.context)
    except ValueError as exc:
        parser.error(str(exc))
    return args


if __name__ == "__main__":
    asyncio.run(run(parse_args()))
