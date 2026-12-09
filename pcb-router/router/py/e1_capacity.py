"""E1 (LAYERS_MERGED.md 2.1): escape capacity, planner only. For each board dir: every pin array planned by
plan_escape.plan_array (strict), no realisation. One JSON row per array: signal balls, plan flow, shortfall,
escape layers offered, planned escapes per layer (and how many on role-P layers), NETW groups.

Arms (coordinator 11-14: PCBR_ESC_NETW=1 on every arm, so the arms differ only by the two rule switches; one
reference row set, arm I0ref = arm I with NETW=0, shows how much the reference-class planner overstates capacity):
  I      PCBR_ROLES=interim  PCBR_ESC_LAYERS=role  PCBR_ESC_NETW=1
  A      PCBR_ROLES=interim  PCBR_ESC_LAYERS=type  PCBR_ESC_NETW=1
  M      PCBR_ROLES=merged   PCBR_ESC_LAYERS=role  PCBR_ESC_NETW=1
  D      PCBR_ROLES=merged   PCBR_ESC_LAYERS=all   PCBR_ESC_NETW=1
  I0ref  PCBR_ROLES=interim  PCBR_ESC_LAYERS=role  PCBR_ESC_NETW=0
(R needs P5.) PCBR_ROLES is S0's switch: the board dirs must come from that ingest (a merged board.pcbr with an
inner copper layer has LCLASS records, an interim one has none); the driver checks it and the environment.
args: <out.json> <arm> [--plans <dir>] <board dir> [<board dir> ...]   (BLAS threads = 1; one process per arm and
board set). --plans writes each board's round-1 plan to <dir>\<board>\escape_plan.txt (P4's check: arm M's plan files
equal arm I's apart from SOURCE on the 22 boards whose merged roles equal the interim roles)."""
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter

ARMS = {"I": ("interim", "role", "1"), "A": ("interim", "type", "1"), "M": ("merged", "role", "1"),
        "D": ("merged", "all", "1"), "I0ref": ("interim", "role", "0")}
out_path, arm = sys.argv[1], sys.argv[2]
board_args = sys.argv[3:]
plans_dir = None
if board_args[:1] == ["--plans"]:
    plans_dir, board_args = board_args[1], board_args[2:]
if arm not in ARMS:
    raise SystemExit("arm must be one of %s" % ", ".join(ARMS))
roles, layers, netw = ARMS[arm]
for k, v in (("PCBR_ESC_LAYERS", layers), ("PCBR_ESC_NETW", netw)):
    if os.environ.get(k, {"PCBR_ESC_LAYERS": "role", "PCBR_ESC_NETW": "0"}[k]) != v:
        raise SystemExit("arm %s needs %s=%s, the environment has %r" % (arm, k, v, os.environ.get(k)))

PY = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
sys.path.insert(0, PY)
import plan_escape as pe  # noqa: E402

commit = None
for git in (os.environ.get("PCBR_GIT"), "git", r"D:\Codex-Managed\03_Runtimes\PortableGit\cmd\git.exe"):
    try:
        commit = subprocess.run([git, "-C", PY, "rev-parse", "--short", "HEAD"], capture_output=True,
                                text=True).stdout.strip() or None
    except (OSError, TypeError):
        continue
    if commit:
        break
env = {k: os.environ.get(k) for k in ("PCBR_ROLES", "PCBR_ESC_LAYERS", "PCBR_ESC_NETW", "PCBR_ESC_L0FB", "PCBR_ESC_PULL",
                                      "PCBR_ESC_VSIZE", "PCBR_ESC_THERMAL", "PCBR_ESC_LAT", "PCBR_HUMAN_REF",
                                      "PCBR_BGA_MINVIA")}
header = {"experiment": "E1 escape capacity, planner only (LAYERS_MERGED.md 2.1)", "arm": arm, "PCBR_ROLES": roles,
          "PCBR_ESC_LAYERS": layers, "PCBR_ESC_NETW": netw,
          "gate_model": "per-net (NETW=1)" if netw == "1" else "reference class (NETW=0)",
          "label": "merged layer roles" if roles == "merged" else "interim layer roles",
          "commit": commit, "env": env, "boards": []}
rows = []


def dump():
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"header": header, "rows": rows}, f, indent=1)


for bd in board_args:
    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        B = pe.BoardData(bd, tmp)
        b = B.b
        nl = len(b["layers"])
        has_lr = bool(b.get("layer_roles"))
        if nl > 2 and has_lr != (roles == "merged"):
            raise SystemExit("%s: board.pcbr %s LCLASS records, arm %s needs PCBR_ROLES=%s boards"
                             % (bd, "has" if has_lr else "has no", arm, roles))
        header["boards"].append({"board": B.name, "source": B.hash})
        plans = []
        for aid, arr in enumerate(pe.find_arrays(b)):
            t1 = time.time()
            P = pe.plan_array(B, arr, "strict", {}, {}, lambda s: None)
            res, ctx = P["res"], P["ctx"]
            sig = len(ctx.cls["signal"])
            used = Counter(res["routed"].values())
            rows.append({
                "board": B.name, "aid": aid, "ref": ctx.fp["ref"], "signal": sig, "flow": res["flow"],
                "shortfall": sig - res["flow"], "R0": res["R0"],
                "escape_layers": [b["layers"][l]["name"] for l in sorted(P["h_layers"])],
                "planned_per_layer": {b["layers"][l]["name"]: n for l, n in sorted(used.items())},
                "planned_on_role_P": sum(n for l, n in used.items() if b["layers"][l]["role"] != "S"
                                         and l not in (0, nl - 1)),
                "via_objects": sum(len(v["chain"]) for v in res["vias_list"]),
                "netw": P.get("netw"), "plan_s": round(time.time() - t1, 1)})
            plans.append((aid, P))
        if plans_dir:
            pd = os.path.join(plans_dir, B.name)
            os.makedirs(pd, exist_ok=True)
            pe.write_plan(os.path.join(pd, "escape_plan.txt"), B, plans)
    dump()
    print("%s done %.1fs" % (os.path.basename(bd), time.time() - t0), flush=True)
dump()
print("arm %s NETW=%s rows %d shortfall total %d" % (arm, netw, len(rows), sum(r["shortfall"] for r in rows)))
