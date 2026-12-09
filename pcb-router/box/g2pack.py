"""g2pack.py: gate2's independent re-check package (coordinator 11-15 ~15:45Z: "a fresh checker has to reproduce the
identity from the raw data"; small: no board.pcbr, hashes only). Owner G.

  python3 -I g2pack.py <runs root> <stage dir> <gate dir> <code dir>

For the six gate2 sets (pw679 / pwm36 _4307add_G2{old,new,newn}) it copies:
  set files   rows.jsonl, set.json, DONE.json, TABLE.md, CENSUS.md
  per board   boards/<id>/{row.json, row_base.json, out_stats.json, bare_stats.json, human_stats.json},
              judge/<id>/{human_stats.json, fab_floor/fab_floor.json}   (what bench.evaluate_row / bench.human_stats and
              tools/l0_table.py read for the verdict, plus row.json and fab_floor.json)
For L0's six sets (the ref side; runs\\L0_rows_fd79fd0 on the PC already has rows.jsonl, set.json, row.json,
out_stats.json, bare_stats.json, judge/<id>/human_stats.json of the NEW / NEW-N sets and some board.pcbr) it adds what
the PC lacks: judge/<id>/fab_floor/fab_floor.json and boards/<id>/human_stats.json (OLD's, before the leak guard's judge
dir), and the same hashes.
HASHES.tsv, one line per file of both sides: set, board, side (work = boards/<id>, judge = judge/<id>), name, bytes,
sha256 of the raw file, and for router route files (*.routes in the work dir, human* excepted, as route_gate) the
sha256 and line count of route_gate.norm_routes(path, [(set dir, "<SET>")]) joined by "\\n" (the `same` filter:
SOURCE and time STAT lines dropped, time tokens -> T). Files hashed: board.pcbr, board_neck.pcbr, every *.routes,
out.kicad_pcb (the final board), in the work dir; board.pcbr, board_neck.pcbr, human*.routes in the judge dir.
gate/: route_gate.py and gate2.sh as run, the GATE_* outputs, ENV.txt, COMMANDS.txt (the six command lines as gate2.sh
ran them; --code defaulted to the new set's set.json code). code/: the verdict code of that tag (router/py, harness,
tools top-level files, PACKAGE.json). MANIFEST.txt: sha256, bytes, path of every file in the package."""
import hashlib
import json
import os
import shutil
import sys

import importlib.util  # noqa: E402

R, ST, GATE, CODE = sys.argv[1:5]
spec = importlib.util.spec_from_file_location("route_gate", "/root/pcbr/tmp/route_gate.py")   # the copy gate2.sh ran
RG = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RG)

