"""The pair-close judged run's read-out (owner G; coordinator 11-15). Any python >= 3.8.

  python m5c_report.py <run root> [--md M5CLOSE.md] [--json M5CLOSE.json]

<run root> as m5_close_box.sh writes it: c0_<arm>/<H>_<off|on>.{routes,txt,out,err}, c0_<arm>/walls.txt and
load.log, judge/<arm>/<H>_<tag>/ (m5c_judge.py), s0j/S0J.json (m5c_s0j.py), ENV.txt.
Per arm (dflt = human escape routes, "assisted: critical nets pre-routed"; dash = empty routes file; ball =
PCBR_PAIR_ESC=ball with the empty routes file, "fully automatic, interim layer roles"), PCBR_PAIR_CLOSE off -> on:
1. clean by pcbr's verdict (PAIR status=clean and open=0; m5_close_tally.py's definition), per board and in all, with
   the pairs lost and gained;
2. the KiCad judge (head a8d2baa's pair_m5 path; judge_hard.py is the same file in dev_d): kicad_clean (routed, no
   pair-rule hit, connected) off -> on, lost / gained, pair-rule hits by type;
3. fab_floor impedance_neck and pair_neck_mismatch, head (v2) and dev_d (1115d, v4), only as off -> on deltas (the
   pairs were routed on the 11-14 S0 and are judged against the current S0's rules): counts off / on / delta per
   board; with dev_d's --detail records, the records new with the switch on (must be 0) and those removed (records
   compared without their uuid fields);
4. guards: PAIR lines with close=0 equal off (seconds=, tunerej=, close=, closeruns= aside, as the tally), and every
   net outside the kept pairs (close= first field not 0) has the same T / V records off and on (other lines, STAT
   aside, too); the stripped fields close= / closeruns= hold their switch-off values on every off-arm line (PASS / FAIL);
5. wall per board off and on, the on / off ratio, H40 / H38 / H37 against the 1.05 line, with the arm's mean load;
   tested and printed as PASS / FAIL: every run's wall <= 900 s, H40's pcbr seconds= on / off <= 1.05;
6. the denominator per arm: counted pairs (PAIR lines without status "nothing") off and on, and pcbr's RESULT pairs=;
   the router tag (ENV.txt tag=, with its note) in the header.
Current-S0 form (coordinator 11-15: the boards of classgap_boards_off, no s0j/): routing and judging share one S0, so the
absolute counts are reportable too (the deltas lead); fab_floor columns for every judge tree that has output (head,
dev_d, and dev_e = A's 1115e, v5, when m5c_judge.py ran with --deve), new / removed --detail records for dev_d and dev_e.
"""
import collections
import json
import os
import re
import sys

ARMS = (("dflt", "default: human escape routes (assisted: critical nets pre-routed)"),
        ("dash", "`-`: empty routes file"),
        ("ball", "ball: PCBR_PAIR_ESC=ball, empty routes file (fully automatic, interim layer roles)"))
BOARDS = ("H37", "H38", "H39", "H40", "H41", "H42", "H43")
WATCH = ("H40", "H38", "H37")
VOLATILE = re.compile(r" (seconds|tunerej|close|closeruns)=\S+")
# the stripped fields' switch-off values (PCBR_PAIR_CLOSE unset), checked on every off-arm PAIR line; seconds= and
# tunerej= have no switch-off value (timing, and S3 tuning's own counters)
OFF_VALUES = {"close": "0/0/0/0/-", "closeruns": "-"}
WALL_MAX_S = 900.0
H40_SECONDS_RATIO_MAX = 1.05
NET_RECS = ("T", "V", "ARC", "VFLASH")
JUDGES = ("head", "dev_d", "dev_e")   # fab_floor trees: head a8d2baa (v2), dev_d 1115d (v4.1), dev_e 1115e (v5) if judged
DETAIL = ("dev_d", "dev_e")


