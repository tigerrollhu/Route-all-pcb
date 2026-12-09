"""s5u_rule.py (D, 11-16): design/S5_CLOCK_FIX.md section 4's rule (judge b7d6041, fixed before any data), applied to U1's
U.json. Plain Python, reads one file, runs nothing. Label: "S5 clock fix test: interim identity + H15 diagnostic; not
a gate row".

  python3 -I s5u_rule.py <U1 out>/U.json --out <dir>

  1. E_b(fs, fv) = (seg part of x{fs} + via part of x{fv}) x W_UNIT x 1.2 x wscale / L_b, for every cell b with a
     seconds_units line and each (fs, fv) in {32, 64, 128, 256, 512, 1024}^2 (L_b = its --time-limit).
     W_UNIT = 6.67e-8 s (dated correction 11-16, S5_CLOCK_FIX.md section 4: it was 3.0e-8; code check F1).
  2. G(fs, fv) = max(0.25, 1.25 x the largest E_b over the identity cells, rounded up to 0.05).
  3. D(fs, fv) = W_X / L + E_BX(fs, fv) - G(fs, fv), W_X = BX's seconds_work at its U1 end.
  4. Pick the pair with the largest D; ties (within 1e-9) to the larger allowances, read as the larger fs + fv, then the
     larger fs. EXCESS_GRACE = G, U_FREE_SEG / U_FREE_VIA = the pair.
  5. STOP (no constants commit) if, for the pick, G > 1.0 or D < 1.5.
  6. Reported, not a line: BM's E and D at the pick; u_out against u_seg + u_via; max_seg / max_via; the cell that
     sets G; whether any other pair passes both tests; the check of each line's excess_s against x_seg + x_via at the
     committed allowances; the unit price B-X implies on the box (section 4's correction: information only, it moves
     no constant).
Only on a U1 that passed (U.json verdict PASS, mode count) and with every identity cell at chk=1. Out: <out>/RULE.json,
RULE.md; last stdout line "S5U_RULE GO fs=<> fv=<> grace=<>" or "S5U_RULE STOP <reason>".
"""
import argparse
import json
import math
import os
import sys

W_UNIT, HEADROOM = 6.67e-8, 1.2   # opt/topo.rs W_UNIT and WORK_HEADROOM (W_UNIT corrected 11-16 from 3.0e-8, F1)
CAND = (32, 64, 128, 256, 512, 1024)
G_FLOOR, G_MARGIN, G_STEP, G_MAX, D_MIN = 0.25, 1.25, 0.05, 1.0, 1.5
U_FREE_NOW = (64, 128)   # the allowances in T1 (opt/topo.rs), for the excess_s check
H15 = "H15_olimex-imx8mp-som-rev-b"
BOX_PC = 2.2             # the box's cost per checker operation against the PC's (C_NOTES.md, 11-15 00:30, H37)


