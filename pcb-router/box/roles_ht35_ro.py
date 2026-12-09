"""roles_ht35_ro.py: read-out of the HT-35 ROLES gate (judge repo design/ROLES_HT35_GATE.md section 2, bf97f00; owner G).

  python roles_ht35_ro.py --ri <arm I set> --rm <arm M set> --code <tag dir> --roles-json <LAYERS_MERGED_roles.json>
      --pcbr <pcbr> --out <dir> [--rr-i DIR --rr-m DIR] [--rr-fi DIR] [--rr-fm DIR] [--jobs 8]

Per board, both arms (I = PCBR_ROLES=interim, M = merged):
 2.1 S0 roles, router side (boards/<id>/board.pcbr) and judge side (judge/<id>/board.pcbr): LAYER role tokens, M's
     LCLASS class / step / keep, LBAN rows; M's tokens against LAYERS_MERGED_roles.json; counts against LAYERS_MERGED
     4.1: inner layers I closes and M opens (29 on 13 boards), I-closed signal-typed (83 on 26) of which M keeps planes
     (57: 38 K, 19 R), boards with no routable inner layer (13 -> 4), LBAN rows (1, H37). FILL lines within 2 nm count
     as equal wherever two board files are compared.
 2.2 c3 reference: vias_ref and wl_ref_ll (bench.evaluate_row of the tag, human = bench.human_stats) and wl_ref_trim_mm;
     a board where one moves lists the human copper trimmed differently (judge/<id>/human.routes against
     human_trim.routes, per arm): layer, net, class, length, and the LBAN row(s) whose layer set and classes cover it.
 2.3 routes: every router .routes file after route_gate's `same` filter (SOURCE and time STAT lines dropped, time tokens
     -> T, set dirs -> <SET>); tracks per layer and vias of the final routes (opt.routes, else detail.routes).
 2.4 rows: c1 (unconnected), c2, c3, c5, all4, (a), (b), c3*, vias, WL, time_s, flags; paired W / L of M against I on
     (a), c1 and the unconnected count (strictly fewer is a win); each verdict change split routes / reference / both.
 2.5 `pcbr check` of arm M's board.pcbr with each of arm M's routes files: closed_plane and class_ban per board and file.
     Arm I's routes against arm M's board.pcbr only where the two router-side board.pcbr differ in nothing but LAYER
     role tokens and the merged records (LBOARD LCLASS LSHARE LBAN PROTECT), FILL within 2 nm; else skipped with the
     first differing line. pcbr check takes a routes file made for another board.pcbr with a warning only (rs/src/main.rs
     load_routes), so arm I's routes are read as they are, never copied or edited.
 2.6 rerun lists: rerun_both.ids ((a), c1 or c3* differs between the arms), rerun_I.ids / rerun_M.ids (a flagged row:
     backstop, crash, timeout, error). With --rr-* the reruns are read: held or not.
 Lines G1-G4 and KILL read mechanically (section 3); the independent check and the director decide.
Out: ROLES_HT35.md, ROLES_HT35.json, rerun_*.ids. Read-only on the sets."""
import argparse
import concurrent.futures as cf
import json
import math
import os
import re
import subprocess
import sys

MERGED_KW = ("LBOARD", "LCLASS", "LSHARE", "LBAN", "PROTECT")
STAT_TIME = re.compile(r"^STAT (\S*(seconds|wall)\S*|batch_makespan\S*|batch_critical\S*)( |$)")
TIME_TOK = re.compile(r"\b(seconds|secs|t|t_\w+|wall|wall_s|time|time_s|elapsed|ms)=-?\d+(?:\.\d+)?(?:e-?\d+)?")
NUM = re.compile(r"^-?\d+$")


def rows(d):
    out = {}
    p = os.path.join(d or "", "rows.jsonl")
    if d and os.path.exists(p):
        for ln in open(p, encoding="utf-8"):
            if ln.strip():
                r = json.loads(ln)
                out[r["id"]] = r
    return out


