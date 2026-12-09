"""One historical table; not a source of (a) or (b) (JUDGE_MERGED.md 4.6). The L0 table under the v7 router contract's via_in_pad, one variable (coordinator 11-15). Owner: A.

  python l0_table_v7.py <runs/box> <out dir> --l0-table <tools/l0_table.py at 77c35f0> --vip <listing dir>
                        --claimed <results/L0/L0_TABLE.json> [--manifest <box MANIFEST.txt of <runs>>]
                        -- <l0_table.py arguments after <runs> <out>>

What it is: L0's stored rows judged exactly as L0_TABLE.md has them, by tools/l0_table.py at judge-repo commit 77c35f0
(the script L0_TABLE.md names, sha256 5be8095a46e4f09e; its verdicts are the run's own bench.evaluate_row, router
fd79fd0), with exactly one change: the v7 router contract's via_in_pad of type (ii) fails all4 on every row of ours,
on every arm, OLD included. Nothing else of the judge changes since L0_TABLE is applied: L0's judge-side reports
predate S0 05a3269, so a literal v7 rejudge leaves via_below_class "not checked" and fails every row (fab_floor v7
lines 680-682 and bench.evaluate_row at router cfae244, lines 480-489), which would say nothing about the copper.

The change, in bench.evaluate_row's result e of a row of ours (never a Freerouting row; L0 has none):
  - n = the board's type (ii) via count from KiCad: tools/fab_floor.py v7 via_in_pad (judge be03e3f) on the stored
    out.kicad_pcb, the declarations read from the board file (footprint field VIA_IN_PAD / VIP, or the board setup's
    filled + capped vias), no POFV exemption (L0 ran without PCBR_VIP); listing results\\S0_LAND\\scripts\\
    lk_vip_v7_list.py, one <set>.jsonl per set in --vip;
  - e["all4"] = e["all4"] and n == 0; a board with no listing row, an error row or a listing that disagrees with
    fab_floor's own count is "not checked" and fails all4 the same way (never a pass);
  - c1, c2, c3, c5 are untouched; type (i) (exposed / thermal pads of the via's own net) is a column only.
(a) and (b) are then derived by l0_table.py's own ok() and beats() from the changed all4, unchanged.

Steps: (1) the 77c35f0 script is run unchanged (base) and must reproduce --claimed (every key but provenance), else
exit 1; (2) it is run with the change (v7); (3) per set and arm, every board whose all4, (a) or (b) changes, with the
via count and footprints, and the boards where (a) or (b) changes but all4 does not, or all4 changes but (a) does not
(expected: none); (4) the human disclosure from the same listing (human_pw679.jsonl: the human source boards);
(5) L0_TABLE_v7.json and L0_TABLE_v7.md in <out dir>, the base and v7 runs' own L0_TABLE.json / .md in
<out dir>/l0_table_v7_runs/{base,v7}. Reads rows, board dirs and the listing; writes only under <out dir>."""
import argparse
import collections
import hashlib
import importlib.util
import json
import os
import sys

LABEL = ("L0 copper (fd79fd0) judged as in L0_TABLE (table script tools/l0_table.py at 77c35f0) plus the v7 router "
         "contract via_in_pad type (ii), applied to every arm of ours, OLD included; other judge changes since "
         "L0_TABLE not applied because L0's judge-side reports predate 05a3269; the full v7 judge comes on L1's A/B.")
ARMS = ("OLD", "NEW", "NEW-N")


def sha(p, n=64):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:n]


