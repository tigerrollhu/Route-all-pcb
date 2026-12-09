"""Tune-path leak test (owner: M6; TUNE_ROOM_DECISION.md §4a condition 2, director 11-15). G wires it next to
leak_test.py later; this file does not touch leak_test.py.

  venv python leak_tune.py <root> [--boards H01,H07,H13,H20] [--pcbr <pcbr.exe>]

The question: does the length tuner (tune_prep.py + `pcbr tune tune`) read the human's serpentine settings? The human
board file the tune path can reach is the judge-side `ref_refill.kicad_pcb` (tune_prep.py's patterns(): the tuning
patterns' `min_spacing` / `max_amplitude` -> NETP fields 2 and 3). Arms, each on its own copy of the board's K9 folder
(constraints\\report.json and hard.kicad_dru copied with their mtime, so the groups file's DRU line is the same) at
ONE path, run one after the other:
  orig    an unchanged copy of ref_refill.kicad_pcb
  same    the unchanged copy again (the control: a difference here = the tool is nondeterministic, the test is void)
  sp      every tuning pattern's min_spacing x1.5 and max_amplitude x0.6
  amp     every tuning pattern's min_spacing x0.75 and max_amplitude x1.8
Per arm:
  own.txt     `tune_prep.py --own` (the automatic path) -> must be byte-identical to orig's
  def.txt     `tune_prep.py` without --own (the assisted groups file; it does read the patterns)
  own.routes  `pcbr tune tune <board> <routes> own.txt` in the default environment -> must equal orig's
  def.routes  `pcbr tune tune <board> <routes> def.txt` in the default environment -> must equal orig's (the second
              guard: tune.rs takes NETP spacing / amplitude as -1 unless PCBR_HUMAN_REF=1)
  href.routes the same under PCBR_HUMAN_REF=1: the calibration. It must DIFFER from orig's on a board with tuning
              patterns (the perturbation reaches the channel); on a board without patterns it cannot.
  *_u.routes, *_bands.txt  the reservation channel (plan_reservations reads NETP spacing too): `untune` on the same
              routes, no patterns, `--reserve-out`, for each of own / def / href as above.
The routes and board are fixed inputs: runs\\m6\\b7\\<H>\\board_len.pcbr and untuned.routes (batch10). Reports are
compared too, with the `seconds=` token normalised. Exit 0 only when every board passes: every own* and def* output
(groups file own.txt, routes, bands, reports; def.txt excepted, it carries the perturbed values by design) identical in
every arm, `same` identical in all files, and on boards with patterns the calibration (href routes or bands) differs
in sp and in amp.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

DATA = r"C:\Users\notin\pcb-route-data"
HT = os.path.join(DATA, "runs", "pcbr_ht", "boards")
K9 = os.path.join(DATA, "boards", "hardtier_k9")
B7 = os.path.join(DATA, "runs", "m6", "b7")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREP = os.path.join(ROOT, "router", "py", "tune_prep.py")
PY = sys.executable
ARMS = [("orig", 1.0, 1.0), ("same", 1.0, 1.0), ("sp", 1.5, 0.6), ("amp", 0.75, 1.8)]
NUM = re.compile(r"\((min_spacing|max_amplitude) ([-\d.]+)\)")


def perturb(src, dst, f_sp, f_amp):
    """Copy of a KiCad board with every tuning pattern's min_spacing / max_amplitude scaled. Returns the count."""
    txt = open(src, encoding="utf-8", errors="surrogateescape", newline="").read()
    n = [0]

    def sub(m):
        n[0] += 1
        f = f_sp if m.group(1) == "min_spacing" else f_amp
        return "(%s %s)" % (m.group(1), ("%.6f" % (float(m.group(2)) * f)).rstrip("0").rstrip("."))
    out = NUM.sub(sub, txt) if (f_sp, f_amp) != (1.0, 1.0) else txt
    with open(dst, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(out)
    return n[0] if (f_sp, f_amp) != (1.0, 1.0) else 0


def norm_report(path):
    if not os.path.exists(path):
        return None
    return re.sub(r"seconds=[\d.]+", "seconds=T", open(path, encoding="ascii", errors="replace").read())


def raw(path):
    return open(path, "rb").read() if os.path.exists(path) else None


def run(cmd, env=None):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return p.returncode, (p.stdout + p.stderr)[-600:]


def board(h, root, pcbr):
    ing = [d for d in os.listdir(HT) if d.startswith(h + "_")][0]
    slug = ing[1:]
    k9 = os.path.join(root, "k9")
    kd = os.path.join(k9, slug)
    os.makedirs(os.path.join(kd, "constraints"), exist_ok=True)
    for f in ("report.json", "hard.kicad_dru"):
        shutil.copy2(os.path.join(K9, slug, "constraints", f), os.path.join(kd, "constraints", f))
    si = os.path.join(root, "ingest", ing)
    os.makedirs(si, exist_ok=True)
    for f in ("board.pcbr", "constraints.json"):
        shutil.copy2(os.path.join(HT, ing, f), os.path.join(si, f))
    bl = os.path.join(B7, h, "board_len.pcbr")
    ut = os.path.join(B7, h, "untuned.routes")
    res = {"board": h, "arms": {}}
    env0 = {k: v for k, v in os.environ.items() if k not in ("PCBR_HUMAN_REF", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS")}
    env0.update(PCBR_TUNE_K9=k9, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    for arm, fs, fa in ARMS:
        ad = os.path.join(root, "arms", h, arm)
        os.makedirs(ad, exist_ok=True)
        n = perturb(os.path.join(K9, slug, "ref_refill.kicad_pcb"), os.path.join(kd, "ref_refill.kicad_pcb"), fs, fa)
        info = {"patterns_changed": n}
        for mode, flag in (("own", ["--own"]), ("def", [])):
            od = os.path.join(ad, "prep_" + mode)
            rc, tail = run([PY, PREP, si, od] + flag, env=env0)
            if rc != 0:
                raise RuntimeError("%s %s prep %s rc=%s %s" % (h, arm, mode, rc, tail))
            shutil.copy(os.path.join(od, "tune_groups.txt"), os.path.join(ad, mode + ".txt"))
        for out, gf, href in (("own", "own.txt", False), ("def", "def.txt", False), ("href", "def.txt", True)):
            env = dict(env0)
            if href:
                env["PCBR_HUMAN_REF"] = "1"
            # pcbr.exe: `pcbr tune tune ...`; the M6 dev driver (m6drv*.exe, tune.rs's cli alone): `m6drv tune ...`
            sub = [] if os.path.basename(pcbr).lower().startswith("m6drv") else ["tune"]
            rc, tail = run([pcbr] + sub + ["tune", bl, ut, os.path.join(ad, gf), os.path.join(ad, out + ".routes"),
                                           "--report", os.path.join(ad, out + "_report.txt")], env=env)
            info[out + "_rc"] = rc
            if rc not in (0, 1) or not os.path.exists(os.path.join(ad, out + ".routes")):
                raise RuntimeError("%s %s tune %s rc=%s %s" % (h, arm, out, rc, tail))
            # the reservation channel (plan_reservations reads NETP spacing): untune on the same routes, no
            # patterns, --reserve-out
            rc, tail = run([pcbr] + sub + ["untune", bl, ut, os.path.join(ad, gf), os.path.join(ad, out + "_u.routes"),
                                           "--report", os.path.join(ad, out + "_u_report.txt"), "--reserve-out",
                                           os.path.join(ad, out + "_bands.txt")], env=env)
            info[out + "_u_rc"] = rc
            if rc not in (0, 1) or not os.path.exists(os.path.join(ad, out + "_bands.txt")):
                raise RuntimeError("%s %s untune %s rc=%s %s" % (h, arm, out, rc, tail))
        res["arms"][arm] = info
        os.remove(os.path.join(kd, "ref_refill.kicad_pcb"))
    shutil.rmtree(os.path.join(root, "ingest", ing), ignore_errors=True)
    # compare against orig
    o = os.path.join(root, "arms", h, "orig")
    files = ["own.txt", "def.txt"] + ["%s%s" % (r, s) for r in ("own", "def", "href") for s in (".routes", "_u.routes", "_bands.txt")]
    cmp = {}
    for arm, _, _ in ARMS[1:]:
        a = os.path.join(root, "arms", h, arm)
        c = {f: raw(os.path.join(a, f)) is not None and raw(os.path.join(a, f)) == raw(os.path.join(o, f)) for f in files}
        for r in ("own", "def", "href"):
            for s in ("_report.txt", "_u_report.txt"):
                ra = norm_report(os.path.join(a, r + s))
                c[r + s] = ra is not None and ra == norm_report(os.path.join(o, r + s))
        cmp[arm] = c
    pats = res["arms"]["sp"]["patterns_changed"] > 0
    must = [f for f in cmp["same"] if f.startswith("own") or (f.startswith("def") and f != "def.txt")]
    ok = all(cmp[a][f] for a in ("same", "sp", "amp") for f in must) and all(cmp["same"].values())
    # the calibration: under PCBR_HUMAN_REF=1 the perturbation must reach the tune output or the bands
    reach = {arm: [f for f in ("href.routes", "href_bands.txt", "href_u.routes") if not cmp[arm][f]] for arm in ("sp", "amp")}
    calib = bool(reach["sp"]) and bool(reach["amp"]) if pats else None
    res.update({"patterns": pats, "compare": cmp, "must_equal": must, "calibration_reached": reach,
                "own_equal_def_routes": raw(os.path.join(o, "own.routes")) == raw(os.path.join(o, "def.routes")),
                "def_equal_href_routes_orig": raw(os.path.join(o, "def.routes")) == raw(os.path.join(o, "href.routes")),
                "pass": bool(ok and (calib is not False)), "calibration_differs": calib})
    return res


def below_normal():
    """PC-sharing rule (coordinator 11-15): a light job runs at BelowNormal priority; child processes inherit it."""
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)


def main():
    below_normal()
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--boards", default="H01,H07,H13,H20")
    ap.add_argument("--pcbr", required=True)
    a = ap.parse_args()
    os.makedirs(a.root, exist_ok=True)
    rows = []
    for h in a.boards.split(","):
        r = board(h, os.path.abspath(a.root), a.pcbr)
        rows.append(r)
        print("%s patterns=%s pass=%s calibration_differs=%s reached=%s own=def routes=%s def=href routes (orig)=%s | %s" % (
            h, r["patterns"], r["pass"], r["calibration_differs"], r["calibration_reached"], r["own_equal_def_routes"],
            r["def_equal_href_routes_orig"],
            "; ".join("%s: %s" % (arm, ",".join("%s=%s" % (f, int(v)) for f, v in c.items())) for arm, c in r["compare"].items())))
    with open(os.path.join(a.root, "leak_tune.json"), "w", encoding="utf-8") as f:
        json.dump({"pcbr": a.pcbr, "boards": rows}, f, indent=1)
    return 0 if all(r["pass"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
