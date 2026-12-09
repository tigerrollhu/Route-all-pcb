"""Second read of a judge-lock identity run (owner G; coordinator 11-15): every judge_x JSON that differs from the stored
one, classed from the files themselves.

  python3 lockid_cls.py <lockid out dir> [--sets-root <runs/box>]

For each result of box/lockid.py (own and shared): the judge_x JSONs of the stored set and of the copy.
- KiCad DRC reports (drc.json): violations and unconnected_items compared (time / date / source / path keys aside)
  (a) as lists: equal = "identical";
  (b) as multisets with every item uuid: equal = "same items, other order";
  (c) by (type, severity) counts and by the net of each unconnected pair: equal = "same counts; another item of the
      same net named in N pairs";
  else "DIFFERENT".
- other JSONs (pcbr_human / pcbr_ours: the side S0 of pcbr_side_counts on the board copies): differing keys listed;
  only *_hash keys = "side S0 hash only".
Writes <out>/LOCKID_CLASSES.md / .json.
"""
import collections
import glob
import json
import os
import re
import sys

TIME_KEY = re.compile(r"time|seconds|wall|elapsed|^date$|lock_wait|_s$|^t$|^t_|^source$", re.I)


def strip(x):
    if isinstance(x, dict):
        return {k: strip(v) for k, v in x.items() if not TIME_KEY.search(str(k))}
    if isinstance(x, list):
        return [strip(v) for v in x]
    return x


def load(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def net_of(item):
    d = item.get("description", "")
    m = re.search(r"\[([^\]]*)\]", d)
    return m.group(1) if m else d


def drc_class(a, b):
    a, b = strip(a), strip(b)
    out = {}
    for k in ("violations", "unconnected_items", "schematic_parity"):
        x, y = a.get(k, []), b.get(k, [])
        if x == y:
            out[k] = "identical"
            continue
        cx = collections.Counter(json.dumps(v, sort_keys=True) for v in x)
        cy = collections.Counter(json.dumps(v, sort_keys=True) for v in y)
        if cx == cy:
            out[k] = "same items, other order"
            continue
        tx = collections.Counter("%s/%s" % (v.get("type"), v.get("severity")) for v in x)
        ty = collections.Counter("%s/%s" % (v.get("type"), v.get("severity")) for v in y)
        if k == "unconnected_items":
            nx = collections.Counter(tuple(sorted(net_of(i) for i in v.get("items", []))) for v in x)
            ny = collections.Counter(tuple(sorted(net_of(i) for i in v.get("items", []))) for v in y)
        else:
            nx = ny = None
        if tx == ty and nx == ny:
            n = sum((cx - cy).values())
            out[k] = "same counts; another item named in %d %s" % (n, "pairs (same nets)" if k == "unconnected_items" else "entries")
        else:
            out[k] = "DIFFERENT: %s | %s" % (json.dumps(dict(tx))[:200], json.dumps(dict(ty))[:200])
    rest = sorted((set(a) | set(b)) - {"violations", "unconnected_items", "schematic_parity"})
    od = [k for k in rest if a.get(k) != b.get(k)]
    if od:
        out["other keys"] = "DIFFERENT: " + ",".join(od)
    return out


def flat_diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        r = []
        for k in sorted(set(a) | set(b)):
            r += flat_diff(a.get(k), b.get(k), path + "/" + str(k))
        return r
    return [] if a == b else [path]


def main(argv):
    out = os.path.abspath(argv[1])
    root = argv[argv.index("--sets-root") + 1] if "--sets-root" in argv else "/root/pcbr/data/runs/box"
    res = {}
    md = ["# Judge-lock identity run: judge_x differences classed from the files (%s)" % out, "",
          "| mode | set | board | bench row, verdict, fab_floor.json | judge_x: DRC reports | judge_x: other JSONs |", "|---|---|---|---|---|---|"]
    bad = 0
    for mode in ("own", "shared"):
        for f in sorted(glob.glob(os.path.join(out, mode, "results", "*.json"))):
            r = load(f)
            s, bid = r["set"], r["id"]
            xo = os.path.join(root, s, "judge", bid, "judge_x")
            xn = os.path.join(out, mode, s, "judge", bid, "judge_x")
            names = set()
            for top in (xo, xn):
                for dp, _, fns in os.walk(top):
                    names |= {os.path.relpath(os.path.join(dp, x), top) for x in fns if x.endswith(".json")}
            drc, oth = {}, {}
            for n in sorted(names):
                a, b = load(os.path.join(xo, n)), load(os.path.join(xn, n))
                if a is None or b is None:
                    oth[n] = "only on one side"
                elif os.path.basename(n) == "drc.json":
                    c = drc_class(a, b)
                    if any(v != "identical" for v in c.values()):
                        drc[n] = c
                else:
                    d = flat_diff(strip(json.loads(json.dumps(a))), strip(json.loads(json.dumps(b).replace(os.path.join(out, mode, s), os.path.join(root, s)))))
                    if d:
                        oth[n] = "side S0 hash only (%s)" % ",".join(x.split("/")[-1] for x in d) if all(x.endswith("_hash") for x in d) else "DIFFERENT: " + ",".join(d[:6])
            judged = not (r.get("row_diff") or r.get("verdict_diff") or (r.get("fab_diff") and r.get("fab_diff") != "both absent"))
            hard = (not judged) or any("DIFFERENT" in v for c in drc.values() for v in c.values()) or any("DIFFERENT" in v or v == "only on one side" for v in oth.values())
            bad += hard
            res["%s %s %s" % (mode, s, bid)] = {"judged_equal": judged, "drc": drc, "other": oth, "hard_difference": hard}
            md.append("| %s | %s | %s | %s | %s | %s |" % (
                mode, s[:5], bid[:40], "equal" if judged else "**DIFFER**",
                "; ".join("%s: %s" % (n, ", ".join("%s %s" % (k, v) for k, v in c.items() if v != "identical")) for n, c in drc.items()) or "identical",
                "; ".join("%s: %s" % kv for kv in oth.items()) or "identical"))
    md[1:1] = ["", "**%s** (%d boards with a difference outside the side S0 hashes, the DRC item order and the item KiCad names "
               "in an unconnected pair)" % ("NO HARD DIFFERENCE" if not bad else "HARD DIFFERENCES", bad)]
    with open(os.path.join(out, "LOCKID_CLASSES.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(out, "LOCKID_CLASSES.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
