"""RESERVE credit fixtures (PCBR_S3R_RSV_CREDIT=1 with PCBR_S3R_RESERVE=1 and PCBR_S3R=1; off by default), ported 12-06
from line A v1 (6e2331c) onto the rule-faithful RESERVE (47afd6f).

  venv python test_rsv_credit.py [<router py dir>]

  K1  _s3r_rsv_credit_on: only with PCBR_S3R=1, PCBR_S3R_RESERVE=1 and PCBR_S3R_RSV_CREDIT=1 (stripped)
  K2  _rsv_credit: a round that did not run 0; ran 80.25 s -> 80.25; 300 -> 300; 2500 -> 300; a rejected round counts
  K3  _anchor_plan_bounds: no credit = the old formula; credit 300 with room 800 = room 500 without (the same kill)
  K4  _stitch_wall: end_s 2940 with RSV_CREDIT 0 (no credit_s), 3240 with 300 (credit_s 300)
  K5  wiring (source text): sig3 '|rsvc' after '|rsv', the S3r record's credit_s, RSV_CREDIT set after S3, the row's
      rsv_credit_s, S3 never kept across the switch; each only under s3r_rsvc
Deletes nothing."""
import importlib.util
import os
import sys

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
PY = ARGS[0] if ARGS else os.path.dirname(os.path.abspath(__file__))
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
sys.path.insert(0, PY)
FAIL, NCHK = [], [0]


def check(name, cond, detail=None):
    NCHK[0] += 1
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if detail is not None:
            print("       %s" % (str(detail)[:1500],), flush=True)
    return cond


def load(name, env):
    saved = dict(os.environ)
    try:
        os.environ.update(env)
        spec_ = importlib.util.spec_from_file_location(name, os.path.join(PY, "pipeline.py"))
        m = importlib.util.module_from_spec(spec_)
        spec_.loader.exec_module(m)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return m


P = load("p_k", {})


def on(env):
    saved = dict(os.environ)
    try:
        os.environ.update(env)
        return P._s3r_rsv_credit_on()
    finally:
        os.environ.clear()
        os.environ.update(saved)


ALL = {"PCBR_S3R": "1", "PCBR_S3R_RESERVE": "1", "PCBR_S3R_RSV_CREDIT": "1"}
check("K1. all three keys: on", on(ALL) is True)
check("K1. stripped values: on", on({"PCBR_S3R": " 1", "PCBR_S3R_RESERVE": "1 ", "PCBR_S3R_RSV_CREDIT": " 1 "}) is True)
for k in ALL:
    e = dict(ALL)
    e.pop(k)
    check("K1. without %s: off" % k, on(e) is False)
check("K1. CREDIT=0: off", on(dict(ALL, PCBR_S3R_RSV_CREDIT="0")) is False)
check("K1. nothing set: off", on({}) is False)

check("K2. no round: 0", P._rsv_credit({"ran": False, "seconds": 120.0}) == 0.0 and P._rsv_credit(None) == 0.0)
check("K2. ran 80.25 s -> 80.25", P._rsv_credit({"ran": True, "accepted": True, "seconds": 80.25}) == 80.25)
check("K2. 300 -> 300, 2500 -> 300", P._rsv_credit({"ran": True, "seconds": 300}) == 300.0
      and P._rsv_credit({"ran": True, "seconds": 2500}) == 300.0)
check("K2. a rejected round counts (412 -> 300)", P._rsv_credit({"ran": True, "accepted": False, "seconds": 412}) == 300.0)

b0 = P._anchor_plan_bounds(800.0, 100.0)
b1 = P._anchor_plan_bounds(800.0, 100.0, None)
b2 = P._anchor_plan_bounds(800.0, 100.0, 300.0)
b3 = P._anchor_plan_bounds(500.0, 100.0)
check("K3. no credit: None arg = the old call", b0 == b1, (b0, b1))
check("K3. credit 300, room 800: kill = room 500's kill (the hard cap does not move)", b2 is not None and b3 is not None
      and abs(b2[0] - b3[0]) < 1e-9, (b2, b3))

P.RSV_CREDIT["s"] = 0.0
w0 = P._stitch_wall({"time_s": 1000.0}, __import__("time").time(), 10.0)
P.RSV_CREDIT["s"] = 300.0
w1 = P._stitch_wall({"time_s": 1000.0}, __import__("time").time(), 10.0)
P.RSV_CREDIT["s"] = 0.0
check("K4. _stitch_wall: end_s %s without credit (no credit_s)" % (P.HT_TIMEOUT - P.STITCH_MARGIN_S - P.STITCH_TAIL_S),
      w0["end_s"] == P.HT_TIMEOUT - P.STITCH_MARGIN_S - P.STITCH_TAIL_S and "credit_s" not in w0, w0)
check("K4. _stitch_wall: end_s + 300 with RSV_CREDIT 300, credit_s 300",
      w1["end_s"] == P.HT_TIMEOUT - P.STITCH_MARGIN_S - P.STITCH_TAIL_S + 300.0 and w1.get("credit_s") == 300.0, w1)

src = open(os.path.join(PY, "pipeline.py"), encoding="utf-8").read()
check("K5. sig3 gets |rsvc after |rsv, only under s3r_rsvc",
      '+ ("|rsv" if s3r_rsv else "") + ("|rsvc" if s3r_rsvc else "")' in src)
check("K5. the S3r record's credit_s under s3r_rsvc", 'rec3r["reserve"]["credit_s"] = _rsv_credit(rec3r["reserve"])' in src)
check("K5. RSV_CREDIT from the S3r record after S3, under s3r_rsvc",
      'RSV_CREDIT["s"] = float((((stages.get("S3r") or {}).get("reserve") or {}).get("credit_s")) or 0.0)' in src)
check("K5. the row's rsv_credit_s under s3r_rsvc", 'row["rsv_credit_s"] = RSV_CREDIT["s"]' in src)
check("K5. S3 never kept across the credit switch", '("rsvc" in str((e or {}).get("sig") or "").split("|")) != _s3r_rsv_credit_on()' in src)
check("K5. stitch_loop's budget moves by the credit", 'budget["end_s"] += RSV_CREDIT["s"]' in src)

print("")
if FAIL:
    print("FAILED: %d checks, %d failed" % (NCHK[0], len(FAIL)))
    sys.exit(1)
print("ALL OK: %d checks, 0 failed" % NCHK[0])
