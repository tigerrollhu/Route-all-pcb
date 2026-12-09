"""Leak test (owner: G; director / coordinator 11-14; v3 = results\\AUDIT_LEAK.md section 6): does the router read
the human's copper? Any python >= 3.8, no KiCad for prepare / compare; `run` drives the benchmark box.

  python leak_test.py prepare|run|compare|all <root> [--suite pipeline|ht|m4a] [--arms a,same,...] [--tag TAG]
                      [--label L] [--env K=V ...] [--workers 4] [--jobs 24] [--timeout 1800] [--sample F] [--code DIR]

Every arm but `a` makes ONE change to the human's copper (the stripped board stays the same), so a difference names
the read it exercises. Arm `a` routes an unchanged copy of the human original (the board file plus its same-stem
sidecars), arm `same` another unchanged copy at another path: the control. If `same` is not identical, the router
is nondeterministic on that board and the test is void there.
  broad arms (every board):
  del     every track (segment, arc) and via deleted
  shift   every track +0.5 mm in x, every via (size) +0.1 mm
  vias    every second via deleted (1st, 3rd, ...); a board with 0 vias gets 3 vias at track midpoints
  wl      every track +0.5 mm in x and every 4th track over 1 mm replaced by a 1 mm detour
  width   per net, the tracks at the net's narrowest width x0.7 (sample mode D) or x1.5 (mode S)
  inner   every track on an inner copper layer deleted
  drc     3 clearance violations: a copy of a track of another net, 0.05 mm off it        (also R11)
  fill    every zone's filled_polygon / fill_segments dropped
  b       (first calibration) mode D boards: del; mode S boards: shift; both: fills dropped
  item arms (AUDIT_LEAK section 6; queued only on the boards where the change applies, else n/a):
  r1      one signal track (a copy of an outer-layer track of a net with no zone there) on every inner power-type
          layer the human left without tracks                                        (layer role P -> S)
  r2      one via at a track midpoint on a board with 0 vias                           (NET vcap 0 -> -1)
  r3      every via touching same-net SMD pad copper on an outer layer moved off the pad (FP vip)
  r4      every via of the least-used non-through span made a through via            (SPAN records)
  r5      every non-through via's drill +0.01 mm                                       (span padstacks)
  r6      per net, its single narrowest track -0.01 mm                                 (neck width)
  r7      one via deleted (the first)                                                  (RULE human_vias, S3 price)
  r8      the longest track segment deleted                                            (R8 / R9: human WL, targets)
  r10     2-layer boards with <= 600 pads whose S3 (arm a) has more vias than the human: vias added at the longest
          segments' midpoints until the human has as many as S3 (R10: S5 45 -> 30 s). Prepared after arm a ran.
  R12 (h_retry) is not run: h_retry is off in L0.
Suites:
  pipeline  each arm is a box set leak_<label>_<arm> (box.sh start, board id "LT_<id>", PCBR_JUDGE_EXTRAS=0);
            compared per board: S0 board*.pcbr (not board_cal), bare.kicad_pcb, constraints.json, input/*;
            S3 detail*.routes; S5 opt*.routes; S6 out.kicad_pcb and every other *.routes but human*.routes.
  ht        S0 of the HT boards: `ingest.py batch-ht` per arm on a K9 root of perturbed ref_refill boards
            (<root>/ht/k9/<arm>/<slug>), --no-drc in every arm; arm a also writes the judge side (human.routes for
            the m4a suite), the other arms --no-judge.
            Compared: boards/<id>/ S0 files as above.
  m4a       plan_escape `run` (box\\run_escape.py, strict, the tag's defaults) on copies of arm a's HT router-side
            dirs plus human.routes: original (orig) or perturbed (pert: per human via, alternately moved onto the
            nearest same-net pad centre within 3 mm or, when it sits on a pad centre, 1 mm off it; dia and drill x0.8
            or x1.25 alternately), each in two env arms: default (def) and PCBR_HUMAN_REF=1 (href), plus def_same, a
            second default run on orig (the control). def_orig vs def_same and def_orig vs def_pert must be identical
            (escape*.routes, escape_plan.txt); href_orig vs href_pert is the calibration. Each run has its own out dir,
            so its own cache_board.pkl.
  s0x3      pre-flight (coordinator 11-14): every sample board (pipeline + HT arm) and the guide-class PW boards 0099
            0151 0169 0592, router-side S0 3 times, each a fresh `ingest.py batch[-ht] --only <id> --no-judge` process,
            one after another at the same work path; board.pcbr and the other S0 files must be byte-identical (raw).
Processes: in the pipeline suite every board of every arm (`same` included) runs its own S0 in fresh processes
(pipeline.py: `ingest.py strip`, `one`, `fill` as subprocesses) on its own copy of the input; no arm reuses another's
S0 output. In the ht suite every (arm, board) is its own `batch-ht --only` process. The m4a suite alone shares one
S0 output (HT arm a's router-side dir, copied per run) by design: it tests plan_escape with board.pcbr fixed.
Normalisations (the only ones; raw identity is reported too):
  1. paths: each arm's source dir and run dir -> <SRC> / <SET> (the arms necessarily live in different dirs);
  2. hashes of board.pcbr (it holds the arm's path; board.pcbr itself is compared): .routes SOURCE lines and the
     constraints.json "board_pcbr_hash" line dropped;
     time: .routes STAT lines whose key names a time (seconds, wall; and batch_makespan*, batch_critical*, which C
     named S3 wall-time lines, 7d0c64b) dropped; time tokens inside STAT values
     (seconds=, secs=, t=, t_<x>=, wall=, wall_s=, time=, time_s=, elapsed=, ms=) -> <name>=T;
  3. .kicad_pcb uuid / tstamp values -> U. They do differ between arms: KiCad gives every item the file has no uuid
     for a new random one on load (c2d8e0b calibration, H15 bare.kicad_pcb, a vs fill: 6970 of 7259 uuids differ)
     and the router's own copper in out.kicad_pcb gets new ones (0149: 41 of 364); where the source has them all
     they come out identical without the rewrite (0656 bare.kicad_pcb: 0 of 2734 differ);
  4. .kicad_pcb order: the top-level forms, and inside each footprint its own items, compared as sorted multisets,
     each form with its whitespace runs collapsed to one space; nothing inside an item is altered beyond 3 (KiCad
     saves in uuid order, so the order follows the new uuids of 3).
A board with no router file in either arm (e.g. S0 failed in both) is "no output", never a pass. A board whose
row.json holds an error in either arm, with the files present equal, is "failed run", never a pass either (a stage
that failed in both arms leaves no file to differ). A board whose run ended S3 / S5 on the wall backstop in either arm
(row.json s3_backstop / s5_backstop, S2's cut included, or `STAT backstop` != 0 in a router .routes file) is
"BACKSTOP": never a pass and never a leak signal, whatever its files say (REVIEW_BACKSTOP step 2, coordinator 11-15).
The report names, per board and arm, the first stage whose file differs, the file, the first differing line or form
of both arms with its record, and the differing lines by record. Expected differences (human*.routes,
board_cal.pcbr, ref.kicad_pcb, human_stats.json) are listed as such. Exit code 0 only when every queued board of
every compared arm is identical.
"""
import argparse
import collections
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "leak_sample.json")
BROAD = ("same", "del", "shift", "vias", "wl", "width", "inner", "drc", "fill")
ITEMS = ("r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r10")
LATE = ("r10",)
HT_ARMS = ("same", "del", "shift", "vias", "wl", "width", "inner", "drc", "fill", "r1", "r3", "r4", "r5", "r6", "r7", "r8")
SHIFT_MM, VIA_ADD_MM, DETOUR_MM, DRC_OFF_MM, NECK_MM, DRILL_MM = 0.5, 0.1, 1.0, 0.05, 0.01, 0.01
BOX = "/root/pcbr"

# ------------------------------------------------------------------ s-expression helpers (a .kicad_pcb as text)


def forms(text, start=0):
    """(head, i, j) of every child form of the form that opens at text[start] ('('); j exclusive."""
    out, depth, i, k, n = [], 0, start, None, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "(":
            depth += 1
            if depth == 2:
                k = i
        elif c == ")":
            if depth == 2 and k is not None:
                m = re.match(r"\(([^\s()]+)", text[k:k + 64])
                out.append((m.group(1) if m else "", k, i + 1))
                k = None
            depth -= 1
            if depth == 0:
                break
        i += 1
    return out


def _num(x):
    s = ("%.6f" % x).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _xy(form, key):
    m = re.search(r"\(%s (-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)" % key, form)
    return (float(m.group(1)), float(m.group(2))) if m else None


def _field(form, key):
    m = re.search(r"\(%s ([^()]*)\)" % key, form)
    return m.group(1).strip() if m else None


