"""FX-OWNPRO, KiCad part: H14's own project file (RULES_GAPS.md 11-16 16:5x, reading (iii)) against
expected.json["kicad"] (written before the code). Heavy: KiCad 9.0.8, one process at a time.

  venv python -B -I tools/fixtures/ownpro/run_kicad.py --code <combo tree> --work <new dir> [--board <orig .kicad_pcb>]
                                                       [--k9 <hardtier_k9 dir>]

--code: a tree in a judge pack's layout (tools/combo_tree.py: <code>/router/py, <code>/harness). --board: default H14
(C:\\Users\\notin\\pcb-route-data\\boards\\hardtier\\14_zynqpcb-dftboard-juliancoy\\DFTBoard.kicad_pcb: a KiCad 5 file,
7 net classes inside, no .kicad_pro, no .kicad_dru). Steps, all under --work (must not exist):
  own_a, own_b      `KICAD_PY <code>/harness/kpro.py own <board> <dir>` (ownpro's kicad_write_own: AUDIT_MERGED 5.4's
                      recipe, the original as ref.kicad_pcb in a fresh folder, LoadBoard, SaveBoard to the same path;
                      its ref.kicad_pro), each compared after the function (link 2, kpro.project_text) with the other
                      (5.4 (1)) and with <k9>\\<board folder>\\ref.kicad_pro after the function (5.4 (3))
  judge/own.kicad_pro = own_a's ref.kicad_pro; drc_new/fx.kicad_pcb = own_a's KiCad 9 board (its ref.kicad_pcb after
                      the save), fx.kicad_pro written by the router's signoff.copy_project(board, drc_new, "fx", judge_dir=judge)
  probe             KiCad's python on drc_new/fx.kicad_pcb: each net's effective class and its clearance
  drc_new, drc_orig (a copy of the original KiCad 5 file, no project), drc_none (the KiCad 9 copy, no project file)
                      kicad-cli DRC through harness evaluate.run_drc
Nothing outside --work is written; nothing is deleted.
"""
import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
H14 = r"C:\Users\notin\pcb-route-data\boards\hardtier\14_zynqpcb-dftboard-juliancoy\DFTBoard.kicad_pcb"
K9 = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))["kicad"]
RES = []

PROBE = r'''import json, sys
sys.path.insert(0, sys.argv[3])
import kquiet  # noqa: F401
import pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
ns = b.GetDesignSettings().m_NetSettings
out = {}
for name in [str(n) for n in b.GetNetInfo().NetsByName().keys()]:
    if not name:
        continue
    nc = ns.GetEffectiveNetClass(name)
    out[name] = [str(nc.GetName()), int(nc.GetClearance())]
json.dump({"version": str(pcbnew.GetBuildVersion()), "nets": out}, open(sys.argv[2], "w", encoding="utf-8"))
'''


def case(name, got, want):
    RES.append((name, got == want, got, want))


def rb(p):
    with open(p, "rb") as f:
        return f.read()


def tok(s, i):
    while s[i] in " \t\r\n":
        i += 1
    if s[i] == '"':
        j = i + 1
        while s[j] != '"':
            j += 2 if s[j] == "\\" else 1
        return s[i + 1:j], j + 1
    if s[i] in "()":
        return s[i], i + 1
    j = i
    while s[j] not in " \t\r\n()":
        j += 1
    return s[i:j], j


def block_end(s, i):
    depth, j = 0, i
    while True:
        c = s[j]
        if c == '"':
            j += 1
            while s[j] != '"':
                j += 2 if s[j] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1


