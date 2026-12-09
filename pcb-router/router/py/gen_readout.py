"""P5 read-outs from a run's rows.jsonl (owner D; MERGED.md 2.9, 2.13, P5): per generator and per trigger, the boards
fired and the boards kept, counted as 2.9 counts them; each generator's added time per board and in total against the
baseline's; the gate items of 2.13 (no crash or backstop candidate, time inside the board cap); the admission of 2.9
(kept on >= 3 boards of PW-679, or >= 1 of PW-M) under the compute caps (the whole list <= 4 x the baseline's total
board time; re-run generators <= 2.5 x in total, admitted in order of yield = counted boards per added second).
Reads only our own numbers (the ledger's own / key / time fields); nothing against the human (that credit is the
judge repo's results\\P5\\scripts\\p5_credit.py).

Kept = the board's final kept candidate (row field kept_gen). Counted (2.9, A's rule) = kept and better above the WL
step (F's steps 1-5) than the best candidate before it in list order, so a move kept over G_S5R on WL alone, or one
whose via / open gain G_S5R already had, is kept but not counted for the move. A G_S5R count is an S5 effect (P8's
price rungs). "replaced" = how often a candidate replaced the kept one on the way (it may be replaced later).
G1a / G1b on the medium tier: excluded by Addendum 1 (MERGED.md); the read-out counts those boards apart.
Coverage (coordinator 11-15): per generator and size tier (row field gen_tier), the boards where it ran, where its
trigger fired but the 600 det-s board cap skipped it, where 2.10's medium extra run decided (taken, or not open), where
Addendum 1 excluded it, and where its trigger did not fire. With PCBR_LB_PTH flipped (pipeline._lb_note in the reason
string), the boards where G2 / G_VIA / G_S5R's decision would change.

  venv python gen_readout.py <rows.jsonl> [--set pw679|pwm] [--per-board]"""
import argparse
import collections
import json
import re

