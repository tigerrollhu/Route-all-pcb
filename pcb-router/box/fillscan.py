"""Fill-less scan (owner G; coordinator 11-15, after H02's fill step segfaulted in 3 of 12 S0 runs at e8afcb3 and the
base arm alike). For every board*.pcbr kept under the given run dirs: the ZONE / ZPOLY / FILL / THERMAL record counts
(FORMAT.md 1.11 and CU T), END present, and where kept the S0 rc / ok (pipeline.json stages S0, S0j) and any
stderr file of the board naming a segfault. Flags:
  A  zones declared (ZONE > 0) and 0 FILL records
  B  fewer FILL (or THERMAL) records than a sibling run: the same board, the same file at the same place
     (work dir / judge dir / judge_x side copy), the same S0 code tag; the deficit is given
  T  no END line (file cut short)
Siblings on another code tag are compared too and listed apart (code changes may change fills).
A flagged work-dir board.pcbr / board_neck.pcbr / board_v.pcbr of a set that has a row in rows.jsonl reached routing:
that row is listed as invalid. A flagged judge-side file is listed with its row (the judge input).

  python3 fillscan.py <out dir> <group>=<dir> ...
"""
import collections
import json
import os
import re
import sys
import time

SEG = re.compile(r"segmentation fault|sigsegv|core dumped|signal 11|returned -11|rc[=: ]+-11", re.I)
KINDS = ("ZONE", "ZPOLY", "FILL", "THERMAL")


def counts(p):
    c = collections.Counter()
    last = ""
    zones_by_layer = 0
    with open(p, "rb") as f:
        for ln in f:
            t = ln.split(b" ", 1)[0].strip()
            if t:
                last = t
            if t in (b"ZONE", b"ZPOLY", b"FILL", b"THERMAL"):
                c[t.decode()] += 1
            elif t == b"CU" and ln[3:5] == b"Z ":
                c["CU_Z"] += 1   # FORMAT.md 1.x item 11: zone fill as saved on the board (calibration exporters only)
    return {k: c.get(k, 0) for k in KINDS + ("CU_Z",)}, last == b"END", os.path.getsize(p)


def place_of(rel):
    """(id, place, file) from a path relative to a group dir."""
    parts = rel.split("/")
    fn = parts[-1]
    if "boards" in parts:
        i = parts.index("boards")
        return parts[i + 1], "work/" + "/".join(parts[i + 2:-1]), fn
    if "judge" in parts:
        i = parts.index("judge")
        return parts[i + 1], "judge/" + "/".join(parts[i + 2:-1]), fn
    return (parts[-2] if len(parts) > 1 else "-"), "/".join(parts[:-2]), fn


def code_of(gdir):
    sj = os.path.join(gdir, "set.json")
    if os.path.exists(sj):
        try:
            d = json.load(open(sj, encoding="utf-8"))
            return d.get("tag") or os.path.basename(d.get("code") or "") or "?"
        except ValueError:
            pass
    m = re.search(r"([0-9a-f]{7})", os.path.basename(gdir))
    return m.group(1) if m else "?"


