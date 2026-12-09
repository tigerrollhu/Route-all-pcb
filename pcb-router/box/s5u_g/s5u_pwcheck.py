"""s5u_pwcheck.py (G, 11-16): read-only check before U1 (S5 check R1 / code check F3): does every board a set lists
(its rows.jsonl) have what s5u_run.py needs for an identity cell? It uses s5u_run.py's own s5_entry / jl / stats /
fnum (imported from the staged kit, not copied) and the same conditions as s5u_run.py:222-236 and 252-256: a baseline
S5 call in pipeline.json, detail.routes, S5's output (opt_s5.routes, else opt.routes), no opt_fallback, lambda_nm, a
--time-limit; and whether the set ran on the gate exe (set.json pcbr_sha256 = sha256 of the gate exe: stored
reference, no replay). Also, information only: the stored S5 seconds (sum, max) and the reference's STAT backstop.
Writes nothing.

  /root/pcbr/venv/bin/python -I s5u_pwcheck.py --kit /root/pcbr/tmp/s5u --gate-pcbr <exe> --set LABEL=<set dir> ...
Last line: S5U_PWCHECK <label>=<ok>/<listed> ... (ALL OK | MISSING)."""
import argparse
import hashlib
import json
import os
import sys


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kit", required=True)
    ap.add_argument("--gate-pcbr", required=True)
    ap.add_argument("--set", action="append", required=True)
    a = ap.parse_args()
    sys.path.insert(0, os.path.abspath(a.kit))
    import s5u_run as su  # the staged kit's own helpers
    gate = sha(a.gate_pcbr)
    out, allok = [], True
    for s in a.set:
        k, _, d = s.partition("=")
        sj = su.jl(os.path.join(d, "set.json")) or {}
        listed = []
        with open(os.path.join(d, "rows.jsonl"), encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    listed.append(json.loads(ln)["id"])
        listed = sorted(set(listed))
        bad, secs, bs, tls = [], [], 0, set()
        for bid in listed:
            wd = os.path.join(d, "boards", bid)
            pj = su.jl(os.path.join(wd, "pipeline.json"))
            e = su.s5_entry(pj, wd)
            ref = os.path.join(wd, "opt_s5.routes") if os.path.exists(os.path.join(wd, "opt_s5.routes")) else os.path.join(wd, "opt.routes")
            miss = [n for n, ok in (("baseline S5 call in pipeline.json", e), ("detail.routes", os.path.exists(os.path.join(wd, "detail.routes"))),
                                    ("S5 output", os.path.exists(ref)), ("S5 ran (no opt_fallback)", not (pj or {}).get("opt_fallback")),
                                    ("lambda_nm", (pj or {}).get("lambda_nm") is not None),
                                    ("--time-limit", e is not None and su.fnum(e.get("time_limit")) is not None)) if not ok]
            if miss:
                bad.append((bid, miss))
                continue
            secs.append(su.fnum(e.get("s")) or 0.0)
            tls.add(e.get("time_limit"))
            st = su.stats(ref) or {}
            if str(st.get("backstop", "0")).split()[0] not in ("0", ""):
                bs += 1
        ok = len(listed) - len(bad)
        allok = allok and not bad
        print("set %s %s: listed %d, with an S5 input %d, missing %d %s; ran on the gate exe: %s; stored S5 seconds sum %.0f, max %.1f; "
              "reference STAT backstop != 0: %d; distinct --time-limit strings %d" % (
                  k, d, len(listed), ok, len(bad), bad[:10], sj.get("pcbr_sha256") == gate, sum(secs), max(secs) if secs else 0.0, bs, len(tls)))
        out.append("%s=%d/%d" % (k, ok, len(listed)))
    print("S5U_PWCHECK %s %s" % (" ".join(out), "ALL OK" if allok else "MISSING"))
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main())