def _shift_xy(form):
    return re.sub(r"\((start|end|mid) (-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)\)",
                  lambda m: "(%s %s %s)" % (m.group(1), _num(float(m.group(2)) + SHIFT_MM), m.group(3)), form)


def _via_size(form):
    return re.sub(r"\(size (\d+(?:\.\d+)?)\)", lambda m: "(size %s)" % _num(float(m.group(1)) + VIA_ADD_MM), form)


def _set_pts(form, a, b):
    form = re.sub(r"\(start -?[\d.]+ -?[\d.]+\)", "(start %s %s)" % (_num(a[0]), _num(a[1])), form, count=1)
    return re.sub(r"\(end -?[\d.]+ -?[\d.]+\)", "(end %s %s)" % (_num(b[0]), _num(b[1])), form, count=1)


def _new_uuid(form, seed):
    u = str(uuid.uuid5(uuid.NAMESPACE_URL, seed))
    form = re.sub(r'\(uuid "?[0-9A-Fa-f-]+"?\)', '(uuid "%s")' % u, form)
    return re.sub(r"\(tstamp [0-9A-Fa-f-]+\)", "(tstamp %s)" % u, form)


def _drop_kids(form, heads):
    kids = [(h, i, j) for h, i, j in forms(form) if h in heads]
    for h, i, j in reversed(kids):
        a = i
        while a > 0 and form[a - 1] in " \t":
            a -= 1
        if a > 0 and form[a - 1] == "\n":
            a -= 1
        form = form[:a] + form[j:]
    return form, len(kids)


def _indent_of(text, i):
    a = text.rfind("\n", 0, i) + 1
    return text[a:i] if text[a:i].strip() == "" else "\t"


def copper_layers(text, top):
    """(all copper layer names, inner copper layer names, {name: type}) from the (layers ...) table"""
    for head, i, j in top:
        if head == "layers":
            names, types = [], {}
            for m in re.finditer(r'\(\s*\d+\s+(?:"([^"]+)"|([^\s()"]+))\s+(signal|power|mixed|jumper)\b', text[i:j]):
                n = m.group(1) or m.group(2)
                names.append(n)
                types[n] = m.group(3)
            return names, [n for n in names if n not in ("F.Cu", "B.Cu")], types
    return [], [], {}


def _layer(form):
    v = _field(form, "layer")
    return v.strip('"') if v else None


def _via_layers(form):
    m = re.search(r"\(layers ([^()]*)\)", form)
    return tuple(x.strip('"') for x in m.group(1).split()) if m else ()


def _via_kind(form):
    m = re.match(r"\(via\s+(blind|micro|buried)\b", form)
    t = re.search(r"\(type (blind|micro|buried)\)", form)
    return (m.group(1) if m else None) or (t.group(1) if t else None)


def _seg_len(form):
    a, b = _xy(form, "start"), _xy(form, "end")
    return math.hypot(b[0] - a[0], b[1] - a[1]) if a and b else 0.0


def _via_at(x, y, net, size, drill, seed):
    return '(via (at %s %s) (size %s) (drill %s) (layers "F.Cu" "B.Cu") %s (uuid "%s"))' % (
        _num(x), _num(y), _num(size), _num(drill), net, uuid.uuid5(uuid.NAMESPACE_URL, seed))


def pads_abs(text, top):
    """[(x, y, r, net field, outer copper?, smd?)] per footprint pad; board position = footprint at + the pad's
    local at rotated by the footprint angle (x' = x cos + y sin, y' = -x sin + y cos; checked on 0246 / 0390 / 0656
    against track ends); r = half the larger pad size"""
    out = []
    for h, i, j in top:
        if h != "footprint":
            continue
        f = text[i:j]
        m = re.search(r"\(at (-?[\d.]+) (-?[\d.]+)(?: (-?[\d.]+))?\)", f)
        if not m:
            continue
        x, y, rot = float(m.group(1)), float(m.group(2)), float(m.group(3) or 0)
        c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        for h2, a, b in forms(f, 0):
            if h2 != "pad":
                continue
            p = f[a:b]
            m2 = re.search(r"\(at (-?[\d.]+) (-?[\d.]+)", p)
            sz = re.search(r"\(size (-?[\d.]+) (-?[\d.]+)\)", p)
            if not (m2 and sz):
                continue
            px, py = float(m2.group(1)), float(m2.group(2))
            lay = re.search(r"\(layers ([^()]*)\)", p)
            ls = lay.group(1) if lay else ""
            out.append((x + px * c + py * s, y - px * s + py * c, max(float(sz.group(1)), float(sz.group(2))) / 2.0,
                        net_key(p), any(k in ls for k in ("F.Cu", "B.Cu", "*.Cu")),
                        re.match(r'\(pad\s+(?:"[^"]*"|\S+)\s+smd\b', p) is not None))
    return out


def net_key(form):
    """the net of a track / via / pad form: its first token ((net 3) and (net 3 "GND") -> "3"; (net "GND") -> GND)"""
    m = re.search(r'\(net\s+("[^"]*"|[^\s()]+)', form)
    return m.group(1).strip('"') if m else None


