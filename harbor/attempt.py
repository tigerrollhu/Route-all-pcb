"""Organizer-only slot bindings and durable publications shared by intake and verifier."""
import os
from pathlib import Path
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "for_score/benchmark_v1.7.6"))
import common17 as c


def binding(plan, method, case, seed):
    c.require(method in c.index(plan["methods"], "name"), "unregistered method")
    c.require(type(seed) is int and seed in plan["seeds"], "unregistered seed")
    board = c.index(plan["cases"], "id")[case]
    c.require(board["budget_s"] == c.BUDGET_S and board["memory_limit_mib"] == c.MEMORY_MIB,
              "WP2 requires 3600 seconds and 8192 MiB")
    return dict(id=case, board_id=board["board_id"], task_sha=board["task_sha"],
                plan_sha=c.digest(plan), method=method, seed=seed, budget_s=c.BUDGET_S,
                memory_limit_mib=c.MEMORY_MIB, kind="timed", origin="controller", rankable=True,
                sample=f"{c.safe_id(method)}/{c.safe_id(case)}/{seed}")


def sync_dir(directory):
    if os.name == "posix":
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish(path, obj, *, replace=False):
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write((c.jdump(obj) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
        if replace:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)  # publish once, even across competing processes
        sync_dir(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def start_attempt(slot, fields, now):
    slot.mkdir(parents=True, exist_ok=False, mode=0o700)
    start = dict(**fields, attempt_id=uuid.uuid4().hex, start_ns=now())
    publish(slot / "start.json", c.seal("attempt_start", start))
    return start


def load_start(slot, fields):
    if (slot / "start.json").exists():
        start = c.opened("attempt_start", c.read(slot / "start.json"))
    else:
        # A controller may have transferred only the signed tournament receipt and PCB.
        receipt = c.opened("timed_authorization", c.read(slot / "clock.json"))
        start = {k: v for k, v in receipt.items() if k not in ("end_ns", "elapsed_s", "submitted_sha")}
    c.require(type(start["start_ns"]) is int and start["start_ns"] >= 0, "invalid start clock")
    c.require(start == dict(**fields, attempt_id=c.safe_id(start["attempt_id"]), start_ns=start["start_ns"]),
              "attempt does not match plan")
    return start


def load_receipt(slot, start):
    pcb, clock = slot / "intake.kicad_pcb", slot / "clock.json"
    if not clock.exists():
        c.require(not pcb.exists(), "incomplete intake, organizer review required")
        return None
    receipt = c.opened("timed_authorization", c.read(clock))
    end = receipt["end_ns"]
    delta = end - start["start_ns"]
    c.require(type(end) is int and 0 < delta <= start["budget_s"] * 10**9 and
              receipt == dict(**start, end_ns=end, elapsed_s=delta / 1e9, submitted_sha=c.sha(pcb)),
              "invalid receipt, wrong slot or altered PCB")
    return receipt