CAP_ALL, CAP_RERUN = 4.0, 2.5      # 2.9 compute cap; the director's re-run cap (11-14)
KEEP_MIN = {"pw679": 3, "pwm": 1}  # 2.9
BOARD_CAP_DET = 600.0              # 2.8 / 2.10: 10 minutes per board on the deterministic clock
S5_EFFECT = ("G_S5R",)
LB_SW = re.compile(r"with PCBR_LB_PTH=(\d): (fires|no fire)")   # pipeline._lb_note


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rows")
    ap.add_argument("--set", default="pw679", choices=sorted(KEEP_MIN))
    ap.add_argument("--per-board", action="store_true", help="one line per board with a generator that fired")
    a = ap.parse_args()
    C = collections.Counter
    fired, replaced, kept, counted, t_gen, bad = C(), C(), C(), C(), C(), C()
    t_max, n_t = collections.defaultdict(float), C()
    by_trig, cnt_trig = collections.defaultdict(C), collections.defaultdict(C)
    cov, lbsw, tiers = collections.defaultdict(C), collections.defaultdict(C), C()
    excluded = C()
    t_base, n, over_cap, flagged = 0.0, 0, [], []
    lines = []
    rows = {}
    for ln in open(a.rows, encoding="utf-8"):
        if ln.strip():
            r = json.loads(ln)
            rows[r.get("id")] = r
    for bid, r in rows.items():
        cands = r.get("cands")
        if not cands:
            continue
        n += 1
        t_base += float(cands[0].get("time_s") or 0.0)
        tier = r.get("gen_tier")
        if tier is None:   # rows before gen_tier: the pipeline's size rule (layers > 2 or pads > 600)
            tier = ("medium" if (r.get("layers") or 2) > 2 or (r.get("pads") or 0) > 600 else "small") + "*"
        tiers[tier] += 1
        trig = {}
        for g in r.get("gens") or []:
            why = str(g.get("why") or "")
            trig[g["gen"]] = [tr.strip() for tr in why.split(";")[0].split("+")]
            if "excluded by Addendum 1" in why:
                cls = "excluded"
            elif why.startswith("medium:"):
                cls = "2.10 run"
            elif "skipped: board cap" in why:
                cls = "cap"
            elif g.get("fired"):
                cls = "ran"
            else:
                cls = "no trigger"
            cov[(g["gen"], tier)][cls] += 1
            m = LB_SW.search(why)
            if m:
                lbsw[g["gen"]]["PCBR_LB_PTH=%s: %s" % m.groups()] += 1
            if "excluded by Addendum 1" in str(g.get("why") or ""):
                excluded[g["gen"]] += 1
            if g.get("fired"):
                fired[g["gen"]] += 1
                t = float(g.get("time_s") or 0.0)
                t_gen[g["gen"]] += t
                n_t[g["gen"]] += 1
                t_max[g["gen"]] = max(t_max[g["gen"]], t)
                for tr in trig[g["gen"]]:
                    by_trig[g["gen"]][tr] += 1
        for c in cands[1:]:
            if c.get("key") is None or c.get("backstop"):
                bad[c["gen"]] += 1
        det = sum(float(c.get("t_det_s") or 0.0) for c in cands)
        if det > BOARD_CAP_DET + 1e-6:
            over_cap.append((bid, round(det, 1)))
        if r.get("s3_backstop") or r.get("s5_backstop") or r.get("crash"):
            flagged.append(bid)
        # the ledger in list order: who replaced the kept one; the final kept one, counted when above WL
        best, prev_best = None, None
        for c in cands:
            k = c.get("key")
            if k is None:
                continue
            if best is None:
                best = c
                continue
            if k < best["key"]:
                replaced[c["gen"]] += 1
                prev_best, best = best, c
        kg = r.get("kept_gen")
        if best is not None and kg not in (None, "base") and best.get("gen") == kg:
            kept[kg] += 1
            if prev_best is not None and best["key"][:5] < prev_best["key"][:5]:
                counted[kg] += 1
                for tr in trig.get(kg) or []:
                    cnt_trig[kg][tr] += 1
        if a.per_board and any(g.get("fired") for g in r.get("gens") or []):
            b0 = cands[0].get("own") or {}
            kc = best.get("own") if best else {}
            lines.append("  %-44s kept %-6s  base vias %s / WL %s / open %s -> vias %s / WL %s / open %s  fired %s" % (
                str(bid)[:44], kg, b0.get("vias"), b0.get("wl"), b0.get("opens"), (kc or {}).get("vias"), (kc or {}).get("wl"),
                (kc or {}).get("opens"), ",".join(g["gen"] for g in r.get("gens") or [] if g.get("fired"))))
    print("boards with a ledger: %d; baseline total board time %.0f s" % (n, t_base))
    print("%-7s %6s %8s %6s %8s %9s %8s %8s %7s %5s  triggers" % ("gen", "fired", "replaced", "kept", "counted", "time_s",
                                                                   "s/board", "max_s", "x base", "bad"))
    for g in [x for x in sorted(set(fired) | set(replaced))]:
        print("%-7s %6d %8d %6d %8d %9.0f %8.1f %8.1f %7.3f %5d  %s%s" % (
            g, fired[g], replaced[g], kept[g], counted[g], t_gen[g], t_gen[g] / n_t[g] if n_t[g] else 0.0, t_max[g],
            t_gen[g] / t_base if t_base else 0.0, bad[g], dict(by_trig[g]), "  (an S5 effect: P8's price rungs)" if g in S5_EFFECT else ""))
    print("counted boards by the trigger that held (a board with two triggers counts under each):")
    for g in sorted(cnt_trig):
        print("  %-7s %s" % (g, dict(cnt_trig[g])))
    for g, c in sorted(excluded.items()):
        print("%-7s not fired on %d medium-tier boards: excluded by Addendum 1" % (g, c))
    print("coverage per generator and tier (boards; tiers %s; * = from layers / pads, rows without gen_tier):" % dict(tiers))
    print("  %-7s %-8s %5s %5s %8s %8s %10s" % ("gen", "tier", "ran", "cap", "2.10 run", "excluded", "no trigger"))
    for (g, t) in sorted(cov):
        c = cov[(g, t)]
        print("  %-7s %-8s %5d %5d %8d %8d %10d" % (g, t, c["ran"], c["cap"], c["2.10 run"], c["excluded"], c["no trigger"]))
    print("  (cap = trigger fired, skipped by the 600 det-s board cap; 2.10 run = medium tier, 2.10's one extra run taken or "
          "not open, trigger not read)")
    if lbsw:
        print("lower-bound rule switched (PCBR_LB_PTH flipped), boards where the decision would change:")
        for g in sorted(lbsw):
            print("  %-7s %s" % (g, dict(lbsw[g])))
    tot = t_base + sum(t_gen.values())
    print("whole list: %.0f s = %.3f x the baseline (cap %.1f x: %s)" % (tot, tot / t_base if t_base else 0.0, CAP_ALL,
                                                                          "inside" if t_base and tot <= CAP_ALL * t_base else "OUTSIDE"))
    print("boards over the %.0f det-s board cap: %d %s" % (BOARD_CAP_DET, len(over_cap), over_cap[:20]))
    print("rows with a backstop or crash flag: %d %s" % (len(flagged), flagged[:20]))
    # admission (2.9 + the re-run cap): by yield, while both caps hold
    order = sorted(fired, key=lambda g: -(counted[g] / t_gen[g] if t_gen[g] else 0.0))
    used = 0.0
    print("admission (counted on >= %d boards; no bad candidate; list <= %.1f x, re-runs <= %.1f x the baseline):" % (
        KEEP_MIN[a.set], CAP_ALL, CAP_RERUN))
    for g in order:
        x = t_gen[g] / t_base if t_base else 0.0
        if counted[g] < KEEP_MIN[a.set]:
            verdict = "not admitted: counted on %d boards" % counted[g]
        elif bad[g]:
            verdict = "not admitted: %d candidates crashed or hit a backstop" % bad[g]
        elif 1.0 + used + x > CAP_ALL or used + x > CAP_RERUN:
            verdict = "not admitted: cap (%.2f + %.2f x)" % (used, x)
        else:
            used += x
            verdict = "admitted (re-run total %.2f x)" % used
        print("  %-7s yield %.4f boards/s  %s" % (g, counted[g] / t_gen[g] if t_gen[g] else 0.0, verdict))
    if lines:
        print("per board (own numbers of the baseline and of the kept candidate):")
        print("\n".join(lines))


if __name__ == "__main__":
    main()
