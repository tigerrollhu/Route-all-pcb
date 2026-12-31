"""Offline organizer harness. Only the mock router, public exam and a socket enter each agent."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

HARBOR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARBOR))
from intake.server import Intake, listen
from attempt import c, load_receipt

AGENT = "pcb-bench-agent:v1.8"
VERIFIER = "pcb-bench-verifier:v1.8"
BASE = "/opt/route-all-pcb/for_score/benchmark_v1.7.6"
DOCKER = ["docker", "run", "--rm", "--network=none"]
TRUSTED = [*DOCKER, "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp"]
CASE = "unseen_demo"
SEED = 7
EXAMPLES = c.BASE / "examples"
EXPECTED = {
    "direct": ("SCORED", 1, 89.5376), "spaced": ("SCORED", 1, 100.0),
    "moved": ("REJECTED_SUBMISSION", 0, 0), "foreign": ("REJECTED_SUBMISSION", 0, 0),
    "open": ("SCORED", 0, 0), "absent": ("MISSING", 0, 0),
    "late": ("TIMEOUT", 0, 0), "failed": ("ROUTER_FAILURE", 0, 0),
    "retry": ("SCORED", 1, 89.5376),
    "freerouting": ("SCORED", 1, 89.5376),
}


def initialize(root):
    # The original synthetic example has a 60 s budget. Re-freeze a private WP2 copy only.
    task = root / "catalog" / CASE
    shutil.copytree(EXAMPLES / "compiled", task, ignore=shutil.ignore_patterns("identity.json"))
    challenge = task / "exam/challenge.json"
    challenge.write_text(c.jdump(dict(c.read(challenge), budget_s=3600)), encoding="utf8")
    design = c.read(EXAMPLES / "plan.json")
    design["cases"] = ["catalog/" + CASE]
    for name in ("late", "failed", "retry"):
        design["methods"].append(dict(design["methods"][0], name=name))
    design["methods"].append(dict(name="freerouting", command=["pcb_freerouting.py", "{exam}", "{output}"]))
    (root / "design.json").write_text(c.jdump(design), encoding="utf8")
    c.DB = root / "private"
    c.DB.mkdir()
    subprocess.run([*TRUSTED, "-v", f"{c.DB}:{BASE}/private", "-v", f"{root}/catalog:{BASE}/catalog",
                    "-v", f"{root}:{BASE}/run", VERIFIER, "python", "-c",
                    "from tournament import *; from init_cases import verify_engine; verify_engine(); "
                    "private_key(init=True); freeze_task(CAT/'unseen_demo', 'unseen_demo'); "
                    "create_plan(read('run/design.json'), BASE/'run/plan')"], check=True)


PI_MOCK = """
import assert from "node:assert/strict";
import { loadExtensions } from "/usr/local/lib/node_modules/@earendil-works/pi-coding-agent/dist/core/extensions/loader.js";
const loaded = await loadExtensions(["/opt/pcb-tools/pi_extensions/submit_pcb.ts"], "/work");
assert.deepEqual(loaded.errors, []);
const tools = loaded.extensions[0].tools;
assert.deepEqual([...tools.keys()], ["submit_pcb"]);
let stops = 0;
const run = path => tools.get("submit_pcb").definition.execute("mock", {path}, undefined,
    undefined, {shutdown() { stops++; }});
for (const path of ["link.kicad_pcb", "/exam/input.kicad_pcb", "../x.kicad_pcb", "folder.kicad_pcb",
                    "empty.kicad_pcb", "bad.txt", "typo.kicad_pcb"]) await assert.rejects(run(path));
assert.equal(stops, 0);
const result = await run("/work/answer.kicad_pcb");
assert.equal(stops, 1);
console.log(JSON.stringify(result.details));
"""


def contestant(intake, socket, variant):
    method = intake.start["method"]
    script = """
set -eu
test ! -e /organizer
test ! -e /work/answer.kicad_pcb
pcb_time.py
if [ "$1" = freerouting ]; then
    pcb_freerouting.py /exam/input.kicad_pcb answer.kicad_pcb 2>ki.log
else
    python /mock.py /exam/input.kicad_pcb answer.kicad_pcb 7 "$1"
fi
"""
    if method == "direct":
        script += """