def perturb(text, arm, mode, seed, extra=None):
    """one board: the text with the arm's change to the human's copper, and a count of what changed"""
    top = forms(text, text.index("(kicad_pcb"))
    cu, inner, ltype = copper_layers(text, top)
    cnt = collections.Counter()
    tracks = [(h, i, j) for h, i, j in top if h in ("segment", "arc")]
    segs = [(h, i, j) for h, i, j in tracks if h == "segment"]
    vias = [(h, i, j) for h, i, j in top if h == "via"]
    zones = [(h, i, j) for h, i, j in top if h == "zone"]
    edits = {}     # i -> (j, replacement text) ; replacement "" deletes
    adds = []      # new forms, appended after the last top-level form

    def drop(i, j, what):
        edits[i] = (j, "")
        cnt[what] += 1

    def seg_net(s):
        n = re.search(r"\(net [^()]*\)", s)
        return n.group(0) if n else None

    if arm in ("del", "b") and not (arm == "b" and mode != "D"):
        for h, i, j in tracks + vias:
            drop(i, j, h + " deleted")
    if arm == "shift" or (arm == "b" and mode == "S"):
        for h, i, j in tracks:
            edits[i] = (j, _shift_xy(text[i:j]))
            cnt[h + " shifted"] += 1
        for h, i, j in vias:
            edits[i] = (j, _via_size(text[i:j]))
            cnt["via resized"] += 1
    if arm in ("fill", "b"):
        for h, i, j in zones:
            f, n = _drop_kids(text[i:j], ("filled_polygon", "fill_segments"))
            if n:
                edits[i] = (j, f)
                cnt["zone fills dropped"] += n
    if arm == "vias" or (arm == "r2" and not vias):
        if vias and arm == "vias":
            for k, (h, i, j) in enumerate(vias):
                if k % 2 == 0:
                    drop(i, j, "via deleted")
        elif not vias:
            for k, (h, i, j) in enumerate(segs[:3 if arm == "vias" else 1]):
                s = text[i:j]
                a, b = _xy(s, "start"), _xy(s, "end")
                if not (a and b and seg_net(s)):
                    continue
                adds.append(_via_at((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, seg_net(s), 0.6, 0.3, "%s/via%d" % (seed, k)))
                cnt["via added"] += 1
    if arm == "wl":
        n4 = 0
        for h, i, j in tracks:
            s = _shift_xy(text[i:j])
            cnt[h + " shifted"] += 1
            a, b = _xy(s, "start"), _xy(s, "end")
            if h == "segment" and a and b and math.hypot(b[0] - a[0], b[1] - a[1]) > 1.0:
                n4 += 1
                if n4 % 4 == 0:
                    L = math.hypot(b[0] - a[0], b[1] - a[1])
                    m = ((a[0] + b[0]) / 2 - (b[1] - a[1]) / L * DETOUR_MM, (a[1] + b[1]) / 2 + (b[0] - a[0]) / L * DETOUR_MM)
                    s2 = _new_uuid(_set_pts(s, m, b), "%s/detour%d" % (seed, i))
                    s = _set_pts(s, a, m) + "\n" + _indent_of(text, i) + s2
                    cnt["detours"] += 1
            edits[i] = (j, s)
    if arm in ("width", "r6"):
        mins = {}
        for h, i, j in tracks:
            net, w = _field(text[i:j], "net"), _field(text[i:j], "width")
            if net is not None and w is not None:
                mins[net] = min(mins.get(net, 1e9), float(w))
        once = set()
        for h, i, j in tracks:
            s = text[i:j]
            net, w = _field(s, "net"), _field(s, "width")
            if net is None or w is None or float(w) != mins.get(net):
                continue
            if arm == "width":
                f = 0.7 if mode == "D" else 1.5
                edits[i] = (j, re.sub(r"\(width [^()]*\)", "(width %s)" % _num(float(w) * f), s, count=1))
                cnt["narrowest tracks x%g" % f] += 1
            elif net not in once and float(w) > 2 * NECK_MM:
                once.add(net)
                edits[i] = (j, re.sub(r"\(width [^()]*\)", "(width %s)" % _num(float(w) - NECK_MM), s, count=1))
                cnt["narrowest track per net -%g mm" % NECK_MM] += 1
    if arm == "inner":
        for h, i, j in tracks:
            if _layer(text[i:j]) in inner:
                drop(i, j, "inner-layer %s deleted" % h)
    if arm == "drc":
        made, used = 0, set()
        for x in range(len(segs)):
            if made == 3:
                break
            h1, i1, j1 = segs[x]
            s1 = text[i1:j1]
            n1, l1 = _field(s1, "net"), _field(s1, "layer")
            for y in range(x + 1, len(segs)):
                h2, i2, j2 = segs[y]
                s2 = text[i2:j2]
                if y in used or _field(s2, "layer") != l1 or _field(s2, "net") == n1:
                    continue
                a, b = _xy(s2, "start"), _xy(s2, "end")
                if not (a and b):
                    continue
                c = _set_pts(s1, (a[0] + DRC_OFF_MM, a[1] + DRC_OFF_MM), (b[0] + DRC_OFF_MM, b[1] + DRC_OFF_MM))
                adds.append(_new_uuid(c, "%s/drc%d" % (seed, made)))
                used.add(y)
                made += 1
                cnt["clearance violations added"] += 1
                break
    if arm == "r1":
        used_l = {_layer(text[i:j]) for h, i, j in tracks}
        for k, L in enumerate(n for n in inner if ltype.get(n) == "power" and n not in used_l):
            znets = {net_key(text[i:j]) for h, i, j in zones if re.search(r'\(layers? [^()]*"?%s"?' % re.escape(L), text[i:j])}
            src = next((text[i:j] for h, i, j in segs if _layer(text[i:j]) in ("F.Cu", "B.Cu") and net_key(text[i:j])
                        and net_key(text[i:j]) not in znets | {"0", ""}), None)
            if src is None:
                continue
            s = re.sub(r'\(layer "?[^()"]+"?\)', '(layer "%s")' % L, src, count=1)
            adds.append(_new_uuid(s, "%s/r1_%d" % (seed, k)))
            cnt["signal track added on empty power layer %s" % L] += 1
    if arm == "r3":   # ingest's rule: the via land touches same-net pad copper on an outer layer (SMD or THT pad)
        pads = [p for p in pads_abs(text, top) if p[4]]
        for k, (h, i, j) in enumerate(vias):
            s = text[i:j]
            at, sz, net = _xy(s, "at"), _field(s, "size"), net_key(s)
            if not (at and sz):
                continue
            vr = float(sz.split()[0]) / 2.0
            hit = next((p for p in pads if p[3] == net and math.hypot(at[0] - p[0], at[1] - p[1]) <= p[2] + vr), None)
            if hit:
                nx = hit[0] + hit[2] + vr + 0.2
                edits[i] = (j, re.sub(r"\(at -?[\d.]+ -?[\d.]+", "(at %s %s" % (_num(nx), _num(at[1])), s, count=1))
                cnt["in-pad via moved off its pad"] += 1
    if arm in ("r4", "r5"):
        nt = [(h, i, j) for h, i, j in vias if _via_kind(text[i:j]) or (_via_layers(text[i:j]) and set(_via_layers(text[i:j])) != {"F.Cu", "B.Cu"})]
        if arm == "r4" and nt:
            groups = collections.defaultdict(list)
            for h, i, j in nt:
                groups[(_via_kind(text[i:j]), _via_layers(text[i:j]))].append((i, j))
            key = min(groups, key=lambda g: (len(groups[g]), str(g)))
            for i, j in groups[key]:
                s = re.sub(r"^\(via\s+(blind|micro|buried)\b", "(via", text[i:j])
                s = re.sub(r"\s*\(type (blind|micro|buried)\)", "", s)
                s = re.sub(r"\(layers [^()]*\)", '(layers "F.Cu" "B.Cu")', s, count=1)
                edits[i] = (j, s)
                cnt["%s %s via made through" % (key[0] or "", "-".join(key[1]))] += 1
        if arm == "r5":
            for h, i, j in nt:
                s = re.sub(r"\(drill (\d+(?:\.\d+)?)", lambda m: "(drill %s" % _num(float(m.group(1)) + DRILL_MM), text[i:j], count=1)
                edits[i] = (j, s)
                cnt["non-through via drill +%g mm" % DRILL_MM] += 1
    if arm == "r7" and vias:
        h, i, j = vias[0]
        drop(i, j, "via deleted")
    if arm == "r8" and segs:
        h, i, j = max(segs, key=lambda t: (_seg_len(text[t[1]:t[2]]), -t[1]))
        drop(i, j, "longest segment deleted (%.2f mm)" % _seg_len(text[i:j]))
    if arm == "r10" and extra and extra.get("add", 0) > 0:
        size, drill = 0.6, 0.3
        if vias:
            s = text[vias[0][1]:vias[0][2]]
            size, drill = float(_field(s, "size").split()[0]), float(_field(s, "drill").split()[0])
        longest = sorted(segs, key=lambda t: (-_seg_len(text[t[1]:t[2]]), t[1]))
        k = 0
        while k < extra["add"] and longest:
            h, i, j = longest[k % len(longest)]
            s = text[i:j]
            a, b = _xy(s, "start"), _xy(s, "end")
            f = (0.5, 0.25, 0.75, 0.125, 0.875)[(k // len(longest)) % 5]
            adds.append(_via_at(a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]), seg_net(s), size, drill, "%s/r10_%d" % (seed, k)))
            cnt["via added (S3 %d, human %d)" % (extra["s3"], extra["vh"])] += 1
            k += 1
    parts, last = [], 0
    for i in sorted(edits):
        j, rep = edits[i]
        a = i
        if rep == "":
            while a > last and text[a - 1] in " \t":
                a -= 1
            if a > last and text[a - 1] == "\n":
                a -= 1
        parts.append(text[last:a])
        parts.append(rep)
        last = j
    rest = text[last:]
    if adds:
        k = rest.rstrip().rfind(")")  # the root's closing paren
        ind = "\t" if "\n\t(" in text else "  "
        rest = rest[:k] + "".join(ind + a + "\n" for a in adds) + rest[k:]
    parts.append(rest)
    return "".join(parts), dict(cnt)


def board_facts(text):
    top = forms(text, text.index("(kicad_pcb"))
    cu, _, _ = copper_layers(text, top)
    return {"copper_layers": len(cu), "vias": sum(1 for h, i, j in top if h == "via"),
            "pads": sum(1 for h, i, j in top if h == "footprint" for h2, a, b in forms(text[i:j], 0) if h2 == "pad")}


# ------------------------------------------------------------------ prepare


def map_path(code, p):
    sys.path.insert(0, os.path.join(code, "router", "py"))
    import plat  # noqa: E402
    return plat.map_path(p)


def data_dir(code):
    sys.path.insert(0, os.path.join(code, "router", "py"))
    import plat  # noqa: E402
    return plat.data()


def queue_entries(code):
    out = {}
    for q in ("q5_pcbworld_679.json", "q2_hard10.json", "q4_hard_rest.json"):
        p = os.path.join(code, "baseline", q)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                for x in json.load(f):
                    out.setdefault(x["id"], x)
    return out


def load_manifest(root):
    mp = os.path.join(root, "MANIFEST.json")
    man = {"boards": {}}
    if os.path.exists(mp):
        with open(mp, encoding="utf-8") as f:
            man = json.load(f)
        if isinstance(man.get("boards"), list):   # first-calibration layout
            man["boards"] = {b["id"]: dict(b, changed={"b": b.get("changed")}) for b in man["boards"]}
    for k in ("boards", "ht", "m4a"):
        man.setdefault(k, {})
    return man


def save_manifest(root, man, **kw):
    man.update(kw)
    man.update({"shift_mm": SHIFT_MM, "via_add_mm": VIA_ADD_MM, "detour_mm": DETOUR_MM, "drc_offset_mm": DRC_OFF_MM,
                "neck_mm": NECK_MM, "drill_mm": DRILL_MM, "made_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    with open(os.path.join(root, "MANIFEST.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, indent=1)


def late_extra(label, arm, bid, orig):
    """r10: arm a's S3 via count against the human's; None while arm a has not run that board"""
    d = os.path.join(runs_dir(), set_name(label, "a"), "boards", "LT_" + bid)
    p = os.path.join(d, "detail.routes")
    if not os.path.exists(os.path.join(runs_dir(), set_name(label, "a"), "DONE.json")) or not os.path.exists(p):
        return None
    with open(p, encoding="utf-8", errors="replace") as f:
        s3 = sum(1 for ln in f if ln.startswith("V "))
    bf = board_facts(orig)
    small = bf["copper_layers"] == 2 and bf["pads"] <= 600
    return {"s3": s3, "vh": bf["vias"], "add": (s3 - bf["vias"]) if small else 0, "small_tier": small}


def is_ht(bid):
    return bid[:1] == "H" and bid[1:2].isdigit()


def prepare(root, sample, code, arms, label=None, skip_ht=False):
    with open(sample, encoding="utf-8") as f:
        smp = json.load(f)
    if skip_ht or load_manifest(root).get("skip_ht"):
        smp["boards"] = [b for b in smp["boards"] if not is_ht(b["id"])]
    qe = queue_entries(code)
    os.makedirs(root, exist_ok=True)
    man = load_manifest(root)
    for s in smp["boards"]:
        bid, mode = s["id"], s["mode"]
        e = qe.get(bid)
        if e is None:
            sys.exit("no queue entry for %s" % bid)
        pcb = map_path(code, e["pcb"])
        sd, name = os.path.dirname(pcb), os.path.basename(pcb)
        stem = os.path.splitext(name)[0]
        side = [n for n in sorted(os.listdir(sd)) if os.path.splitext(n)[0] == stem and n != name]
        rec = man["boards"].setdefault(bid, {"id": bid})
        rec.update({"cat": s["cat"], "mode": mode, "src": pcb, "sidecars": side, "items": s.get("items")})
        rec.setdefault("changed", {})
        rec.setdefault("queued", {})
        with open(pcb, encoding="utf-8", newline="") as f:
            orig = f.read()
        for arm in arms:
            text, cnt = orig, {}
            if arm in LATE:
                extra = late_extra(label, arm, bid, orig)
                if extra is None:
                    rec["queued"][arm] = None   # waits for arm a
                    continue
                text, cnt = perturb(orig, arm, mode, "%s/%s" % (bid, arm), extra)
                cnt = dict(cnt, **({"_s3_vias": extra["s3"], "_human_vias": extra["vh"]} if not cnt else {}))
            elif arm not in ("a", "same"):
                text, cnt = perturb(orig, arm, mode, "%s/%s" % (bid, arm))
            rec["changed"][arm] = cnt
            q = arm in ("a", "same", "b") or arm in BROAD or any(v for k, v in cnt.items() if not k.startswith("_"))
            rec["queued"][arm] = bool(q)
            if not q:
                continue
            d = os.path.join(root, "src", arm, bid)
            os.makedirs(d, exist_ok=True)
            for n in side:
                shutil.copyfile(os.path.join(sd, n), os.path.join(d, n))
            with open(os.path.join(d, name), "w", encoding="utf-8", newline="") as f:
                f.write(text)
        print("%-44s %-15s %s %s" % (bid[:44], s["cat"], mode, json.dumps({a: rec["changed"].get(a) for a in arms if a not in ("a", "same")})))
    for arm in arms:
        ents = []
        for s in smp["boards"]:
            rec = man["boards"][s["id"]]
            if rec["queued"].get(arm):
                e = qe[s["id"]]
                ent = {k: v for k, v in e.items() if k not in ("id", "pcb")}
                ent.update({"id": "LT_" + s["id"], "pcb": os.path.join(root, "src", arm, s["id"], os.path.basename(rec["src"]))})
                ents.append(ent)
        if any(man["boards"][s["id"]]["queued"].get(arm) is not None for s in smp["boards"]):
            with open(os.path.join(root, "q_%s.json" % arm), "w", encoding="utf-8") as f:
                json.dump(ents, f, indent=1)
    save_manifest(root, man, sample=os.path.abspath(sample), code=code, skip_ht=bool(skip_ht or man.get("skip_ht")),
                  arms_prepared=sorted(set(man.get("arms_prepared", [])) | set(arms)))
    return 0


def ht_slug(bid):
    return bid[1:] if bid[:1] in "Hh" and bid[1:2].isdigit() else bid


def prepare_ht(root, sample, code, arms):
    """the K9 root of each arm: <root>/ht/k9/<arm>/<slug>/ref_refill.kicad_pcb (perturbed), its .kicad_pro, and
    constraints/hard.kicad_dru; plus <root>/ht/boards.json (the HT queue entries)"""
    with open(sample, encoding="utf-8") as f:
        smp = json.load(f)
    qe = queue_entries(code)
    k9 = os.path.join(data_dir(code), "boards", "hardtier_k9")
    man = load_manifest(root)
    ids = list(dict.fromkeys([b["id"] for b in smp.get("ht_boards", [])] + [b["id"] for b in smp.get("m4a_boards", [])]))
    modes = {b["id"]: b.get("mode", "S") for b in smp.get("ht_boards", []) + smp.get("m4a_boards", [])}
    ht_only = {b["id"] for b in smp.get("ht_boards", [])}
    os.makedirs(os.path.join(root, "ht"), exist_ok=True)
    with open(os.path.join(root, "ht", "boards.json"), "w", encoding="utf-8") as f:
        json.dump([qe[i] for i in ids], f, indent=1)
    for bid in ids:
        slug = ht_slug(bid)
        sd = os.path.join(k9, slug)
        name = "ref_refill.kicad_pcb" if os.path.exists(os.path.join(sd, "ref_refill.kicad_pcb")) else "ref.kicad_pcb"
        with open(os.path.join(sd, name), encoding="utf-8", newline="") as f:
            orig = f.read()
        rec = man["ht"].setdefault(bid, {"id": bid, "changed": {}, "queued": {}})
        rec.update({"src": os.path.join(sd, name), "mode": modes[bid], "s0_arms": bid in ht_only})
        for arm in arms:
            if arm != "a" and bid not in ht_only:
                continue   # an m4a-only board needs arm a's S0 and judge side only
            text, cnt = orig, {}
            if arm not in ("a", "same"):
                text, cnt = perturb(orig, arm, modes[bid], "%s/%s" % (bid, arm))
            q = arm in ("a", "same") or any(cnt.values())
            rec["changed"][arm], rec["queued"][arm] = cnt, bool(q)
            if not q:
                continue
            d = os.path.join(root, "ht", "k9", arm, slug)
            os.makedirs(os.path.join(d, "constraints"), exist_ok=True)
            with open(os.path.join(d, name), "w", encoding="utf-8", newline="") as f:
                f.write(text)
            for n in os.listdir(sd):
                if n.endswith(".kicad_pro") and n.startswith(os.path.splitext(name)[0] + "."):
                    shutil.copyfile(os.path.join(sd, n), os.path.join(d, n))
            hd = os.path.join(sd, "constraints", "hard.kicad_dru")
            if os.path.exists(hd):
                shutil.copyfile(hd, os.path.join(d, "constraints", "hard.kicad_dru"))
        print("%-36s %s" % (bid[:36], json.dumps({a: rec["changed"].get(a) for a in arms if a not in ("a", "same")})[:600]))
    save_manifest(root, man, ht_code=code)
    return 0


def _v_line(ln, dx, dia_f):
    p = ln.split()
    p[3], p[4] = str(int(p[3]) + dx[0]), str(int(p[4]) + dx[1])
    p[5], p[6] = str(int(round(int(p[5]) * dia_f))), str(int(round(int(p[6]) * dia_f)))
    return " ".join(p)


def prepare_m4a(root, sample, code):
    """in_orig/<id>, in_pert/<id>: copies of HT arm a's router-side dir plus human.routes (original / perturbed)"""
    with open(sample, encoding="utf-8") as f:
        smp = json.load(f)
    man = load_manifest(root)
    ha = os.path.join(root, "ht", "out", "a")
    for b in smp.get("m4a_boards", []):
        bid = b["id"]
        bd, jd = os.path.join(ha, "boards", bid), os.path.join(ha, "judge", bid)
        hr = os.path.join(jd, "human.routes")
        if not (os.path.exists(os.path.join(bd, "board.pcbr")) and os.path.exists(hr)):
            print("m4a: %s has no arm-a S0 / judge human.routes yet" % bid)
            continue
        pads = []   # (x, y, net) of every PAD record, nm
        with open(os.path.join(bd, "board.pcbr"), encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.startswith("PAD "):
                    p = ln.split()
                    pads.append((int(p[5]), int(p[6]), p[4]))
        with open(hr, encoding="utf-8", newline="") as f:
            lines = f.read().split("\n")
        cnt, k, out = collections.Counter(), 0, []
        for ln in lines:
            if not ln.startswith("V "):
                out.append(ln)
                continue
            p = ln.split()
            x, y, net = int(p[3]), int(p[4]), p[1]
            on = next((q for q in pads if abs(q[0] - x) < 20000 and abs(q[1] - y) < 20000), None)
            dx = (0, 0)
            if k % 2 == 0 and on is not None:
                dx = (1000000, 0)
                cnt["via moved 1 mm off a pad centre"] += 1
            elif k % 2 == 0 or on is None:
                near = min((q for q in pads if q[2] == net), key=lambda q: math.hypot(q[0] - x, q[1] - y), default=None)
                if near is not None and math.hypot(near[0] - x, near[1] - y) <= 3000000:
                    dx = (near[0] - x, near[1] - y)
                    cnt["via moved onto a same-net pad centre"] += 1
            f_ = 0.8 if k % 2 == 0 else 1.25
            cnt["dia/drill x%g" % f_] += 1
            out.append(_v_line(ln, dx, f_))
            k += 1
        for kind, txt in (("orig", "\n".join(lines)), ("pert", "\n".join(out))):
            d = os.path.join(root, "m4a", "in_" + kind, bid)
            if os.path.isdir(d):
                shutil.rmtree(d)
            shutil.copytree(bd, d)
            with open(os.path.join(d, "human.routes"), "w", encoding="utf-8", newline="") as f:
                f.write(txt)
        man["m4a"][bid] = {"id": bid, "changed": dict(cnt), "human_routes": hr}
        print("m4a %-30s %s" % (bid[:30], json.dumps(dict(cnt))))
    save_manifest(root, man, m4a_code=code)
    return 0


# ------------------------------------------------------------------ run (box)


def runs_dir():
    return os.path.join(os.environ.get("PCBR_DATA", BOX + "/data"), "runs", "box")


def set_name(label, arm):
    return "leak_%s_%s" % (label, arm)


def _start_set(root, label, arm, workers, timeout, env, tag):
    """box.sh start without code/current: the tag's run_set.py and pcbr (a build elsewhere may move current)"""
    s = set_name(label, arm)
    q = os.path.join(root, "q_%s.json" % arm)
    if os.path.exists(os.path.join(runs_dir(), s, "set.json")):
        print("exists, kept:", s)
        return True
    if not os.path.exists(q):
        return False
    with open(q, encoding="utf-8") as f:
        if not json.load(f):
            print("nothing to run (no board changed):", arm)
            return False
    pcbr = os.path.join(BOX, "bin", tag, "pcbr")
    if not os.access(pcbr, os.X_OK):
        sys.exit("tag %s is not built" % tag)
    subprocess.run([os.path.join(BOX, "venv", "bin", "python"), os.path.join(BOX, "code", tag, "box", "run_set.py"), "start", q,
                    "--set", s, "--pcbr", pcbr, "--workers", str(workers), "--threads", "4", "--timeout", str(timeout)] + env, check=True)
    return True


def run(root, tag, label, arms, envs, workers, timeout, code, sample):
    env = ["--env", "PCBR_JUDGE_EXTRAS=0"] + [x for e in envs for x in ("--env", e)]
    live = [a for a in arms if a not in LATE and _start_set(root, label, a, workers, timeout, env, tag)]
    late = [a for a in arms if a in LATE]
    if late:
        while not os.path.exists(os.path.join(runs_dir(), set_name(label, "a"), "DONE.json")):
            time.sleep(20)
        prepare(root, sample, code, late, label=label)
        live += [a for a in late if _start_set(root, label, a, workers, timeout, env, tag)]
    while not all(os.path.exists(os.path.join(runs_dir(), set_name(label, a), "DONE.json")) for a in live):
        time.sleep(20)
    return 0


def _pool(jobs, cmds, log):
    """run (argv, env, logfile) items, `jobs` at a time"""
    running, todo = [], list(cmds)
    while todo or running:
        while todo and len(running) < jobs:
            argv, env, lf, cwd = todo.pop(0)
            fh = open(lf, "w", encoding="utf-8")
            running.append((subprocess.Popen(argv, env=env, stdout=fh, stderr=subprocess.STDOUT, cwd=cwd), fh, lf))
        for r in list(running):
            if r[0].poll() is not None:
                r[1].close()
                log.append({"log": r[2], "rc": r[0].returncode})
                running.remove(r)
        time.sleep(2)


def run_ht(root, tag, arms, envs, jobs):
    """batch-ht per (arm, board), --only <id>; arm a with the judge side; own XDG dirs per process"""
    code = os.path.join(BOX, "code", tag)
    man = load_manifest(root)
    base = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    for e in envs:
        k, v = e.split("=", 1)
        base[k] = v
    cmds = []
    for arm in arms:
        for bid, rec in man["ht"].items():
            if not rec["queued"].get(arm):
                continue
            out = os.path.join(root, "ht", "out", arm)
            if os.path.exists(os.path.join(out, "boards", bid, "board.pcbr")):
                continue
            x = os.path.join(root, "ht", "xdg", "%s_%s" % (arm, bid[:3]))
            os.makedirs(os.path.join(x, "config"), exist_ok=True)
            os.makedirs(os.path.join(x, "cache"), exist_ok=True)
            kc = os.path.expanduser("~/.config/kicad")
            if os.path.isdir(kc) and not os.path.isdir(os.path.join(x, "config", "kicad")):
                shutil.copytree(kc, os.path.join(x, "config", "kicad"))
            os.makedirs(os.path.join(out, "logs"), exist_ok=True)
            argv = [os.path.join(BOX, "venv", "bin", "python"), "ingest.py", "batch-ht", os.path.join(root, "ht", "boards.json"),
                    out, "--k9", os.path.join(root, "ht", "k9", arm), "--only", bid, "--no-drc"] + ([] if arm == "a" else ["--no-judge"])
            cmds.append((argv, dict(base, XDG_CONFIG_HOME=os.path.join(x, "config"), XDG_CACHE_HOME=os.path.join(x, "cache")),
                         os.path.join(out, "logs", bid[:3] + ".log"), os.path.join(code, "router", "py")))
    log = []
    _pool(jobs, cmds, log)
    with open(os.path.join(root, "ht", "run_%s.json" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())), "w", encoding="utf-8") as f:
        json.dump({"tag": tag, "env": envs, "runs": log}, f, indent=1)
    return 0


def run_m4a(root, tag, envs, jobs):
    code, pcbr = os.path.join(BOX, "code", tag), os.path.join(BOX, "bin", tag, "pcbr")
    base = dict(os.environ)
    for e in envs:
        k, v = e.split("=", 1)
        base[k] = v
    cmds = []
    # def_same: a second default run on in_orig (the control); each run has its own out dir, so its own cache_board.pkl
    for ea, kind, extra in (("def", "orig", {}), ("def", "pert", {}), ("def", "same", {}), ("href", "orig", {"PCBR_HUMAN_REF": "1"}),
                            ("href", "pert", {"PCBR_HUMAN_REF": "1"})):
        out = os.path.join(root, "m4a", "out", "%s_%s" % (ea, kind))
        if os.path.exists(os.path.join(out, "DONE.json")):
            continue
        os.makedirs(out, exist_ok=True)
        env = dict(base, **extra)
        if ea == "def":
            env.pop("PCBR_HUMAN_REF", None)
        cmds.append(([os.path.join(BOX, "venv", "bin", "python"), os.path.join(code, "box", "run_escape.py"), "--code", code,
                      "--pcbr", pcbr, "--boards", os.path.join(root, "m4a", "in_" + ("orig" if kind == "same" else kind)),
                      "--out", out, "--variant", "strict", "--jobs", str(jobs)], env, out + ".log", code))
    log = []
    _pool(5, cmds, log)
    with open(os.path.join(root, "m4a", "run.json"), "w", encoding="utf-8") as f:
        json.dump({"tag": tag, "env": envs, "runs": log}, f, indent=1)
    return 0


# ------------------------------------------------------------------ s0x3 pre-flight (coordinator 11-14)

# guide-class PW boards (pcb-place's random S0 widths) and D's 4 boards whose RPOLY / OUTLINE moved between two S0
# runs on the PC (11-14); plus leak_sample.json's s0x3_rpoly (5 PW-679 boards with RPOLY records, fixed-seed draw)
S0X3_EXTRA = ("0099", "0151", "0169", "0592", "0237", "0279", "0373", "0425")
S0_FILES = re.compile(r"^(board(?!_cal)[^/]*\.pcbr|bare\.kicad_pcb|constraints\.json|input/.+)$")


def prepare_s0x3(root, sample, code):
    with open(sample, encoding="utf-8") as f:
        smp = json.load(f)
    qe = queue_entries(code)
    ids = [b["id"] for b in smp["boards"]] + [b["id"] for b in smp.get("ht_boards", [])] + [b["id"] for b in smp.get("s0x3_rpoly", [])]
    for p in S0X3_EXTRA:
        ids += [i for i in sorted(qe) if i.startswith(p + "_")][:1]
    ids = list(dict.fromkeys(ids))
    d = os.path.join(root, "s0x3")
    os.makedirs(d, exist_ok=True)
    pw = [dict(qe[i], pcb=map_path(code, qe[i]["pcb"])) for i in ids if not is_ht(i)]
    ht = [qe[i] for i in ids if is_ht(i)]
    for n, x in (("pw_boards.json", pw), ("ht_boards.json", ht)):
        with open(os.path.join(d, n), "w", encoding="utf-8") as f:
            json.dump(x, f, indent=1)
    print("s0x3: %d PW + %d HT boards" % (len(pw), len(ht)))
    return 0


def run_s0x3(root, tag, envs, jobs, runs=3):
    """per board, `runs` router-side S0 runs one after another, each a fresh `ingest.py batch[-ht] --only <id>
    --no-judge` process at the SAME work path (so board.pcbr can be compared raw); outputs kept in run<k>/<id>"""
    code = os.path.join(BOX, "code", tag)
    d = os.path.join(root, "s0x3")
    py = os.path.join(BOX, "venv", "bin", "python")
    base = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    for e in envs:
        k, v = e.split("=", 1)
        base[k] = v
    cmds = []
    for n, sub in (("pw_boards.json", "batch"), ("ht_boards.json", "batch-ht")):
        with open(os.path.join(d, n), encoding="utf-8") as f:
            for x in json.load(f):
                bid = x["id"]
                wd = os.path.join(d, "work", bid[:4])
                x_ = os.path.join(d, "xdg", bid[:4])
                steps = []
                for k in range(1, runs + 1):
                    out = os.path.join(d, "run%d" % k, bid)
                    if os.path.isdir(out):
                        continue
                    extra = ["--no-drc"] if sub == "batch-ht" else []
                    steps.append("rm -rf '%s' && %s ingest.py %s '%s' '%s' --only '%s' --no-judge %s; echo \"run %d rc=$?\"; "
                                 "mkdir -p '%s' && cp -a '%s/boards/%s/.' '%s/' && cp -a '%s/ingest_log.jsonl' '%s/'" % (
                                     wd, py, sub, os.path.join(d, n), wd, bid, " ".join(extra), k, out, wd, bid, out, wd, out))
                if not steps:
                    continue
                os.makedirs(os.path.join(x_, "config"), exist_ok=True)
                os.makedirs(os.path.join(x_, "cache"), exist_ok=True)
                kc = os.path.expanduser("~/.config/kicad")
                if os.path.isdir(kc) and not os.path.isdir(os.path.join(x_, "config", "kicad")):
                    shutil.copytree(kc, os.path.join(x_, "config", "kicad"))
                os.makedirs(os.path.join(d, "logs"), exist_ok=True)
                cmds.append((["bash", "-c", "; ".join(steps)], dict(base, XDG_CONFIG_HOME=os.path.join(x_, "config"),
                             XDG_CACHE_HOME=os.path.join(x_, "cache")), os.path.join(d, "logs", bid[:4] + ".log"),
                             os.path.join(code, "router", "py")))
    log = []
    _pool(jobs, cmds, log)
    with open(os.path.join(d, "run_%s.json" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())), "w", encoding="utf-8") as f:
        json.dump({"tag": tag, "env": envs, "runs": log}, f, indent=1)
    return 0


def compare_s0x3(root, label, runs=3):
    import hashlib
    d = os.path.join(root, "s0x3")
    ids = sorted({b for k in range(1, runs + 1) if os.path.isdir(os.path.join(d, "run%d" % k))
                  for b in os.listdir(os.path.join(d, "run%d" % k))})
    md = ["# S0 x%d pre-flight %s" % (runs, label), "",
          "Each board: %d router-side S0 runs (`ingest.py batch[-ht] --only <id> --no-judge`), each a fresh process, one "
          "after another at the same work path; files compared raw (no normalisation): board*.pcbr (not board_cal), "
          "bare.kicad_pcb, constraints.json, input/*." % runs, "",
          "| board | board.pcbr sha256 (run 1) | files | identical in all runs | differing files (first differing line of board.pcbr) |",
          "|---|---|---|---|---|"]
    res, ok_n = {}, 0
    for bid in ids:
        dirs = [os.path.join(d, "run%d" % k, bid) for k in range(1, runs + 1)]
        names = set()
        for x in dirs:
            names |= set(_files(x))
        names = sorted(n for n in names if S0_FILES.match(n))
        diff, first = [], ""
        for n in names:
            hs = []
            for x in dirs:
                p = os.path.join(x, n)
                hs.append(hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None)
            if len(set(hs)) != 1:
                diff.append(n)
                if n == "board.pcbr" and all(hs):
                    la = open(os.path.join(dirs[0], n), encoding="utf-8", errors="replace").read().split("\n")
                    for x in dirs[1:]:
                        lb = open(os.path.join(x, n), encoding="utf-8", errors="replace").read().split("\n")
                        k = next((i for i, (u, v) in enumerate(zip(la, lb)) if u != v), min(len(la), len(lb)))
                        if k < max(len(la), len(lb)):
                            first = "line %d: `%s` vs `%s`" % (k + 1, (la[k] if k < len(la) else "(end)")[:120], (lb[k] if k < len(lb) else "(end)")[:120])
                            break
        bp = os.path.join(dirs[0], "board.pcbr")
        h0 = hashlib.sha256(open(bp, "rb").read()).hexdigest()[:16] if os.path.exists(bp) else "missing"
        # the gate: every board*.pcbr raw-identical; the other S0 files: raw, else after normalisations 3 / 4 (named)
        pcbr_bad = [n for n in diff if n.endswith(".pcbr")]
        normed = []
        for n in diff:
            if n.endswith(".pcbr") or not all(os.path.exists(os.path.join(x, n)) for x in dirs):
                continue
            ls = [norm(os.path.join(x, n), [])[1] for x in dirs]
            if all(v == ls[0] for v in ls[1:]):
                normed.append(n)
        good = bool(names) and not pcbr_bad and set(diff) <= set(normed) and all(os.path.isdir(x) for x in dirs) and h0 != "missing"
        ok_n += good
        res[bid] = {"identical": good, "files": names, "differing_raw": diff, "identical_after_normalisation": normed,
                    "first": first, "board_pcbr_sha16": h0}
        cell = "; ".join(x for x in (("raw differs, identical after uuid / order normalisation: " + ", ".join(normed)) if normed else "",
                                     ("DIFFERS: " + ", ".join(n for n in diff if n not in normed)) if set(diff) - set(normed) else "",
                                     first) if x) or "-"
        md.append("| %s | %s | %d | %s | %s |" % (bid[:34], h0, len(names), "yes" if good else "**NO**", cell))
    md += ["", "Identical (board*.pcbr raw; other S0 files raw or after normalisations 3 / 4): %d/%d" % (ok_n, len(ids))]
    txt = "\n".join(md) + "\n"
    out = os.path.join(root, "S0X3_%s" % label)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "S0X3_REPORT.md"), "w", encoding="utf-8") as f:
        f.write(txt)
    with open(os.path.join(out, "s0x3.json"), "w", encoding="utf-8") as f:
        json.dump({"label": label, "identical": ok_n, "boards": len(ids), "per_board": res}, f, indent=1)
    print(txt)
    return 0 if ids and ok_n == len(ids) else 1