def main(argv):
    out = os.path.abspath(argv[1])
    os.makedirs(out, exist_ok=True)
    specs = [a.split("=", 2) for a in argv[2:]]   # <group>=<dir>[=<code tag>]
    groups = [(s[0], s[1]) for s in specs]
    given = {s[0]: s[2] for s in specs if len(s) == 3}
    recs = []
    rows = {}
    for gname, gdir in groups:
        code = given.get(gname) or code_of(gdir)
        rp = os.path.join(gdir, "rows.jsonl")
        ids = {}
        if os.path.exists(rp):
            for ln in open(rp, encoding="utf-8"):
                if ln.strip():
                    try:
                        x = json.loads(ln)
                        ids[x.get("id")] = {k: x.get(k) for k in ("all4", "crash", "error", "cause") if k in x}
                    except ValueError:
                        pass
        rows[gname] = ids
        for dp, dns, fns in os.walk(gdir):
            dns.sort()
            for fn in sorted(fns):
                if not (fn.startswith("board") and fn.endswith(".pcbr")):
                    continue
                p = os.path.join(dp, fn)
                rel = os.path.relpath(p, gdir).replace(os.sep, "/")
                bid, place, f = place_of(rel)
                try:
                    c, end, size = counts(p)
                except OSError as e:
                    c, end, size = {k: None for k in KINDS}, False, -1
                r = {"group": gname, "code": code, "id": bid, "place": place, "file": f, "rel": rel, "size": size,
                     "end": end, **c}
                if size >= 0 and time.time() - os.path.getmtime(p) < 300:
                    r["fresh"] = True   # written in the last 5 min by a running set: counted, not flagged
                bd = os.path.dirname(p)
                pj = os.path.join(bd, "pipeline.json")
                if os.path.exists(pj) and place.startswith("work"):
                    try:
                        st = json.load(open(pj, encoding="utf-8")).get("stages") or {}
                        r["S0"] = {k: (st.get("S0") or {}).get(k) for k in ("ok", "rc")}
                        r["S0j"] = {k: (st.get("S0j") or {}).get(k) for k in ("ok", "rc")}
                    except ValueError:
                        r["S0"] = "pipeline.json unreadable"
                segs = []
                for sf in os.listdir(bd):
                    if "stderr" in sf.lower() or sf.endswith(".log"):
                        try:
                            with open(os.path.join(bd, sf), encoding="utf-8", errors="replace") as fh:
                                txt = fh.read(2_000_000)
                            if SEG.search(txt):
                                segs.append(sf)
                        except OSError:
                            pass
                r["segv_files"] = segs
                r["has_row"] = bid in ids
                recs.append(r)
    # siblings
    sib = collections.defaultdict(list)
    for r in recs:
        sib[(r["id"], r["place"], r["file"])].append(r)
    flagged = []
    cross = []
    for key, rs in sib.items():
        for r in rs:
            if r.get("fresh"):
                continue
            fl = []
            if r["ZONE"] and not r["FILL"] and not r.get("CU_Z"):
                fl.append("A")
            elif r["ZONE"] and not r["FILL"]:
                r["note"] = "FILL 0 but %d CU Z records (calibration export: the board's own fill copper)" % r["CU_Z"]
            if not r["end"]:
                fl.append("T")
            same = [s for s in rs if s is not r and s["code"] == r["code"] and s["FILL"] is not None]
            if same and r["FILL"] is not None:
                mf = max(s["FILL"] for s in same)
                mt = max(s["THERMAL"] for s in same)
                if r["FILL"] < mf or r["THERMAL"] < mt:
                    fl.append("B")
                    r["sibling_max"] = {"FILL": mf, "THERMAL": mt, "n": len(same)}
            other = [s for s in rs if s["code"] != r["code"] and s["FILL"] is not None]
            if other and r["FILL"] is not None and r["FILL"] < max(s["FILL"] for s in other):
                cross.append({"group": r["group"], "code": r["code"], "id": r["id"], "place": r["place"], "file": r["file"],
                              "FILL": r["FILL"], "THERMAL": r["THERMAL"],
                              "other": sorted({(s["group"], s["code"], s["FILL"], s["THERMAL"]) for s in other})})
            if fl:
                r["flags"] = fl
                flagged.append(r)
    per = collections.OrderedDict()
    for r in recs:
        g = per.setdefault(r["group"], collections.Counter())
        g["files"] += 1
        g["with_zones"] += 1 if r["ZONE"] else 0
        for f in r.get("flags", []):
            g["flag_" + f] += 1
        g["segv_files"] += 1 if r["segv_files"] else 0
        g["S0_not_ok"] += 1 if isinstance(r.get("S0"), dict) and r["S0"].get("ok") is False else 0
    invalid = [r for r in flagged if r["place"].startswith("work") and r["has_row"]]
    judge_side = [r for r in flagged if r["place"].startswith("judge") and r["has_row"]]
    res = {"groups": dict(groups), "per_group": {g: dict(c) for g, c in per.items()}, "flagged": flagged,
           "invalid_rows": [{k: r.get(k) for k in ("group", "code", "id", "file", "flags", "FILL", "THERMAL", "ZONE", "sibling_max", "S0")}
                            for r in invalid],
           "judge_side_rows": [{k: r.get(k) for k in ("group", "code", "id", "place", "file", "flags", "FILL", "THERMAL", "ZONE", "sibling_max")}
                               for r in judge_side],
           "cross_code_fewer": cross, "files": len(recs)}
    with open(os.path.join(out, "FILLSCAN.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    md = ["# Fill-less scan (board*.pcbr: ZONE / FILL / THERMAL counts, END, S0 rc)", "",
          "Flags: A = zones and 0 FILL (and no CU Z fill copper); B = fewer FILL or THERMAL than a sibling run on the same "
          "code tag; T = no END.", "",
          "| group | dir | code | files | with zones | FILL total | THERMAL total | A | B | T | stderr naming a segfault | S0 ok=False |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    codes = {r["group"]: r["code"] for r in recs}
    for r in recs:
        per[r["group"]]["fill_total"] += r["FILL"] or 0
        per[r["group"]]["thermal_total"] += r["THERMAL"] or 0
    for g, gdir in groups:
        c = per.get(g, collections.Counter())
        md.append("| %s | %s | %s | %d | %d | %d | %d | %d | %d | %d | %d | %d |" % (
            g, gdir, codes.get(g, given.get(g) or code_of(gdir)), c["files"], c["with_zones"], c["fill_total"], c["thermal_total"],
            c["flag_A"], c["flag_B"], c["flag_T"], c["segv_files"], c["S0_not_ok"]))
    notes = [r for r in recs if r.get("note")]
    md += ["", "## Zones with FILL 0 but CU Z fill copper (calibration exports, not flagged): %d" % len(notes), ""]
    md += ["- %s %s [%s] %s: ZONE %s, %s" % (r["group"], r["id"], r["place"], r["file"], r["ZONE"], r["note"]) for r in notes]
    zl = [r for r in recs if r["ZONE"]]
    md += ["", "## Files with zones: %d (per file: group id place file ZONE FILL THERMAL CU_Z)" % len(zl), ""]
    md += ["- %s %s [%s] %s %s %s %s %s" % (r["group"], r["id"], r["place"], r["file"], r["ZONE"], r["FILL"], r["THERMAL"],
                                            r.get("CU_Z")) for r in zl[:400]]
    md += ["", "## Flagged files (%d)" % len(flagged), ""]
    for r in flagged:
        md.append("- %s %s [%s] %s: flags %s; ZONE %s FILL %s THERMAL %s; siblings %s; S0 %s; row %s; segv files %s" % (
            r["group"], r["id"], r["place"], r["file"], ",".join(r["flags"]), r["ZONE"], r["FILL"], r["THERMAL"],
            r.get("sibling_max"), r.get("S0"), r["has_row"], r["segv_files"]))
    md += ["", "## Rows that reached routing on a flagged work-dir file (invalid): %d" % len(invalid), ""]
    md += ["- %s %s %s flags %s" % (r["group"], r["id"], r["file"], ",".join(r["flags"])) for r in invalid]
    md += ["", "## Rows whose judge-side file is flagged: %d" % len(judge_side), ""]
    md += ["- %s %s [%s] %s flags %s" % (r["group"], r["id"], r["place"], r["file"], ",".join(r["flags"])) for r in judge_side]
    md += ["", "## Fewer FILL than a sibling on another code tag (informational): %d" % len(cross), ""]
    md += ["- %s (%s) %s [%s] %s FILL %s THERMAL %s; other: %s" % (x["group"], x["code"], x["id"], x["place"], x["file"],
                                                                 x["FILL"], x["THERMAL"], x["other"][:6]) for x in cross[:300]]
    with open(os.path.join(out, "FILLSCAN.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:40]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
