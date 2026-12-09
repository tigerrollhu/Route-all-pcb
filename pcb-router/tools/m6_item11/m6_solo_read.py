"""M6 item 11 revision 3 step 2, SOLO probe read (design\\ITEM11_NEXT_FABLE.md step 2; a probe, never a row).

  venv python m6_solo_read.py [--root R\\solo] [--json R\\solo\\solo_read.json]

Run dirs <root>\\<H>_n<level> (m6_solojob.ps1; level unset, 1, 2), H20 and H07. Per run: the set-up's `lencap net`
lines (s3_1.log): listed members, members with a solo plan (solo_nm not "-"), the four members with no solo plan at
step 0 (H20 DDR3_DQ1, DDR3_DQ3; H07 MEM_B.CA0, MEM_B.CA4), plans gained and lost against the unset level. Control: the
unset level's `lencap net` lines equal step 5 seed 0's (R\\s5\\<H>_s0_lencap\\s3_1.log).
Lines (written before the run): Go: one existing level gives all four a solo plan and takes none away (43 / 43 and
56 / 56). Kill: no level gives any of the four a plan. Between: some of the four.
"""
import argparse
import json
import os
import re

R = r"C:\Users\notin\pcb-route-data\runs\m6"
LN = re.compile(r"^lencap net (\d+) (.*) pre_nm (\d+) solo_nm (\S+) cap_nm (\S+)")
FOUR = {"H20": ["DDR3_DQ1", "DDR3_DQ3"], "H07": ["/AP DDR/MEM_B.CA0", "/AP DDR/MEM_B.CA4"]}
LEVELS = ["unset", "1", "2"]


def lencap_lines(p):
    out = {}
    if not os.path.exists(p):
        return None
    for ln in open(p, encoding="utf-8", errors="replace"):
        m = LN.match(ln.rstrip("\r\n"))
        if m:
            out[m.group(2)] = {"id": int(m.group(1)), "pre_nm": int(m.group(3)), "solo_nm": None if m.group(4) == "-" else int(m.group(4))}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(R, "solo"))
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    res = {}
    for h in FOUR:
        ref = lencap_lines(os.path.join(R, "s5", "%s_s0_lencap" % h, "s3_1.log"))
        base = None
        for lv in LEVELS:
            d = os.path.join(a.root, "%s_n%s" % (h, lv))
            cur = lencap_lines(os.path.join(d, "s3_1.log"))
            if not cur:
                print("%s level %s: not run (%s)" % (h, lv, d))
                continue
            plans = sorted(n for n, v in cur.items() if v["solo_nm"] is not None)
            r = {"listed": len(cur), "with_plan": len(plans), "four": {n: cur.get(n, {}).get("solo_nm") is not None for n in FOUR[h]}}
            if lv == "unset":
                base = set(plans)
                r["control_equals_step5_s0"] = ref == cur
            if base is not None:
                r["gained"] = sorted(set(plans) - base)
                r["lost"] = sorted(base - set(plans))
            res.setdefault(h, {})[lv] = r
            print("%s level %s: %d / %d with a solo plan; four %s; gained %s; lost %s%s" % (
                h, lv, len(plans), len(cur), r["four"], r.get("gained"), r.get("lost"),
                "; control = step 5 s0: %s" % r["control_equals_step5_s0"] if lv == "unset" else ""))
    per = {}
    for lv in LEVELS:
        rs = [res.get(h, {}).get(lv) for h in FOUR]
        if all(rs):
            per[lv] = {"all_four": all(all(r["four"].values()) for r in rs), "any_of_four": sum(sum(r["four"].values()) for r in rs),
                       "none_lost": all(not r.get("lost") for r in rs), "complete": all(r["with_plan"] == r["listed"] for r in rs)}
    go = any(v["all_four"] and v["none_lost"] for k, v in per.items() if k != "unset")
    kill = per and all(v["any_of_four"] == 0 for v in per.values())
    if len(per) < len(LEVELS):
        verdict = "not read (runs missing)"
    else:
        verdict = "go" if go else ("kill" if kill else "between")
    print("PER LEVEL %s" % json.dumps(per))
    print("VERDICT %s" % verdict)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"boards": res, "per_level": per, "verdict": verdict}, f, indent=1)


if __name__ == "__main__":
    main()