# ------------------------------------------------------------------ compare

STAGE_ORDER = {"S0": 0, "S1": 0, "S3": 1, "S5": 2, "S6": 3}
HUMAN = re.compile(r"^(human.*\.routes|board_cal\.pcbr|ref\.kicad_pcb|human_stats\.json)$")
STAT_TIME = re.compile(r"^STAT (\S*(seconds|wall)\S*|batch_makespan\S*|batch_critical\S*)( |$)")
TIME_TOK = re.compile(r"\b(seconds|secs|t|t_\w+|wall|wall_s|time|time_s|elapsed|ms)=-?\d+(?:\.\d+)?(?:e-?\d+)?")
UUID = re.compile(r'\((uuid|tstamp) "?[0-9A-Fa-f-]+"?\)')


def classify(name):
    """stage of a router file in a pipeline / ht board dir (name relative to it), None = not compared"""
    base = os.path.basename(name)
    if HUMAN.match(base):
        return None
    if name.startswith("input/") or name.startswith("input\\"):
        return "S0"
    if name != base:
        return None
    if base in ("bare.kicad_pcb", "constraints.json") or (base.endswith(".pcbr") and base.startswith("board")):
        return "S0"
    if base.endswith(".routes"):
        return "S3" if base.startswith("detail") else ("S5" if base.startswith("opt") else "S6")
    if base == "out.kicad_pcb":
        return "S6"
    return None