def pcb_classes(p):
    """The net_class blocks of a KiCad 5 .kicad_pcb: {name: {clearance, track_width, nets}}."""
    s = open(p, encoding="utf-8", errors="replace").read()
    out = {}
    for m in re.finditer(r"\(net_class\s", s):
        body = s[m.start():block_end(s, m.start())]
        _, k = tok(body, 1)
        name, k = tok(body, k)
        cl = re.search(r"\(clearance\s+([-0-9.]+)\)", body)
        tw = re.search(r"\(trace_width\s+([-0-9.]+)\)", body)
        nets = []
        for nm in re.finditer(r"\(add_net\s", body):
            nets.append(tok(body, nm.end())[0])
        out[name] = {"clearance": float(cl.group(1)) if cl else None, "track_width": float(tw.group(1)) if tw else None,
                     "nets": sorted(nets)}
    return out


def pro_classes(p):
    """A .kicad_pro's classes with their nets (netclass_assignments or netclass_patterns)."""
    j = json.loads(rb(p).decode("utf-8-sig"))
    ns = j.get("net_settings") or {}
    out = {c.get("name"): {"clearance": c.get("clearance"), "track_width": c.get("track_width"), "nets": []}
           for c in ns.get("classes") or []}
    for net, cl in (ns.get("netclass_assignments") or {}).items():
        for c in (cl if isinstance(cl, list) else [cl]):
            out.setdefault(c, {"nets": []})["nets"].append(net)
    for pt in ns.get("netclass_patterns") or []:
        out.setdefault(pt.get("netclass"), {"nets": []})["nets"].append(pt.get("pattern"))
    for v in out.values():
        v["nets"] = sorted(v["nets"])
    return out