def load_jsonl(p):
    out = {}
    with open(p, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                r = json.loads(ln)
                out[r["id"]] = r
    return out


def diff(a, b, path="", out=None, cap=20):
    out = [] if out is None else out
    if len(out) >= cap:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(path + "/" + str(k) + (" only in claimed" if k in a else " only in rerun"))
            else:
                diff(a[k], b[k], path + "/" + str(k), out, cap)
    elif a != b:
        out.append("%s: claimed %s, rerun %s" % (path, json.dumps(a)[:80], json.dumps(b)[:80]))
    return out


def main():
    argv = sys.argv[1:]
    if "--" not in argv:
        sys.exit("usage: see the docstring (l0_table.py's own arguments follow --)")
    i = argv.index("--")
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("out")
    ap.add_argument("--l0-table", required=True)
    ap.add_argument("--vip", required=True)
    ap.add_argument("--claimed", required=True)
    ap.add_argument("--manifest", help="the box's sha256 list of every file under <runs> (rows, board dirs); recorded")
    a = ap.parse_args(argv[:i])
    rest = argv[i + 1:]
    sub = argparse.ArgumentParser()
    sub.add_argument("--pw", nargs=3)
    sub.add_argument("--pwm", nargs=3)
    sub.add_argument("--code")
    sub.add_argument("--d3")
    sub.add_argument("--pwt")
    sub.add_argument("--marked", default="")
    s, _ = sub.parse_known_args(rest)
    if sha(a.l0_table, 16) != "5be8095a46e4f09e":
        sys.exit("l0_table.py is not the 77c35f0 blob (sha256 %s)" % sha(a.l0_table, 16))

    spec = importlib.util.spec_from_file_location("l0_table", a.l0_table)
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    sys.path.insert(0, os.path.join(s.code, "router", "py"))
    import bench  # noqa: E402  (the run's own bench, fd79fd0: the module l0_table.main imports again)
    orig_eval = bench.evaluate_row

    sets = dict(zip(("PW-679 " + k for k in ARMS), s.pw))
    if s.pwm:
        sets.update(zip(("PW-M " + k for k in ARMS), s.pwm))
    vip = {name: load_jsonl(os.path.join(a.vip, name + ".jsonl")) for name in sets.values()}
    human = load_jsonl(os.path.join(a.vip, "human_pw679.jsonl"))
    state = {"apply": False, "set": None}

    def evaluate_row(r, hs_dir=None, fr=False, human=None):
        e = orig_eval(r, hs_dir=hs_dir, fr=fr, human=human)
        if not state["apply"] or fr:
            return e
        v = vip.get(state["set"], {}).get(r.get("id"))
        e["all4_l0"] = e.get("all4")
        if v is None or v.get("error") or v.get("v7") is None or not v.get("agree"):
            e["v7_via_in_pad"], e["v7_cause"] = None, "via_in_pad not checked (%s)" % (
                "no listing row" if v is None else (v.get("error") or ("listing disagrees" if not v.get("agree") else "pads unreadable")))
            e["all4"] = False
        else:
            n = int(v["v7"]["count"])
            e["v7_via_in_pad"], e["v7_via_in_pad_exposed"] = n, int(v["v7"]["exposed"])
            e["v7_cause"] = ("router contract (via_in_pad, type (ii) %d)" % n) if n else None
            e["all4"] = bool(e.get("all4")) and n == 0
        return e

    bench.evaluate_row = evaluate_row
    orig_rows = L.rows

    def rows(d):
        state["set"] = os.path.basename(os.path.normpath(d))
        return orig_rows(d)

    L.rows = rows
    runs_dir = os.path.join(a.out, "l0_table_v7_runs")
    res_v = {}
    for tag, apply in (("base", False), ("v7", True)):
        state["apply"] = apply
        od = os.path.join(runs_dir, tag)
        if L.main([a.runs, od] + rest) != 0:
            sys.exit("l0_table.main failed (%s)" % tag)
        with open(os.path.join(od, "L0_TABLE.json"), encoding="utf-8") as f:
            res_v[tag] = json.load(f)
        mp = os.path.join(od, "L0_TABLE.md")
        with open(mp, encoding="utf-8") as f:
            body = f.read()
        with open(mp, "w", encoding="utf-8") as f:
            f.write("**%s**\n\n%s" % (
                "l0_table_v7.py's base run: tools/l0_table.py at 77c35f0, unchanged, on L0's rows (it must reproduce "
                "L0_TABLE.json); not a v7 table." if tag == "base" else
                "l0_table_v7.py's v7 run: " + LABEL + " The table is ../../L0_TABLE_v7.md.", body))
    with open(a.claimed, encoding="utf-8") as f:
        claimed = json.load(f)
    rep = diff({k: v for k, v in claimed.items() if k != "provenance"},
               {k: v for k, v in res_v["base"].items() if k != "provenance"})

    # per board, by l0_table's own functions: all4 (crit), (a) ok(), (b) beats()
    per = {}
    for key, name in sets.items():
        d = os.path.join(a.runs, name)
        out = {}
        for tag, apply in (("base", False), ("v7", True)):
            state["apply"] = apply
            R = L.rows(d)
            out[tag] = {i: (L.crit(r, "all4"), L.ok(r), L.beats(r), (r.get("_e") or {}).get("v7_cause")) for i, r in R.items()}
        per[key] = out
    state["apply"] = False
    flips, odd, unchecked = {}, {}, {}
    for key, out in per.items():
        name = sets[key]
        fl, od_ = {}, []
        for i in sorted(out["base"]):
            b, v = out["base"][i], out["v7"][i]
            if b[:3] != v[:3]:
                lv = vip[name].get(i) or {}
                fl[i] = {"all4": [b[0], v[0]], "a": [b[1], v[1]], "b": [b[2], v[2]], "why": v[3],
                         "type_ii_vias": (lv.get("v7") or {}).get("count"), "by_fp": (lv.get("v7") or {}).get("by_fp"),
                         "first_pads": [x["pads"][0]["pad"] for x in (lv.get("list") or []) if x["class"] == "ii"][:4]}
                if (b[1] != v[1] or b[2] != v[2]) and b[0] == v[0]:
                    od_.append((i, "(a) or (b) changed, all4 did not"))
                if b[0] != v[0] and b[1] == v[1]:
                    od_.append((i, "all4 changed, (a) did not"))
        flips[key], odd[key] = fl, od_
        unchecked[key] = sorted(i for i, x in out["v7"].items() if x[3] and x[3].startswith("via_in_pad not checked"))

    # tiers: the 77c35f0 membership (the same code as l0_table.main), all4 counted beside (a) / (b)
    with open(os.path.join(s.code, "baseline", "q5_pcbworld_679.json"), encoding="utf-8") as f:
        allid = sorted(x["id"] for x in json.load(f))
    with open(s.pwt or os.path.join(s.code, "box", "q_pwt.json"), encoding="utf-8") as f:
        pwt = {x["id"] for x in json.load(f)}
    with open(s.d3, encoding="utf-8") as f:
        d3 = json.load(f)
    d3t = {t: set(d3[t]["train"]) for t in ("easy", "medium", "hard")}
    mk = {i for i in allid if i[:4] in [m for m in s.marked.split(",") if m]}
    tiers = {"D3-A (easy)": [i for i in allid if i in d3t["easy"]], "D3-B (medium)": [i for i in allid if i in d3t["medium"]],
             "D3-C (hard)": [i for i in allid if i in d3t["hard"]], "PW-T": [i for i in allid if i in pwt], "PW-679": allid}
    tl = []
    for t, ids in tiers.items():
        tl.append((t, "PW-679", ids))
        tl.append((t + " without marked", "PW-679", [i for i in ids if i not in mk]))
    if s.pwm:
        tl.append(("PW-M (own run)", "PW-M", sorted(set().union(*[set(per["PW-M " + k]["base"]) for k in ARMS]))))
    tier_tab, tier_check = {}, []
    for t, grp, ids in tl:
        row = {}
        for k in ARMS:
            o = per["%s %s" % (grp, k)]
            lv = vip[sets["%s %s" % (grp, k)]]
            row[k] = {}
            for tag in ("base", "v7"):
                tt = res_v[tag]["tiers"][t][k]
                c4 = sum(1 for i in ids if o[tag].get(i, (False,))[0])
                ca = sum(1 for i in ids if o[tag].get(i, (False, False))[1])
                cb = sum(1 for i in ids if o[tag].get(i, (False, False, False))[2])
                if (ca, cb, len(ids)) != (tt["a_pass"], tt["b_beats"], tt["boards"]):
                    tier_check.append((t, k, tag, (ca, cb, len(ids)), (tt["a_pass"], tt["b_beats"], tt["boards"])))
                row[k][tag] = {"boards": len(ids), "a": tt["a_pass"], "b": tt["b_beats"], "all4": c4,
                               "c1": tt.get("c1_complete", 0), "c2": tt.get("c2_drc_clean", 0), "c3": tt.get("c3_vias_wl", 0),
                               "c5": tt.get("c5_time", 0)}
            for c in ("c1", "c2", "c3", "c5"):
                if row[k]["base"][c] != row[k]["v7"][c]:
                    tier_check.append((t, k, c + " differs between base and v7", row[k]["base"][c], row[k]["v7"][c]))
            row[k]["vip"] = {"boards_type_ii": sum(1 for i in ids if (lv.get(i) or {}).get("list_ii")),
                             "type_ii_vias": sum((lv.get(i) or {}).get("list_ii") or 0 for i in ids),
                             "type_i_vias": sum((lv.get(i) or {}).get("list_i") or 0 for i in ids),
                             "boards_no_listing": sum(1 for i in ids if i not in lv)}
        tier_tab[t] = row

    # the human disclosure (PW-679's human source boards, and the PW-M subset)
    def hd(ids):
        hs = [human.get(i[5:]) for i in ids]
        hs = [h for h in hs if h and not h.get("error")]
        return {"boards": len(hs), "missing": len(ids) - len(hs),
                "boards_with_via_in_pad": sum(1 for h in hs if h["list_ii"] or h["list_i"] or h["list_declared"]),
                "boards_type_ii": sum(1 for h in hs if h["list_ii"]), "type_ii_vias": sum(h["list_ii"] for h in hs),
                "type_ii_other_net": sum(1 for h in hs for v in h["list"] if v["class"] == "ii" and any(p["pad_net"] != v["net"] for p in v["pads"])),
                "boards_type_i_only": sum(1 for h in hs if h["list_i"] and not h["list_ii"]),
                "type_i_vias": sum(h["list_i"] for h in hs), "declared_vias": sum(h["list_declared"] for h in hs),
                "disagree": sum(1 for h in hs if not h.get("agree"))}
    human_disc = {"PW-679": hd(allid)}
    if s.pwm:
        human_disc["PW-M"] = hd(tl[-1][2])

    inputs = {"l0_table.py (77c35f0)": [a.l0_table, sha(a.l0_table)], "l0_table_v7.py": [os.path.abspath(__file__), sha(os.path.abspath(__file__))],
              "bench.py (run code)": [os.path.join(s.code, "router", "py", "bench.py"), sha(os.path.join(s.code, "router", "py", "bench.py"))],
              "claimed L0_TABLE.json": [a.claimed, sha(a.claimed)]}
    for name in sets.values():
        p = os.path.join(a.runs, name, "rows.jsonl")
        inputs["rows " + name] = [p, sha(p)]
        p = os.path.join(a.vip, name + ".jsonl")
        inputs["listing " + name] = [p, sha(p)]
    p = os.path.join(a.vip, "human_pw679.jsonl")
    inputs["listing human"] = [p, sha(p)]
    for k, p in (("q5_pcbworld_679.json (tier PW-679)", os.path.join(s.code, "baseline", "q5_pcbworld_679.json")),
                 ("q_pwt.json (tier PW-T)", s.pwt or os.path.join(s.code, "box", "q_pwt.json")),
                 ("pcbworld_d3.json (tiers D3-A/B/C)", s.d3)):
        inputs[k] = [os.path.abspath(p), sha(p)]
    if a.manifest:
        inputs["MANIFEST.txt (every file under <runs>, box sha256)"] = [os.path.abspath(a.manifest), sha(a.manifest)]
    inputs["argv"] = sys.argv[1:]
    l27 ={"base": res_v["base"]["lines_2_7"], "v7": res_v["v7"]["lines_2_7"]}
    out = {"label": LABEL, "base_reproduces_claimed": not rep, "base_vs_claimed_diff": rep, "inputs_sha256": inputs,
           "tiers": tier_tab, "tier_count_check": tier_check, "flips": flips, "a_b_all4_inconsistent": odd,
           "via_in_pad_not_checked": unchecked, "human_disclosure": human_disc, "lines_2_7": l27,
           "changed_state_v7": res_v["v7"]["changed_state"], "groups_v7": res_v["v7"]["groups"],
           "provenance_base_run": res_v["base"]["provenance"]}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "L0_TABLE_v7.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)

    md = ["# L0 table under the v7 via_in_pad contract (one variable)", "", "**" + LABEL + "**", "",
          "Script: tools/l0_table_v7.py (sha256 %s) around tools/l0_table.py at 77c35f0 (sha256 %s); router fd79fd0 "
          "(the run's bench.evaluate_row); via_in_pad = tools/fab_floor.py v7 (judge be03e3f) by KiCad's PAD.HitTest on "
          "each stored out.kicad_pcb (listing: results\\S0_LAND\\scripts\\lk_vip_v7_list.py). Inputs and sha256: "
          "L0_TABLE_v7.json inputs_sha256." % (sha(os.path.abspath(__file__), 16), sha(a.l0_table, 16)), "",
          "The change: all4 = all4 and (type (ii) via_in_pad == 0) on every row of ours, every arm, OLD included; a "
          "board without a listing fails it (not checked). (a) and (b) come from l0_table.py's own ok() / beats() on "
          "the changed all4. c1, c2, c3, c5 are unchanged. Type (i) is a column only. Declarations from the board file "
          "(footprint field VIA_IN_PAD / VIP, or setup filled + capped); no POFV exemption (L0 ran without PCBR_VIP).", "",
          "Base check: the 77c35f0 script rerun unchanged on the same rows %s L0_TABLE.json (every key but provenance)%s." % (
              "reproduces" if not rep else "DOES NOT reproduce", "" if not rep else ": " + "; ".join(rep[:5])), "",
          "| tier | arm | boards | (a) L0 -> v7 | (b) L0 -> v7 | all4 L0 -> v7 | c1 | c2 | c3 | c5 | boards with type (ii) | type (ii) vias | type (i) vias |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for t, row in tier_tab.items():
        for k in ARMS:
            b, v, x = row[k]["base"], row[k]["v7"], row[k]["vip"]
            md.append("| %s | %s | %d | %d -> %d | %d -> %d | %d -> %d | %d | %d | %d | %d | %d | %d | %d |" % (
                t, k, b["boards"], b["a"], v["a"], b["b"], v["b"], b["all4"], v["all4"], v["c1"], v["c2"], v["c3"], v["c5"],
                x["boards_type_ii"], x["type_ii_vias"], x["type_i_vias"]))
    md += ["", "c1-c5 are the same under both (the change touches all4 only). Tier membership and every other column as in "
           "L0_TABLE.md (77c35f0).", "", "2.7 lines (PW-679, (a) OLD against NEW-N): L0 %s; v7 %s." % (
               json.dumps(l27["base"]), json.dumps(l27["v7"])), "", "## Boards that flip", ""]
    for key, fl in flips.items():
        md.append("- %s: %d board(s)%s" % (key, len(fl), "" if fl else "."))
        for i, x in fl.items():
            md.append("  - %s: all4 %s -> %s, (a) %s -> %s, (b) %s -> %s; %s; by footprint %s; first pads %s" % (
                i, x["all4"][0], x["all4"][1], x["a"][0], x["a"][1], x["b"][0], x["b"][1], x["why"],
                json.dumps(x["by_fp"]), ", ".join(x["first_pads"])))
    md += ["", "Boards where (a) or (b) changes but all4 does not, or all4 changes but (a) does not: %s." % (
        "none" if not any(odd.values()) else json.dumps({k: v for k, v in odd.items() if v})),
        "Boards whose via_in_pad could not be checked (no listing / error / disagreement; they fail all4): %s." % (
            "none" if not any(unchecked.values()) else json.dumps({k: v for k, v in unchecked.items() if v})),
        "Tier count check (this script's ok() / beats() counts against l0_table.main's, and c1-c5 equal in base and v7): %s." % (
            "equal on every tier and arm" if not tier_check else json.dumps(tier_check)), "",
        "## Human disclosure (never a verdict)", "",
        "The human source boards, the same KiCad listing (fab_floor v7 via_in_pad; the human's vias, nothing exempt "
        "beyond the board file's declarations):", "",
        "| set | boards | with a via in a pad | with type (ii) | type (ii) vias | of them other-net | type (i) only | type (i) vias | declared | missing |",
        "|---|---|---|---|---|---|---|---|---|---|"]
    for k, h in human_disc.items():
        md.append("| %s | %d | %d | %d | %d | %d | %d | %d | %d | %d |" % (
            k, h["boards"], h["boards_with_via_in_pad"], h["boards_type_ii"], h["type_ii_vias"], h["type_ii_other_net"],
            h["boards_type_i_only"], h["type_i_vias"], h["declared_vias"], h["missing"]))
    md += ["", "The base and v7 runs' own tables (l0_table.py's full output, groups and paired statistics included): "
           "l0_table_v7_runs\\base\\L0_TABLE.md and l0_table_v7_runs\\v7\\L0_TABLE.md beside this file."]
    with open(os.path.join(a.out, "L0_TABLE_v7.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:12]))
    print("base reproduces claimed:", not rep, "| flips:", {k: len(v) for k, v in flips.items()},
          "| inconsistent:", sum(len(v) for v in odd.values()), "| not checked:", sum(len(v) for v in unchecked.values()))
    return 0 if not rep and not tier_check else 1


if __name__ == "__main__":
    raise SystemExit(main())
