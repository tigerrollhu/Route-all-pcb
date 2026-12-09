"""A fake KiCad program for the crash-retry unit tests (no KiCad). It stands where KiCad's python or kicad-cli
stands in a kicad_step.run call.

  python fakekicad.py <inputs...> --out <reports...>

State dir: env FAKEKICAD_STATE. plan.json there is a list with one action per run (the last one repeats); n.txt
counts the runs. Every run writes run<n>.json (its argv and environment). An action may hold:
  modify {path: text}   files to write (made with their folders)
  remove [path]          files to remove
  read [path]            files (text) or folders (every file and folder under it, relative, "/") to record in
                         read<n>.json, keyed by base name
  child_sleep s          start a python child that sleeps s seconds (its pid in child<n>.pid)
  sleep s                sleep s seconds after the first output line
  write "ok" | "partial" | "none"   the reports (default "ok": a .json report gets {"ok": n}, others a line)
  rc                     the exit status (default 0)
"""
import json
import os
import subprocess
import sys
import time

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))   # py\, for testkeep
import testkeep  # noqa: E402  PCBR_TEST_KEEP=1 (inherited): a removed file is set aside, never deleted

st = os.environ["FAKEKICAD_STATE"]
args = sys.argv[1:]
i = args.index("--out")
inputs, reports = args[:i], args[i + 1:]
nf = os.path.join(st, "n.txt")
n = 1 + (int(open(nf).read()) if os.path.exists(nf) else 0)
with open(nf, "w") as f:
    f.write(str(n))
with open(os.path.join(st, "plan.json"), encoding="utf-8") as f:
    plan = json.load(f)
act = plan[min(n, len(plan)) - 1]
with open(os.path.join(st, "run%d.json" % n), "w", encoding="utf-8") as f:
    json.dump({"argv": sys.argv[1:], "env": dict(os.environ)}, f)
for p, text in (act.get("modify") or {}).items():
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
for p in act.get("remove") or []:
    testkeep.remove(p, away=True)   # away: the step under test reads these folders
if act.get("read"):
    got = {}
    for p in act["read"]:
        if os.path.isdir(p):
            items = []
            for root, dirs, files in os.walk(p):
                for x in dirs + files:
                    items.append(os.path.relpath(os.path.join(root, x), p).replace("\\", "/"))
            got[os.path.basename(p)] = sorted(items)
        else:
            got[os.path.basename(p)] = open(p, encoding="utf-8").read() if os.path.exists(p) else None
    with open(os.path.join(st, "read%d.json" % n), "w", encoding="utf-8") as f:
        json.dump(got, f)
if act.get("child_sleep"):
    c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(%s)" % act["child_sleep"]])
    with open(os.path.join(st, "child%d.pid" % n), "w") as f:
        f.write(str(c.pid))
print("FAKE try %d" % n, flush=True)
sys.stderr.write("fake stderr %d\n" % n)
sys.stderr.flush()
if act.get("sleep"):
    time.sleep(act["sleep"])
w = act.get("write", "ok")
for r in reports:
    if w == "none":
        continue
    with open(r, "w", encoding="utf-8") as f:
        if w == "partial":
            f.write("partial")
        elif r.endswith(".json"):
            json.dump({"ok": n}, f)
        else:
            f.write("(kicad_pcb ok %d)\n" % n)
sys.exit(act.get("rc", 0))