def clearances(report):
    """Required-clearance values (the first 'x mm' of each description) of a DRC report's clearance violations."""
    rep = json.loads(rb(report).decode("utf-8"))
    c = collections.Counter()
    for v in rep.get("violations", []):
        if v.get("type") == "clearance":
            m = re.search(r"([0-9]+\.[0-9]+)\s*mm", v.get("description", ""))
            c[m.group(1) if m else "?"] += 1
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--board", default=H14)
    ap.add_argument("--k9", default=K9)
    a = ap.parse_args()
    code, work, orig = os.path.abspath(a.code), os.path.abspath(a.work), os.path.abspath(a.board)
    os.makedirs(work)
    sys.path.insert(0, os.path.join(code, "router", "py"))
    sys.path.insert(0, os.path.join(code, "harness"))
    import kpro
    import evaluate
    import signoff
    from kicad_env import KICAD_PY, kicad_env
    log = {"code": code, "board": orig, "board_sha256": hashlib.sha256(rb(orig)).hexdigest(), "steps": []}

    import kicad_step

    def run(cmd, name, reports):
        # through kicad_step.run (JUDGE_MERGED 2.1: a KiCad start outside it is refused by the launch guard; J, 11-17
        # 17:0x, a test changed after it failed: before, subprocess.run, which the guard refused at the first start).
        # rc: 0, or the last attempt's rc when the step failed after its attempts.
        rc, out, err = 0, "", ""
        try:
            with kicad_step.context("FX-OWNPRO", log=os.path.join(work, "kicad_steps.jsonl")):
                out, err = kicad_step.run(name, cmd, reports, env=kicad_env(), timeout=1800)
        except kicad_step.KicadStepError as e:
            tries = (e.record or {}).get("tries") or [{}]
            rc = tries[-1].get("rc") or 1
            err = str(e)
        out, err = out or "", err or ""
        log["steps"].append({"step": name, "cmd": cmd, "rc": rc, "stdout": out[-2000:], "stderr": err[-2000:]})
        return subprocess.CompletedProcess(cmd, rc, out, err)

    # 1. two generations
    gens = {}
    for x in ("own_a", "own_b"):
        os.makedirs(os.path.join(work, x))   # a fresh folder, as the pin tool makes it
        f = os.path.join(work, x, "ref.kicad_pro")   # 5.4's recipe: the ref.kicad_pro the save writes
        p = run([KICAD_PY, os.path.join(code, "harness", "kpro.py"), "own", orig, os.path.join(work, x)], x, [f])
        info = {}
        try:
            info = json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            pass
        named = info.get("ref_kicad_pro")
        ok_name = bool(named) and os.path.normcase(os.path.abspath(named)) == os.path.normcase(f)
        gens[x] = {"rc": p.returncode, "pro": f if os.path.exists(f) and ok_name else None, "info": info}
    ok1 = all(g["rc"] == 0 and g["pro"] for g in gens.values())
    if ok1:
        fa, fb = (kpro.project_text(rb(gens[x]["pro"]))[0] for x in ("own_a", "own_b"))
        ok1 = fa == fb and bool(gens["own_a"]["info"].get("kicad_version"))
    log["generations"] = {x: {"rc": g["rc"], "sha256": hashlib.sha256(rb(g["pro"])).hexdigest() if g["pro"] else None,
                              "info": g["info"]} for x, g in gens.items()}
    case("two generations, byte-equal after the function, version recorded", ok1,
         EXP["kpro.py own in two fresh folders (AUDIT_MERGED 5.4's recipe): both write ref.kicad_pro, byte-equal after the "
             "function (5.4 (1), link 2); KiCad's version line recorded"])
    k9pro = os.path.join(a.k9, os.path.basename(os.path.dirname(orig)), "ref.kicad_pro")
    log["k9_ref_pro"] = {"path": k9pro, "sha256": hashlib.sha256(rb(k9pro)).hexdigest() if os.path.exists(k9pro) else None}
    case("5.4 (3): after the function, byte-equal to the k9 ref.kicad_pro after the function",
         bool(gens["own_a"]["pro"]) and os.path.exists(k9pro)
         and kpro.project_text(rb(gens["own_a"]["pro"]))[0] == kpro.project_text(rb(k9pro))[0],
         EXP["5.4 (3), link 2: the generated ref.kicad_pro through the function is byte-equal to "
             "hardtier_k9\\<board folder>\\ref.kicad_pro through the function"])
    if not gens["own_a"]["pro"]:
        return finish(work, log)

    # 2. classes against the original's net_class blocks
    pc, gc = pcb_classes(orig), pro_classes(gens["own_a"]["pro"])
    diffs = []
    for n, v in pc.items():
        g = gc.get(n)
        if g is None:
            diffs.append("%s missing" % n)
            continue
        for key in ("clearance", "track_width"):
            if g.get(key) is None or abs(float(g[key]) - float(v[key])) > 1e-9:
                diffs.append("%s %s %r vs %r" % (n, key, v[key], g.get(key)))
        if n != "Default" and g["nets"] != v["nets"]:
            diffs.append("%s nets %d vs %d" % (n, len(v["nets"]), len(g["nets"])))
    diffs += ["%s extra" % n for n in gc if n not in pc]
    log["class_differences"] = diffs
    case("classes equal the original's", not diffs and len(pc) > 0,
         EXP["the generated file's net classes equal the original's net_class blocks: names, clearance, track width, and each class's nets"])

    # 3. the sign-off's project file beside a KiCad 9 copy; KiCad's view of its classes
    jd = os.path.join(work, "judge")
    os.makedirs(jd)
    shutil.copyfile(gens["own_a"]["pro"], os.path.join(jd, "own.kicad_pro"))
    dn = os.path.join(work, "drc_new")
    os.makedirs(dn)
    shutil.copyfile(os.path.join(work, "own_a", "ref.kicad_pcb"), os.path.join(dn, "fx.kicad_pcb"))
    try:
        signoff.copy_project(orig, dn, "fx", judge_dir=jd)
    except TypeError as e:
        log["copy_project_error"] = repr(e)
    probe_py = os.path.join(work, "probe.py")
    with open(probe_py, "w", encoding="utf-8") as f:
        f.write(PROBE)
    pj = os.path.join(work, "probe.json")
    run([KICAD_PY, probe_py, os.path.join(dn, "fx.kicad_pcb"), pj, os.path.join(code, "harness")], "probe", [pj])
    ok3 = False
    if os.path.exists(pj) and os.path.exists(os.path.join(dn, "fx.kicad_pro")):
        pr = json.load(open(pj, encoding="utf-8"))
        nets = pr["nets"]
        n_cls = len(pro_classes(os.path.join(dn, "fx.kicad_pro")))
        clr = sorted(set(v[1] for v in nets.values()))
        wrong = [(n, nets.get(n), c) for c, v in pc.items() for n in v["nets"] if n and (nets.get(n) or [None])[0] != c]
        log["probe"] = {"version": pr.get("version"), "classes_in_project": n_cls, "clearances_nm": clr,
                        "nets": len(nets), "wrong_class": wrong[:20], "n_wrong": len(wrong)}
        ok3 = n_cls == len(pc) == 7 and clr == [102000] and not wrong
    case("KiCad sees 7 classes, 0.102 mm, nets in their classes", ok3,
         EXP["KiCad's python, loading a KiCad 9 copy of H14 (no net class inside) beside the project file signoff.copy_project "
             "writes from own.kicad_pro: 7 classes, every clearance 0.102 mm, every net of the original's class lists in its class"])

    # 4, 5. DRCs
    do = os.path.join(work, "drc_orig")
    os.makedirs(do)
    shutil.copyfile(orig, os.path.join(do, "orig.kicad_pcb"))
    dz = os.path.join(work, "drc_none")
    os.makedirs(dz)
    shutil.copyfile(os.path.join(work, "own_a", "ref.kicad_pcb"), os.path.join(dz, "none.kicad_pcb"))
    cnt = {}
    for name, board in (("new", os.path.join(dn, "fx.kicad_pcb")), ("orig", os.path.join(do, "orig.kicad_pcb")),
                        ("none", os.path.join(dz, "none.kicad_pcb"))):
        wdir = os.path.join(os.path.dirname(board), "drc")
        os.makedirs(wdir)
        try:
            r = evaluate.run_drc(board, workdir=wdir, step="drc")
            cnt[name] = clearances(r["report"])
        except Exception as e:  # noqa: BLE001
            log["drc_%s_error" % name] = repr(e)[-600:]
            cnt[name] = None
    log["clearance_values"] = {k: (dict(v) if v is not None else None) for k, v in cnt.items()}

    def required(c):   # the distinct required clearances, as numbers ("0.102" and "0.1020" are one value)
        return sorted({round(float(x), 6) for x in c}) if c and sum(c.values()) > 0 and "?" not in c else None
    # coordinator 23:03: replaces the equal-multiset case after its first run (23:01, H14: 436 against 435, 4 item pairs
    # with other actual distances on the KiCad 9 re-saved geometry, 1 pair more; every one requiring 0.102 mm)
    case("DRC: every clearance violation requires the class clearance; with no project file 0.2 mm",
         [required(cnt.get("new")), required(cnt.get("orig")), required(cnt.get("none"))],
         EXP["kicad-cli DRC: every clearance violation of that copy (beside the pinned file) and of the original KiCad 5 file "
             "requires 0.102 mm, the class clearance, with at least one on each; the copy with no project file requires "
             "0.2 mm on every one (coordinator 23:03; replaces the equal-multiset case after its first run)"])
    case("DRC with no project file differs", cnt.get("none") is not None and cnt.get("orig") is not None and cnt["none"] != cnt["orig"],
         EXP["the same KiCad 9 copy with no project file (the committed code's reading (i)): its multiset differs from the original's"])
    return finish(work, log)


def finish(work, log):
    with open(os.path.join(work, "FX_OWNPRO_KICAD.json"), "w", encoding="utf-8") as f:
        json.dump(dict(log, results=[{"case": n, "ok": ok, "got": repr(g)[:300]} for n, ok, g, _ in RES]), f, indent=1)
    bad = [x for x in RES if not x[1]]
    for name, ok, got, want in RES:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-OWNPRO kicad %s: %d cases, %d failed (work %s)" % ("PASS" if not bad and len(RES) == 6 else "FAIL", len(RES), len(bad), work))
    return 1 if bad or len(RES) != 6 else 0


if __name__ == "__main__":
    sys.exit(main())
