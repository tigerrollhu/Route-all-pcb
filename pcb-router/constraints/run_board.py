"""Reconstruct length / diff-pair constraints for one hard-tier board and validate them with KiCad DRC.

  venv\\Scripts\\python.exe run_board.py <slug> [<slug> ...] [--force]

Per board (outputs in <board>\\constraints\\):
  nets.json        extract_nets.py (KiCad python): per-net length, class, pads, diff-pair partner
  probe.kicad_dru  own rules + promoted copies + HT_* probe rules with zero tolerance (measures the
                   human routing with KiCad's own DRC: lengths, skews, coupled gaps, uncoupled lengths)
  hard.kicad_dru   final rules: own rules verbatim, promoted/widened copies, HT_* rules with
                   tol = max(spec, human rounded up)
  check.kicad_pcb/.kicad_pro/.kicad_dru  copy of ref + hard rules; check_drc.json = validation
  report.json      everything measured / decided; a section is appended to hardtier\\CONSTRAINTS.md
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, r"D:\fuether\pcb-route\harness")
from kicad_env import KICAD_CLI, KICAD_PY, kicad_env  # noqa: E402
import hardrules as H  # noqa: E402

WORK = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
REF_TABLE = r"D:\fuether\pcb-route\hardtier\ref_table.jsonl"
MD = r"D:\fuether\pcb-route\hardtier\CONSTRAINTS.md"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def ref_row(slug):
    row = None
    if os.path.exists(REF_TABLE):
        for line in open(REF_TABLE, encoding="utf-8"):
            r = json.loads(line)
            if r.get("slug") == slug:
                row = r
    return row


def run_drc(pcb, out):
    if os.path.exists(out):
        os.remove(out)
    t0 = time.time()
    p = subprocess.run([KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm",
                        "--all-track-errors", "-o", out, pcb], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=kicad_env())
    if not os.path.exists(out):
        raise RuntimeError("DRC failed: " + p.stdout[-1000:] + p.stderr[-1000:])
    log("  DRC %.0f s" % (time.time() - t0))
    return json.load(open(out, encoding="utf-8"))


def safe_name(n):
    return n.replace("\\", "?").replace("'", "?").replace('"', "?")


class Board:
    def __init__(self, slug):
        self.slug = slug
        self.bd = os.path.join(WORK, slug)
        self.cd = os.path.join(self.bd, "constraints")
        os.makedirs(self.cd, exist_ok=True)
        self.row = ref_row(slug)
        self.n = self.row.get("n") if self.row else None
        self.notes = []

    # ------------------------------------------------------------------ setup
    def extract(self, force=False):
        out = os.path.join(self.cd, "nets.json")
        ref = os.path.join(self.bd, "ref.kicad_pcb")
        if force or not os.path.exists(out) or os.path.getmtime(out) < os.path.getmtime(ref) \
                or os.path.getmtime(out) < os.path.getmtime(os.path.join(HERE, "extract_nets.py")):
            log("  extract")
            p = subprocess.run([KICAD_PY, os.path.join(HERE, "extract_nets.py"), ref, out], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", env=kicad_env(), timeout=3600)
            if p.returncode != 0:
                raise RuntimeError(p.stdout[-800:] + p.stderr[-800:])
        self.data = json.load(open(out, encoding="utf-8"))
        self.nets = self.data["nets"]
        for nm, r in self.nets.items():
            r["name"] = nm

    def load_own(self):
        p = os.path.join(self.bd, "ref.kicad_dru")
        self.own_text = open(p, encoding="utf-8", errors="replace").read() if os.path.exists(p) else ""
        self.own = H.parse_dru(self.own_text)
        for r in self.own:
            r["ev"] = H.CondEval(r["condition"])

        def has(r, t):
            for c in r["constraints"]:
                if c["type"] == t and (t != "diff_pair_gap" or c.get("min") is not None or c.get("max") is not None):
                    return True
            return False
        self.own_len = [r for r in self.own if has(r, "length")]
        self.own_skew = [r for r in self.own if has(r, "skew")]
        self.own_dp = [r for r in self.own if has(r, "diff_pair_gap") or has(r, "diff_pair_uncoupled")]
        self.promote = [r for r in self.own if (r in self.own_len or r in self.own_skew or r in self.own_dp)]

    def governed(self, rules, net):
        r = self.nets.get(net)
        if r is None:
            return False
        return any(x["ev"].eval(r) is not False for x in rules)

    # ------------------------------------------------------------------ classification
    def classify(self):
        self.mem = H.classify(self.data, self.own, self.n, self.notes)
        self.dpg = H.classify_pairs(self.nets, self.mem)
        self.undet = H.undetected_pair_like(self.nets)
        assigned = set()
        self.skew_groups = []
        # Designer's grouping classes: if >= 75 % of a memory group sits in one non-Default class
        # and the rest is in Default, the Default nets were left out of matching by the designer:
        # move them to their own group.
        split = []
        for g in self.mem["memory"]:
            cls = [self.nets[n].get("netclass") or "Default" for n in g["nets"]]
            nd = [c for c in cls if c != "Default"]
            top = max(set(nd), key=nd.count) if nd else None
            if top and nd.count(top) >= 0.75 * len(cls) and set(cls) <= {top, "Default"} and "Default" in cls:
                rest = [n for n, c in zip(g["nets"], cls) if c == "Default"]
                main = dict(g, nets=[n for n, c in zip(g["nets"], cls) if c == top])
                self.notes.append("group %s/%s: %d nets in class Default left out of class %s -> separate group (%s)"
                                  % (g["kind"], g["dev"], len(rest), top, ", ".join(rest)))
                split.append(main)
                split.append(dict(g, nets=rest, unclassed=True))
            else:
                split.append(g)
        self.mem["memory"] = split
        for i, g in enumerate(self.mem["memory"]):
            keep = []
            for n in g["nets"]:
                if n in assigned:
                    self.notes.append("net %s already in another group (skipped in %s)" % (n, g["kind"]))
                    continue
                if self.governed(self.own_skew, n):
                    self.notes.append("net %s governed by an own skew rule (left to it)" % n)
                    continue
                keep.append(n)
            if len(keep) < 2:
                continue
            assigned.update(keep)
            label = {"lane": "lane %s %s" % (g["dev"], ",".join(g.get("strobe", [])[:1])),
                     "ca": "CA/CMD+CK %s%s" % ("+".join(g.get("devs", [g["dev"]])), (" ch" + g["chan"]) if g.get("chan") else ""),
                     "hyperram": "HyperRAM DQ/RWDS/CK %s" % g["dev"], "sdram": "SDRAM bus %s" % g["dev"]}[g["kind"]]
            if g.get("unclassed"):
                label += " (class Default part)"
            spec_lane, spec_ca, src, conf = H.MEM_SPEC[g["family"]]
            spec = spec_ca if g["kind"] == "ca" else spec_lane
            self.skew_groups.append({"id": "mem%02d_%s" % (i, g["kind"]), "label": label, "family": g["family"],
                                     "kind": g["kind"], "nets": keep,
                                     "fromto": {k: v for k, v in g["fromto"].items() if k in keep},
                                     "spec": round(spec, 3), "src": src, "conf": conf})
        # diff-pair groups. Not-high-speed pairs (sense, audio, LED, CAN, RS485, VRP/VRN) get no rule; an
        # unclassified pair gets rules only if the designer marked it: a non-Default net class, a diff-pair
        # tuning pattern, or an own diff-pair rule that may match it. Otherwise it is reported, not guessed.
        tpmode = {}
        for t in self.data.get("tuning_patterns", []):
            tpmode.setdefault(t.get("net"), set()).add(t.get("mode"))

        def marked(p):
            for nn in p:
                ncs = [x for x in (self.nets[nn].get("netclass") or "Default").split(",") if x and x != "Default"]
                if ncs or (tpmode.get(nn, set()) & {"diff_pair", "diff_pair_skew"}) or self.governed(self.own_dp, nn):
                    return True
            return False
        self.excluded_pairs, self.unmarked_pairs = [], []
        keep = []
        for g in self.dpg:
            if g["iface"] == "nonhs":
                self.excluded_pairs += g["pairs"]
                continue
            if g["iface"] == "other":
                um = [p for p in g["pairs"] if not marked(p)]
                if um:
                    self.unmarked_pairs += um
                    g = dict(g, pairs=[p for p in g["pairs"] if marked(p)])
                    if not g["pairs"]:
                        continue
            keep.append(g)
        if self.excluded_pairs:
            self.notes.append("EXCLUDED (not high-speed, no rule): %d pairs: %s" % (
                len(self.excluded_pairs), ", ".join(p[0] for p in self.excluded_pairs[:12])))
        if self.unmarked_pairs:
            self.notes.append("AMBIGUOUS: %d unclassified pairs in class Default without diff-pair tuning pattern or own rule: "
                              "no rule (%s)" % (len(self.unmarked_pairs), ", ".join(p[0] for p in self.unmarked_pairs[:12])))
        self.dpg_all = self.dpg
        self.dpg = keep
        self.dp_rules, self.dps_rules = [], []
        for g in self.dpg:
            pairs = [p for p in g["pairs"] if not (self.governed(self.own_dp, p[0]) or self.governed(self.own_dp, p[1]))]
            gov = len(g["pairs"]) - len(pairs)
            if gov:
                g["governed_by_own"] = gov
            if pairs:
                noms = set()
                for p in pairs:
                    for nn in p:
                        nc = self.nets[nn].get("netclass") or "Default"
                        v = self.data["netclasses"].get(nc, self.data["netclasses"].get("Default", {})).get("diff_pair_gap")
                        if v:
                            noms.add(round(v, 4))
                        for r in self.own:
                            if r["ev"].eval(self.nets[nn]) is False:
                                continue
                            for c in r["constraints"]:
                                if c["type"] == "diff_pair_gap":
                                    for k in ("min", "opt", "max"):
                                        if c.get(k) and H.to_mm(c[k]):
                                            noms.add(round(H.to_mm(c[k]), 4))
                noms = sorted(noms) or [0.1]
                self.dp_rules.append({"id": g["id"], "iface": g["iface"], "pairs": pairs, "noms": noms,
                                      "spec_lo": round(noms[0] * (1 - H.GAP_SPEC_TOL), 4),
                                      "spec_hi": round(noms[-1] * (1 + H.GAP_SPEC_TOL), 4)})
            spec = H.DP_SPEC[g["iface"]][0]
            if spec is None:
                continue
            sp = [p for p in g["pairs"] if p[0] not in assigned and p[1] not in assigned
                  and not (self.governed(self.own_skew, p[0]) or self.governed(self.own_skew, p[1]))]
            if sp:
                self.dps_rules.append({"id": g["id"], "iface": g["iface"], "pairs": sp, "spec": spec})
        # tuning-pattern lengths: a pattern's stored target window is the designer's length target when it
        # overrides the rules, or (override_custom_rules no) when no own length rule covers the net, so the
        # stored value is the one the tuner used. Placeholder targets (KiCad default 1e6 mm, INT_MAX nm =
        # 2147.48 mm) and diff_pair_skew patterns carry no length target.
        self.len_rules = []
        tp = self.data.get("tuning_patterns", [])
        per_net = {}
        skipped = {"no_target": 0, "skew_mode": 0, "multipad": 0, "governed": 0, "missing": 0, "in_skew_group": 0,
                   "conflicting": 0}
        used = {"override_yes": 0, "override_no": 0}
        for t in tp:
            if t.get("mode") == "diff_pair_skew":
                skipped["skew_mode"] += 1
                continue
            a, b, tg = t.get("tmin"), t.get("tmax"), t.get("target")
            if not all(isinstance(x, float) for x in (a, b, tg)) or not (0 < tg < 1000 and b < 1000 and a <= b):
                skipped["no_target"] += 1
                continue
            nn = [t["net"]]
            if t.get("mode") == "diff_pair" and self.nets.get(t["net"], {}).get("dp_partner"):
                nn.append(self.nets[t["net"]]["dp_partner"])
            took = False
            for n in nn:
                if n not in self.nets:
                    skipped["missing"] += 1
                elif len(self.nets[n]["pads"]) != 2:
                    skipped["multipad"] += 1
                elif self.governed(self.own_len, n):
                    skipped["governed"] += 1
                elif n in assigned:
                    skipped["in_skew_group"] += 1  # matching already encoded; no absolute window on top
                else:
                    per_net.setdefault(n, []).append((a, b))
                    took = True
            if took:
                used["override_yes" if t.get("override") == "yes" else "override_no"] += 1
        win = {}
        for n, ws in per_net.items():
            if len(set(ws)) > 1:
                skipped["conflicting"] += 1
                self.notes.append("AMBIGUOUS: net %s has %d different tuning targets %s: no length window"
                                  % (n, len(set(ws)), sorted(set(ws))))
                continue
            win.setdefault(ws[0], set()).add(n)
        for i, ((a, b), ns) in enumerate(sorted(win.items())):
            self.len_rules.append({"id": "len%02d" % i, "nets": sorted(ns), "tmin": round(a, 4), "tmax": round(b, 4)})
        self.tp_skipped = skipped
        self.tp_used = used

    # ------------------------------------------------------------------ rule text
    def cond(self, names, fromto=None):
        names = [safe_name(n) for n in names]
        if fromto:
            return H.group_cond(names, {safe_name(k): v for k, v in fromto.items()})
        return H.name_cond(names)

    def section1(self, widened):
        out = ["", "# ===== section 1: promoted copies (severity error) of this board's own length / skew / diff-pair rules",
               "# (same condition and layer; '__htw' rules widen an own rule to the shipped human routing where it fails)"]
        self.rule_names = set(r["name"] for r in self.own)
        for r in self.promote:
            cons = [c for c in r["constraints"] if c["type"] in ("length", "skew", "diff_pair_gap", "diff_pair_uncoupled")]
            sev = "error"  # promoted whatever the own rule / project severity was (recorded in report.json)
            msg = "own rule %s had (severity %s): promoted copy is error" % (r["name"], r["severity"])
            if r["severity"] and r["severity"] != "error" and msg not in self.notes:
                self.notes.append(msg)
            # one copy per constraint family: KiCad's matched-length check groups items by the rule that won
            # for ANY of length/skew and then applies every constraint of that rule, so a copy holding both
            # length and skew would re-impose its length window on nets whose length override is a later rule
            fams = [("", [c for c in cons if c["type"] == "length"]), ("S", [c for c in cons if c["type"] == "skew"]),
                    ("D", [c for c in cons if c["type"] in ("diff_pair_gap", "diff_pair_uncoupled")])]
            fams = [(suf, cs) for suf, cs in fams if cs]
            for suf, cs in fams:
                nm = r["name"] + "__ht" + (suf if len(fams) > 1 else "")
                self.rule_names.add(nm)
                out.append(H.emit_rule(nm, cs, r["condition"], r["layer"], sev))
            for k, (cons_w, names) in enumerate(widened.get(r["name"], [])):
                wn = r["name"] + "__htw%d" % k
                self.rule_names.add(wn)
                c0 = "(%s) && " % r["condition"] if r["condition"] else ""
                cnd = c0 + "(%s)" % self.cond(names) if names else (r["condition"] or "")
                out.append(H.emit_rule(wn, cons_w, cnd, r["layer"], sev))
        return out

    def write_rules(self, path, probe, st):
        L = ["(version 1)", "", "# ===== section 0: this board's own rules (ref.kicad_dru), verbatim"]
        for line in self.own_text.splitlines():
            if line.strip().startswith("(version"):
                continue
            L.append(line)
        L += self.section1(self.widen_specs(st))
        L += ["", "# ===== section 2: reconstructed constraints (hardtier/CONSTRAINTS.md); tol = max(spec, human)"]
        for g in self.skew_groups:
            tol = 0.0 if probe else st["skew"][g["id"]]
            L.append("# %s: %d nets, spec %.3f mm, human %s" % (g["label"], len(g["nets"]), g["spec"],
                                                             "-" if probe else "%.4f mm" % st["skew_h"].get(g["id"], 0)))
            L.append(H.emit_rule("HT_" + g["id"], [{"type": "skew", "max": tol}], self.cond(g["nets"], g["fromto"])))
        for g in self.dp_rules:
            names = [n for p in g["pairs"] for n in p]
            c = self.cond(names)
            if probe:
                # gap only: every coupled segment fails min 100 mm and reports its gap. Uncoupled length is NOT
                # probed here: KiCad counts as coupled only segments inside the gap window of the rule in force,
                # so under this rule it would equal the whole net length. It is measured by validation round 0
                # with the final window (uncoupled max starts at the spec value) and folded in.
                L.append(H.emit_rule("HT_" + g["id"] + "_G", [{"type": "diff_pair_gap", "min": 100.0}], c))
            else:
                s = st["dp"][g["id"]]
                L.append("# %s: %d pairs, nominal gap %s mm" % (g["iface"], len(g["pairs"]), g["noms"]))
                L.append(H.emit_rule("HT_" + g["id"] + "_D", [
                    {"type": "diff_pair_gap", "min": s["lo"], "opt": g["noms"][0], "max": s["hi"]},
                    {"type": "diff_pair_uncoupled", "max": s["U"]}], c))
        for g in self.dps_rules:
            names = [n for p in g["pairs"] for n in p]
            tol = 0.0 if probe else st["dps"][g["id"]]
            L.append(H.emit_rule("HT_" + g["id"] + "_S", [{"type": "skew", "max": tol, "flags": ["within_diff_pairs"]}],
                                 self.cond(names)))
        for g in self.len_rules:
            if probe:
                cons = [{"type": "length", "min": 9999.0}]
            else:
                a, b = st["len"][g["id"]]
                cons = [{"type": "length", "min": a, "max": b}]
            L.append(H.emit_rule("HT_" + g["id"], cons, self.cond(g["nets"])))
        L.append("")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(L))

    # ------------------------------------------------------------------ own-rule widening
    def widen_specs(self, st):
        """own rule name -> list of (constraints, net names) overrides."""
        res = {}
        for r in self.promote:
            w = st["own"].get(r["name"])
            if not w:
                continue
            lst = []
            cons = [dict(c) for c in r["constraints"] if c["type"] in ("length", "skew", "diff_pair_gap", "diff_pair_uncoupled")]
            if w.get("len"):
                cw = []
                for c in cons:
                    c = dict(c)
                    if c["type"] == "length":
                        acts = list(w["len"].values())
                        if c.get("min") is not None and min(acts) < H.to_mm(c["min"]):
                            c["min"] = H.floor01(min(acts))
                        if c.get("max") is not None and max(acts) > H.to_mm(c["max"]):
                            c["max"] = H.ceil01(max(acts))
                        if c.get("opt") is not None and c.get("min") is not None and c.get("max") is not None:
                            lo = c["min"] if isinstance(c["min"], float) else H.to_mm(c["min"])
                            hi = c["max"] if isinstance(c["max"], float) else H.to_mm(c["max"])
                            if not (lo <= H.to_mm(c["opt"]) <= hi):
                                c["opt"] = None
                    cw.append(c)
                # each override carries only the constraint type it widens: a later rule wins per type,
                # so a copied original length window in the skew override would undo the length override
                lst.append(([c for c in cw if c["type"] == "length"], sorted(w["len"])))
            if w.get("skew") is not None:
                cw = []
                for c in cons:
                    c = dict(c)
                    if c["type"] == "skew" and c.get("max") is not None and w["skew"] > H.to_mm(c["max"]):
                        c["max"] = H.ceil01(w["skew"])
                    if c["type"] == "skew":
                        cw.append(c)
                lst.append((cw, None))
            for pk, pv in sorted(w.get("dp", {}).items()):
                cw = []
                for c in [c for c in cons if c["type"] in ("diff_pair_gap", "diff_pair_uncoupled")]:
                    c = dict(c)
                    if c["type"] == "diff_pair_gap" and pv.get("gaps"):
                        if c.get("min") is not None and min(pv["gaps"]) < H.to_mm(c["min"]):
                            c["min"] = H.floor01s(min(pv["gaps"]))
                        if c.get("max") is not None and max(pv["gaps"]) > H.to_mm(c["max"]):
                            c["max"] = H.ceil01(max(pv["gaps"]))
                    if c["type"] == "diff_pair_uncoupled" and pv.get("U") is not None and c.get("max") is not None \
                            and pv["U"] > H.to_mm(c["max"]):
                        c["max"] = H.ceil01(pv["U"])
                    cw.append(c)
                lst.append((cw, list(pk)))
            if lst:
                res[r["name"]] = lst
        return res

    def own_base(self, rule):
        if rule is None:
            return None
        for r in self.promote:
            if rule.startswith(r["name"] + "__ht"):
                return r["name"]
        for r in self.promote:
            if rule == r["name"]:
                return r["name"]
        return None

    # ------------------------------------------------------------------ measurement -> tolerances
    def absorb(self, viols, st, final=False):
        """Fold measured values (probe) or residual violations (validation) into the state."""
        changed = 0
        gid_skew = {"HT_" + g["id"]: g["id"] for g in self.skew_groups}
        gid_dpU = {}
        gid_dpG = {"HT_" + g["id"] + "_G": g["id"] for g in self.dp_rules}
        gid_dpD = {"HT_" + g["id"] + "_D": g["id"] for g in self.dp_rules}
        gid_dps = {"HT_" + g["id"] + "_S": g["id"] for g in self.dps_rules}
        gid_len = {"HT_" + g["id"]: g["id"] for g in self.len_rules}
        for v in viols:
            t, rule, nums = v["type"], v["rule"], v["nums"]
            if t not in H.CONSTRAINT_TYPES or not nums:
                continue
            if t == "skew_out_of_range" and len(nums) >= 2:
                val = abs(nums[1])
                if rule in gid_skew:
                    g = gid_skew[rule]
                    st["skew_h"][g] = max(st["skew_h"].get(g, 0.0), val)
                    st["skew_n"][g] = st["skew_n"].get(g, 0) + 1
                    changed += 1
                    continue
                if rule in gid_dps:
                    g = gid_dps[rule]
                    st["dps_h"][g] = max(st["dps_h"].get(g, 0.0), val)
                    changed += 1
                    continue
                b = self.own_base(rule)
                if b:
                    w = st["own"].setdefault(b, {})
                    w["skew"] = max(w.get("skew") or 0.0, val)
                    changed += 1
                    continue
            elif t == "length_out_of_range":
                val = nums[-1]
                if rule in gid_len:
                    g = gid_len[rule]
                    for n in v["nets"][:1]:
                        st["len_h"].setdefault(g, {})[n] = val
                    changed += 1
                    continue
                b = self.own_base(rule)
                if b and v["nets"]:
                    st["own"].setdefault(b, {}).setdefault("len", {})[v["nets"][0]] = val
                    changed += 1
                    continue
            elif t in ("diff_pair_gap_out_of_range", "diff_pair_uncoupled_length_too_long"):
                val = nums[-1]
                pk = tuple(sorted(v["nets"][:2]))
                key = None
                for d in (gid_dpU, gid_dpG, gid_dpD):
                    if rule in d:
                        key = d[rule]
                if key is not None:
                    h = st["dp_h"].setdefault(key, {"gaps": [], "U": 0.0})
                    if t == "diff_pair_gap_out_of_range":
                        h["gaps"].append(val)
                    else:
                        h["U"] = max(h["U"], val)
                    changed += 1
                    continue
                b = self.own_base(rule)
                if b:
                    pv = st["own"].setdefault(b, {}).setdefault("dp", {}).setdefault(pk, {"gaps": [], "U": None})
                    if t == "diff_pair_gap_out_of_range":
                        pv["gaps"].append(val)
                    else:
                        pv["U"] = max(pv["U"] or 0.0, val)
                    changed += 1
                    continue
            st["unattributed"].append(v["type"] + " | " + str(rule) + " | " + v["desc"][-120:])
        self.tolerances(st)
        return changed

    def tolerances(self, st):
        for g in self.skew_groups:
            h = st["skew_h"].get(g["id"], 0.0)
            st["skew"][g["id"]] = max(g["spec"], H.ceil01(h)) if h > 0 else g["spec"]
        for g in self.dp_rules:
            h = st["dp_h"].get(g["id"], {"gaps": [], "U": 0.0})
            lo, hi = g["spec_lo"], g["spec_hi"]
            if h["gaps"]:
                lo = min(lo, H.floor01s(min(h["gaps"])))
                hi = max(hi, H.ceil01(max(h["gaps"])))
            U = max(H.UNCOUPLED_SPEC[0], H.ceil01(h["U"])) if h["U"] > 0 else H.UNCOUPLED_SPEC[0]
            st["dp"][g["id"]] = {"lo": lo, "hi": hi, "U": U}
        for g in self.dps_rules:
            h = st["dps_h"].get(g["id"], 0.0)
            st["dps"][g["id"]] = max(g["spec"], H.ceil01(h)) if h > 0 else g["spec"]
        for g in self.len_rules:
            h = st["len_h"].get(g["id"], {})
            a, b = g["tmin"], g["tmax"]
            if h:
                a = min(a, H.floor01(min(h.values())))
                b = max(b, H.ceil01(max(h.values())))
            st["len"][g["id"]] = (a, b)

    # ------------------------------------------------------------------ main
    def run(self, force=False):
        t0 = time.time()
        log(self.slug, "n=%s" % self.n)
        self.extract(force)
        self.load_own()
        self.classify()
        st = {"skew": {}, "skew_h": {}, "skew_n": {}, "dp": {}, "dp_h": {}, "dps": {}, "dps_h": {},
              "len": {}, "len_h": {}, "own": {}, "unattributed": []}
        for ext in (".kicad_pcb", ".kicad_pro"):
            src = os.path.join(self.bd, "ref" + ext)
            dst = os.path.join(self.cd, "check" + ext)
            if force or not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(src):
                shutil.copy(src, dst)
        check = os.path.join(self.cd, "check.kicad_pcb")
        # probe
        probe = os.path.join(self.cd, "probe.kicad_dru")
        self.write_rules(probe, True, st)
        shutil.copy(probe, os.path.join(self.cd, "check.kicad_dru"))
        log("  probe: %d skew groups, %d dp groups, %d intra-skew groups, %d length rules, %d own rules promoted"
            % (len(self.skew_groups), len(self.dp_rules), len(self.dps_rules), len(self.len_rules), len(self.promote)))
        rep = run_drc(check, os.path.join(self.cd, "probe_drc.json"))
        viols = H.parse_violations(rep, self.rule_names)
        self.absorb(viols, st)
        st["probe_unattributed"] = list(st["unattributed"])
        st["unattributed"] = []
        hard = os.path.join(self.cd, "hard.kicad_dru")
        iters = []
        for it in range(4):
            self.write_rules(hard, False, st)
            shutil.copy(hard, os.path.join(self.cd, "check.kicad_dru"))
            rep = run_drc(check, os.path.join(self.cd, "check_drc.json"))
            viols = H.parse_violations(rep, self.rule_names)
            resid = [v for v in viols if v["type"] in H.CONSTRAINT_TYPES]
            iters.append(len(resid))
            log("  validation iter %d: %d constraint violations" % (it, len(resid)))
            if not resid:
                break
            self.absorb(resid, st)
        self.validation = {"iters": iters, "by_type": H.by_type_nosev(rep), "unconnected": len(rep.get("unconnected_items", []))}
        base = H.by_type_nosev(self.row["drc_saved"]["by_type"]) if self.row and self.row.get("drc_saved") else {}
        diffs = {}
        for k in set(base) | set(self.validation["by_type"]):
            if k in H.CONSTRAINT_TYPES:
                continue
            a, b = base.get(k, 0), self.validation["by_type"].get(k, 0)
            if a != b:
                diffs[k] = (a, b)
        self.validation["other_type_diffs"] = diffs
        self.validation["new_type_counts"] = {k: self.validation["by_type"].get(k, 0) for k in H.CONSTRAINT_TYPES}
        self.validation["baseline_constraint_counts"] = {k: base.get(k, 0) for k in H.CONSTRAINT_TYPES}
        self.validation["baseline_unconnected"] = self.row["drc_saved"]["unconnected"] if self.row and self.row.get("drc_saved") else None
        self.st = st
        self.secs = time.time() - t0
        self.save_report()
        log("  done %.0f s" % self.secs)

    def save_report(self):
        st = self.st
        widened = self.widen_specs(st)
        rep = {
            "slug": self.slug, "n": self.n, "board": self.row.get("board") if self.row else None,
            "own_rules": [{"name": r["name"], "types": sorted(set(c["type"] for c in r["constraints"]))} for r in self.own],
            "own_promoted": [r["name"] for r in self.promote],
            "own_widened": {k: [{"nets": names, "constraints": [{x: c.get(x) for x in ("type", "min", "opt", "max")} for c in cw]}
                                for cw, names in v] for k, v in widened.items()},
            "own_original": {r["name"]: [{x: c.get(x) for x in ("type", "min", "opt", "max")} for c in r["constraints"]
                                         if c["type"] in ("length", "skew", "diff_pair_gap", "diff_pair_uncoupled")]
                             for r in self.promote},
            "skew_groups": [dict(g, human=st["skew_h"].get(g["id"], 0.0), tol=st["skew"][g["id"]],
                                 reported=st["skew_n"].get(g["id"], 0)) for g in self.skew_groups],
            "dp_rules": [dict(g, human_gaps=[min(st["dp_h"].get(g["id"], {}).get("gaps") or [0]),
                                             max(st["dp_h"].get(g["id"], {}).get("gaps") or [0])],
                              human_U=st["dp_h"].get(g["id"], {}).get("U", 0.0), **st["dp"][g["id"]]) for g in self.dp_rules],
            "dps_rules": [dict(g, human=st["dps_h"].get(g["id"], 0.0), tol=st["dps"][g["id"]]) for g in self.dps_rules],
            "len_rules": [dict(g, human=st["len_h"].get(g["id"], {}), window=st["len"][g["id"]]) for g in self.len_rules],
            "dp_groups_all": [{"id": g["id"], "iface": g["iface"], "pairs": len(g["pairs"]),
                               "governed_by_own": g.get("governed_by_own", 0)} for g in self.dpg],
            "excluded_pairs": self.excluded_pairs, "unmarked_pairs": self.unmarked_pairs,
            "undetected_pairs": self.undet, "tp_total": len(self.data.get("tuning_patterns", [])),
            "tp_skipped": self.tp_skipped, "tp_used": self.tp_used, "notes": self.notes, "validation": self.validation,
            "unattributed": st["unattributed"], "probe_unattributed": st.get("probe_unattributed", []),
            "mem_family": self.mem.get("family"), "mem_ends": self.mem.get("ends"), "mem_ctrl": self.mem.get("ctrl"),
            "secs": round(self.secs),
        }
        json.dump(rep, open(os.path.join(self.cd, "report.json"), "w", encoding="utf-8"), indent=1, default=str)
        self.report = rep


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv
    for slug in args:
        b = Board(slug)
        if "--dry" in sys.argv:
            b.extract(force)
            b.load_own()
            b.classify()
            st = {"skew": {}, "skew_h": {}, "skew_n": {}, "dp": {}, "dp_h": {}, "dps": {}, "dps_h": {},
                  "len": {}, "len_h": {}, "own": {}, "unattributed": []}
            b.write_rules(os.path.join(b.cd, "probe.kicad_dru"), True, st)
            for g in b.skew_groups:
                print("SKEW", g["id"], g["label"], len(g["nets"]), "fromto", len(g["fromto"]), g["nets"][:12])
            for g in b.dp_rules:
                print("DP", g["id"], len(g["pairs"]), g["noms"], g["pairs"][:3])
            for g in b.dps_rules:
                print("DPS", g["id"], len(g["pairs"]))
            for g in b.len_rules:
                print("LEN", g["id"], g["tmin"], g["tmax"], g["nets"])
            print("tp skipped", b.tp_skipped, "used", b.tp_used, "promote", [r["name"] for r in b.promote])
            print("excluded", len(b.excluded_pairs), "unmarked", len(b.unmarked_pairs))
            print("undetected", b.undet[:10])
            for n in b.notes:
                print("NOTE", n)
            continue
        try:
            b.run(force)
            import mdwriter
            mdwriter.append_board(b.report)
        except Exception as e:
            import traceback
            traceback.print_exc()
            log("FAILED", slug, repr(e))


if __name__ == "__main__":
    main()