def classify_m4a(name):
    base = os.path.basename(name)
    if name == base and ((base.startswith("escape") and base.endswith(".routes")) or base == "escape_plan.txt"):
        return "S1"
    return None


def norm(path, subs):
    with open(path, "rb") as f:
        raw = f.read()
    t = raw.decode("utf-8", "replace")
    for a, b in subs:
        t = t.replace(a, b)
    if path.endswith(".kicad_pcb"):
        t = UUID.sub(r"(\1 U)", t)
        i = t.find("(kicad_pcb")
        if i >= 0:
            fs = []
            for h, a, b in forms(t, i):
                f = t[a:b]
                if h == "footprint":   # a footprint's own items (fp_text, fp_line, pad, ...) in sorted order too
                    kids = forms(f, 0)
                    head = f[:kids[0][1]] if kids else f
                    f = head + " ".join(sorted(" ".join(f[x:y].split()) for _, x, y in kids)) + ")"
                fs.append(" ".join(f.split()))
            return raw, sorted(fs)
    lines = t.split("\n")
    if path.endswith(".routes"):
        lines = [TIME_TOK.sub(lambda m: m.group(1) + "=T", ln) if ln.startswith("STAT ") else ln
                 for ln in lines if not (ln.startswith("SOURCE ") or STAT_TIME.match(ln))]
    if os.path.basename(path) == "constraints.json":
        lines = [ln for ln in lines if '"board_pcbr_hash"' not in ln]
    return raw, lines


