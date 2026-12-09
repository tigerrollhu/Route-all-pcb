"""DRC-only equivalence of two KiCad 9.0.8 builds (PC MSVC vs box gcc), owner: G.

  python drc_equiv.py run     <list.json> <outdir>
  python drc_equiv.py compare <outdir A> <outdir B> [--md FILE]

list.json: [{"id": .., "pcb": <board>, "pro": <.kicad_pro or null>, "dru": <rule file or null>}, ..]
(Windows paths are mapped to this machine's data root by router/py/plat.py.)
Per board, in <outdir>/<id>/:
  saved/board.kicad_pcb  (+ board.kicad_pro, board.kicad_dru): the judge's DRC, harness evaluate.run_drc
                         (kicad-cli pcb drc --format json --severity-all --units mm --all-track-errors),
                         zone fills as saved
  refill/board.kicad_pcb harness kboard.py refill (pcbnew ZONE_FILLER, the refill of the pipeline and of
                         judge_hard), then the same DRC
  result.json            per stage: counts per severity:type, unconnected, every violation as
                         (severity, type, sorted item uuids) and its description, sha256 of each zone's
                         fill (its filled_polygon blocks) and of the whole board file
compare: per board and stage, the per-type counts, the violation (severity, type, uuids) multisets, the
unconnected entries per net, the zone fills and the descriptions (KiCad's language included) must be
identical. Not compared, because they differ between two runs on one machine: the item subset of a
type kicad-cli capped (>= 199 items) and which two items an unconnected entry names. Board-file bytes
are listed (SaveBoard's footprint order and TrueType render caches differ between builds / fonts).
"""
import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HARNESS = os.path.join(ROOT, "harness")
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
sys.path.insert(0, HARNESS)
import plat  # noqa: E402


def _block_end(t, i):
    """index after the s-expression that starts at t[i] == '('"""
    depth, n, q = 0, len(t), False
    while i < n:
        c = t[i]
        if q:
            if c == "\\":
                i += 1
            elif c == '"':
                q = False
        elif c == '"':
            q = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def zone_fills(path):
    """{zone uuid: sha256 of its filled_polygon blocks} (order of zones kept in the key list)."""
    t = open(path, encoding="utf-8", errors="replace").read()
    out = {}
    for m in re.finditer(r"\n\s*\(zone[\s\n]", t):
        s = m.start() + t[m.start():].index("(")
        e = _block_end(t, s)
        z = t[s:e]
        u = re.search(r'\(uuid "?([0-9a-fA-F-]+)"?\)', z)
        key = u.group(1) if u else "noid@%d" % s
        h = hashlib.sha256()
        for f in re.finditer(r"\(filled_polygon[\s\n]", z):
            fe = _block_end(z, f.start())
            h.update(re.sub(r"\s+", " ", z[f.start():fe]).encode())
        out[key] = h.hexdigest()[:16]
    return out


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ln in f:
            h.update(ln.rstrip(b"\r\n") + b"\n")
    return h.hexdigest()[:16]


def drc(board, wd):
    import evaluate
    t0 = time.time()
    d = evaluate.run_drc(board, workdir=wd)
    with open(d["report"], encoding="utf-8") as f:
        rep = json.load(f)
    viol = []

    def nets(v):
        return sorted({n for it in v.get("items", []) for n in NETS.findall(it.get("description", ""))})
    for v in rep.get("violations", []):
        viol.append([v.get("severity", ""), v.get("type", ""), sorted(it.get("uuid", "") for it in v.get("items", [])),
                     v.get("description", ""), nets(v)])
    for v in rep.get("unconnected_items", []):
        viol.append([v.get("severity", ""), "unconnected:" + v.get("type", ""),
                     sorted(it.get("uuid", "") for it in v.get("items", [])), v.get("description", ""), nets(v)])
    return {"by_type": d["by_type"], "unconnected": d["unconnected"], "errors": d["drc_errors"],
            "warnings": d["drc_warnings"], "violations": viol, "drc_s": round(time.time() - t0, 1),
            "kicad_version": rep.get("kicad_version"), "zones": zone_fills(board), "board_sha": file_sha(board)}