ln -s answer.kicad_pcb link.kicad_pcb
touch empty.kicad_pcb bad.txt
mkdir folder.kicad_pcb
node --input-type=module <<'JS'
""" + PI_MOCK + """
JS
echo edited > answer.kicad_pcb
if submit-pcb answer.kicad_pcb 2>error; then exit 1; fi
grep 'HTTP 409' error
"""
    elif method == "late":
        script += "if submit-pcb answer.kicad_pcb 2>error; then exit 1; fi\ngrep 'HTTP 410' error\n"
    elif method == "failed":
        script += "exit 9\n"
    elif method != "absent":
        script += "submit-pcb answer.kicad_pcb\n"
    env = dict(os.environ, PCB_INTAKE_TOKEN=intake.token)
    cmd = [*DOCKER, "--memory=8589934592", "--memory-swap=8589934592", "-i",
           "-v", f"{intake.slot}/public:/exam:ro", "-v", f"{EXAMPLES}/router_demo.py:/mock.py:ro",
           "-v", f"{socket}:/run/pcb-intake/intake.sock:ro", "-e", "PCB_INTAKE_TOKEN",
           "-e", "PCB_INTAKE_SOCKET=/run/pcb-intake/intake.sock", AGENT, "bash", "-s", "--", variant]
    run = subprocess.run(cmd, input=script, text=True, env=env, timeout=90)
    assert run.returncode == (9 if method == "failed" else 0), method


def mock_attempt(root, method, variant, previous_token):
    event = threading.Event()
    plan = root / "plan"
    intake = Intake(plan, method, CASE, SEED, on_submitted=lambda _: event.set())
    slot = intake.slot
    shutil.copytree(root / "catalog" / CASE / "exam", slot / "public")
    if method == "late":
        # Move only the organizer's test clock past the deadline, without waiting an hour.
        intake.now = lambda: intake.deadline + 1
    # DrvFS cannot bind AF_UNIX sockets. Only transient IPC lives in Linux shared memory.
    with tempfile.TemporaryDirectory(dir="/dev/shm") as ipc:
        socket = Path(ipc) / "intake.sock"
        with listen(intake, socket) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                if previous_token:
                    probe = subprocess.run([sys.executable, "-B", HARBOR / "tools/pcb_time.py"],
                                           env=dict(os.environ, PCB_INTAKE_TOKEN=previous_token,
                                                    PCB_INTAKE_SOCKET=str(socket)), capture_output=True)
                    assert probe.returncode == 1 and b"invalid attempt token" in probe.stdout
                contestant(intake, socket, variant)
            finally:
                server.shutdown()
                thread.join()
    receipt = load_receipt(slot, intake.start)
    if method in ("late", "absent", "failed"):
        assert not receipt and not event.is_set()
    else:
        assert event.is_set() and receipt == intake.receipt
        recovered = Intake(plan, method, CASE, SEED)
        assert recovered.receipt == receipt and recovered.status()["closed"]
        assert recovered.submit(None, 1)[0] == 409
    return intake


def trusted(root):
    return [*TRUSTED, "-v", f"{root}/catalog:{BASE}/catalog:ro",
            "-v", f"{root}/private/organizer.key:{BASE}/private/organizer.key:ro"]


def judge(root, intake, crash=False):
    method = intake.start["method"]
    logs = root / "logs" / method
    logs.mkdir(parents=True, exist_ok=True)
    attempt = intake.slot.relative_to(root / "plan")
    # Only the selected slot is writable. The scorer's dest() requires the canonical BASE path.
    cmd = [*trusted(root), "-v", f"{root}/plan/plan.json:{BASE}/plan/plan.json:ro",
           "-v", f"{intake.slot}:{BASE}/plan/{attempt}", "-v", f"{logs}:/logs/verifier",
           "-e", f"PCB_METHOD={method}", "-e", f"PCB_CASE={CASE}", "-e", f"PCB_SEED={SEED}"]
    if not intake.receipt:
        cmd += ["-e", "PCB_FAILURE=" + EXPECTED[method][0], "-e", "PCB_ELAPSED_S=" + str(intake.status()["elapsed_s"])]
    if crash:
        cmd += ["-e", "KPY=/bin/false"]
    proc = subprocess.run([*cmd, VERIFIER, "/tests/test.sh"])
    assert proc.returncode == int(crash), method
    reward = c.read(logs / "reward.json")
    expected = ("INVALID_OR_EVALUATION_ERROR", 0, 0) if crash else EXPECTED[method]
    assert (reward["status"], reward["cp"], round(reward["hs_score"], 4)) == expected, reward
    out = c.opened("attempt", c.read(intake.slot / "outcome.json"))
    assert out["state"] == reward["status"] and out["elapsed_s"] == reward["elapsed_s"]
    if intake.receipt:
        assert reward["submitted_sha"] == c.sha(intake.slot / "intake.kicad_pcb") == intake.receipt["submitted_sha"]
    if reward["status"] == "SCORED":
        score = c.read(intake.slot / "score/result.json")
        assert score["HS-Score"] == reward["hs_score"] and score["HS-Upper"] == reward["hs_upper"]
        assert score["L1"]["geometry_CP"] == reward["geometry_cp"] and score["L1"]["Rout"] == reward["rout"]
    return reward


def main():
    root = Path(tempfile.mkdtemp(prefix="wp2-", dir=HARBOR / ".runs")).resolve()
    print("Evidence:", root, flush=True)
    initialize(root)
    bench = [*trusted(root), "-v", f"{root}/plan:{BASE}/plan", VERIFIER, "python", "bench.py"]
    rank = [*bench, "rank", "--plan", "plan"]
    previous_token = ""
    for method in EXPECTED:
        print("Testing", method, flush=True)
        variant = {"open": "omit", "moved": "move", "retry": "direct"}.get(method, method)
        intake = mock_attempt(root, method, variant, previous_token)
        previous_token = intake.token
        if method == "retry":
            judge(root, intake, crash=True)
            blocked = subprocess.run(rank, text=True, capture_output=True)
            assert blocked.returncode and "run bench.py rescore first" in blocked.stderr, blocked.stderr
            subprocess.run([*bench, "rescore", "--plan", "plan", "--case", CASE,
                            "--method", method, "--seed", str(SEED)], check=True)
            assert (intake.slot / "evaluation_1.log").is_file()
        judge(root, intake)
    subprocess.run(rank, check=True, stdout=subprocess.DEVNULL)
    paper = {r["method"]: r for r in c.rows(root / "plan/paper.csv")}
    assert set(paper) == set(EXPECTED)
    for method, (_, cp, hs) in EXPECTED.items():
        assert float(paper[method]["CP"]) == cp and round(float(paper[method]["HS-Score"]), 4) == hs
    pairs = list(c.rows(root / "plan/pairs.csv"))
    assert len(pairs) == len(EXPECTED) * (len(EXPECTED) - 1) // 2
    print("WP2 PASS", len(paper), "methods,", len(pairs), "pairs:", root / "plan")


if __name__ == "__main__":
    main()