def record(lines, k, kicad):
    if kicad:
        return (re.findall(r"\(([^\s()]+)", lines[k]) or ["?"])[0] if k < len(lines) else "(end)"
    return " ".join(lines[k].split()[:2]) if k < len(lines) else "(end)"


def diff_file(pa, pb, sa, sb):
    ra, la = norm(pa, sa)
    rb, lb = norm(pb, sb)
    if la == lb:
        return {"raw_identical": ra == rb, "identical": True}
    kicad = pa.endswith(".kicad_pcb")
    ca, cb = collections.Counter(la), collections.Counter(lb)
    if kicad:   # sorted forms: the first form of each arm that the other arm lacks
        oa = sorted((ca - cb).elements())
        ob = sorted((cb - ca).elements())
        k = next((i for i, x in enumerate(la) if x in set(oa)), 0)
        a, b = (oa[0] if oa else "(none)"), (ob[0] if ob else "(none)")
    else:
        k = next((i for i, (x, y) in enumerate(zip(la, lb)) if x != y), min(len(la), len(lb)))
        a = la[k] if k < len(la) else "(end of file)"
        b = lb[k] if k < len(lb) else "(end of file)"
    by = collections.Counter()
    for ln in set(ca) | set(cb):
        d = abs(ca[ln] - cb[ln])
        if d:
            by[" ".join(ln.split()[:2]) if not kicad else (re.findall(r"\(([^\s()]+)", ln) or ["?"])[0]] += d
    return {"identical": False, "raw_identical": False, "first_line": k + 1, "record": record(la, k, kicad) if not kicad else
            (re.findall(r"\(([^\s()]+)", a) or ["?"])[0], "a": a[:240], "b": b[:240],
            "lines_a": len(la), "lines_b": len(lb), "differing_lines_by_record": dict(by.most_common(12))}