G2 = ["%s_4307add_G2%s" % (q, a) for q in ("pw679", "pwm36") for a in ("old", "new", "newn")]
L0 = ["%s_fd79fd0_L0%s" % (q, a) for q in ("pw679", "pwm36") for a in ("old", "new", "newn")]
SETF = ("rows.jsonl", "set.json", "DONE.json", "TABLE.md", "CENSUS.md")
WORKF = ("row.json", "row_base.json", "out_stats.json", "bare_stats.json", "human_stats.json")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cp(src, rel):
    dst = os.path.join(ST, "files", rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


if os.path.exists(ST):
    sys.exit("exists " + ST)
os.makedirs(ST)
hl = ["set\tboard\tside\tname\tbytes\tsha256\tnorm_sha256\tnorm_lines"]
counts = {}
for s in G2 + L0:
    sd = os.path.join(R, s)
    g2 = s in G2
    n = {"boards": 0, "copied": 0, "hashed": 0}
    if g2:
        for f in SETF:
            if os.path.exists(os.path.join(sd, f)):
                cp(os.path.join(sd, f), os.path.join(s, f)); n["copied"] += 1
    for bid in sorted(os.listdir(os.path.join(sd, "boards"))):
        wd, jd = os.path.join(sd, "boards", bid), os.path.join(sd, "judge", bid)
        if not os.path.isdir(wd):
            continue
        n["boards"] += 1
        for f in WORKF:
            p = os.path.join(wd, f)
            if os.path.exists(p) and (g2 or f == "human_stats.json"):
                cp(p, os.path.join(s, "boards", bid, f)); n["copied"] += 1
        for f in ("human_stats.json", os.path.join("fab_floor", "fab_floor.json")):
            p = os.path.join(jd, f)
            if os.path.exists(p) and (g2 or f != "human_stats.json"):
                cp(p, os.path.join(s, "judge", bid, f)); n["copied"] += 1
        names = sorted(x for x in os.listdir(wd) if x.endswith(".routes") or x in ("board.pcbr", "board_neck.pcbr", "out.kicad_pcb"))
        for x in names:
            p = os.path.join(wd, x)
            ns = nl = ""
            if x.endswith(".routes") and not x.startswith("human"):
                lines = RG.norm_routes(p, [(sd, "<SET>")])
                ns, nl = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest(), str(len(lines))
            hl.append("\t".join((s, bid, "work", x, str(os.path.getsize(p)), sha(p), ns, nl))); n["hashed"] += 1
        if os.path.isdir(jd):
            for x in sorted(y for y in os.listdir(jd) if y in ("board.pcbr", "board_neck.pcbr") or (y.startswith("human") and y.endswith(".routes"))):
                p = os.path.join(jd, x)
                hl.append("\t".join((s, bid, "judge", x, str(os.path.getsize(p)), sha(p), "", ""))); n["hashed"] += 1
    counts[s] = n
with open(os.path.join(ST, "HASHES.tsv"), "w", encoding="utf-8") as f:
    f.write("\n".join(hl) + "\n")
gd = os.path.join(ST, "gate")
os.makedirs(gd)
for p in ["/root/pcbr/tmp/route_gate.py", "/root/pcbr/tmp/gate2.sh"] + [os.path.join(GATE, x) for x in sorted(os.listdir(GATE))]:
    shutil.copy2(p, gd)
with open(os.path.join(gd, "COMMANDS.txt"), "w", encoding="utf-8") as f:
    f.write("# gate2.sh's route_gate lines as run (PY=/root/pcbr/venv/bin/python, G=/root/pcbr/tmp, R=%s, O=%s); no --code:\n"
            "# route_gate takes the new set's set.json code = %s (its router/py/bench.py judges both sides)\n" % (R, GATE, CODE))
    for q in ("pw679", "pwm36"):
        for a in ("old", "new", "newn"):
            f.write("/root/pcbr/venv/bin/python /root/pcbr/tmp/route_gate.py %s/%s_fd79fd0_L0%s %s/%s_4307add_G2%s %s --label %s_%s > %s/GATE_%s_%s.txt 2>&1\n"
                    % (R, q, a, R, q, a, GATE, q, a, GATE, q, a))
cd = os.path.join(ST, "code", os.path.basename(CODE))
for sub in (("router", "py"), ("harness",), ("tools",)):
    src = os.path.join(CODE, *sub)
    dst = os.path.join(cd, *sub)
    os.makedirs(dst, exist_ok=True)
    for x in sorted(os.listdir(src)):
        if os.path.isfile(os.path.join(src, x)) and not x.endswith(".pyc"):
            shutil.copy2(os.path.join(src, x), dst)
shutil.copy2(os.path.join(CODE, "PACKAGE.json"), cd)
with open(os.path.join(ST, "COUNTS.json"), "w", encoding="utf-8") as f:
    json.dump(counts, f, indent=1)
man = []
for dp, dn, fn in os.walk(ST):
    dn.sort()
    for x in sorted(fn):
        p = os.path.join(dp, x)
        man.append("%s  %d  %s" % (sha(p), os.path.getsize(p), os.path.relpath(p, ST)))
with open(os.path.join(ST, "MANIFEST.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(man) + "\n")
print(json.dumps(counts))
print("files in package: %d; HASHES.tsv lines: %d" % (len(man) + 1, len(hl) - 1))
