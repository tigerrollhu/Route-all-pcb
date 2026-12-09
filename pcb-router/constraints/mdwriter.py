"""Append one board's section to hardtier/CONSTRAINTS.md (header with method + spec table on first use)."""
import os

import hardrules as H

MD = r"D:\fuether\pcb-route\hardtier\CONSTRAINTS.md"


def header():
    L = ["# Hard-tier boards: reconstructed length / diff-pair constraints (criterion 4)", "",
         "Code: `D:\\fuether\\pcb-route\\constraints\\` (`extract_nets.py` under KiCad python, `hardrules.py`, `run_board.py`, `mdwriter.py`).",
         "Outputs per board: `<board>\\constraints\\hard.kicad_dru` (judge rules), `probe.kicad_dru`, `report.json`, `check.*` + `check_drc.json` (validation).",
         "To judge a re-routed board: put `hard.kicad_dru` next to it as `<name>.kicad_dru` (with its `.kicad_pro`) and run",
         "`kicad-cli pcb drc --format json --severity-all --all-track-errors --units mm`; criterion 4 holds when the report has zero",
         "`length_out_of_range`, `skew_out_of_range`, `diff_pair_gap_out_of_range`, `diff_pair_uncoupled_length_too_long`.", "",
         "## Method", "",
         "1. **Extract** (KiCad 9 python): per net routed length (segments + true arc length), effective net class, pads with",
         "   schematic pin function and position, KiCad diff-pair partner (port of `DRC_ENGINE::MatchDpSuffix`: last non-digit/underscore",
         "   char is `+ - P N`, partner must exist), footprints, tuning-pattern objects (targets, `override_custom_rules`).",
         "2. **Classify**. Memory end devices = parts with >= 8 pads whose pin function is DQn/DQLn/DQUn, or >= 8 DQ-named nets and",
         "   a DRAM part value, plus DIMM/SO-DIMM sockets whose data nets reach no on-board DRAM; flash parts with DQ/DQS pins",
         "   (xSPI NOR) are skipped and noted. Controller = the non-passive part sharing most memory nets. Role of a net from the",
         "   memory pin function, else from its name after vendor prefixes are normalised (DQ/DATA, DM/DMI/DQM/DBI, DQS/RDQS/`DQ_S`",
         "   strobe, WCK, RWDS, CK, CA/CMD/CTL; Olimex `S0S` prefix; RESET/ZQ/VREF/ALERT excluded). **Byte lane** = strobe pair +",
         "   DQ/DM/WCK of the same byte, from pin functions (DQL/DQU, DQ n//8), else net names, else nearest strobe ball (reported).",
         "   A data bus shared by several devices (dual rank) is laned once. **CA group** = CA/CMD/CTL + CK nets per (device set,",
         "   channel); a channel letter counts only if the data nets of those devices carry two channels (so `_B` = active-low and",
         "   `A0` = address bit 0 are not channels); a CA group without CK takes the CK group of the same devices/ranks when that is",
         "   unambiguous. Multi-pad nets that reach the controller and the first device get `A.fromTo('<ctrl>-*','<dev>-*')`",
         "   (fly-by first segment). HyperRAM: DQ+RWDS+CK. SDR SDRAM: one bus group.",
         "   **Diff pairs**: interface from the net leaf, then the net-class name, then the sheet path (USB2/3, PCIe, HDMI incl.",
         "   Allwinner HTX, MIPI incl. CAM lanes, LVDS incl. FPD-Link, SATA, SerDes, SGMII, Ethernet MDI, clock); DDR DQS/CK pairs go",
         "   to the memory groups. Not-high-speed pairs (sense, audio, LED, CAN, RS485, VRP/VRN, ADC inputs) get no rule. An",
         "   unclassified pair gets rules only if the designer marked it (non-Default net class, diff-pair tuning pattern, or an own",
         "   diff-pair rule); otherwise it is reported as ambiguous. Group = interface + bus name with digits masked.",
         "3. **Rules** (`hard.kicad_dru`; in KiCad the last matching rule of a constraint type wins): section 0 = the board's own",
         "   `.kicad_dru` verbatim; section 1 = promoted copies of every own `length`/`skew`/`diff_pair_gap`(min/max)/`diff_pair_uncoupled`",
         "   rule (same condition + layer, `(severity error)`, one copy per constraint family `__ht`/`__htS`/`__htD`, because KiCad's",
         "   matched-length check groups nets by the rule that won for any of length/skew and then applies all of that rule's",
         "   constraints), plus single-family `__htwN` overrides that widen an own rule to the human value for exactly the",
         "   nets/pairs that fail it; section 2 = added `HT_*` rules, all `(severity error)`: one `skew` rule per length",
         "   group, one `diff_pair_gap`+`diff_pair_uncoupled` rule per diff-pair group, one `skew ... (within_diff_pairs)` rule per",
         "   non-memory diff-pair group, `length` windows from tuning-pattern targets on 2-pad nets (patterns with",
         "   `override_custom_rules yes`, or `no` when no own length rule covers the net, so the stored target is the one the tuner",
         "   used; KiCad placeholder targets 1e6 mm / 2147.48 mm, nets with conflicting targets, and nets already in a",
         "   reconstructed skew group are left out). Nets an own rule of the same constraint type may match (tri-state",
         "   evaluation of its condition) are left to the own rule.",
         "4. **Tolerances measured by KiCad itself**: a probe DRC with zero-tolerance `HT_*` rules (skew max 0; gap min 100 mm;",
         "   length min 9999 mm) reports every net's skew/length and every coupled segment's gap. tol = max(spec, human rounded up",
         "   to 0.01 mm). The coupled-gap window is [min(spec_lo, human_min), max(spec_hi, human_max)] because KiCad 9 reports every",
         "   out-of-window coupled segment (any parallel P/N segment pair with nothing between counts as coupled, at any distance).",
         "   Uncoupled length is measured in validation round 0 with that final window (KiCad counts only in-window segments as",
         "   coupled, so it cannot be probed under the min-100 rule) starting from the 5 mm spec, and folded in.",
         "5. **Validate**: `check.kicad_pcb` (copy of ref) + `hard.kicad_dru` as `check.kicad_dru` -> kicad-cli DRC; the four",
         "   constraint types must be 0 and every other violation type must equal the board's own DRC in `ref_table.jsonl`",
         "   (`drc_saved`). Residual violations are folded back and re-run (max 4 rounds). KiCad 9.0.8 DRC is not repeatable",
         "   for some counts: re-running a board's own rules on an identical copy (`constraints\\base\\`, `base_recheck.py`) moves",
         "   `hole_clearance` by up to 4 and `clearance` / `malformed_courtyard` by up to 2. Such boards are marked **PASS (noise)**",
         "   when only those types differ, by <= 4 from that re-run; any other difference would be **CHECK**.", "",
         "KiCad 9.0.8 semantics checked on a synthetic board: `(constraint skew (max X) (within_diff_pairs))` parses and checks",
         "each name-detected pair separately; skew = net length minus the longest net of the rule's group; later rule wins;",
         "`(severity error)` in a rule overrides the project's severity (even `ignore`); gap errors are reported even when",
         "the uncoupled length passes. DRC length = track length (equal to the extractor's sum on WREN; no via length added).",
         "Seen on the real boards: an own `diff_pair_gap (opt X)` rule without min still reports gaps below a min (0.1 mm on the",
         "SO-DIMM DDR5 tester); KiCad computes a negative coupled gap for some arc pairs (-0.14 mm there) and a negative",
         "`(min -0.15mm)` parses and is honoured; the uncoupled length counts only coupled segments inside the gap window.",
         "Limits: one `skew` rule per net, so DDR DQS/CK intra-pair skew is bounded only by its lane/CA group tolerance and",
         "HDMI/MIPI/LVDS lane-to-lane skew (incl. the ADC LVDS data-to-clock lanes on ThunderScope/Haasoscope) is not encoded",
         "(intra-pair wins), except where the board's own rules or tuning targets carry it; pairs KiCad does not detect by name",
         "(`_t/_c`, lower-case `_p/_n`) get no gap/uncoupled check; series-resistor split nets are matched per segment;",
         "fly-by CA groups check only the controller-to-first-device segment.", "",
         "## Spec values used", "",
         "ps are converted at %.1f ps/mm (stripline, Er ~4.0-4.3) -- assumption. KiCad skew is the spread against the longest net," % H.PS_PER_MM,
         "so a +/-X ps window is encoded as spread <= X (conservative).", "",
         "| interface | value used | source | status |", "|---|---|---|---|"]
    for fam, (lane, ca, src, conf) in H.MEM_SPEC.items():
        L.append("| %s byte lane / CA group skew | %.2f / %.2f mm | %s | %s |" % (fam, lane, ca, src, conf))
    for k, (v, src, conf) in H.DP_SPEC.items():
        if v is not None:
            L.append("| %s intra-pair skew | %.3f mm | %s | %s |" % (k, v, src, conf))
    L.append("| diff-pair uncoupled length | %.1f mm | %s | %s |" % UNC())
    L.append("| diff-pair coupled-gap window | nominal -/+%d %% | nominal = net-class diff-pair gap and own-rule gap values | typical/unconfirmed |"
             % int(H.GAP_SPEC_TOL * 100))
    L += ["", "Sources: Intel EMIF Handbook v2 length-matching rules (intel.com/content/www/us/en/docs/programmable/683385/17-0/length-matching-rules.html);",
          "Microchip PolarFire SoC board design guide, skew constraints (onlinedocs.microchip.com, GUID-8DC1D7B1);",
          "Philips/NXP PCIe PCB routing guide (community.nxp.com); TI SNLA426 (PCIe redriver layout); TI SLLA414 / TI USB training;",
          "Cadence 2025 USB design guidelines. The boards' own controller guides (UG586/UG933/UG583, NXP HDGs, ST AN5122, Lattice",
          "TN1265) were not read; every value above is a floor only (tol = max(spec, human)).", "",
          "## Boards", ""]
    return "\n".join(L) + "\n"


