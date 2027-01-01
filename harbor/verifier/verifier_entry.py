"""Score one explicitly mounted WP2 slot and export the Harbor summary."""
import argparse
import os
from pathlib import Path
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from attempt import binding, c, load_receipt, load_start, publish
import tournament as t
from init_cases import verify_engine

FAILURES = ("MISSING", "TIMEOUT", "ROUTER_FAILURE")


def evaluate(folder, method, case, seed, failure, elapsed_s):
    verify_engine()
    plan = t.plan_data(folder)
    board = c.index(plan["cases"], "id")[case]
    slot = t.slot(folder, method, case, seed)
    start = load_start(slot, binding(plan, method, case, seed))
    outcome = slot / "outcome.json"
    result = receipt = None
    try:
        receipt = load_receipt(slot, start)
        if outcome.exists():
            # A verifier retry or a completed bench.py rescore only needs a fresh summary.
            saved = c.opened("attempt", c.read(outcome))
            c.require(saved["attempt_id"] == start["attempt_id"], "wrong attempt")
            elapsed_s = saved["elapsed_s"]
            state = saved["state"]
            if state != t.OPEN:
                state, result = t.enrolled(folder, plan, board, method, seed)
        elif receipt:
            # The slot is a bind mount under BASE. All logs and partial evidence survive a crash.
            state = t.judge(slot, c.BASE / board["case"], receipt)
            if state == "SCORED":
                result, origin = t.verify(slot / "score", c.BASE / board["case"])
                c.require(origin == receipt, "score receipt mismatch")
        else:
            c.require(failure in FAILURES, "explicit organizer failure state required if no receipt")
            c.require(elapsed_s is None or c.numeric(elapsed_s) and elapsed_s >= 0, "invalid failure time")
            state = failure
    except Exception:
        with (slot / "evaluation.log").open("a", encoding="utf-8") as log:
            traceback.print_exc(file=log)
        state, result = t.OPEN, None

    if receipt:
        elapsed_s = receipt["elapsed_s"]
    if not outcome.exists():
        info = {k: v for k, v in start.items() if k != "start_ns"}
        publish(outcome, c.seal("attempt", dict(**info, state=state, elapsed_s=elapsed_s)))

    level = result["L1"] if result else {}
    return dict(status=state, submitted_sha=receipt["submitted_sha"] if receipt else None,
                elapsed_s=elapsed_s, cp=int(bool(level.get("official_entry"))),
                geometry_cp=level.get("geometry_CP", 0), rout=level.get("Rout", 0.0),
                hs_score=result["HS-Score"] if result else 0.0,
                hs_upper=result["HS-Upper"] if result else 0.0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, default=c.BASE / "plan")
    for name in ("method", "case", "seed"):
        value = os.environ.get("PCB_" + name.upper())
        parser.add_argument("--" + name, default=value, type=int if name == "seed" else str,
                            required=value is None)
    parser.add_argument("--failure", choices=FAILURES, default=os.environ.get("PCB_FAILURE"))
    parser.add_argument("--elapsed-s", type=float, default=os.environ.get("PCB_ELAPSED_S"))
    args = parser.parse_args()
    reward = evaluate(c.dest(args.plan), args.method, args.case, args.seed, args.failure, args.elapsed_s)
    logs = Path("/logs/verifier")
    logs.mkdir(parents=True, exist_ok=True)
    publish(logs / "reward.json", reward, replace=True)
    print(c.jdump(reward))
    return int(reward["status"] == t.OPEN)


if __name__ == "__main__":
    raise SystemExit(main())