def pair_lines(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if ln.startswith("PAIR "):
                p = ln.split()
                out[p[1]] = (p[3], p[2], dict(x.split("=", 1) for x in p[5:] if "=" in x), ln.rstrip("\n"))
    return out


def clean(fd):
    return fd.get("status") == "clean" and fd.get("open") == "0"


def result_line(path):
    """pcbr's RESULT line fields (pairs=, seconds=, ...) of a report"""
    r = {}
    if os.path.exists(path):
        for ln in open(path, encoding="utf-8"):
            if ln.startswith("RESULT "):
                r = dict(x.split("=", 1) for x in ln.split()[1:] if "=" in x)
    return r


def routes_by_net(path):
    nets, other = collections.defaultdict(collections.Counter), collections.Counter()
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.rstrip("\n")
            t = ln.split()
            if t and t[0] in NET_RECS and len(t) > 1:
                nets[t[1]][ln] += 1
            elif not ln.startswith("STAT"):
                other[ln] += 1
    return nets, other


def walls(d):
    w = {}
    p = os.path.join(d, "walls.txt")
    if os.path.exists(p):
        for ln in open(p, encoding="utf-8-sig"):
            m = re.match(r"(\S+) (\S+) wall=([0-9.]+)", ln.strip())
            if m:
                w[(m.group(1), m.group(2))] = float(m.group(3))
    return w


def mean_load(d):
    v = []
    p = os.path.join(d, "load.log")
    if os.path.exists(p):
        for ln in open(p, encoding="utf-8"):
            t = ln.split()
            if len(t) >= 2:
                try:
                    v.append(float(t[1]))
                except ValueError:
                    pass
    return round(sum(v) / len(v), 1) if v else None


def strip_uuid(x):
    if isinstance(x, dict):
        return {k: strip_uuid(v) for k, v in x.items() if "uuid" not in k.lower()}
    if isinstance(x, list):
        return [strip_uuid(v) for v in x]
    return x


def load_json(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def arm_read(root, arm):
    d = os.path.join(root, "c0_" + arm)
    jroot = os.path.join(root, "judge", arm)
    wall = walls(d)
    res = {"boards": {}, "mean_load": mean_load(d)}
    tot = collections.Counter()
    lost, gained, klost, kgained = [], [], [], []
    fab = {j: {t: collections.Counter() for t in ("off", "on")} for j in JUDGES}
    new_rec, rem_rec, guard_bad, off_bad = {j: [] for j in DETAIL}, {j: [] for j in DETAIL}, [], []
    for h in BOARDS:
        po, pn = (os.path.join(d, "%s_%s.txt" % (h, t)) for t in ("off", "on"))
        if not (os.path.exists(po) and os.path.exists(pn)):
            res["boards"][h] = {"missing": True}
            continue
        a, b = pair_lines(po), pair_lines(pn)
        co = {k for k, v in a.items() if clean(v[2])}
        cn = {k for k, v in b.items() if clean(v[2])}
        e = {"pcbr_clean": [len(co), len(cn)], "pcbr_lost": sorted(a[k][0] for k in co - cn),
             "pcbr_gained": sorted(b[k][0] for k in cn - co)}
        # denominator: counted pairs (PAIR lines without status "nothing"), off and on, and pcbr's RESULT pairs=
        ro, rn = result_line(po), result_line(pn)
        e["pairs_counted"] = [sum(1 for v in a.values() if v[2].get("status") != "nothing"),
                              sum(1 for v in b.values() if v[2].get("status") != "nothing")]
        e["result_pairs"] = [ro.get("pairs"), rn.get("pairs")]
        tot["pairs_off"] += e["pairs_counted"][0]
        tot["pairs_on"] += e["pairs_counted"][1]
        # the fields the guards strip hold their switch-off values on every off-arm PAIR line
        e["off_fields_bad"] = sorted(v[0] for v in a.values() if any(v[2].get(f) != val for f, val in OFF_VALUES.items()))
        if e["off_fields_bad"]:
            off_bad.append(h)
        e["pcbr_seconds"] = [ro.get("seconds"), rn.get("seconds")]
        lost += ["%s %s" % (h, x) for x in e["pcbr_lost"]]
        gained += ["%s %s" % (h, x) for x in e["pcbr_gained"]]
        tot["pcbr_off"] += len(co)
        tot["pcbr_on"] += len(cn)
        # guards
        kept = {k for k, v in b.items() if v[2].get("close", "0/").split("/")[0] != "0"}
        close0_diff = [b[k][0] for k in b if k not in kept and (k not in a or VOLATILE.sub("", a[k][3]) != VOLATILE.sub("", b[k][3]))]
        close0_diff += [a[k][0] for k in a if k not in b]
        knets = set()
        for k in kept:
            knets |= {k, b[k][1]}
        no, oo = routes_by_net(os.path.join(d, "%s_off.routes" % h))
        nn, on = routes_by_net(os.path.join(d, "%s_on.routes" % h))
        net_diff = sorted(n for n in set(no) | set(nn) if n not in knets and no.get(n) != nn.get(n))
        kept_changed = sorted(n for n in knets if no.get(n) != nn.get(n))
        e["guard"] = {"kept_pairs": len(kept), "close0_pair_lines_differing": close0_diff,
                      "nets_outside_kept_differing": net_diff, "other_lines_equal": oo == on,
                      "kept_pair_nets_changed": len(kept_changed)}
        if close0_diff or net_diff or oo != on:
            guard_bad.append(h)
        # KiCad judge
        jo, jn = (load_json(os.path.join(jroot, "%s_%s" % (h, t), "m5_pairs.json")) for t in ("off", "on"))
        if jo and jn:
            ko = {r["pname"]: r for r in jo["pairs"] if r["status"] != "nothing"}
            kn = {r["pname"]: r for r in jn["pairs"] if r["status"] != "nothing"}
            so = {k for k, r in ko.items() if r.get("kicad_clean")}
            sn = {k for k, r in kn.items() if r.get("kicad_clean")}
            e["kicad_clean"] = [len(so), len(sn)]
            e["kicad_lost"], e["kicad_gained"] = sorted(so - sn), sorted(sn - so)
            e["kicad_hits_by_type"] = [jo["summary"].get("kicad_hits_by_type"), jn["summary"].get("kicad_hits_by_type")]
            klost += ["%s %s" % (h, x) for x in e["kicad_lost"]]
            kgained += ["%s %s" % (h, x) for x in e["kicad_gained"]]
            tot["kicad_off"] += len(so)
            tot["kicad_on"] += len(sn)
        else:
            e["kicad_clean"] = None
        # fab_floor deltas
        e["fab"] = {}
        for j in JUDGES:
            fo, fn = (load_json(os.path.join(jroot, "%s_%s" % (h, t), "fab_%s.json" % j)) for t in ("off", "on"))
            if not (fo and fn and fo.get("by_type") and fn.get("by_type")):
                e["fab"][j] = None
                continue
            x = {}
            for ty in ("impedance_neck", "pair_neck_mismatch"):
                vo, vn = fo["by_type"].get(ty, 0), fn["by_type"].get(ty, 0)
                x[ty] = [vo, vn, vn - vo]
                fab[j]["off"][ty] += vo
                fab[j]["on"][ty] += vn
            if j in DETAIL and "detail" in fo and "detail" in fn:
                ro = collections.Counter(json.dumps(strip_uuid(r), sort_keys=True) for r in fo["detail"])
                rn = collections.Counter(json.dumps(strip_uuid(r), sort_keys=True) for r in fn["detail"])
                nw, rm = list((rn - ro).elements()), list((ro - rn).elements())
                x["detail_new_on"], x["detail_removed_on"] = len(nw), len(rm)
                new_rec[j] += ["%s %s" % (h, s[:300]) for s in nw]
                rem_rec[j] += ["%s %s" % (h, s[:300]) for s in rm]
            e["fab"][j] = x
        wo, wn = wall.get((h, "off")), wall.get((h, "on"))
        e["wall_s"] = [wo, wn, round(wn / wo, 3) if wo and wn else None]
        res["boards"][h] = e
    # timing guards, tested: every run's wall <= 900 s; H40's pcbr seconds= on / off <= 1.05
    over = ["%s %s %.1f" % (h, t, wall[(h, t)]) for h in BOARDS for t in ("off", "on") if (h, t) in wall and wall[(h, t)] > WALL_MAX_S]
    nowall = ["%s %s" % (h, t) for h in BOARDS for t in ("off", "on") if (h, t) not in wall]
    s40 = (res["boards"].get("H40") or {}).get("pcbr_seconds") or [None, None]
    try:
        r40 = round(float(s40[1]) / float(s40[0]), 3)
    except (TypeError, ValueError, ZeroDivisionError):
        r40 = None
    res["timing_guards"] = {
        "wall_le_900": {"verdict": "PASS" if not over and not nowall else "FAIL", "over": over, "no_wall": nowall},
        "h40_seconds_ratio_le_1.05": {"verdict": "PASS" if r40 is not None and r40 <= H40_SECONDS_RATIO_MAX else "FAIL",
                                       "seconds_off_on": s40, "ratio": r40}}
    res["off_fields"] = {"verdict": "PASS" if not off_bad else "FAIL", "boards": off_bad, "values": OFF_VALUES}
    res.update({"totals": dict(tot), "pcbr_lost": lost, "pcbr_gained": gained, "kicad_lost": klost, "kicad_gained": kgained,
                "fab_totals": {j: {t: dict(c) for t, c in v.items()} for j, v in fab.items()},
                "detail_new_on": new_rec, "detail_removed_on": rem_rec, "guard_failed_boards": guard_bad,
                "dev_d_detail_new_on": new_rec["dev_d"], "dev_d_detail_removed_on": rem_rec["dev_d"]})
    return res


def main(argv):
    root = argv[1]
    md_p = argv[argv.index("--md") + 1] if "--md" in argv else os.path.join(root, "M5CLOSE.md")
    js_p = argv[argv.index("--json") + 1] if "--json" in argv else os.path.join(root, "M5CLOSE.json")
    s0j = load_json(os.path.join(root, "s0j", "S0J.json")) or {}
    env = open(os.path.join(root, "ENV.txt"), encoding="utf-8").read() if os.path.exists(os.path.join(root, "ENV.txt")) else ""
    out = {"root": root, "s0j": {k: s0j.get(k) for k in ("tag", "PCBR_ROLES", "pcbr_sha256")}, "arms": {}}
    tag = re.search(r"^tag=(\S+)", env, re.M)
    note = re.search(r"^router tag note: (.+)$", env, re.M)
    out["router_tag"] = tag.group(1) if tag else None
    md = ["# Pair-close judged run (M5, TUNE_ROOM_DECISION.md 1): PCBR_PAIR_CLOSE off -> on", "",
          "Router tag: %s.%s" % (out["router_tag"] or "not in ENV.txt", (" " + note.group(1)[0].upper() + note.group(1)[1:] + ".") if note else ""), "",
          "```", env.strip(), "```", ""]
    if s0j:
        md += ["fab_floor's judge input: judge-side S0 at %s, PCBR_ROLES=%s (m5c_s0j.py; feeds fab_floor's --report only). "
               "The pairs were routed on the 11-14 S0 and are judged against the current S0's rules: impedance_neck and "
               "pair_neck_mismatch are read only as off -> on deltas." % (s0j.get("tag"), s0j.get("PCBR_ROLES")), ""]
    else:
        md += ["Routing and judging share one S0 (the board set in ENV above: router side boards/<id>, judge side "
               "judge/<id> with its own landing report as fab_floor's --report): absolute impedance_neck / "
               "pair_neck_mismatch counts are reportable; the off -> on deltas lead.", ""]
    judges = [j for j in JUDGES if any(os.path.exists(os.path.join(root, "judge", a, "%s_off" % h, "fab_%s.json" % j))
                                       for a, _ in ARMS for h in BOARDS)]
    out["judges"] = judges
    for arm, label in ARMS:
        r = arm_read(root, arm)
        out["arms"][arm] = r
        t = r["totals"]
        lt = "under shared load (~%s/92)" % r["mean_load"]
        tg = r["timing_guards"]
        md += ["## Arm %s" % label, "",
               "pcbr verdict clean %s -> %s (%+d) of %s / %s counted pairs (off / on; PAIR lines without status \"nothing\"); "
               "lost %d, gained %d. KiCad clean (head a8d2baa pair rules + connected) "
               "%s -> %s; lost %d, gained %d. Walls %s." % (
                   t.get("pcbr_off"), t.get("pcbr_on"), t.get("pcbr_on", 0) - t.get("pcbr_off", 0), t.get("pairs_off"), t.get("pairs_on"),
                   len(r["pcbr_lost"]), len(r["pcbr_gained"]), t.get("kicad_off"), t.get("kicad_on"), len(r["kicad_lost"]),
                   len(r["kicad_gained"]), lt), "",
               "Timing guards: every run's wall <= %.0f s: **%s**%s; H40 pcbr seconds= on / off <= %.2f: **%s** (%s -> %s, ratio %s). "
               "Off-arm PAIR fields stripped by the guards at their switch-off values (%s): **%s**%s." % (
                   WALL_MAX_S, tg["wall_le_900"]["verdict"],
                   (" (over: %s; no wall: %s)" % (", ".join(tg["wall_le_900"]["over"]) or "-", ", ".join(tg["wall_le_900"]["no_wall"]) or "-"))
                   if tg["wall_le_900"]["verdict"] == "FAIL" else "",
                   H40_SECONDS_RATIO_MAX, tg["h40_seconds_ratio_le_1.05"]["verdict"], tg["h40_seconds_ratio_le_1.05"]["seconds_off_on"][0],
                   tg["h40_seconds_ratio_le_1.05"]["seconds_off_on"][1], tg["h40_seconds_ratio_le_1.05"]["ratio"],
                   ", ".join("%s=%s" % kv for kv in OFF_VALUES.items()), r["off_fields"]["verdict"],
                   (" (boards %s)" % ", ".join(r["off_fields"]["boards"])) if r["off_fields"]["boards"] else ""), "",
               "Headline (closure's delta under one judge input): %s; totals off -> on: %s. Guards failed on: %s." % (
                   "; ".join("%s records new with the switch on **%d** (must be 0), removed %d" % (
                       j, len(r["detail_new_on"][j]), len(r["detail_removed_on"][j])) for j in judges if j in DETAIL),
                   "; ".join("%s %s -> %s" % (j, r["fab_totals"][j]["off"], r["fab_totals"][j]["on"]) for j in judges),
                   ", ".join(r["guard_failed_boards"]) or "none"), "",
               "| " + " | ".join(["board", "pairs counted off / on", "pcbr clean off -> on", "KiCad clean off -> on"] +
                                  ["%s imp_neck / pair_mm (off, on, delta)" % j for j in judges] +
                                  ["%s new / removed" % j for j in judges if j in DETAIL] +
                                  ["kept pairs", "close=0 lines differing", "nets outside kept differing", "wall s off / on (ratio)"]) + " |",
               "|---|---|---|---|" + "---|" * (len(judges) + len([j for j in judges if j in DETAIL])) + "---|---|---|---|"]
        for h in BOARDS:
            e = r["boards"][h]
            if e.get("missing"):
                md.append("| %s | missing |" % h)
                continue

            def f3(x):
                return "-" if not x else "%s / %s" % ("%d,%d,%+d" % tuple(x["impedance_neck"]), "%d,%d,%+d" % tuple(x["pair_neck_mismatch"]))
            w = e["wall_s"]
            flag = ""
            if h in WATCH and w[2] is not None:
                flag = " **over 1.05**" if w[2] > 1.05 else " (<= 1.05)"
            g = e["guard"]
            fj = {j: e["fab"].get(j) for j in judges}
            cells = (["%s" % h, "%d / %d" % tuple(e["pairs_counted"]), "%d -> %d" % (e["pcbr_clean"][0], e["pcbr_clean"][1]),
                      "%d -> %d" % tuple(e["kicad_clean"]) if e.get("kicad_clean") else "-"] +
                     [f3(fj[j]) for j in judges] +
                     ["%s / %s" % (fj[j].get("detail_new_on"), fj[j].get("detail_removed_on")) if fj[j] else "-"
                      for j in judges if j in DETAIL] +
                     ["%d" % g["kept_pairs"], "%d" % len(g["close0_pair_lines_differing"]),
                      "%d" % len(g["nets_outside_kept_differing"]), "%s / %s (%s)%s" % (w[0], w[1], w[2], flag)])
            md.append("| " + " | ".join(cells) + " |")
        md += ["", "pcbr lost: %s" % ("; ".join(r["pcbr_lost"]) or "none"), "pcbr gained: %s" % ("; ".join(r["pcbr_gained"]) or "none"),
               "KiCad lost: %s" % ("; ".join(r["kicad_lost"]) or "none"), "KiCad gained: %s" % ("; ".join(r["kicad_gained"]) or "none")]
        md += ["%s records new with the switch on: %s" % (j, "; ".join(r["detail_new_on"][j][:20]) or "none") for j in judges if j in DETAIL]
        md += [""]
    with open(js_p, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    with open(md_p, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