def lines(p):
    try:
        return open(p, encoding="utf-8", errors="replace").read().split("\n")
    except OSError:
        return None


def board_facts(p):
    L = lines(p)
    if L is None:
        return None
    f = {"layers": [], "lclass": {}, "lban": [], "nets": {}, "classes": {}, "crules": []}
    for ln in L:
        t = ln.split()
        if not t:
            continue
        k = t[0]
        if k == "LAYER" and len(t) >= 6:
            f["layers"].append({"i": int(t[1]), "name": t[3], "type": t[4], "role": t[5]})
        elif k == "LCLASS":
            f["lclass"][int(t[1])] = {"class": t[2], "step": t[3], "keep": t[4]}
        elif k == "LBAN":
            f["lban"].append({"k": int(t[1]), "layers": t[2], "classes": t[3], "line": ln.strip()})
        elif k == "NET" and len(t) >= 4:
            f["nets"][int(t[1])] = (t[2], t[3])
        elif k == "CLASS" and len(t) >= 3:
            f["classes"][t[1]] = t[2]
        elif k == "CRULE":
            f["crules"].append(ln.strip()[:200])
    return f


def layerset(s, n):
    if s == "*":
        return set(range(n))
    if s == "-":
        return set()
    out = set()
    for x in s.split(","):
        if "-" in x[1:]:
            a, b = x.split("-", 1)
            out |= set(range(int(a), int(b) + 1))
        elif x:
            out.add(int(x))
    return out


def inner_routable(f):
    n = len(f["layers"])
    return [l["i"] for l in f["layers"] if 0 < l["i"] < n - 1 and l["role"] == "S"]


def fill_eq(a, b):
    ta, tb = a.split(), b.split()
    if len(ta) != len(tb):
        return False
    for x, y in zip(ta, tb):
        if x != y:
            if not (NUM.match(x) and NUM.match(y) and abs(int(x) - int(y)) <= 2):
                return False
    return True


def board_diff_roles_only(pa, pb):
    """None when the two board.pcbr differ only in LAYER role tokens and the merged records (FILL within 2 nm),
    else the first differing pair of lines."""
    A, B = lines(pa), lines(pb)
    if A is None or B is None:
        return "board missing"

    def norm(L):
        out = []
        for ln in L:
            t = ln.split()
            if not t or t[0] in MERGED_KW:
                continue
            out.append(" ".join(t[:-1]) if t[0] == "LAYER" else ln)
        return out
    A, B = norm(A), norm(B)
    if len(A) != len(B):
        return "line counts %d / %d (after dropping the merged records)" % (len(A), len(B))
    for x, y in zip(A, B):
        if x != y and not (x.startswith("FILL") and y.startswith("FILL") and fill_eq(x, y)):
            return "%s || %s" % (x[:120], y[:120])
    return None


def norm_routes(p, subs):
    t = open(p, "rb").read().decode("utf-8", "replace")
    for a, b in subs:
        t = t.replace(a, b)
    return [TIME_TOK.sub(lambda m: m.group(1) + "=T", ln) if ln.startswith("STAT ") else ln
            for ln in t.split("\n") if not (ln.startswith("SOURCE ") or STAT_TIME.match(ln))]


def route_files(wd):
    try:
        return sorted(n for n in os.listdir(wd) if n.endswith(".routes") and not n.startswith("human"))
    except OSError:
        return []


def tracks(p):
    T = {}
    for ln in lines(p) or []:
        if ln.startswith("T "):
            t = ln.split()
            T[ln.strip()] = (int(t[1]), int(t[2]), math.hypot(int(t[8]) - int(t[6]), int(t[9]) - int(t[7])) / 1e6)
    return T


def per_layer(p):
    c, v = {}, 0
    for ln in lines(p) or []:
        if ln.startswith("T "):
            l = int(ln.split()[2])
            c[l] = c.get(l, 0) + 1
        elif ln.startswith("V "):
            v += 1
    return c, v


