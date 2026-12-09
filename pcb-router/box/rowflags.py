"""Rows of box sets with a backstop, a crash, a timeout or a wall-clock kill (owner: G; coordinator 11-15: does any
gate2 row so far carry a backstop or a timeout under the shared load?). Backstop as box/route_gate.py: the row's
backstop list, s3_backstop / s5_backstop, or STAT backstop != 0 in a route file of boards/<id>/. Timeout / kill: any
row key containing timeout, timed, kill, hard or signal with a true value (run_set: bench_timed_out), a nonzero rc /
returncode, crash, or an error text.
  python -I rowflags.py <runs root> <set dir>..."""
import json
import os
import re
import sys

PAT = re.compile(r"timeout|timed|kill|hard|signal", re.I)


def stat_backstop(p):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.startswith("STAT backstop "):
                    v = ln.split()
                    return len(v) > 2 and v[2] not in ("0", "0.0")
    except OSError:
        pass
    return False


def main():
    keys_seen = set()
    for d in sys.argv[2:]:
        p = os.path.join(d, "rows.jsonl")
        if not os.path.exists(p):
            print("%s: no rows.jsonl" % os.path.basename(d))
            continue
        rows = [json.loads(ln) for ln in open(p, encoding="utf-8") if ln.strip()]
        hits = []
        for r in rows:
            why = []
            bs = set(r.get("backstop") or [])
            if r.get("s3_backstop"):
                bs.add("S3")
            if r.get("s5_backstop"):
                bs.add("S5")
            wd = os.path.join(d, "boards", r["id"])
            try:
                for n in sorted(os.listdir(wd)):
                    if n.endswith(".routes") and not n.startswith("human") and stat_backstop(os.path.join(wd, n)):
                        bs.add("STAT " + n)
            except OSError:
                pass
            if bs:
                why.append("backstop " + ",".join(sorted(bs)))
            if r.get("crash"):
                why.append("crash %s" % str(r.get("crash"))[:80])
            if r.get("error"):
                why.append("error %s" % str(r.get("error"))[:120])
            for k, v in r.items():
                if PAT.search(k):
                    keys_seen.add(k)
                    if v and v not in (0, "0", "none", "None"):
                        why.append("%s=%s" % (k, str(v)[:60]))
            for k in ("rc", "returncode"):
                if r.get(k) not in (None, 0, "0"):
                    why.append("%s=%s" % (k, r.get(k)))
            if why:
                hits.append((r["id"], "; ".join(why), r.get("time_s")))
        print("%s: rows %d, flagged %d" % (os.path.basename(d), len(rows), len(hits)))
        for h in hits:
            print("   %s  %s  time_s=%s" % h)
    print("row keys matching timeout/timed/kill/hard/signal: %s" % (sorted(keys_seen) or "none"))


if __name__ == "__main__":
    main()