def UNC():
    return H.UNCOUPLED_SPEC


WORK = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
# KiCad 9.0.8 counts of these types differ between two DRC runs of the same rules on the same file
NOISE_TYPES = ("hole_clearance", "clearance", "malformed_courtyard")
NOISE_MAX = 4


def verdict_of(rep):
    """(verdict, note). PASS = constraint types 0, every other type equal to the board's own DRC in
    ref_table, same unconnected. PASS (noise) = same, except counts of NOISE_TYPES that also move when the
    board's own rules are simply re-run on an identical copy (constraints/base/base_drc.json)."""
    v = rep["validation"]
    c0 = all(x == 0 for x in v["new_type_counts"].values())
    un = v["unconnected"] == v.get("baseline_unconnected")
    if c0 and un and not v["other_type_diffs"]:
        return "**PASS**", ""
    p = os.path.join(WORK, rep["slug"], "constraints", "base", "base_drc.json")
    if c0 and un and os.path.exists(p):
        import json
        rr = H.by_type_nosev(json.load(open(p, encoding="utf-8")))
        now = v["by_type"]
        d_rr = {k: (rr.get(k, 0), now.get(k, 0)) for k in set(rr) | set(now)
                if k not in H.CONSTRAINT_TYPES and rr.get(k, 0) != now.get(k, 0)}
        if all(k in NOISE_TYPES and abs(a - b) <= NOISE_MAX for k, (a, b) in d_rr.items()):
            return "**PASS (noise)**", (
                "Other-type differences are KiCad DRC run-to-run noise: the board's own rules re-run on an identical copy "
                "give %s (baseline %s); hard.kicad_dru vs that re-run: %s." % (
                    {k: rr.get(k, 0) for k in v["other_type_diffs"]},
                    {k: a for k, (a, b) in v["other_type_diffs"].items()},
                    ("unchanged" if not d_rr else {k: "%d -> %d" % ab for k, ab in d_rr.items()})))
    return "**CHECK**", ""