def backstop(r, wd):
    s = set((r or {}).get("backstop") or [])
    if (r or {}).get("s3_backstop"):
        s.add("S3")
    if (r or {}).get("s5_backstop"):
        s.add("S5")
    for n in route_files(wd):
        for ln in lines(os.path.join(wd, n)) or []:
            if ln.startswith("STAT backstop "):
                v = ln.split()
                if len(v) > 2 and v[2] not in ("0", "0.0"):
                    s.add(n)
    return sorted(s)


def verdict(B, l0, r, wd):
    if not r:
        return None
    e = B.evaluate_row(r, human=B.human_stats(wd) or {})
    bs = backstop(r, wd)
    a = bool(e.get("all4")) and not bs and not r.get("crash")
    vh, wh = e.get("vias_ref"), e.get("wl_ref_ll")
    b = a and None not in (r.get("vias"), vh, e.get("wl"), wh) and r["vias"] < vh and e["wl"] < wh
    v = {k: bool(e.get(k)) for k in ("c1", "c2", "c3", "c5", "all4")}
    v.update(a=a, b=bool(b), c3s=v["c1"] and v["c2"] and v["c3"], unconnected=r.get("unconnected"), vias=r.get("vias"),
             wl=e.get("wl"), time_s=r.get("time_s"), vias_ref=vh, wl_ref_ll=wh, wl_ref_trim_mm=r.get("wl_ref_trim_mm"),
             flags={"backstop": bs, "crash": bool(r.get("crash")), "timeout": bool(r.get("bench_timed_out")),
                    "error": (str(r.get("error"))[:160] if r.get("error") else None)})
    v["flagged"] = bool(bs or r.get("crash") or r.get("bench_timed_out") or r.get("error"))
    return v


def check_counts(pcbr, board, routes):
    try:
        p = subprocess.run([pcbr, "check", board, routes], capture_output=True, text=True, timeout=900,
                           env=dict(os.environ, OMP_NUM_THREADS="1", RAYON_NUM_THREADS="1"))
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}
    rep = (p.stdout or "") + "\n"
    c = {"closed_plane": 0, "class_ban": 0, "viol": 0}
    for ln in rep.split("\n"):
        if ln.startswith("VIOL "):
            c["viol"] += 1
            rel = ln.split()[1]
            if rel in c:
                c[rel] += 1
    c["rc"] = p.returncode
    c["warn"] = "another board.pcbr" in (p.stderr or "")
    return c


