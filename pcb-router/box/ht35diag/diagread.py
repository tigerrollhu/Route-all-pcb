#!/usr/bin/env python3
# diagread.py (G): read-only summary of ht35diag's DIAG.json: one line per run, then the faulthandler stacks
import json, sys
J = json.load(open(sys.argv[1]))
print("meta", J["meta"])
for r in J["runs"]:
    print("%-4s %-11s %s %-7s try %s rc %s s %s peak %s fh %s" % (r["board"][:3], r["step"], r.get("env_src", "I"), r.get("roles"),
          r.get("attempt", "-"), r["rc"], r["s"], r["peak_rss_gb"], r["faulthandler"]))
seen = 0
for r in J["runs"]:
    if r["faulthandler"]:
        seen += 1
        t = r["stderr_tail"]
        i = t.find("Fatal Python error")
        print("=" * 10, r["board"][:3], r.get("env_src"), r.get("roles"))
        print("\n".join(ln for ln in t[i:].split("\n") if "Font '" not in ln)[:2500])