def f3(x):
    return "%.3f" % x if isinstance(x, (int, float)) else str(x)


def append_board(rep):
    if not os.path.exists(MD):
        with open(MD, "w", encoding="utf-8") as f:
            f.write(header())
    L = ["### %s. %s (`%s`)" % (rep.get("n"), rep.get("board"), rep["slug"]), ""]
    own = rep["own_rules"]
    L.append("- Own `.kicad_dru`: %d rules%s; promoted to error: %s." % (
        len(own), (" (" + ", ".join("%s[%s]" % (r["name"], "/".join(r["types"])) for r in own if set(r["types"]) & {"length", "skew", "diff_pair_gap", "diff_pair_uncoupled"}) + ")") if own else "",
        ", ".join(rep["own_promoted"]) or "none"))
    tp = rep["tp_total"]
    used = rep.get("tp_used", {})
    L.append("- Length data shipped: %s own length/skew rules, %d tuning patterns (%d patterns -> %d nets used as length windows, "
             "override yes/no %d/%d; skipped %s)." % (
                 sum(1 for r in own if set(r["types"]) & {"length", "skew"}), tp, sum(used.values()),
                 sum(len(g["nets"]) for g in rep["len_rules"]), used.get("override_yes", 0), used.get("override_no", 0),
                 {k: v for k, v in rep["tp_skipped"].items() if v}))
    L.append("- Memory: %s; end devices %s; controller %s." % (rep.get("mem_family") or "none", rep.get("mem_ends") or "-", rep.get("mem_ctrl") or "-"))
    if rep["skew_groups"]:
        L += ["", "| length group (KiCad `skew`) | nets | fromTo nets | spec mm | human mm | tol mm |", "|---|---|---|---|---|---|"]
        for g in rep["skew_groups"]:
            L.append("| %s | %d | %d | %.3f | %.4f | %.3f |" % (g["label"], len(g["nets"]), len(g["fromto"]), g["spec"], g["human"], g["tol"]))
    if rep["dp_rules"] or rep["dps_rules"]:
        dps = {g["id"]: g for g in rep["dps_rules"]}
        L += ["", "| diff-pair group | iface | pairs | gap nominal mm | gap window used mm (human min..max) | uncoupled human / tol mm | intra-skew spec / human / tol mm |",
              "|---|---|---|---|---|---|---|"]
        done = set()
        for g in rep["dp_rules"]:
            s = dps.get(g["id"])
            done.add(g["id"])
            L.append("| %s | %s | %d | %s | %.2f..%.2f (%.3f..%.3f) | %.3f / %.2f | %s |" % (
                g["id"], g["iface"], len(g["pairs"]), "/".join(f3(x) for x in g["noms"]), g["lo"], g["hi"],
                g["human_gaps"][0], g["human_gaps"][1], g["human_U"], g["U"],
                ("%.3f / %.4f / %.3f" % (s["spec"], s["human"], s["tol"])) if s else
                ("in memory group" if g["iface"].startswith("mem_") else "own skew rule")))
        for g in rep["dps_rules"]:
            if g["id"] not in done:
                L.append("| %s | %s | %d | own rule | own rule | own rule | %.3f / %.4f / %.3f |" % (
                    g["id"], g["iface"], len(g["pairs"]), g["spec"], g["human"], g["tol"]))
    gov = [g for g in rep["dp_groups_all"] if g["governed_by_own"]]
    if gov:
        L.append("")
        L.append("- Diff pairs whose gap/uncoupled stay with the own (promoted) rules: %d pairs in %d groups." % (
            sum(g["governed_by_own"] for g in gov), len(gov)))
    if rep["len_rules"]:
        L.append("- Tuning-pattern length windows: " + "; ".join(
            "%d net(s) target %.2f..%.2f -> %.2f..%.2f" % (len(g["nets"]), g["tmin"], g["tmax"], g["window"][0], g["window"][1])
            for g in rep["len_rules"]))
    if rep["own_widened"]:
        L.append("- **Own rules widened to the human routing** (original -> widened):")
        for name, lst in rep["own_widened"].items():
            orig = rep["own_original"].get(name, [])
            o = ", ".join("%s(%s)" % (c["type"], " ".join("%s %s" % (k, c[k]) for k in ("min", "max") if c.get(k) is not None)) for c in orig)
            for w in lst:
                ww = ", ".join("%s(%s)" % (c["type"], " ".join("%s %s" % (k, (H.fmt(c[k]) if isinstance(c[k], float) else c[k])) for k in ("min", "max") if c.get(k) is not None)) for c in w["constraints"])
                nets = w["nets"]
                L.append("  - `%s`: %s -> %s for %s" % (name, o, ww, ("%d nets" % len(nets)) if nets and len(nets) > 2 else (", ".join(nets) if nets else "the whole group")))
    v = rep["validation"]
    verdict, noise = verdict_of(rep)
    L.append("- Validation (human routing + hard.kicad_dru): %s. Constraint types now %s (own rules on baseline: %s); other types vs baseline: %s; unconnected %s (baseline %s); rounds %s." % (
        verdict, v["new_type_counts"], v["baseline_constraint_counts"],
        "unchanged" if not v["other_type_diffs"] else v["other_type_diffs"], v["unconnected"], v.get("baseline_unconnected"), v["iters"]))
    if noise:
        L.append("  - " + noise)
    if rep["undetected_pairs"]:
        L.append("- Pair-like nets KiCad does not detect (no gap/uncoupled check): %d, e.g. %s." % (
            len(rep["undetected_pairs"]), ", ".join("/".join(p) for p in rep["undetected_pairs"][:4])))
    if rep.get("excluded_pairs"):
        L.append("- Not-high-speed pairs without rule: %d (%s)." % (
            len(rep["excluded_pairs"]), ", ".join(p[0] for p in rep["excluded_pairs"][:6])
            + (", ..." if len(rep["excluded_pairs"]) > 6 else "")))
    other = [n for n in rep["notes"] if n.startswith("non-DRAM") or n.startswith("data bus shared") or "merged with" in n]
    if other:
        L.append("- Classifier notes: " + " | ".join(other[:6]))
    amb = [n for n in rep["notes"] if n.startswith("AMBIGUOUS") or "alone" in n]
    if amb:
        L.append("- Ambiguities: " + " | ".join(amb[:8]) + (" | ... (%d more in report.json)" % (len(amb) - 8) if len(amb) > 8 else ""))
    if rep["unattributed"] or rep["probe_unattributed"]:
        L.append("- Unattributed constraint reports: %d probe / %d final (see report.json)." % (len(rep["probe_unattributed"]), len(rep["unattributed"])))
    L.append("")
    sec = "\n".join(L) + "\n"
    txt = open(MD, encoding="utf-8").read()
    tag = "(`%s`)" % rep["slug"]
    start = -1
    for ln_start in [i for i in range(len(txt)) if txt.startswith("### ", i)]:
        eol = txt.find("\n", ln_start)
        if tag in txt[ln_start:eol]:
            start = ln_start
            break
    if start >= 0:  # replace this board's earlier section
        nxt = txt.find("\n### ", start + 4)
        end = len(txt) if nxt < 0 else nxt + 1
        txt = txt[:start] + sec + txt[end:]
        with open(MD, "w", encoding="utf-8") as f:
            f.write(txt)
    else:
        with open(MD, "a", encoding="utf-8") as f:
            f.write(sec)