def main(argv=None):
    ap = argparse.ArgumentParser()
    for k in ("--ri", "--rm", "--code", "--roles-json", "--pcbr", "--out"):
        ap.add_argument(k, required=True)
    for k in ("--rr-i", "--rr-m", "--rr-fi", "--rr-fm"):
        ap.add_argument(k)
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench as B
    os.makedirs(a.out, exist_ok=True)
    RI, RM = rows(a.ri), rows(a.rm)
    ref_roles = json.load(open(a.roles_json, encoding="utf-8"))
    ids = sorted(set(RI) | set(RM))
    subs = [(a.ri, "<SET>"), (a.rm, "<SET>")]
    res, md = {}, []
    cnt = {"opened": [], "closed_signal_I": [], "stay": [], "stay_K": 0, "stay_R": 0, "noroute_I": [], "noroute_M": [],
           "lban": [], "ref_mismatch": [], "side_mismatch": []}
    checks = []
    for i in ids:
        wI, wM = os.path.join(a.ri, "boards", i), os.path.join(a.rm, "boards", i)
        jI, jM = os.path.join(a.ri, "judge", i), os.path.join(a.rm, "judge", i)
        e = {"id": i}
        fI, fM = board_facts(os.path.join(wI, "board.pcbr")), board_facts(os.path.join(wM, "board.pcbr"))
        gI, gM = board_facts(os.path.join(jI, "board.pcbr")), board_facts(os.path.join(jM, "board.pcbr"))
        h = i.split("_")[0]
        if fI and fM:
            n = len(fM["layers"])
            lay = []
            for lm in fM["layers"]:
                li = next((x for x in fI["layers"] if x["i"] == lm["i"]), {})
                lc = fM["lclass"].get(lm["i"], {})
                rj = next((x for x in (ref_roles.get(h) or {}).get("layers", []) if x["i"] == lm["i"]), None)
                jc = None if not rj else ("S" if rj.get("class") is None else str(rj["class"]).split("+")[0][:2].rstrip("0123456789") or str(rj["class"]))
                ok_ref = rj is not None and rj.get("role") == lm["role"]
                lay.append({"i": lm["i"], "name": lm["name"], "type": lm["type"], "I": li.get("role"), "M": lm["role"],
                            "class": lc.get("class"), "step": lc.get("step"), "keep": lc.get("keep"),
                            "ref_role": rj and rj.get("role"), "ref_class": rj and rj.get("class"), "ref_ok": ok_ref})
                if not ok_ref:
                    cnt["ref_mismatch"].append("%s %s M %s ref %s" % (h, lm["name"], lm["role"], rj and rj.get("role")))
                inner = 0 < lm["i"] < n - 1
                if inner and li.get("role") == "P" and lm["role"] == "S":
                    cnt["opened"].append((h, lm["name"]))
                if inner and li.get("role") == "P" and lm["type"] == "signal":
                    cnt["closed_signal_I"].append((h, lm["name"]))
                    if lm["role"] == "P":
                        cnt["stay"].append((h, lm["name"]))
                        cc = lc.get("class") or ""
                        cnt["stay_K"] += cc == "K"
                        cnt["stay_R"] += cc.startswith("R")
            e["layers"] = lay
            if not inner_routable(fI):
                cnt["noroute_I"].append(h)
            if not inner_routable(fM):
                cnt["noroute_M"].append(h)
            cnt["lban"] += ["%s %s" % (h, b["line"]) for b in fM["lban"]]
            for side, (x, y) in (("I", (fI, gI)), ("M", (fM, gM))):
                if x and y and [l["role"] for l in x["layers"]] != [l["role"] for l in y["layers"]]:
                    cnt["side_mismatch"].append("%s arm %s: router %s judge %s" % (h, side, "".join(l["role"] for l in x["layers"]),
                                                                                 "".join(l["role"] for l in y["layers"])))
        vI, vM = verdict(B, None, RI.get(i), wI), verdict(B, None, RM.get(i), wM)
        e["I"], e["M"] = vI, vM
        ref_moved = bool(vI and vM and any(
            (vI[k] is None) != (vM[k] is None) or (vI[k] is not None and abs(float(vI[k]) - float(vM[k])) > 1e-6)
            for k in ("vias_ref", "wl_ref_ll", "wl_ref_trim_mm")))
        e["ref_moved"] = ref_moved
        if ref_moved:
            tI = tracks(os.path.join(jI, "human.routes"))
            trI = set(tI) - set(tracks(os.path.join(jI, "human_trim.routes")))
            tM = tracks(os.path.join(jM, "human.routes"))
            trM = set(tM) - set(tracks(os.path.join(jM, "human_trim.routes")))
            only_m, only_i = sorted(trM - trI), sorted(trI - trM)
            items, unexpl = [], 0
            for ln in only_m:
                net, lay_, mm = tM[ln]
                nm, cid = (gM or {}).get("nets", {}).get(net, ("?", "?"))
                nl = len((gM or {}).get("layers", [])) or 1
                bans = [b for b in (gM or {}).get("lban", []) if lay_ in layerset(b["layers"], nl) and str(cid) in b["classes"].split(",")]
                lname = next((l["name"] for l in (gM or {}).get("layers", []) if l["i"] == lay_), str(lay_))
                items.append({"layer": lname, "net": nm, "class": (gM or {}).get("classes", {}).get(str(cid), cid), "mm": round(mm, 3),
                              "lban": [b["line"] for b in bans], "crule": [(gM or {})["crules"][b["k"]] if b["k"] < len((gM or {}).get("crules", [])) else None for b in bans]})
                unexpl += not bans
            e["trim"] = {"only_M": items, "only_I_count": len(only_i), "only_I_mm": round(sum(tI[x][2] for x in only_i), 3),
                         "unexplained": unexpl + (0 if only_m else 1)}
        rmv = []
        for n_ in sorted(set(route_files(wI)) | set(route_files(wM))):
            pi, pm = os.path.join(wI, n_), os.path.join(wM, n_)
            same = os.path.exists(pi) and os.path.exists(pm) and norm_routes(pi, subs) == norm_routes(pm, subs)
            rmv.append((n_, same))
            if os.path.exists(pm):
                checks.append((i, "M", n_, os.path.join(wM, "board.pcbr"), pm))
        e["routes"] = rmv
        e["routes_moved"] = any(not s for _, s in rmv)
        fin = lambda w: os.path.join(w, "opt.routes") if os.path.exists(os.path.join(w, "opt.routes")) else os.path.join(w, "detail.routes")  # noqa: E731
        e["per_layer"] = {"I": per_layer(fin(wI)), "M": per_layer(fin(wM))}
        bd = board_diff_roles_only(os.path.join(wI, "board.pcbr"), os.path.join(wM, "board.pcbr"))
        e["board_diff_beyond_roles"] = bd
        if bd is None:
            for n_ in route_files(wI):
                checks.append((i, "I_on_Mboard", n_, os.path.join(wM, "board.pcbr"), os.path.join(wI, n_)))
        res[i] = e
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        futs = {ex.submit(check_counts, a.pcbr, b, r): (i, arm, n_) for i, arm, n_, b, r in checks}
        for fu in cf.as_completed(futs):
            i, arm, n_ = futs[fu]
            res[i].setdefault("check", {}).setdefault(arm, {})[n_] = fu.result()
    # paired lines
    W = {k: 0 for k in ("a", "c1", "unc")}
    L = dict(W)
    both, fI_, fM_, changes = [], [], [], []
    for i, e in res.items():
        vI, vM = e.get("I"), e.get("M")
        if not (vI and vM):
            continue
        for k in ("a", "c1"):
            W[k] += vM[k] and not vI[k]
            L[k] += vI[k] and not vM[k]
        ui, um = vI["unconnected"], vM["unconnected"]
        if ui is not None and um is not None:
            W["unc"] += um < ui
            L["unc"] += um > ui
        if any(vI[k] != vM[k] for k in ("a", "c1", "c3s")):
            both.append(i)
        ch = [k for k in ("c1", "c2", "c3", "c5", "all4", "a", "b", "c3s") if vI[k] != vM[k]]
        if ch:
            changes.append((i, ch, "both" if e["routes_moved"] and e["ref_moved"] else "routes" if e["routes_moved"] else
                            "reference" if e["ref_moved"] else "neither"))
        if vI["flagged"]:
            fI_.append(i)
        if vM["flagged"]:
            fM_.append(i)
    for n_, L_ in (("rerun_both.ids", both), ("rerun_I.ids", fI_), ("rerun_M.ids", fM_)):
        open(os.path.join(a.out, n_), "w", encoding="utf-8", newline="\n").write("".join(x + "\n" for x in L_))
    # reruns read
    held = {}
    if a.rr_i or a.rr_m or a.rr_fi or a.rr_fm:
        rI, rM, rfI, rfM = rows(a.rr_i), rows(a.rr_m), rows(a.rr_fi), rows(a.rr_fm)
        for i in both:
            x = verdict(B, None, rI.get(i), os.path.join(a.rr_i or "", "boards", i))
            y = verdict(B, None, rM.get(i), os.path.join(a.rr_m or "", "boards", i))
            o = [res[i]["I"][k] != res[i]["M"][k] for k in ("a", "c1", "c3s")]
            held[i] = {"kind": "verdict differs", "held": bool(x and y and [x[k] != y[k] for k in ("a", "c1", "c3s")] == o and
                                                              all(x[k] == res[i]["I"][k] and y[k] == res[i]["M"][k] for k in ("a", "c1", "c3s"))),
                       "rerun_I": x and {k: x[k] for k in ("a", "c1", "c3s", "flagged")}, "rerun_M": y and {k: y[k] for k in ("a", "c1", "c3s", "flagged")}}
        for arm, L_, R_, d in (("I", fI_, rfI, a.rr_fi), ("M", fM_, rfM, a.rr_fm)):
            for i in L_:
                x = verdict(B, None, R_.get(i), os.path.join(d or "", "boards", i))
                held["%s:%s" % (arm, i)] = {"kind": "flagged on arm %s" % arm, "held": bool(x and x["flagged"]), "rerun": x and x["flags"]}
    # lines
    newfail = [i for i, e in res.items() if e.get("M") and e.get("I") and e["M"]["flagged"] and not e["I"]["flagged"]
               and held.get("M:%s" % i, {"held": True})["held"]]
    conflicts = {i: {n_: (c.get("closed_plane"), c.get("class_ban")) for n_, c in e.get("check", {}).get("M", {}).items()
                     if c.get("closed_plane") or c.get("class_ban")} for i, e in res.items()}
    conflicts = {k: v for k, v in conflicts.items() if v}
    unexpl = [i for i, e in res.items() if e.get("ref_moved") and e.get("trim", {}).get("unexplained")]
    kill_wl = {k: (W[k] - L[k] <= -2 * math.sqrt(W[k] + L[k])) if (W[k] + L[k]) else False for k in W}
    g = {"G1 no new failure": not newfail, "G2 no conflict left": not conflicts, "G3 every reference move explained": not unexpl,
         "G4 not worse": all(L[k] <= W[k] for k in W)}
    kill = bool(conflicts) or bool(newfail) or bool(unexpl) or any(kill_wl.values())
    reading = "GO (mechanical)" if all(g.values()) else "KILL (mechanical)" if kill else "Between (mechanical)"
    out = {"lines": g, "kill_wl": kill_wl, "W": W, "L": L, "reading": reading, "new_failures": newfail, "conflicts": conflicts,
           "unexplained_ref_moves": unexpl, "rerun_both": both, "rerun_I": fI_, "rerun_M": fM_, "held": held, "changes": changes,
           "counts": {k: (v if isinstance(v, int) else len(v)) for k, v in cnt.items()},
           "count_lists": {k: v for k, v in cnt.items() if not isinstance(v, int)}, "boards": res}
    json.dump(out, open(os.path.join(a.out, "ROLES_HT35.json"), "w", encoding="utf-8"), indent=1, default=str)
    c = out["counts"]
    md += ["# HT-35 ROLES gate read-out (design/ROLES_HT35_GATE.md; arm I = interim, arm M = merged)", "",
           "Labels: arm I rows \"fully automatic, interim layer roles\"; arm M rows \"merged layer roles, gate run\".", "",
           "I = %s (%d rows); M = %s (%d rows); code %s" % (a.ri, len(RI), a.rm, len(RM), a.code), "",
           "## Lines (mechanical reading; the independent check and the director decide)", ""]
    md += ["- %s: **%s**" % (k, "PASS" if v else "FAIL") for k, v in g.items()]
    md += ["- paired M vs I: (a) W %d L %d; c1 W %d L %d; unconnected W %d L %d; KILL by W - L <= -2 sqrt(W + L): %s" % (
        W["a"], L["a"], W["c1"], L["c1"], W["unc"], L["unc"], kill_wl), "- reading: **%s**" % reading,
        "- new failures on M (after the reruns): %s; conflicts in M's routes: %s; unexplained reference moves: %s" % (newfail, conflicts, unexpl), "",
        "## 2.1 S0 roles against LAYERS_MERGED 4.1", "",
        "- inner layers I closes and M opens: %d on %d boards (4.1: 29 on 13)" % (c["opened"], len({x[0] for x in cnt["opened"]})),
        "- I-closed inner layers typed signal: %d on %d boards (4.1: 83 on 26); of them planes under M: %d, K %d, R %d (4.1: 57, 38 / 19)" % (
            c["closed_signal_I"], len({x[0] for x in cnt["closed_signal_I"]}), c["stay"], cnt["stay_K"], cnt["stay_R"]),
        "- boards with no routable inner layer: I %d %s; M %d %s (4.1: 13 -> 4, H25 H31 H32 H38)" % (
            c["noroute_I"], sorted(cnt["noroute_I"]), c["noroute_M"], sorted(cnt["noroute_M"])),
        "- LBAN rows: %d %s (4.1: 1, H37)" % (c["lban"], cnt["lban"][:5]),
        "- M's role tokens against LAYERS_MERGED_roles.json: %d mismatches %s" % (c["ref_mismatch"], cnt["ref_mismatch"][:20]),
        "- router side against judge side (role strings): %d differ %s" % (c["side_mismatch"], cnt["side_mismatch"][:10]), "",
        "## Per board", "",
        "| board | I a / c1 / c3* / unc | M a / c1 / c3* / unc | routes moved | ref moved | M conflicts (cp / cb, final) | I routes on M board (cp / cb) | flags I / M |",
        "|---|---|---|---|---|---|---|---|"]
    for i in ids:
        e = res[i]
        vI, vM = e.get("I") or {}, e.get("M") or {}
        f = lambda v: "%s / %s / %s / %s" % tuple("y" if v.get(k) is True else "-" if v.get(k) is False else v.get(k) for k in ("a", "c1", "c3s", "unconnected")) if v else "missing"  # noqa: E731
        ck = e.get("check", {})
        fn = "opt.routes" if "opt.routes" in ck.get("M", {}) else "detail.routes"
        mc, ic = ck.get("M", {}).get(fn, {}), ck.get("I_on_Mboard", {}).get(fn)
        md.append("| %s | %s | %s | %s | %s | %s / %s | %s | %s / %s |" % (
            i[:30], f(vI), f(vM), "yes" if e.get("routes_moved") else "no", "yes" if e.get("ref_moved") else "no",
            mc.get("closed_plane"), mc.get("class_ban"), ("%s / %s" % (ic.get("closed_plane"), ic.get("class_ban"))) if ic else
            ("skipped: " + str(e.get("board_diff_beyond_roles"))[:60]), "y" if vI.get("flagged") else "-", "y" if vM.get("flagged") else "-"))
    md += ["", "Arm I's routes on arm M's board.pcbr: read with pcbr check as they are (SOURCE warning only), only where the "
           "two board.pcbr differ in nothing but LAYER role tokens and the merged records (FILL within 2 nm).", "",
           "## Verdict changes (split)", ""] + ["- %s: %s (%s)" % (i[:30], ",".join(ch), how) for i, ch, how in changes]
    md += ["", "## Reference moves (2.2)", ""]
    for i, e in res.items():
        if e.get("ref_moved"):
            vI, vM = e["I"], e["M"]
            md.append("- %s: vias_ref %s -> %s, wl_ref_ll %s -> %s, wl_ref_trim_mm %s -> %s; trimmed only under M %d, unexplained %d; "
                      "trimmed only under I %d (%.1f mm)" % (i[:30], vI["vias_ref"], vM["vias_ref"], vI["wl_ref_ll"], vM["wl_ref_ll"],
                                                           vI["wl_ref_trim_mm"], vM["wl_ref_trim_mm"], len(e["trim"]["only_M"]),
                                                           e["trim"]["unexplained"], e["trim"]["only_I_count"], e["trim"]["only_I_mm"]))
            md += ["  - %s %s %s %.3f mm, LBAN %s" % (t["layer"], t["net"], t["class"], t["mm"], t["lban"] or "NONE") for t in e["trim"]["only_M"][:30]]
    md += ["", "## Reruns", "", "- both arms ((a), c1 or c3* differs): %s" % both, "- flagged, arm I: %s; arm M: %s" % (fI_, fM_)]
    md += ["- %s: %s" % (k, "held" if v["held"] else "did not hold") for k, v in held.items()]
    open(os.path.join(a.out, "ROLES_HT35.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