def _files(d):
    out = set()
    if os.path.isdir(d):
        for n in os.listdir(d):
            if os.path.isfile(os.path.join(d, n)):
                out.add(n)
            elif n == "input":
                out |= {"input/" + m for m in os.listdir(os.path.join(d, n)) if os.path.isfile(os.path.join(d, n, m))}
    return out


BACKSTOP_STAGE = {"detail": "S3", "opt": "S5"}


def dir_backstop(d):
    """Stages of one board run that ended on a wall backstop: the row flags s3_backstop / s5_backstop of row.json (any
    S3 / S5 run of the board, S2's cut included; pipeline 79ac67e+) and `STAT backstop <n>`, n != 0, in any router
    .routes file of the dir (human*.routes excepted; box run_set.backstops' rule)."""
    out = set()
    try:
        with open(os.path.join(d, "row.json"), encoding="utf-8") as f:
            r = json.load(f)
        if r.get("s3_backstop"):
            out.add("S3")
        if r.get("s5_backstop"):
            out.add("S5")
    except (OSError, ValueError, AttributeError):
        pass
    try:
        names = os.listdir(d)
    except OSError:
        names = []
    for n in names:
        if not n.endswith(".routes") or n.startswith("human"):
            continue
        try:
            with open(os.path.join(d, n), encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.startswith("STAT backstop "):
                        v = line.split()
                        if len(v) > 2 and v[2] not in ("0", "0.0"):
                            out.add(BACKSTOP_STAGE.get(n[:-7], n[:-7]))
                        break
        except OSError:
            pass
    return sorted(out)


def compare_dirs(ba, bb, sa, sb, cls=classify):
    fa, fb = _files(ba), _files(bb)
    files, expected, missing = [], [], []
    for n in sorted(fa | fb):
        if HUMAN.match(os.path.basename(n)):
            if n in fa and n in fb:
                expected.append({"file": n, "identical": diff_file(os.path.join(ba, n), os.path.join(bb, n), sa, sb)["identical"]})
            continue
        st = cls(n)
        if st is None:
            continue
        if n not in fa or n not in fb:
            missing.append("%s only in %s" % (n, "a" if n in fa else "b"))
            continue
        d = diff_file(os.path.join(ba, n), os.path.join(bb, n), sa, sb)
        d.update({"file": n, "stage": st})
        files.append(d)
    bad = sorted([d for d in files if not d["identical"]], key=lambda d: (STAGE_ORDER[d["stage"]], d["file"]))
    verdict = "no output" if not (files or missing) else ("LEAK" if bad or missing else "identical")
    errs = {}
    for k, d in (("a", ba), ("b", bb)):
        try:
            with open(os.path.join(d, "row.json"), encoding="utf-8") as f:
                e = json.load(f).get("error")
            if e:
                errs[k] = str(e)[:160]
        except (OSError, ValueError):
            pass
    if errs and verdict == "identical":
        # a stage that failed in both arms leaves no file to differ (C's H13 check 11-14: detail timed out in both)
        verdict = "failed run"
    bs = {k: dir_backstop(d) for k, d in (("a", ba), ("b", bb))}
    bs = {k: v for k, v in bs.items() if v}
    if bs and verdict != "no output":
        # REVIEW_BACKSTOP step 2 (coordinator 11-15): a run that ended S3 / S5 on the wall backstop in either arm is
        # never a pass and never a leak signal, whatever its files say
        verdict = "BACKSTOP"
    return {"verdict": verdict, "errors": errs, "backstop": bs, "first_stage": bad[0]["stage"] if bad else None, "differing": bad, "missing": missing,
            "identical_files": [d["file"] for d in files if d["identical"]],
            "raw_differs_only_by_normalisation": [d["file"] for d in files if d["identical"] and not d["raw_identical"]],
            "expected_human_side": expected}


def set_meta(d):
    try:
        with open(os.path.join(d, "set.json"), encoding="utf-8") as f:
            j = json.load(f)
        return {k: j.get(k) for k in ("tag", "commit", "pcbr_sha256", "env", "code")}
    except (OSError, ValueError):
        return None


def results(root, label, arms, suite, man):
    """{arm: [per-board result]}, {arm: meta}"""
    allres, metas = {}, {}
    if suite == "pipeline":
        da = os.path.join(runs_dir(), set_name(label, "a"))
        metas["a"] = set_meta(da)
        for arm in arms:
            db = os.path.join(runs_dir(), set_name(label, arm))
            if not os.path.exists(os.path.join(db, "DONE.json")):
                continue
            metas[arm] = set_meta(db)
            sa = [(os.path.join(root, "src", "a"), "<SRC>"), (da, "<SET>")]
            sb = [(os.path.join(root, "src", arm), "<SRC>"), (db, "<SET>")]
            res = []
            for bid, b in man["boards"].items():
                q = b["queued"].get(arm) if "queued" in b else True   # v2 manifests: every board ran every arm
                r = {"id": bid, "cat": b.get("cat"), "arm": arm, "changed": (b.get("changed") or {}).get(arm)}
                if not q:
                    r["verdict"] = "n/a"
                else:
                    r.update(compare_dirs(os.path.join(da, "boards", "LT_" + bid), os.path.join(db, "boards", "LT_" + bid), sa, sb))
                res.append(r)
            allres[arm] = res
    elif suite == "ht":
        oa = os.path.join(root, "ht", "out", "a")
        for arm in arms:
            ob = os.path.join(root, "ht", "out", arm)
            if not os.path.isdir(ob):
                continue
            sa = [(os.path.join(root, "ht", "k9", "a"), "<SRC>"), (oa, "<SET>")]
            sb = [(os.path.join(root, "ht", "k9", arm), "<SRC>"), (ob, "<SET>")]
            res = []
            for bid, b in man["ht"].items():
                if not b.get("s0_arms"):
                    continue
                r = {"id": bid, "cat": "HT", "arm": arm, "changed": b["changed"].get(arm)}
                if not b["queued"].get(arm):
                    r["verdict"] = "n/a"
                else:
                    r.update(compare_dirs(os.path.join(oa, "boards", bid), os.path.join(ob, "boards", bid), sa, sb))
                res.append(r)
            allres[arm] = res
    else:   # m4a: def_orig vs def_pert (the test), href_orig vs href_pert (calibration), def_orig vs href_orig
        o = os.path.join(root, "m4a", "out")
        src = lambda r: os.path.join(root, "m4a", "in_" + {"same": "orig"}.get(r.split("_")[1], r.split("_")[1]))  # noqa: E731
        for arm, (x, y) in (("same", ("def_orig", "def_same")), ("def", ("def_orig", "def_pert")), ("href", ("href_orig", "href_pert")),
                            ("def_vs_href", ("def_orig", "href_orig"))):
            if not (os.path.exists(os.path.join(o, x, "DONE.json")) and os.path.exists(os.path.join(o, y, "DONE.json"))):
                continue
            sa = [(src(x), "<SRC>"), (os.path.join(o, x), "<SET>")]
            sb = [(src(y), "<SRC>"), (os.path.join(o, y), "<SET>")]
            res = []
            for bid, b in man["m4a"].items():
                r = {"id": bid, "cat": "M4a", "arm": arm, "changed": b.get("changed")}
                r.update(compare_dirs(os.path.join(o, x, bid[:3]), os.path.join(o, y, bid[:3]), sa, sb, classify_m4a))
                res.append(r)
            allres[arm] = res
    return allres, metas


def compare(root, label, arms, suite="pipeline"):
    man = load_manifest(root)
    arms = [a for a in arms if a != "a"]
    allres, metas = results(root, label, arms, suite, man)
    ids = list(dict.fromkeys(r["id"] for res in allres.values() for r in res))
    md = ["# Leak test %s, suite %s" % (label, suite), "",
          "Arm a = the human original; `same` = an unchanged copy (control); each other arm = one change to the human's "
          "copper (tools\\leak_test.py header: arms and the only normalisations). Cell = identical, n/a (the change does "
          "not apply to the board; not run), or the first stage whose router file differs (file: record).", "",
          "- sets: %s" % json.dumps(metas)[:1500], "",
          "| board | cat | " + " | ".join(allres) + " |", "|---|---|" + "---|" * len(allres)]
    for bid in ids:
        cells, cat = [], ""
        for arm in allres:
            r = next((x for x in allres[arm] if x["id"] == bid), None)
            if r is None:
                cells.append("-")
                continue
            cat = r.get("cat") or cat
            if r["verdict"] in ("identical", "n/a"):
                c = r["verdict"]
            elif r["verdict"] in ("no output", "failed run"):
                c = r["verdict"] + (" (%s)" % "; ".join("%s: %s" % kv for kv in r.get("errors", {}).items())[:120] if r.get("errors") else "")
            elif r["verdict"] == "BACKSTOP":
                c = "BACKSTOP (%s)" % "; ".join("%s: %s" % (k if k == "a" else arm, "+".join(v)) for k, v in r["backstop"].items())
            else:
                f = r["differing"][0] if r["differing"] else None
                c = "**%s** %s" % (r["first_stage"] or "missing", ("%s: %s" % (f["file"], f["record"])) if f else "; ".join(r["missing"]))
            cells.append(c)
        md.append("| %s | %s | %s |" % (bid[:34], cat, " | ".join(cells)))
    tot = {arm: (sum(1 for r in res if r["verdict"] == "identical"), sum(1 for r in res if r["verdict"] != "n/a"))
           for arm, res in allres.items()}
    md += ["", "Identical per arm (of the boards run): " + ", ".join("%s %d/%d" % (a, n, m) for a, (n, m) in tot.items())]
    bsl = {arm: [r["id"][:4] for r in res if r["verdict"] == "BACKSTOP"] for arm, res in allres.items()}
    if any(bsl.values()):
        md.append("BACKSTOP (wall backstop in either arm; never a pass, never a leak signal; rerun those boards): " +
                  "; ".join("%s: %s" % (a, ", ".join(v)) for a, v in bsl.items() if v))
    if "same" in allres:
        ok = tot["same"][0] == tot["same"][1]
        nd = [r["id"][:4] for r in allres["same"] if r["verdict"] not in ("identical", "n/a", "failed run", "no output", "BACKSTOP")]
        fl = [r["id"][:4] for r in allres["same"] if r["verdict"] in ("failed run", "no output", "BACKSTOP")]
        md.append("Control `same`: %s" % ("identical on every board" if ok else "; ".join(x for x in (
            "NOT identical on %s: router nondeterminism, the test is void there" % ", ".join(nd) if nd else "",
            "not compared on %s (failed run / no output / BACKSTOP): not a pass" % ", ".join(fl) if fl else "") if x)))
    md += ["", "## First differences", ""]
    for arm in allres:
        for r in allres[arm]:
            for d in r.get("differing", [])[:3]:
                md += ["- [%s] %s %s %s line %d, record `%s`:" % (arm, r["id"][:40], d["stage"], d["file"], d["first_line"], d["record"]),
                       "  - a: `%s`" % d["a"].replace("`", "'"), "  - %s: `%s`" % (arm, d["b"].replace("`", "'")),
                       "  - differing lines by record: %s" % json.dumps(d["differing_lines_by_record"])]
            if r.get("missing"):
                md.append("- [%s] %s missing: %s" % (arm, r["id"][:40], "; ".join(r["missing"])))
    txt = "\n".join(md) + "\n"
    out = os.path.join(root, "LEAK_%s" % label + ("" if suite == "pipeline" else "_" + suite))
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "LEAK_REPORT.md"), "w", encoding="utf-8") as f:
        f.write(txt)
    with open(os.path.join(out, "leak.json"), "w", encoding="utf-8") as f:
        json.dump({"label": label, "suite": suite, "sets": metas, "identical": tot, "arms": allres}, f, indent=1)
    print(txt)
    gate = [a for a in tot if a not in ("href", "def_vs_href")]
    return 0 if gate and all(tot[a][0] == tot[a][1] for a in gate) else 1


