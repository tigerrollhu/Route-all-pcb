"""M6-0 check: tune_prep --own with the human files absent (scratch ingest + K9 copies), against batch10's groups files.
  venv python check_own.py <scratch root>
Per board: own-mode run on a copy of the ingest (board.pcbr, constraints.json only) and of the K9 constraints
(report.json, hard.kicad_dru, mtime kept) - no ref_refill.kicad_pcb, no human.routes anywhere it can look.
Compared with runs\\m6\\b7\\<H>\\tune_groups.txt: RULE / GROUP lines must be equal; NETP lines equal on boards without
patterns; on boards with patterns the NETP lines differ only in fields 2-4 (set to -1)."""
import os
import shutil
import subprocess
import sys

PY = r"C:\Users\notin\pcb-route-data\venv\Scripts\python.exe"
PREP = r"D:\fuether\pcb-route\router\py\tune_prep.py"
HT = r"C:\Users\notin\pcb-route-data\runs\pcbr_ht\boards"
K9 = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
B7 = r"C:\Users\notin\pcb-route-data\runs\m6\b7"
BOARDS = ["H01", "H02", "H07", "H13", "H15", "H18", "H20", "H21", "H22"]


def recs(path, kinds):
    out = {}
    for ln in open(path, encoding="ascii"):
        t = ln.split()
        if t and t[0] in kinds:
            out.setdefault(t[0], []).append(ln.rstrip("\n"))
    return out


def main(root):
    k9 = os.path.join(root, "k9")
    for h in BOARDS:
        ing = [d for d in os.listdir(HT) if d.startswith(h + "_")][0]
        slug = ing[1:]
        si = os.path.join(root, "ingest", ing)
        os.makedirs(si, exist_ok=True)
        for f in ("board.pcbr", "constraints.json"):
            shutil.copy2(os.path.join(HT, ing, f), os.path.join(si, f))
        sk = os.path.join(k9, slug, "constraints")
        os.makedirs(sk, exist_ok=True)
        for f in ("report.json", "hard.kicad_dru"):
            shutil.copy2(os.path.join(K9, slug, "constraints", f), os.path.join(sk, f))
        od = os.path.join(root, "out", h)
        env = dict(os.environ, PCBR_TUNE_K9=k9)
        p = subprocess.run([PY, PREP, si, od, "--own"], capture_output=True, text=True, env=env)
        if p.returncode != 0:
            print(h, "FAILED", p.stdout[-300:], p.stderr[-600:])
            continue
        mine = recs(os.path.join(od, "tune_groups.txt"), {"RULE", "GROUP", "NETP", "DIE", "SOURCE"})
        ref = recs(os.path.join(B7, h, "tune_groups.txt"), {"RULE", "GROUP", "NETP", "DIE", "SOURCE"})
        pats = os.path.exists(os.path.join(B7, h, "patterns.txt")) and any(l.startswith("PAT ") for l in open(os.path.join(B7, h, "patterns.txt")))
        same_rg = mine.get("RULE") == ref.get("RULE") and mine.get("GROUP") == ref.get("GROUP")
        netp_same = mine.get("NETP") == ref.get("NETP")
        human_vals = sum(1 for l in ref.get("NETP", []) if l.split()[2] != "-1" or l.split()[3] != "-1")
        strip = lambda ls: [" ".join(x.split()[:2] + x.split()[5:]) for x in ls]  # noqa: E731
        netp_rest = strip(mine.get("NETP", [])) == strip(ref.get("NETP", []))
        print("%s patterns=%s RULE/GROUP same=%s NETP same=%s (nid+pad_mst same=%s) NETP with human values in batch10=%d/%d "
              "DIE own=%d batch10=%d SOURCE=%s patterns.txt=%s" % (
                  h, pats, same_rg, netp_same, netp_rest, human_vals, len(ref.get("NETP", [])), len(mine.get("DIE", [])),
                  len(ref.get("DIE", [])), mine.get("SOURCE"), os.path.exists(os.path.join(od, "patterns.txt"))))


if __name__ == "__main__":
    main(sys.argv[1])