def up(x, step):
    return round(math.ceil(round(x / step, 9)) * step, 10)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("u_json")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    with open(a.u_json, encoding="utf-8") as f:
        U = json.load(f)
    os.makedirs(a.out, exist_ok=True)
    res = {"label": U.get("label"), "u_json": os.path.abspath(a.u_json), "rule": "design/S5_CLOCK_FIX.md section 4 (judge b7d6041)"}
    if U.get("mode") != "count" or U.get("verdict") != "PASS":
        res["decision"] = "NOT_RUN: U1 is not a passed count run (mode %s, verdict %s)" % (U.get("mode"), U.get("verdict"))
        print("S5U_RULE NOT_RUN")
        with open(os.path.join(a.out, "RULE.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        return 1
    cells = U["cells"]

    def E(o, fs, fv):
        u = o.get("units") or {}
        c = u.get("cand") or {}
        cs, cv = c.get(str(fs)) or c.get(fs), c.get(str(fv)) or c.get(fv)
        L = float(o["time_limit"])
        return (cs[0] + cv[1]) * W_UNIT * HEADROOM * (o.get("wscale") or 1.0) / L

    ident = {k: o for k, o in cells.items() if o["kind"] == "identity" and (o.get("units") or {}).get("chk") == "1"}
    lacking = sorted(k for k, o in cells.items() if o["kind"] == "identity" and k not in ident)
    bx, bm = cells.get("BX"), cells.get("BM")
    if lacking or not ident or not bx or (bx.get("units") or {}).get("chk") != "1":
        # every identity cell enters E_I (section 7, reading 1); one without a chk=1 line is not dropped silently (F6)
        res["decision"] = "NOT_RUN: identity cells without chk=1 %s, or no identity cell, or no BX line" % lacking
        print("S5U_RULE NOT_RUN")
        with open(os.path.join(a.out, "RULE.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        return 1
    wx = float(bx["seconds_work"]) / float(bx["time_limit"])
    table = []
    for fs in CAND:
        for fv in CAND:
            ei = {k: E(o, fs, fv) for k, o in ident.items()}
            top = max(ei, key=ei.get)
            g = max(G_FLOOR, up(G_MARGIN * ei[top], G_STEP))
            ex = E(bx, fs, fv)
            d = wx + ex - g
            row = {"fs": fs, "fv": fv, "E_I_max": ei[top], "E_I_max_cell": top, "G": g, "E_BX": ex, "D": d,
                   "passes": g <= G_MAX and d >= D_MIN}
            if bm and (bm.get("units") or {}).get("chk") == "1":
                row["E_BM"] = E(bm, fs, fv)
                row["D_BM"] = float(bm["seconds_work"]) / float(bm["time_limit"]) + row["E_BM"] - g
            table.append(row)
    dmax = max(r["D"] for r in table)
    tied = [r for r in table if r["D"] >= dmax - 1e-9]
    pick = max(tied, key=lambda r: (r["fs"] + r["fv"], r["fs"]))
    stop = []
    if pick["G"] > G_MAX:
        stop.append("G %.2f > %.1f: the interim boards carry the excess themselves (cell %s)" % (pick["G"], G_MAX, pick["E_I_max_cell"]))
    if pick["D"] < D_MIN:
        stop.append("D %.3f < %.1f: B-X's clock would reach the 0.9 gates only past 60 %% of the backstop's wall" % (pick["D"], D_MIN))
    res.update(pick=pick, table=table, W_X_over_L=wx, stop=stop,
               other_passing_pairs=[(r["fs"], r["fv"]) for r in table if r["passes"] and r is not pick])
    # reported: u_out, max calls, the excess_s check at the committed allowances
    rep = {}
    for k, o in list(ident.items()) + [("BX", bx)] + ([("BM", bm)] if bm else []):
        u = o.get("units") or {}
        try:
            xs = (int(u["x_seg"]) + int(u["x_via"])) * W_UNIT * HEADROOM * (o.get("wscale") or 1.0)
            chk = abs(xs - float(u["excess_s"])) <= 5e-7 + 1e-9 * xs
            useg, uvia, uout = int(u["u_seg"]), int(u["u_via"]), int(u["u_out"])
        except (KeyError, TypeError, ValueError):
            xs, chk, useg, uvia, uout = None, False, None, None, None
        rep[k] = {"u_out_share": (uout / (useg + uvia)) if (useg is not None and useg + uvia) else None, "max_seg": u.get("max_seg"),
                  "max_via": u.get("max_via"), "excess_s_check": chk}
    res["reported"] = rep
    # the unit price B-X implies on the box: its wall above B-I's per-check rate over its units above B-I's per-check
    # count, against BOX_PC x W_UNIT. Information only (section 4's correction): no constant moves on U1's data.
    bi = cells.get(H15)
    price = None
    try:
        cx = bx["work_counts"]["work_seg_checks"] + bx["work_counts"]["work_via_checks"]
        ci = bi["work_counts"]["work_seg_checks"] + bi["work_counts"]["work_via_checks"]
        ux = int(bx["units"]["u_seg"]) + int(bx["units"]["u_via"])
        ui = int(bi["units"]["u_seg"]) + int(bi["units"]["u_via"])
        dw, du = bx["seconds"] - cx * bi["seconds"] / ci, ux - cx * ui / ci
        if dw > 0 and du > 0:
            price = {"box_s_per_unit": dw / du, "expected": BOX_PC * W_UNIT, "ratio": (dw / du) / (BOX_PC * W_UNIT)}
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass
    res["unit_price"] = price
    if stop:
        res["decision"] = "STOP"
        line = "S5U_RULE STOP " + "; ".join(stop)
    else:
        res["decision"] = "GO"
        res["constants"] = {"U_FREE_SEG": pick["fs"], "U_FREE_VIA": pick["fv"], "EXCESS_GRACE": pick["G"]}
        line = "S5U_RULE GO fs=%d fv=%d grace=%.2f" % (pick["fs"], pick["fv"], pick["G"])
    with open(os.path.join(a.out, "RULE.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    md = ["# S5 clock fix: section 4's rule on U1", "", "(%s)" % res["label"], "", "**%s**" % line, "",
          "Pick: fs %d, fv %d: G %.2f (largest interim E %.4f at %s), E_BX %.4f, W_X / L %.4f, D %.4f%s." % (
              pick["fs"], pick["fv"], pick["G"], pick["E_I_max"], pick["E_I_max_cell"], pick["E_BX"], wx, pick["D"],
              (", BM: E %.4f, D %.4f" % (pick["E_BM"], pick["D_BM"])) if "E_BM" in pick else ""),
          "Other pairs passing both tests (reported): %s." % (res["other_passing_pairs"] or "none"), "",
          "| fs | fv | max E interim (cell) | G | E_BX | D | E_BM | passes |", "|---|---|---|---|---|---|---|---|"]
    for r in table:
        md.append("| %d | %d | %.4f (%s) | %.2f | %.4f | %.4f | %s | %s |" % (r["fs"], r["fv"], r["E_I_max"], r["E_I_max_cell"][:30], r["G"],
                                                                          r["E_BX"], r["D"], ("%.4f" % r["E_BM"]) if "E_BM" in r else "-", r["passes"]))
    md += ["", "Unit price B-X implies on the box (information only; it moves no constant): %s" % (
        ("%.3g s per unit against %.3g expected (%.1f x W_UNIT), ratio %.2f" % (price["box_s_per_unit"], price["expected"], BOX_PC,
                                                                            price["ratio"])) if price else "not computable")]
    md += ["", "Reported per cell (u_out / (u_seg + u_via), largest calls, excess_s check at %s): " % (U_FREE_NOW,)]
    md += ["- %s: %s" % (k, json.dumps(v)) for k, v in sorted(rep.items())]
    with open(os.path.join(a.out, "RULE.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:8]))
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