def main(argv):
    ap = argparse.ArgumentParser(prog="leak_test.py")
    ap.add_argument("cmd", choices=("prepare", "run", "compare", "all"))
    ap.add_argument("root")
    ap.add_argument("--suite", default="pipeline", choices=("pipeline", "ht", "m4a", "s0x3"))
    ap.add_argument("--sample", default=SAMPLE)
    ap.add_argument("--code", default=os.path.dirname(HERE))
    ap.add_argument("--arms")
    ap.add_argument("--tag")
    ap.add_argument("--label", default="run")
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--jobs", type=int, default=24)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--skip-ht", action="store_true", help="pipeline suite: the sample's PW boards only")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    dflt = {"pipeline": ("a",) + BROAD + ITEMS, "ht": ("a",) + HT_ARMS, "m4a": (), "s0x3": ()}[a.suite]
    arms = [x for x in (a.arms.split(",") if a.arms else dflt) if x]
    code = os.path.abspath(a.code)
    if a.suite == "s0x3":
        rc = 0
        if a.cmd in ("prepare", "all"):
            rc = prepare_s0x3(root, a.sample, code)
        if a.cmd in ("run", "all") and not rc:
            if not a.tag:
                sys.exit("--tag needed")
            run_s0x3(root, a.tag, a.env, a.jobs)
        if a.cmd in ("compare", "all") and not rc:
            rc = compare_s0x3(root, a.label)
        return rc
    if a.cmd in ("prepare", "all"):
        if a.suite == "pipeline":
            rc = prepare(root, a.sample, code, arms, label=a.label, skip_ht=a.skip_ht)
        elif a.suite == "ht":
            rc = prepare_ht(root, a.sample, code, arms)
        else:
            rc = prepare_m4a(root, a.sample, code)
        if rc or a.cmd == "prepare":
            return rc
    if a.cmd in ("run", "all"):
        if not a.tag:
            sys.exit("--tag needed")
        if a.suite == "pipeline":
            run(root, a.tag, a.label, arms, a.env, a.workers, a.timeout, code, a.sample)
        elif a.suite == "ht":
            run_ht(root, a.tag, arms, a.env, a.jobs)
        else:
            run_m4a(root, a.tag, a.env, a.jobs)
        if a.cmd == "run":
            return 0
    return compare(root, a.label, arms if a.suite != "m4a" else ["def", "href", "def_vs_href"], a.suite)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