def setup(src_pcb, pro, dru, wd):
    os.makedirs(wd, exist_ok=True)
    dst = os.path.join(wd, "board.kicad_pcb")
    shutil.copyfile(src_pcb, dst)
    stem = os.path.splitext(src_pcb)[0]
    pro = pro or (stem + ".kicad_pro" if os.path.exists(stem + ".kicad_pro") else None)
    dru = dru or (stem + ".kicad_dru" if os.path.exists(stem + ".kicad_dru") else None)
    if pro:
        shutil.copyfile(pro, os.path.join(wd, "board.kicad_pro"))
    if dru:
        shutil.copyfile(dru, os.path.join(wd, "board.kicad_dru"))
    return dst, pro, dru


def cmd_run(list_json, outdir):
    from kicad_env import KICAD_PY, kicad_env
    with open(list_json, encoding="utf-8") as f:
        boards = json.load(f)
    for b in boards:
        bid = b["id"]
        od = os.path.join(outdir, bid)
        res = {"id": bid, "host": plat.IS_WIN and "windows" or "posix"}
        src = plat.map_path(b["pcb"])
        board, pro, dru = setup(src, plat.map_path(b.get("pro")), plat.map_path(b.get("dru")),
                                os.path.join(od, "saved"))
        res["inputs"] = {"pcb": src, "pro": pro, "dru": dru, "pcb_sha": file_sha(src)}
        res["saved"] = drc(board, os.path.join(od, "saved", "drc"))
        rboard, _, _ = setup(src, pro, dru, os.path.join(od, "refill"))
        t0 = time.time()
        p = subprocess.run([KICAD_PY, os.path.join(HARNESS, "kboard.py"), "refill", rboard, rboard],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=kicad_env())
        res["refill_rc"] = p.returncode
        res["refill_s"] = round(time.time() - t0, 1)
        res["refill_out"] = (p.stdout or "")[-300:]
        if p.returncode != 0:
            res["refill_err"] = (p.stderr or "")[-800:]
        else:
            res["refill"] = drc(rboard, os.path.join(od, "refill", "drc"))
        with open(os.path.join(od, "result.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        s = res["saved"]
        r = res.get("refill") or {}
        print(json.dumps({"id": bid, "saved_err": s["errors"], "saved_unc": s["unconnected"], "zones": len(s["zones"]),
                          "refill_rc": res["refill_rc"], "refill_err": r.get("errors"), "drc_s": s["drc_s"],
                          "refill_s": res["refill_s"]}), flush=True)
    return 0


NETS = re.compile(r"\[([^\[\]]+)\]")


def _vkey(v):
    """violation identity: its items' uuids; for an unconnected entry its net(s), since which two items
    of the two islands KiCad names varies between runs on one machine (drc_repeat, H24)"""
    if v[1].startswith("unconnected:"):
        return (v[0], v[1], tuple(v[4] if len(v) > 4 else []))
    return (v[0], v[1], tuple(v[2]))


CAP = 199  # kicad-cli stops reporting a type near 200 items; which ones it keeps varies run to run


def cmp_stage(a, b):
    """Capped types (>= CAP items on either side) are listed, not compared: kicad-cli's per-type limit
    is checked by its DRC threads, so the reported subset (and count, 200-203) differs between two
    runs on one machine (drc_repeat: H24 hole_clearance 202 / 200 / 202 / 200)."""
    keys = set(a["by_type"]) | set(b["by_type"])
    capped = sorted(k for k in keys if max(a["by_type"].get(k, 0), b["by_type"].get(k, 0)) >= CAP)
    capset = {k.split(":", 1)[1] for k in capped}
    out = {"capped_types": {k: [a["by_type"].get(k, 0), b["by_type"].get(k, 0)] for k in capped}}
    out["by_type_equal"] = all(a["by_type"].get(k, 0) == b["by_type"].get(k, 0) for k in keys if k not in capped)
    out["unconnected"] = [a["unconnected"], b["unconnected"]]
    if not out["by_type_equal"]:
        out["by_type_diff"] = {k: [a["by_type"].get(k, 0), b["by_type"].get(k, 0)] for k in sorted(keys)
                               if k not in capped and a["by_type"].get(k, 0) != b["by_type"].get(k, 0)}
    ca = collections.Counter(_vkey(v) for v in a["violations"] if v[1] not in capset)
    cb = collections.Counter(_vkey(v) for v in b["violations"] if v[1] not in capset)
    out["violations"] = [sum(ca.values()), sum(cb.values())]
    out["uuid_sets_equal"] = ca == cb
    if ca != cb:
        out["only_a"] = [list(k) for k in list((ca - cb).elements())[:6]]
        out["only_b"] = [list(k) for k in list((cb - ca).elements())[:6]]
    da = collections.Counter((_vkey(v), v[3]) for v in a["violations"] if v[1] not in capset
                             and not v[1].startswith("unconnected:"))
    db = collections.Counter((_vkey(v), v[3]) for v in b["violations"] if v[1] not in capset
                             and not v[1].startswith("unconnected:"))
    out["descriptions_equal"] = da == db
    if da != db:
        out["desc_only_a"] = [x[1] for x in list((da - db).elements())[:4]]
        out["desc_only_b"] = [x[1] for x in list((db - da).elements())[:4]]
    za, zb = a["zones"], b["zones"]
    out["zones"] = len(za)
    out["zone_fills_equal"] = za == zb
    if za != zb:
        out["zones_differ"] = sorted(k for k in set(za) | set(zb) if za.get(k) != zb.get(k))[:20]
        out["zones_differ_n"] = sum(1 for k in set(za) | set(zb) if za.get(k) != zb.get(k))
    out["board_file_equal"] = a["board_sha"] == b["board_sha"]
    out["kicad"] = [a.get("kicad_version"), b.get("kicad_version")]
    out["pass"] = out["by_type_equal"] and out["uuid_sets_equal"] and out["zone_fills_equal"] and \
        a["unconnected"] == b["unconnected"] and out["descriptions_equal"]
    return out


def cmd_compare(da, db, md=None):
    ids = sorted(set(os.listdir(da)) & set(os.listdir(db)))
    rep, ok_all = {}, True
    lines = ["| board | stage | errors | unconnected | per-type counts | violation uuids | zone fills | descriptions | board file | capped types (not compared) | verdict |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for bid in ids:
        pa, pb = os.path.join(da, bid, "result.json"), os.path.join(db, bid, "result.json")
        if not (os.path.exists(pa) and os.path.exists(pb)):
            continue
        a = json.load(open(pa, encoding="utf-8"))
        b = json.load(open(pb, encoding="utf-8"))
        r = {"inputs_equal": a["inputs"]["pcb_sha"] == b["inputs"]["pcb_sha"]}
        for st in ("saved", "refill"):
            if st in a and st in b:
                r[st] = c = cmp_stage(a[st], b[st])
                ok_all &= c["pass"] and r["inputs_equal"]
                yn = lambda x: "same" if x else "DIFF"  # noqa: E731
                capt = ", ".join("%s %d/%d" % (k, x, y) for k, (x, y) in c["capped_types"].items()) or "-"
                lines.append("| %s | %s | %d / %d | %d / %d | %s | %s | %s (%d zones) | %s | %s | %s | %s |" % (
                    bid, st, a[st]["errors"], b[st]["errors"], a[st]["unconnected"], b[st]["unconnected"],
                    yn(c["by_type_equal"]), yn(c["uuid_sets_equal"]), yn(c["zone_fills_equal"]), c["zones"],
                    yn(c["descriptions_equal"]), yn(c["board_file_equal"]), capt, "PASS" if c["pass"] else "FAIL"))
            else:
                r[st] = {"missing": [st in a, st in b]}
                ok_all = False
                lines.append("| %s | %s | missing | | | | | | | | FAIL |" % (bid, st))
        rep[bid] = r
    print(json.dumps(rep, indent=1))
    verdict = "DRC EQUIV %s (%d boards)" % ("PASS" if ok_all and rep else "FAIL", len(rep))
    print(verdict)
    if md:
        with open(md, "w", encoding="utf-8") as f:
            f.write("# DRC equivalence: %s vs %s\n\n%s\n\n" % (da, db, verdict) + "\n".join(lines) + "\n")
    return 0 if ok_all and rep else 1


def main(argv):
    if len(argv) >= 3 and argv[0] == "run":
        return cmd_run(argv[1], argv[2])
    if len(argv) >= 3 and argv[0] == "compare":
        md = argv[argv.index("--md") + 1] if "--md" in argv else None
        return cmd_compare(argv[1], argv[2], md)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
