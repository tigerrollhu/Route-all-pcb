"""S0 ingest (ARCH §1.1, §1.3; FORMAT.md v1): board.pcbr + human copper + human statistics.

Leak guard (coordinator 11-14): routing reads only placement, pads, zones, rules, stackup and the net list.
  KiCad python:  python ingest.py strip <human.kicad_pcb> <outdir> [--dru <rules.kicad_dru>]
                   -> <outdir>\\input.kicad_pcb (+ input.kicad_pro, input.kicad_dru): tracks, arcs, vias,
                   tuning generators and teardrop zones removed, zone fills cleared, project DRC exclusions
                   dropped. The only S0 input of routing.
                 python ingest.py one <input.kicad_pcb> <outdir> [--id ID]
                   router S0: fails (exit 3) if its input holds any track, arc, via or generator, or if its
                   argv / environment names a human board or a judge file; writes the router files only
                   (board.pcbr, board_neck.pcbr, bare.kicad_pcb, bare_stats.json, s0_stats.json,
                   ingest_report.json, model.json / constraints.json on hard boards).
                   PCBR_S0_OWNRULES=1 (default off; the director's ruling 11-20, see ownrules_stage): an input with
                   no .kicad_pro of its own loads the project file strip kept of KiCad's save of the stripped board
                   (<input dir>\\_ownrules_strip\\, staged as <outdir>\\_ownrules\\), and ingest_report.json gets
                   `own_rules`; py\\ownrules_check.py is its gate.
                 python ingest.py ref <human.kicad_pcb> <judgedir> [--id ID] [--dru ..]
                   judge side: the pre-guard `one` on the human board (every human-derived input on), i.e.
                   human.routes, human_stats.json, ref.kicad_pcb, the judge's board.pcbr (for S0h's trim),
                   board_cal.pcbr / human_cal.routes, judge-side role changes.
  PCBR_HUMAN_REF=1 (S0 also takes PCBR_ROLE_HUMAN=1 as an alias) lifts the guard and brings back every
  human-derived input of `one`, for measurement only: `one` then wants the human board and writes what it
  wrote before the guard.

  KiCad python:  python ingest.py one <board.kicad_pcb> <outdir> [--id ID]   (PCBR_HUMAN_REF=1, pre-guard)
  any python:    python ingest.py batch <boards.json> <root> [--layers 2] [--only ID,ID] [--redo]
                                       [--timeout 900] [--no-judge]
                 (router side <root>\\boards\\<id>\\ from the stripped input, judge side <root>\\judge\\<id>\\)

pre-guard `one` / `ref` (KiCad 9 python, imports harness\\kquiet before pcbnew) writes into <outdir>:
  board.pcbr        the routing problem of the stripped board (FORMAT.md §1)
  human.routes      every human track/arc/via (pid -1, flag H; arcs as chords, sagitta <= 1 um)
  human_stats.json  human counts: vias, KiCad WL, like-for-like trimmed WL, per-net vias/WL, ...
                    (superset of harness\\kboard.py stats: usable as evaluate.py --ref)
  bare_stats.json   kboard.py stats of the stripped board (evaluate.py --bare; "unconnected" =
                    connections to make)
  bare.kicad_pcb (+ .kicad_pro/.kicad_dru)  stripped board: tracks, arcs, vias removed, zones kept
                    unfilled
  ref.kicad_pcb (+ .kicad_pro/.kicad_dru)   copy of the human board (calibration, human DRC)
  ingest_report.json  oracle decisions, self-check results, warnings
`batch` runs `one` per board (one KiCad process at a time), then kicad-cli DRC on ref.kicad_pcb
(human_drc\\drc.json) and merges the human DRC counts into human_stats.json; boards already done
are skipped (resume-safe); one line per board in <root>\\ingest_log.jsonl.

Hard boards (M0b; boards whose rule file has custom rules):
  KiCad python:  python ingest.py one <pcb> <outdir> --id ID [--dru <rules.kicad_dru>]   pass 1
                 python ingest.py fill <outdir>                                           pass 2
                 python ingest.py k0check <runs\\k0\\board> <outdir>   compiled table vs K0's KiCad values
  any python:    python ingest.py full <pcb> <outdir> --id ID [--dru ..] [--judge DIR] [--no-judge]
                   router side (strip, one, fill) into <outdir>, judge side (ref, fill, PAIRGEO) into DIR
                   (default <outdir>.judge, or <root>\\judge\\<id> for <root>\\boards\\<id>), no DRC
                 python ingest.py batch-ht <boards.json> <root> [--k9 DIR] [--only ..] [--redo] [--no-drc]
                                           [--no-judge]
Pass 1 loads a copy of the board WITHOUT its rule file (KiCad's implicit values for every oracle
row and CU/HOLE clearance), compiles the rules into CRULE/CTERM (oracle.RuleSet: rule classes,
rule regions), writes board.pcbr, human.routes, board_cal.pcbr + human_cal.routes (with the source
board's zone fill as CU Z), constraints.json (per-net length / skew / diff-pair rules), model.json.
Pass 2 loads bare.kicad_pcb WITH the rules: zone fill -> FILL records, and checks the compiled table
against KiCad's engine on synthetic tracks / vias (every net x layer, every class in every rule
region, every class x span). batch-ht takes boards from the K9 conversions (ref_refill.kicad_pcb)
and the judge's constraints\\hard.kicad_dru as the rule file.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, "..", "..", "harness"))
sys.path.insert(0, HERE)
sys.path.insert(0, HARNESS)

import pcbr_io  # noqa: E402
import layer_roles  # noqa: E402  (PCBR_ROLES: the merged copper-layer roles, LAYERS_MERGED.md P1)
import plat  # noqa: E402  (Windows / Linux layer, G)

INGEST_VERSION = 4  # 3: hard boards (custom rules -> CRULE/CTERM, two KiCad passes, zones, spans); 4: leak guard
SAGITTA = 1000          # nm, chord error for arcs (FORMAT.md §0)
SAG_HARD = 100          # nm, chord error for human arcs on hard boards (+ ARC records, Change 2026-11-14b 15)
POLY_ERR = 1000         # nm, ERROR_OUTSIDE polygonisation error for curved obstacles
# KiCad 9 DRC treats Edge.Cuts strokes as zero width (measured 11-14 on board 0005 with a 0.1 mm
# stroke and min_copper_edge_clearance 0.5 mm: a track at 0.490 mm from the stroke centreline is
# flagged "actual 0.4900 mm", one at 0.475 mm from the stroke's edge is not). So EDGE r = 0 (plus
# chord sagitta for arcs), not FORMAT.md's ceil(width/2); see API.md change 2026-11-14.
EDGE_USE_WIDTH = False
_KEEP_ALIVE = []  # removed board items: their swig proxies must not be garbage-collected (see API.md)
SEV_KEYS = ("clearance", "hole_clearance", "hole_to_hole", "copper_edge_clearance", "solder_mask_bridge",
            "track_width", "annular_width", "drill_out_of_range", "items_not_allowed", "via_diameter",
            "connection_width", "track_angle", "track_segment_length", "too_many_vias", "shorting_items",
            "tracks_crossing", "starved_thermal")  # starved_thermal: board.rs reads sev_starved_thermal (relation 8)
SEV_CODE = {"ignore": 0, "warning": 1, "error": 2, "exclusion": 0, "info": 1}
# ARCH A16 (coordinator 11-14): the router avoids creating excess solder_mask_bridge, hole_clearance and
# copper_edge_clearance over the human whatever severity the project sets. PCBR_A16 (S0's environment):
#   0 (default since 11-14, after G's PW-679 bc69bca losses 0017 0024 0199 0536 0616 0652 under hard
#     enforcement) = the project's severities;
#   1 = these relations at error severity for routing (879f298; the project's own value as RULE proj_sev_<type>);
#     py\a16_fallback.py gives boards that lose completion or criterion 3 the project's values back.
# (A `human` mode that exempted the items the human's copper violates was dropped: S0 must not decide from the
# human's copper; coordinator 11-14.)
A16_KEYS = ("solder_mask_bridge", "hole_clearance", "copper_edge_clearance")


def a16_mode():
    m = os.environ.get("PCBR_A16", "0").strip().lower()
    return m if m in ("0", "1") else "0"


# -- S0 determinism: KiCad on one thread (coordinator 11-15, fill jitter) ---------------------------------------
# KiCad 9's zone filler runs on its thread pool, and on large boards its result depends on thread timing (H43: 6
# fills of one byte-identical bare board in fresh processes gave 5 different polygon sets, 85199-85205 vertices;
# with KiCad's advanced setting MaximumThreads=1: 4 of 4 identical). The KiCad-python S0 processes `one`, `ref`
# (run_one) and `fill` (run_fill) therefore point KiCad at a private configuration directory before they import
# pcbnew. Until 11-17 it held <dir>\9.0\kicad_advanced = "MaximumThreads=1" and nothing else (KiCad's defaults for
# every other setting, the language "Default" among them); since then it is a copy of the job's configuration with
# MaximumThreads=1 put into its kicad_advanced (below, JUDGE_MERGED A2 (a)). Only this process and its children see
# the directory (KICAD_CONFIG_HOME is set in this process's environment just before pcbnew is imported; importers of
# this module that do not run these steps, e.g. tools\fab_floor.py or the pipeline, are untouched).
# Behind PCBR_S0_FILL1=1, default off (coordinator 11-15, after the independent jitter check, judge 5ce177b
# results\JITTER_CHECK\JITTER_CHECK.md, failed on its purpose: on the box H02's one-thread fill still gave the 3 nm
# FILL variant e911d8a3 in 1 of 8 runs, and the PC's H09 two variants in 10). Off (unset), S0 runs KiCad with the
# user's configuration and threads, as before e8afcb3; board.pcbr is byte-identical to e8afcb3^'s. The report keeps
# its kicad_threads / kicad_threads_fill notes. PCBR_KICAD_THREADS=0 (e8afcb3's measurement switch) still means
# KiCad's own configuration, also with PCBR_S0_FILL1=1.
# JUDGE_MERGED A2 (a) and the coordinator's ruling (11-17, K): the private directory is a copy of the job's KiCad
# configuration (KICAD_CONFIG_HOME, the job's copy of the pinned template, JM 3.4) with MaximumThreads=1 put into its
# 9.0/kicad_advanced, so every other setting, the language included, is the job's. Without a job configuration
# (KICAD_CONFIG_HOME unset) nothing is copied and KiCad's own configuration stays: a directory without the language is
# never made. Whether KiCad reads the file at all: only in a process with a wxApp (KICAD_THREADS_FABLE 2.2).
KICAD_ADVANCED_1THREAD = "MaximumThreads=1\n"
_KICAD_CFG = {}


def advanced_one_thread(text):
    """kicad_advanced's text with every MaximumThreads line dropped and MaximumThreads=1 last ("\\n" line ends)"""
    keep = [ln for ln in (text or "").splitlines()
            if ln.strip() and ln.split("=", 1)[0].strip().lower() != "maximumthreads"]
    return "".join(ln + "\n" for ln in keep) + KICAD_ADVANCED_1THREAD


def kicad_one_thread():
    """Called by run_one / run_fill before `import pcbnew`. -> a note for the S0 report (no path in it)."""
    if "note" in _KICAD_CFG:
        return _KICAD_CFG["note"]
    job = os.environ.get("KICAD_CONFIG_HOME")
    if os.environ.get("PCBR_S0_FILL1", "0").strip() != "1":
        note = "KiCad's own configuration (PCBR_S0_FILL1 unset, the default)"
    elif os.environ.get("PCBR_KICAD_THREADS", "1").strip() == "0":
        note = "KiCad's own configuration (PCBR_KICAD_THREADS=0)"
    elif "pcbnew" in sys.modules:
        note = "KiCad's own configuration (pcbnew was imported before S0)"
    elif not job:
        note = "KiCad's own configuration (PCBR_S0_FILL1=1, but KICAD_CONFIG_HOME is unset: no job configuration to copy)"
    elif not os.path.isdir(job):
        note = "KiCad's own configuration (PCBR_S0_FILL1=1, but the job configuration KICAD_CONFIG_HOME is not a folder)"
    else:
        import atexit
        import tempfile
        try:
            base = tempfile.mkdtemp(prefix="pcbr_kicad_cfg_")
            atexit.register(shutil.rmtree, base, True)
            d = os.path.join(base, "kicad")
            shutil.copytree(job, d)
            adv = os.path.join(d, os.environ.get("PCB_KICAD_CFGDIR") or "9.0", "kicad_advanced")
            old = ""
            if os.path.isfile(adv):
                with open(adv, encoding="utf-8", errors="replace") as f:
                    old = f.read()
            os.makedirs(os.path.dirname(adv), exist_ok=True)
            with open(adv, "w", encoding="utf-8", newline="\n") as f:
                f.write(advanced_one_thread(old))
            os.environ["KICAD_CONFIG_HOME"] = d
            note = ("private copy of the job's KiCad configuration, MaximumThreads=1 (KiCad reads kicad_advanced only in "
                    "a process with a wxApp)")
        except OSError as ex:
            note = "KiCad's own configuration (private copy not made: %s)" % (ex.__class__.__name__,)
    _KICAD_CFG["note"] = note
    return note


# -- leak guard (coordinator 11-14) ---------------------------------------------------------------
# One switch for every stage: PCBR_HUMAN_REF=1 brings back every human-derived input, for measurement only.
# PCBR_ROLE_HUMAN=1 (472f575's role-only switch) is read here as an alias of it.
def human_ref():
    return (os.environ.get("PCBR_HUMAN_REF", "").strip() == "1"
            or os.environ.get("PCBR_ROLE_HUMAN", "").strip() == "1")


# PCBR_NECKS=0 (coordinator 11-14, L0's third arm): no neck at all, guide or other. Every track stays at its class
# width (on hard boards the DRU window); nothing in board.pcbr lets S3/S5 below it. Default (unset / 1): rule-minimum
# necks as before.
def necks_on():
    return os.environ.get("PCBR_NECKS", "1").strip() != "0"


# Criterion 2's minimum width (user ruling 11-14; replaces the rule-minimum neck). JLC standard multilayer,
# D:\fuether\pcb-family\fab\DFM.md lines 25, 35, 78-79. Leak-free modes only (default and PCBR_NECKS=0);
# PCBR_HUMAN_REF=1 is unchanged.
FAB_FLOOR_NM = 88900      # user ruling 11-14, fab floor: track width and copper spacing >= 0.0889 mm (3.5 mil)
FAB_FLOOR_BGA_NM = 76200  # user ruling 11-14, fab floor: 0.0762 mm (3 mil) inside a BGA fan-out region
#                           (bga_packages: the package's own area, never a whole module)
# Amendment approved by the user 11-14 evening ("designer values stand"): a class or DRU track width or clearance is
# the board's own process spec and the floor never raises it. Smallest allowed width of a net = min(class value,
# max(board rule minimum, F)); clearance the same; impedance / diff-pair nets neck only inside a BGA fan-out region,
# never below max(board rule minimum, FAB_FLOOR_BGA_NM). The DRU-minimum case (CONSTANTS row 31; judge repo
# pcb-family\judge_freeze\JUDGE_MERGED.md X3): where the matched DRU track_width rule of an impedance / pair net has
# its own minimum below its optimum, the net may neck anywhere, down to max(that minimum, the board minimum, F); the
# BGA-only neck above is the case without such a minimum.
FAB_UNMAKEABLE_NM = 50000     # "unmakeable" (director 11-14): a class, DRU or board-minimum width / clearance below
#                               this is unset and gets the floor (0581 precedent)
FAB_DESIGNER_MIN_NM = 76200   # provisional gate (director 11-14): a value in [FAB_UNMAKEABLE_NM, this) stands as the
#                               board's own, unless the board has any width / clearance setting in (0, FAB_UNMAKEABLE_NM):
#                               then its settings are implausible and all its values under this gate are unset too.
#                               0 is KiCad's "no minimum", unset but no sign of an implausible board.
FAB_BGA_MARGIN_NM = 500000    # BGA fan-out region = the package's ball box (on-grid ball centres +- half a pitch)
#                               joined with its courtyard's box, grown by this margin on every side (coordinator 11-14)
# BGA package test, stricter (coordinator 11-14 after H43's SOM240 connectors: the ruling says "BGA package", and a
# connector is not one): an area array of round or rounded-square pads on a footprint that is not a connector
FAB_BGA_CONN_PREFIXES = ("J", "P", "CN", "CON", "X", "XS", "XP", "XJ")  # connector reference prefixes
FAB_BGA_ROUND_SHARE = 0.25    # more than this share of the array's ball sites must carry a round / rounded-square pad
#                               (packages seen on PW-679 and HT-35: 0.503 (H42 U4, JHL6340: 84 oval balls) to 1.0;
#                               no array between 0 and 0.5, so the value only sets the margin)
FAB_PAIR_NECK_TOL_NM = 500000  # judge: the two members of a diff pair neck over the same stretch when their necked
#                                lengths differ by at most this and every neck lies wholly inside a BGA region
# BGA escape vias at the board's own minimum (director 11-14, PCBR_BGA_MINVIA=1; off by default): inside an A20 BGA
# package region a through via may use the class's minimum padstack (VIAMIN record), drill = the minimum through drill,
# dia = max(minimum via diameter, drill + 2 x minimum annular ring), from the board setup or the class's DRU via rules.
# Trust gate, as for widths (all provisional):
FAB_VIA_MIN_DRILL_NM = 150000   # mechanical drill floor: a minimum drill in [FAB_VIA_UNMAKEABLE_NM, this) is the
#                                 HDI-only (laser micro-via) range: reported, no VIAMIN until approved
FAB_VIA_UNMAKEABLE_NM = 50000   # a minimum drill below this (0 included) is unmakeable = unset: the drill floor applies
FAB_VIA_MIN_ANNULAR_NM = 50000  # a minimum annular ring below this (0 included) is unset: this value applies
NECK_TOL_MIN_NM = 5000        # director 11-14: a width is a neck only when it is narrower than the class width by
#                               more than neck_tol(class width) = max(this, the class value's mil rounding)


def neck_tol(w):
    """Neck rounding tolerance of class width w (director 11-14, "工厂能做就不管": a few um is far below any fab's
    etch tolerance): the larger of NECK_TOL_MIN_NM and the gap between w and its nearest whole-mil value (H04 DQS5_N
    routed at 0.256 mm = 10 mil in a 0.26 mm class: gap 6 um, no neck). The 0.1-mil rounding gap is at most 1.27 um,
    so it never sets the tolerance."""
    w = int(w)
    return max(NECK_TOL_MIN_NM, abs(w - int(round(w / 25400.0)) * 25400))


def is_neck(width, w):
    """A track width counts as a neck of class width w only below w - neck_tol(w)."""
    return int(width) < int(w) - neck_tol(w)
KICAD_DP_DEFAULT = (200000, 250000)  # KiCad's Default net class diff-pair width / gap (nm)


def designer_unset(v, implausible=False):
    """A class / DRU / board-minimum width or clearance (nm) that is treated as unset, so the floor applies: below
    FAB_UNMAKEABLE_NM always; below FAB_DESIGNER_MIN_NM on a board whose settings are implausible."""
    if v is None:
        return False
    v = int(v)
    return v < FAB_UNMAKEABLE_NM or (implausible and v < FAB_DESIGNER_MIN_NM)


def implausible_settings(values):
    """True when any width / clearance setting of the board is in (0, FAB_UNMAKEABLE_NM)."""
    return any(v is not None and 0 < int(v) < FAB_UNMAKEABLE_NM for v in values)


def board_settings(o, ds, class_names, rep_net, hr):
    """The board's width / clearance settings for implausible_settings: the board minimums, every net class's
    track width and clearance (KiCad's net classes of the S0 classes, the Default class), and the DRU track_width /
    clearance values (min, opt, max)."""
    vals = [int(ds.m_TrackMinWidth), int(ds.m_MinClearance)]
    names = [""] + [rep_net.get(ci, (None, ""))[1] for ci in range(len(class_names))]
    for nn in names:
        try:
            nc = o.netclass(nn) if nn else ds.m_NetSettings.GetDefaultNetclass()
            vals += [int(nc.GetTrackWidth()), int(nc.GetClearance())]
        except Exception:  # noqa: BLE001
            continue
    for r in (hr.compiled if hr is not None else ()):
        if r.get("ok") and r.get("type") in ("track_width", "clearance"):
            vals += [r.get(k) for k in ("min", "opt", "max") if r.get(k) is not None]
    return vals


def via_min_padstack(drill_min, dia_min, ann_min):
    """The minimum through-via padstack and its gate verdicts (FAB_VIA_* constants): -> (dia, drill, verdicts);
    dia / drill None when the drill falls in the HDI-only range."""
    from oracle import even_up
    ver = []
    drill = int(drill_min or 0)
    if drill < FAB_VIA_UNMAKEABLE_NM:
        ver.append("drill %d unset: floor %d" % (drill, FAB_VIA_MIN_DRILL_NM))
        drill = FAB_VIA_MIN_DRILL_NM
    elif drill < FAB_VIA_MIN_DRILL_NM:
        ver.append("drill %d in the HDI-only range (< %d): not used" % (drill, FAB_VIA_MIN_DRILL_NM))
        return None, None, ver
    ann = int(ann_min or 0)
    if ann < FAB_VIA_MIN_ANNULAR_NM:
        ver.append("annular ring %d unset: %d" % (ann, FAB_VIA_MIN_ANNULAR_NM))
        ann = FAB_VIA_MIN_ANNULAR_NM
    dia = max(int(dia_min or 0), drill + 2 * ann)
    return even_up(dia), even_up(drill), ver or ["ok"]


KICAD_TRACK_DEFAULT = 200000  # KiCad 9 NETCLASS default track width (nm); with KICAD_DP_DEFAULT: netclass.cpp


def dp_default_classes(pro_json):
    """Director 11-14: the .kicad_pro net classes whose diff-pair width and gap are both exactly KiCad's factory
    defaults (KICAD_DP_DEFAULT) while the class sets its own track width (not KICAD_TRACK_DEFAULT): their DP values
    do not bind. -> {class name: {track_width_nm, dp_width_nm, dp_gap_nm}} (file values only)."""
    out = {}
    for c in ((pro_json or {}).get("net_settings") or {}).get("classes") or []:
        try:
            tw, dw, dg = (int(round(float(c[k]) * 1e6)) for k in ("track_width", "diff_pair_width", "diff_pair_gap"))
        except Exception:  # noqa: BLE001  (a value missing: nothing to decide)
            continue
        if (dw, dg) == KICAD_DP_DEFAULT and tw != KICAD_TRACK_DEFAULT:
            out[str(c.get("name"))] = {"track_width_nm": tw, "dp_width_nm": dw, "dp_gap_nm": dg}
    return out


VIP_POFV_LABEL = "requires filled via-in-pad (POFV)"


def board_via_protection(pcb_text):
    """Director 11-14 (a): the board file's own via-in-pad declaration, KiCad 9's board-setup via protection
    (IPC-4761: (filling yes) and (capping yes) in the (setup ...) block = filled + capped vias, type VII). The
    human's vias never count (their own per-via tokens are not read). -> {filling, capping, filled_capped}"""
    import re
    m = re.search(r"\n\t\(setup\b(.*?)\n\t\)", pcb_text or "", re.S)
    s = m.group(1) if m else ""
    s = s.split("(pcbplotparams", 1)[0]
    fill = re.search(r"\(filling\s+(yes|true)\)", s) is not None
    cap = re.search(r"\(capping\s+(yes|true)\)", s) is not None
    return {"filling": fill, "capping": cap, "filled_capped": fill and cap}


VIP_FIELD_NAMES = ("viainpad", "vip")
VIP_FIELD_YES = ("1", "yes", "y", "true", "allowed", "allow")


def fp_field_vip(fp_list, warn=None):
    """Director 11-14 (a): the footprints whose own field declares via-in-pad. A field qualifies when its name, kept to
    letters and digits and lower-cased, is VIA_IN_PAD or VIP, and its text, stripped and lower-cased, is 1, yes, y,
    true, allowed or allow. KiCad 9 has no pad, footprint or board-setup property for this.
    -> the index into fp_list of each qualifying field, in order, one entry per field. A footprint whose fields cannot
    be read ends the scan there; `warn` gets one line. AUDIT_MERGED M44: this is one of the two functions the pin job
    computes the board's declaration with; run_one uses it too."""
    out = []
    for fid, fp in enumerate(fp_list):
        try:
            for f in fp.GetFields():
                nm = "".join(ch for ch in str(f.GetName()).lower() if ch.isalnum())
                if nm in VIP_FIELD_NAMES and str(f.GetText()).strip().lower() in VIP_FIELD_YES:
                    out.append(fid)
        except Exception as ex:  # noqa: BLE001
            if warn:
                warn("footprint fields unreadable for vip: %r" % (ex,))
            break
    return out


def via_in_pad_declaration(fp_list, pcb_text, warn=None):
    """AUDIT_MERGED M44: the board file's own via-in-pad declaration, the two values the router report's via_in_pad
    block carries (run_one, router side): {"fp_field": the refs of the footprints fp_field_vip names, one per
    footprint, sorted; "board_setup": board_via_protection(pcb_text)}. The pin job computes it from the board file;
    fab_floor reads it from the pin, and valid.py compares it with the router report."""
    ids = sorted(set(fp_field_vip(fp_list, warn)))
    return {"fp_field": sorted(str(fp_list[i].GetReference()) for i in ids),
            "board_setup": board_via_protection(pcb_text)}


VIP_NOFIT_RULE = "design/VIP_NOFIT_RULE_20261120.md sections 1-4 with A1-A7 (router side: section 6)"
VIP_NOFIT_SHAPES = {"circle": "PAD_SHAPE_CIRCLE", "rect": "PAD_SHAPE_RECTANGLE", "oval": "PAD_SHAPE_OVAL",
                    "roundrect": "PAD_SHAPE_ROUNDRECT"}
# The VIP=nofit layer gate (the director's ruling 11-26, point 2; rules v3 Q2 as the user approved it 11-23): an in-pad
# via only on a board with at least VIP_NOFIT_MIN_CU copper layers, or on the two 4-layer boards approved by name
# (H31, H32; no-fit only). The board is named by the sha256 of the original board file S0 strips (as rules v3 OQ12
# keys its release file); ingest_router passes it to `one` as --orig-sha under PCBR_VIP=nofit only. The gate acts on
# the grant (the VIPIN records), never on the list: bga_packages (POFV) stays the no-fit list on every board, so it
# still equals the judge's own list (0da7707 vip_nofit.board_table, Gate A).
VIP_NOFIT_MIN_CU = 6
VIP_NOFIT_NAMED = {
    # the PC copies of the HT-35 router inputs, hashed by the merge session 11-26 (C:\Users\notin\pcb-route-data\boards\
    # hardtier\31_icepi-sbc-allwinner-h3\cm0.kicad_pcb, ...\32_allwinner-h616-devboard-ddr3-kononenko-k\H616_devboard.kicad_pcb)
    "430a3b232c9b6e8219fbd726fc47128079de88286b93ab543ed676d9634188c1": "H31",
    "000e11b99a3446da47099c9f1c698cb2266668149edc368152b7d63dcc8a530d": "H32",
}


def vip_layer_gate(n_cu, orig_sha):
    """PCBR_VIP=nofit's layer gate -> {n_cu, allowed, why, named}. Allowed: n_cu >= VIP_NOFIT_MIN_CU, or the original's
    sha256 names H31 / H32 (VIP_NOFIT_NAMED). An unknown layer count or sha is not allowed (no VIPIN record)."""
    named = VIP_NOFIT_NAMED.get(orig_sha) if orig_sha else None
    if isinstance(n_cu, int) and n_cu >= VIP_NOFIT_MIN_CU:
        return {"n_cu": n_cu, "allowed": True, "why": "%d copper layers (>= %d)" % (n_cu, VIP_NOFIT_MIN_CU), "named": named}
    if named:
        return {"n_cu": n_cu, "allowed": True, "named": named,
                "why": "%s copper layers, %s approved by name (the original's sha256)" % (n_cu, named)}
    return {"n_cu": n_cu, "allowed": False, "named": None,
            "why": "%s copper layers (< %d) and not H31 / H32 by the original's sha256%s: no VIPIN record, the list "
                   "stays as computed" % (n_cu, VIP_NOFIT_MIN_CU, "" if orig_sha else " (no sha given)")}


def vip_nofit_inputs(pcbnew, fp_list, pads_m, fps_m, pkgs_s0, c):
    """PCBR_VIP=nofit: the plain inputs of nofit_list.compute from S0's own board and rules (A1, A2: the stripped
    input and the project file S0 loaded; never routed or human copper). pkgs_s0: S0's BGA packages
    (bga_packages). c: run_one's values (net_cls, class_names, vrows, sid_t, hr, rid_map, regions, ds, fab_impl,
    cu, nl, nc_clr, opt_nm). -> (pkgs, pads, ctx)"""
    import oracle
    import pcbr_io
    ds = c["ds"]
    cu = c["cu"]
    kp = [pad for fp in fp_list for pad in fp.Pads()]   # pads_m order (the pad loop of run_one)
    shp = {getattr(pcbnew, v): k for k, v in VIP_NOFIT_SHAPES.items()}
    opt_nm = c["opt_nm"]
    pkgs, pads = [], {}
    for a in pkgs_s0:
        fid = a["fid"]
        L0 = pads_m[a["pads"][0]]["layers"][0]
        fp = fp_list[fid]
        mine = [pid for pid, p in enumerate(pads_m) if p["fp"] == fid and p["attr"] == "smd" and L0 in p["layers"]]
        lid = cu[L0]
        for pid in mine:
            pad = kp[pid]
            pos = pad.GetPosition()
            deg = pad.GetOrientation().AsDegrees()
            sz = pad.GetSize(lid)
            off = pad.GetOffset(lid)
            ox, oy = rot(off.x, off.y, deg)
            g = {"shape": shp.get(pad.GetShape(lid), "poly"), "cx": pos.x + ox, "cy": pos.y + oy, "w": int(sz.x),
                 "h": int(sz.y), "deg": deg, "rr": 0}
            if isinstance(g["cx"], float) and g["cx"].is_integer():
                g["cx"] = int(g["cx"])
            if isinstance(g["cy"], float) and g["cy"].is_integer():
                g["cy"] = int(g["cy"])
            if g["shape"] == "roundrect":
                g["rr"] = int(pad.GetRoundRectCornerRadius(lid))
            recs = [r for r in pads_m[pid]["cu"] if r["layer"] == L0]
            if g["shape"] == "poly":
                g["prims"] = [((lambda x, y, s=r["shape"]: pcbr_io.core_dist(s, x, y)), pcbr_io.shape_radius(r["shape"]))
                              for r in recs]
            local = opt_nm(pad.GetLocalClearance) is not None or opt_nm(fp.GetLocalClearance) is not None
            pads[pid] = {"num": pads_m[pid]["num"], "net": pads_m[pid]["net"], "x": int(pos.x), "y": int(pos.y),
                         "geom": g, "clr": recs[0]["clr"] if recs else 0, "hclr": recs[0]["hclr"] if recs else 0,
                         "local": bool(local)}
        pkgs.append({"ref": a["ref"], "fid": fid, "layer": L0, "px": int(a["px"]), "py": int(a["py"]),
                     "fp_xy": (fps_m[fid]["x"], fps_m[fid]["y"]), "fp_deg": fps_m[fid]["rot_mdeg"] / 1000.0,
                     "ball_box": a["ring"], "pads": mine})
    hr = c["hr"]
    via_own = {}
    for r in c["vrows"]:
        if r["sid"] == c["sid_t"] and r["rid"] == 0:
            via_own.setdefault(r["cls"], (int(r["clr"]), int(r["hclr"])))
    board = {"min_clearance": int(ds.m_MinClearance), "hole_clearance": int(ds.m_HoleClearance),
             "min_via_diameter": int(ds.m_ViasMinSize), "min_through_drill": int(ds.m_MinThroughDrill),
             "min_annular": int(getattr(ds, "m_ViasMinAnnularWidth", 0))}
    regions = c["regions"]
    first = hr.first_rule_rid if hr is not None else len(regions)
    crules, unclear = [], []
    if hr is not None:
        crules = [r for r in hr.compiled if r["ok"]]
        lay_names = set(n for names_ in _layer_names(pcbnew, hr.b, cu) for n in names_)
        net_cls = c["net_cls"]
        nets_of = {}
        for i in range(1, len(net_cls)):
            nets_of.setdefault(net_cls[i], []).append(i)
        rid_map = c.get("rid_map") or {}
        for r in hr.compiled:
            why = str(r.get("why") or "")
            if r["ok"] or r["type"] not in ("clearance", "hole_clearance") + nofit_via_types() or r.get("min") is None \
                    or why == "never matches":
                continue
            f = hr.rs.items[r["src"]]["formula"]

            def excluded(ca, cb, rv, rp, f=f):
                """A5: plainly excluded = the three-valued condition is False for every (via of a net of class ca
                at the ball box, pad of a net of class cb there / no B item); rv / rp: the rule regions holding the
                ball-box centre for the via / the pad (section 2: an area that does not hold it plainly excludes)."""
                na_ = nets_of.get(ca, [0])[:60] if ca else [0]
                nb_ = ([None] if cb is None else (nets_of.get(cb, [0])[:60] if cb else [0]))
                for na in na_:
                    for nb in nb_:
                        def val(atom, na=na, nb=nb):
                            k, side = atom[0], atom[1] if len(atom) > 1 else "A"
                            n = na if side == "A" else nb
                            if side == "B" and nb is None:
                                return False
                            if k in oracle.NET_ATOMS:
                                return bool(hr.ni.atom(n or 0, atom))
                            if k == "CP":
                                return nb is not None and hr.ni.coupled(na or 0) == nb
                            if k == "K":
                                return atom[2] == ("via" if side == "A" else "pad") or (side == "B" and atom[2] == "smd")
                            if k == "R":
                                return rid_map.get(atom[2], atom[2]) in (rv if side == "A" else rp)
                            if k == "LY":
                                return False if str(atom[2]) not in lay_names else None
                            return None   # references, item tests, fromTo: unknown (never a plain exclusion)
                        if oracle.formula_eval(f, val) is not False:
                            return False
                return True
            unclear.append({"type": r["type"], "min": r["min"], "rule": r["rule"], "why": why, "excluded": excluded})
    ctx = {"net_cls": c["net_cls"], "class_names": c["class_names"], "vrows": c["vrows"], "sid_t": c["sid_t"],
           "via_own": via_own, "nc_clr": c.get("nc_clr"), "board": board, "implausible": bool(c["fab_impl"]),
           "crules": crules, "unclear": unclear, "regions": regions, "first_rule_rid": first,
           "fp_refs": [f["ref"] for f in fps_m], "via_min_padstack": via_min_padstack,
           "designer_unset": designer_unset, "floor_bga_nm": FAB_FLOOR_BGA_NM}
    return pkgs, pads, ctx


def nofit_via_types():
    return ("via_diameter", "hole_size", "annular_width")


def vip_nofit_block(pcbnew, fp_list, pads_m, fps_m, pkgs_s0, vip_log, cnt, ctx_nofit, model=None):
    """PCBR_VIP=nofit (VIP_NOFIT_RULE section 6): computes S0's own no-fit list (nofit_list.compute) and grants
    via-in-pad on the listed packages only: one VIPIN record (FORMAT.md Change 2026-11-22) per listed footprint and
    class of its ball nets, the padstack of a via centred on a ball (the board's own minimum there; none where the
    judge's via_below_class would not take it inside the BGA box). FP vip is left as the board declares it
    (design\\H_VIPNOFIT_ROUTER_FABLE.md 3.4: FP vip means "any via on any same-net pad" to every reader; the grant
    here is narrower, a via centred on its own ball). The via_in_pad block: mode "nofit", bga_packages
    (POFV-labelled: the router's list, section 5), nofit (the list's records, section 4), nofit_fits (the same
    record for each package that fits: disclosure, not the list), nofit_not_computed, in_pad_via (per listed package
    and class: via, src, judge_ok, why, record). A list that is not computed (A6, or no BGA regions) grants nothing."""
    import nofit_list
    vip_log["mode"] = "nofit"
    vip_log["rule"] = VIP_NOFIT_RULE
    gate = vip_layer_gate(ctx_nofit.get("n_cu"), ctx_nofit.get("orig_sha"))   # director 11-26: grant only, never list
    vip_log["layer_gate"] = gate
    if pkgs_s0 is None:
        vip_log.update(nofit=[], nofit_fits=[], in_pad_via={},
                       nofit_not_computed="no BGA regions (fab_bga_regions failed)",
                       counts={"vip_nofit_arrays": 0, "vip_nofit_fit_arrays": 0, "vipin_records": 0,
                               "vip_inpad_judge_conflicts": 0})
        return
    pkgs, pads, ctx = vip_nofit_inputs(pcbnew, fp_list, pads_m, fps_m, pkgs_s0, ctx_nofit)
    res = nofit_list.compute(pkgs, pads, ctx)
    vip_log["nofit"] = res["nofit"]
    vip_log["nofit_fits"] = res["fits"]
    vip_log["nofit_not_computed"] = res["not_computed"]
    vip_log["in_pad_via"] = {}
    listed = set(res["list"]) if res["not_computed"] is None else set()
    names = ctx["class_names"]
    vipin = []
    for pk in pkgs:
        if pk["ref"] not in listed:
            continue
        fid = pk["fid"]
        vip_log["bga_packages"].append({"ref": pk["ref"], "pads": len(next(a["pads"] for a in pkgs_s0
                                                                            if a["fid"] == fid)),
                                        "was_vip": bool(fps_m[fid]["vip"]), "label": VIP_POFV_LABEL})
        classes = sorted({ctx["net_cls"][pads[q]["net"]] for q in pk["pads"] if pads[q]["net"]}) or [0]
        ip = nofit_list.inpad_padstacks(pk, classes, ctx, ctx_nofit["fab_via"])
        blk = {}
        for ca, v in sorted(ip.items()):
            v = dict(v, record=bool(gate["allowed"] and v["judge_ok"] and v["via"] is not None
                                    and ctx["sid_t"] is not None))
            if not gate["allowed"]:
                v["layer_gate"] = False   # listed and computed; the grant is withheld by the layer gate
            if v["record"]:
                vipin.append({"fid": fid, "cls": ca, "sid": ctx["sid_t"], "dia": v["via"][0], "drill": v["via"][1]})
            blk[names[ca]] = v
        vip_log["in_pad_via"][pk["ref"]] = blk
    if vipin and model is not None:
        model["vipin"] = vipin
    # the report's counts as before (vip_bga_packages: the listed packages, 0 on an empty list); the switch's own
    # counts live in the via_in_pad block, so an empty list leaves every other part of the report as off
    cnt["vip_bga_packages"] = len(vip_log["bga_packages"])
    vip_log["counts"] = {"vip_nofit_arrays": len(vip_log["bga_packages"]), "vip_nofit_fit_arrays": len(res["fits"]),
                         "vipin_records": len(vipin),
                         "vip_inpad_judge_conflicts": sum(1 for d in vip_log["in_pad_via"].values() for v in d.values()
                                                          if not v["judge_ok"])}


def pair_gap_windows(o, pairs, cons, ncu):
    """Director 11-14 (gap constraints as widths), for the judge: per KiCad diff pair and copper layer the gap it
    routes at, opt = the matched DRU diff_pair_gap rule's opt (KiCad: the last matching rule on that layer), else
    the effective net class's diff-pair gap (none when the class's DP values are KiCad's defaults, dp_is_unset),
    and dru_min = that rule's own min where it is below opt (the gap may neck to it anywhere). File values only.
    -> [{pair, class_gap_nm, layers: {layer: {opt, dru_min, src}}}]"""
    rules = {r["src"]: r for r in (cons or {}).get("rules", [])}  # net_constraints: "src" = the rule item's index
    nets = (cons or {}).get("nets", {})
    out = []
    for p, n in pairs:
        try:
            nc = o.netclass(p)
            cg = None if o.dp_is_unset(nc) else int(nc.GetDiffPairGap())
        except Exception:  # noqa: BLE001  (no class value: only a DRU rule can give the gap)
            cg = None
        lay = {}
        ms = [m for m in ((nets.get(p) or {}).get("diff_pair_gap") or {}).get("matches", []) if m["certain"]]
        for li in range(ncu):
            win = None
            for m in ms:
                r = rules[m["src"]]
                if r["layers"] is None or li in r["layers"]:
                    win = r
            opt = win["opt"] if win is not None and win["opt"] is not None else cg
            if opt is None:
                continue
            dm = win["min"] if win is not None else None
            lay[str(li)] = {"opt": int(opt), "dru_min": int(dm) if dm is not None and dm < opt else None,
                            "src": ("DRU rule %d" % win["src"]) if win is not None and win["opt"] is not None
                            else "net class diff-pair gap"}
        if lay:
            out.append({"pair": [p, n], "class_gap_nm": cg, "layers": lay})
    return out


def fab_neck(rule_min, floor, kmax, w):
    """User ruling 11-14 rule 2: a neck at max(fab floor, the board's rule minimum), even nm, at most kmax; None
    when that is not a neck of the class width w (is_neck: within neck_tol(w) of w it is not)."""
    from oracle import even_up
    nw = even_up(max(int(rule_min or 0), floor))
    if kmax is not None and floor <= kmax < nw:  # a rule maximum below the floor does not pull the neck under it
        nw = kmax
    if nw < w and not is_neck(nw, w):
        NECK_TOL_DROPPED.add((int(w), int(nw)))
    return nw if is_neck(nw, w) else None


NECK_TOL_DROPPED = set()  # (class width, neck) pairs fab_neck left out as rounding (reported per S0 run)


def neck_or_w(x, w):
    """x where it is a neck of w (is_neck), else w: the smallest allowed width (TRACKRULE drc_wmin) never sits
    within the rounding tolerance just under the class width."""
    return x if is_neck(x, w) else w


def impedance_nets(hr, cons, net_names, kcls, pro_classes, pcb_text=""):
    """User ruling 11-14 rule 3 / MERGED.md 2.15 rule 2: nets never necked (impedance-controlled or differential
    pair), from the board files only.
      (a) nets KiCad treats as a differential pair (MatchDpSuffix, partner net exists; the reason says whether the
          net's own class sets a diff-pair width / gap: .kicad_pro, the Default class only with values other than
          KiCad's defaults), and nets a DRU diff_pair_gap / diff_pair_uncoupled rule, or a track_width rule
          conditioned on a diff pair, matches;
      (b) nets a DRU length or skew rule matches (constraints.json's table, net_constraints);
      (c) an explicit impedance field: KiCad 9 stores none per net or class; a net class key naming an impedance
          with a value would count.
    Ambiguous, logged and not counted: DRU matches that depend on the item, class names that mention an impedance.
    `kcls[i]`: KiCad's net class name of net i."""
    import re
    import oracle
    names = set(net_names[1:])
    idx = {n: i for i, n in enumerate(net_names) if i > 0}
    found = {"a": {}, "b": {}, "c": {}}
    amb = []
    dp = {}
    pairs = set()
    for i in range(1, len(net_names)):
        pol, comp, _base = oracle.match_dp_suffix(net_names[i])
        if pol != 0 and comp in names:
            dp[i] = comp
            pairs.add((net_names[i], comp) if pol > 0 else (comp, net_names[i]))

    def own_dp(cname):
        """'set' / 'default' / None for one KiCad class name (composite 'A,B' names: any member)."""
        out = None
        for part in str(cname).split(","):
            c = pro_classes.get(part.strip())
            if c is None:
                continue
            w, g = c.get("diff_pair_width"), c.get("diff_pair_gap")
            if w is None and g is None:
                continue
            wn = None if w is None else int(round(float(w) * 1e6))
            gn = None if g is None else int(round(float(g) * 1e6))
            if part.strip() == "Default" and (wn in (None, KICAD_DP_DEFAULT[0]) and gn in (None, KICAD_DP_DEFAULT[1])):
                out = out or "default"
            else:
                return "set"
        return out

    # MERGED.md 2.15 (final, user-approved 11-14): no neck on impedance-controlled OR differential-pair nets, so
    # every KiCad diff pair counts; the reason records whether its class also sets a diff-pair width / gap.
    for i in dp:
        s = own_dp(kcls[i])
        found["a"][net_names[i]] = ("diff pair; net class %r sets a diff-pair width / gap" % kcls[i] if s == "set" else
                                    "diff pair; class %r has KiCad's default diff-pair width / gap" % kcls[i]
                                    if s == "default" else "diff pair; class %r sets no diff-pair width / gap" % kcls[i])
    nets_c = (cons or {}).get("nets", {})
    for name, d in nets_c.items():
        for typ, key in (("diff_pair_gap", "a"), ("diff_pair_uncoupled", "a"), ("length", "b"), ("skew", "b")):
            if typ not in d:
                continue
            if d[typ].get("winner") is not None:
                found[key].setdefault(name, "DRU %s rule" % typ)
            else:
                amb.append({"net": name, "why": "DRU %s rule whose match depends on the item" % typ})
    if hr is not None and dp:
        for src, it in enumerate(hr.rs.items):
            c = it["c"]
            if c["type"] != "track_width" or it["rule"].get("implicit") or it.get("err"):
                continue
            atoms = oracle.formula_atoms(it["formula"])
            if not any(a[0] in ("DP", "CP") for a in atoms):
                continue
            for i in dp:
                def val(atom, i=i):
                    if atom[0] in oracle.NET_ATOMS:
                        return hr.ni.atom(i, atom)
                    if atom[0] == "CP":
                        return True  # net i is a diff-pair net
                    return None
                v = oracle.formula_eval(it["formula"], val)
                if v is True:
                    found["a"].setdefault(net_names[i], "DRU diff-pair track_width rule %r" % it["rule"].get("name"))
                elif v is None:
                    amb.append({"net": net_names[i], "why": "DRU diff-pair track_width rule %r depends on the item"
                                % it["rule"].get("name")})
    imp_keys = {}
    for cname, c in pro_classes.items():
        ks = [k for k, v in c.items() if "imped" in k.lower() and v not in (None, "", 0)]
        if ks:
            imp_keys[cname] = ks
    if imp_keys:
        for i in range(1, len(net_names)):
            hit = [p.strip() for p in str(kcls[i]).split(",") if p.strip() in imp_keys]
            if hit:
                found["c"][net_names[i]] = "net class %r has %s" % (hit[0], imp_keys[hit[0]])
    allset = set(found["a"]) | set(found["b"]) | set(found["c"])
    pat = re.compile(r"(?i)(\d+\s*(ohm|r)\b|imped|\bz0\b|_z\d)")
    hinted = sorted({kcls[i] for i in range(1, len(net_names)) if net_names[i] not in allset and pat.search(str(kcls[i]))})
    for cname in hinted:
        amb.append({"class": cname, "why": "class name mentions an impedance; no (a) / (b) / (c) evidence",
                    "nets": sum(1 for i in range(1, len(net_names)) if kcls[i] == cname)})
    amb = [x for x in amb if x.get("net") not in allset]
    seen, amb_u = set(), []
    for x in amb:
        k = json.dumps(x, sort_keys=True)
        if k not in seen:
            seen.add(k)
            amb_u.append(x)
    board = {"stackup_impedance_controlled": bool(re.search(r"\((dielectric_constraints|impedance_controlled)\s+yes\)",
                                                            pcb_text or ""))}
    return {"nets": sorted(allset), "ids": sorted(idx[n] for n in allset), "pairs": sorted(list(p) for p in pairs),
            "a": dict(sorted(found["a"].items())), "b": dict(sorted(found["b"].items())),
            "c": dict(sorted(found["c"].items())), "ambiguous": amb_u, "board": board,
            "counts": {"impedance": len(allset), "a": len(found["a"]), "b": len(found["b"]), "c": len(found["c"]),
                       "ambiguous": len(amb_u), "diff_pair_names": len(dp)}}


STRIP_STEM = "input"
# files only the judge side writes; a router process must not be pointed at any of them
JUDGE_FILES = ("human.routes", "human_trim.routes", "human_stats.json", "human_cal.routes", "board_cal.pcbr",
               "ref.kicad_pcb", "ref_stats.json", "row.json", "rows.jsonl", "drc.json", "human_drc",
               "pin.json")   # the pin's seal in a judge dir (JUDGE_MERGED 1.12)
# the reference pin (judge repo pcb-family\judge_freeze\JUDGE_MERGED.md 1.7, 1.12): its files live under
# <data root>\judge_pins\<pin id>\ and its manifest is REF_PIN_<pin id>.json; neither is ever shown to a router process
JUDGE_DIRS = ("judge", "judge_pins")
JUDGE_FILE_PATTERNS = (("ref_pin_", ".json"),)   # (prefix, suffix) of a lower-case base name
JUDGE_ENV = ("PCBR_TARGETS",)                       # opt's criterion-3 caps (human vias / WL)
JUDGE_ENV_WORDS = ("HUMAN", "JUDGE", "EXCESS", "ALL4", "VERDICT")
# JUDGE_MERGED 1.6: every environment key read on the path of `ingest.py ref` (S0j, with its `fill`) and of `pcbr opt`
# in human mode (S0h), from the code at the judge-fix commit. A pin job and a confirmation job run with every one of
# them unset (1.3), except a Form 3 gate's declared switch (1.10). Python (this file and what `ref` / `fill` import):
#   PCBR_A16 (a16_mode), PCBR_S0_FILL1 and PCBR_KICAD_THREADS (kicad_one_thread), PCBR_HUMAN_REF and
#   PCBR_ROLE_HUMAN (human_ref), PCBR_NECKS (necks_on), PCBR_VIP (the via-in-pad report block), PCBR_GUIDE_NECK,
#   PCBR_PAIR_CLASSGAP, PCBR_ROLES (py\layer_roles.py), PCBR_ORACLE_CHECK (py\oracle.py), PCBR_EXE (pcbr_exe: the
#   `pcbr length` S0 runs for PAIRGEO), KBOARD_REFILL_TIMEOUT (harness\kboard.py).
#   Not listed: PCBR_BGA_MINVIA (read only when href is false, so never on the judge side); PCBR_DATA, PCBR_ROOT
#   (py\plat.py: where the data and code live, not a setting of the reference).
# Rust (router\rs\src): `pcbr opt` in human mode (opt\mod.rs run -> human_mode: trim and lengths only) loads the board
#   (board.rs parse: PCBR_RGRID; RGrid::build: PCBR_RGRID_N) and reads nothing else; `pcbr length` (when S0 runs it)
#   adds PCBR_FT_ORDER (length.rs net_graph), PCBR_FT_DEBUG (main.rs) and PCBR_DP_DEBUG (length.rs, a debug print).
REF_ENV_KEYS = ("PCBR_A16", "PCBR_S0_FILL1", "PCBR_KICAD_THREADS", "PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_NECKS",
                "PCBR_VIP", "PCBR_GUIDE_NECK", "PCBR_PAIR_CLASSGAP", "PCBR_ROLES", "PCBR_ORACLE_CHECK", "PCBR_EXE",
                "KBOARD_REFILL_TIMEOUT", "PCBR_RGRID", "PCBR_RGRID_N", "PCBR_FT_ORDER", "PCBR_FT_DEBUG",
                "PCBR_DP_DEBUG", "PCBR_NET_ORDER")


class LeakError(Exception):
    pass


def net_code_order(nets_by_code):
    """The KiCad net codes (> 0) in the order our dense net ids follow. Default (the judge 9.0.8, and every scored run):
    ascending net code, as always; 9.0.8's codes are the board file's own `(net N "name")` table.
    PCBR_NET_ORDER (set by pipeline.py only on a non-judge KiCad, harness/kicad_versions.py): a JSON list of net names,
    the original file's net table order. KiCad 10 renumbers nets on load (its file format has no net numbers) and the
    router's results follow net ids, so without this a 9-format board routes differently on 10 than on 9.0.8 (12-09 box:
    kit-dev-coldfire 0.7116 vs 0.7397, the same file). Names not in the list keep KiCad's order after the listed ones."""
    codes = sorted(int(c) for c in nets_by_code.keys() if int(c) > 0)
    p = os.environ.get("PCBR_NET_ORDER")
    if not p:
        return codes
    try:
        with open(p, encoding="utf-8") as f:
            names = json.load(f)
    except (OSError, ValueError):
        return codes
    rank = {str(n): i for i, n in enumerate(names)}
    return sorted(codes, key=lambda c: (rank.get(str(nets_by_code[c].GetNetname()), len(rank)), c))


def board_copper(pcbnew, b):
    """Counts of routing copper on a loaded board: tracks, arcs, vias, tuning generators, teardrop zones."""
    n = {"tracks": 0, "arcs": 0, "vias": 0, "generators": 0, "teardrops": 0}
    for t in b.GetTracks():
        tt = t.Type()
        n["vias" if tt == pcbnew.PCB_VIA_T else ("arcs" if tt == pcbnew.PCB_ARC_T else "tracks")] += 1
    try:
        n["generators"] = len(list(b.Generators()))
    except Exception:  # noqa: BLE001  (no generators API)
        pass
    for z in b.Zones():
        try:
            if z.IsTeardropArea():
                n["teardrops"] += 1
        except Exception:  # noqa: BLE001
            pass
    return n


def check_router_call(argv, env, own=()):
    """Raise LeakError when a router process's argv or environment names a .kicad_pcb other than `own` (the
    stripped input) or a judge file / judge directory. pipeline.py can call it before each router subprocess."""
    own_n = set(os.path.normcase(os.path.abspath(p)) for p in own)
    for k in env:  # judge numbers passed by name (criterion-3 targets, the judge's verdicts)
        ku = k.upper()
        if ku in JUDGE_ENV or (any(w in ku for w in JUDGE_ENV_WORDS) and ku not in ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN")):
            raise LeakError("env %s carries judge-side data" % k)
    vals = [("argv", a) for a in argv] + [("env " + k, v) for k, v in env.items()]
    for where, v in vals:
        for tok in str(v).replace(";", os.pathsep).split(os.pathsep) if where != "argv" else [str(v)]:
            t = tok.strip().strip('"')
            if not t:
                continue
            low = t.replace("/", "\\").lower()
            if low.endswith(".kicad_pcb") and os.path.normcase(os.path.abspath(t)) not in own_n:
                raise LeakError("%s names a board other than the stripped input: %s" % (where, t))
            base = low.rstrip("\\").rsplit("\\", 1)[-1]
            if (base in JUDGE_FILES or any("\\%s\\" % d in low + "\\" for d in JUDGE_DIRS) or base.endswith(".judge")
                    or any(base.startswith(a) and base.endswith(b) for a, b in JUDGE_FILE_PATTERNS)):
                raise LeakError("%s names a judge file or directory: %s" % (where, t))


ZCONN_LABEL = {0: "none", 1: "thermal", 2: "solid", 3: "tht"}   # KiCad 9 ZONE_CONNECTION_* (-1 = inherited)
FILL_CELL = 5_000_000   # nm: zone fill copper of the source board is clipped to 5 mm cells (CU Z pieces)
FILL_CELL_MIN_VERTS = 400  # a fill polygon with fewer vertices is written whole


def guide_blocked_pads(pads_m, net_cls, guide_rows, profiles_m, ndir=16, step=25_000):
    """Pads of guide_W nets that a track of the class width cannot leave: on every copper layer of the pad, each of
    `ndir` straight tracks from the pad centre (length: the pad's reach + w + clr) comes closer than max(class clr,
    pad clr) - 100 nm to other-net pad copper on that layer (sampled every `step` nm). -> [pid].
    PW-679 (coordinator 11-14): 0146 and 0267 have none (they route at the guide width), 0169 has its open net's
    pad U1-4; a neck allowed everywhere (f53db47) lengthened 0146 by 14% and 0267 by 14% (C3 lost)."""
    gw = {}
    for g in guide_rows:
        for li in g["layers"]:
            gw[(g["cls"], li)] = (profiles_m[g["pid_opt"]]["width"], g["clr"])
    if not gw:
        return []
    by_layer = {}
    for pi, p in enumerate(pads_m):
        for c in p["cu"]:
            by_layer.setdefault(c["layer"], []).append((pi, p["net"], c["clr"], c["shape"]))

    def reach(s, x, y):
        if s[0] == "C":
            return math.hypot(s[1] - x, s[2] - y) + s[3]
        if s[0] == "K":
            return max(math.hypot(s[1] - x, s[2] - y), math.hypot(s[3] - x, s[4] - y)) + s[5]
        ring = s[2] if s[0] == "P" else s[2][0]
        return max(math.hypot(px - x, py - y) for px, py in ring) + s[1]

    out = []
    for pi, p in enumerate(pads_m):
        n = p["net"]
        if n <= 0 or n >= len(net_cls):
            continue
        ci = net_cls[n]
        layers = sorted({c["layer"] for c in p["cu"]})
        if not layers or not all((ci, li) in gw for li in layers):
            continue
        free = False
        x, y = p["x"], p["y"]
        for li in layers:
            w, clr = gw[(ci, li)]
            L = max(reach(c["shape"], x, y) for c in p["cu"] if c["layer"] == li) + w + clr
            near = [(qclr, s) for (q, qn, qclr, s) in by_layer.get(li, ())
                    if qn != n and q != pi
                    and pcbr_io.core_dist(s, x, y) - pcbr_io.shape_radius(s) < L + w / 2.0 + max(clr, qclr)]
            if not near:
                free = True
                break
            steps = max(2, int(L / step))
            for k in range(ndir):
                dx, dy = math.cos(2 * math.pi * k / ndir), math.sin(2 * math.pi * k / ndir)
                ok = True
                for i in range(steps + 1):
                    px, py = x + dx * L * i / steps, y + dy * L * i / steps
                    if any(pcbr_io.core_dist(s, px, py) - pcbr_io.shape_radius(s) - w / 2.0 < max(clr, qclr) - 100
                           for qclr, s in near):
                        ok = False
                        break
                if ok:
                    free = True
                    break
            if free:
                break
        if not free:
            out.append(pi)
    return out


def oracle_checker_types():
    import oracle
    return oracle.CHECKER_TYPES


# ----------------------------------------------------------------------------------------------
# geometry helpers (KiCad frame, y down; KiCad rotation: x' = x cos + y sin, y' = -x sin + y cos)

def rot(x, y, deg):
    d = deg % 360.0
    if abs(d) < 1e-9 or abs(d - 360.0) < 1e-9:
        return x, y
    if abs(d - 90.0) < 1e-9:
        return y, -x
    if abs(d - 180.0) < 1e-9:
        return -x, -y
    if abs(d - 270.0) < 1e-9:
        return -y, x
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


def snap(pts):
    """Round float points to nm; returns (int points, exact?)."""
    out = []
    exact = True
    for x, y in pts:
        rx, ry = int(round(x)), int(round(y))
        if abs(rx - x) > 1e-6 or abs(ry - y) > 1e-6:
            exact = False
        out.append((rx, ry))
    return out, exact


def ring_clean(ring):
    out = []
    for p in ring:
        if not out or out[-1] != p:
            out.append(p)
    while len(out) > 1 and out[0] == out[-1]:
        out.pop()
    return out


def ring_convex(ring):
    n = len(ring)
    if n < 3:
        return False
    sign = 0
    for i in range(n):
        ax, ay = ring[i]
        bx, by = ring[(i + 1) % n]
        cx, cy = ring[(i + 2) % n]
        cr = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
        if cr != 0:
            s = 1 if cr > 0 else -1
            if sign == 0:
                sign = s
            elif s != sign:
                return False
    return sign != 0


_ESCAPE_DETECTOR = {}


def escape_detector():
    """E's pin-array detector, `plan_escape.find_arrays` (A10(1): S0 and S1 use one array definition).
    S0 runs in KiCad's python, which has no scipy / shapely, so plan_escape cannot be imported; the
    three definitions the detector needs (`rot_to_fp`, `_dominant_step`, `find_arrays`) are taken from
    plan_escape.py's syntax tree and run with math / Counter / defaultdict / os. A change E makes there is
    followed here; a helper the detector starts to need is a NameError at ingest (not a silent copy).
    Rung H ARRAYS_ROBUST: the switch PCBR_ARRAYS_ROBUST is read by the copied `_arrays_robust` (os.environ, as in
    plan_escape), its rule's helpers are copied with the detector."""
    if "f" not in _ESCAPE_DETECTOR:
        import ast
        from collections import Counter, defaultdict
        src_path = os.path.join(HERE, "plan_escape.py")
        tree = ast.parse(open(src_path, encoding="utf-8").read(), src_path)
        want = ("rot_to_fp", "_dominant_step", "find_arrays", "_fp_array", "_arrays_robust", "_jitter_tol",
                "_robust_step", "_phase_classes", "_lattice_origin")
        body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in want]
        missing = set(want) - set(n.name for n in body)
        if missing:
            raise RuntimeError("plan_escape.py lacks %s (S0 array REGIONs, A10(1))" % sorted(missing))
        ns = {"math": math, "Counter": Counter, "defaultdict": defaultdict, "os": os, "__name__": "plan_escape_arrays"}
        exec(compile(ast.Module(body=body, type_ignores=[]), src_path, "exec"), ns)  # noqa: S102
        _ESCAPE_DETECTOR["f"] = ns["find_arrays"]
        _ESCAPE_DETECTOR["robust"] = ns["_arrays_robust"]
    return _ESCAPE_DETECTOR["f"]


def escape_robust():
    """PCBR_ARRAYS_ROBUST as S0's copy of the detector reads it (plan_escape._arrays_robust)."""
    escape_detector()
    return _ESCAPE_DETECTOR["robust"]()


def pin_arrays(pads_m, fps_m, judge=False):
    """Pin arrays of the model by E's detector (escape_detector; since E's c8822b0 it drops QFN-like perimeter
    packages: <= 1 net strictly inside the outer ring), each with its pad box: the on-grid ball centres +- half
    a pitch in the footprint frame (E's Ctx.fbox) as a 4-corner polygon on the board; axis-aligned footprints
    rounded outward (E's Ctx.board_box).
    Rung H ARRAYS_ROBUST (PCBR_ARRAYS_ROBUST=1, router side only): the detector's robust rule. judge=True (`ref`):
    the rule as before whatever the switch (the judge side's BGA regions are fab_floor's, find_arrays as before).
    With the switch, each array gets robust_only: True when the rule as before does not return it with the same balls
    and pitch (bga_packages: then not a BGA package, so the router's BGA floor, VIP and MINVIA stay inside the judge
    side's BGA regions); off: no such key."""
    find_arrays = escape_detector()
    robust = (not judge) and escape_robust()
    out = []
    model = {"pads": pads_m, "fps": fps_m}
    if robust:
        before = {a["fid"]: a for a in find_arrays(model, robust=False)}
    for a in (find_arrays(model, robust=True) if robust else find_arrays(model, robust=False)):
        fp = fps_m[a["fid"]]
        xs = [a["loc"][q][0] for q in a["idx"]]
        ys = [a["loc"][q][1] for q in a["idx"]]
        px, py = a["px"], a["py"]
        u0, v0, u1, v1 = min(xs) - px / 2.0, min(ys) - py / 2.0, max(xs) + px / 2.0, max(ys) + py / 2.0
        ang = fp["rot_mdeg"] / 1000.0 * math.pi / 180.0
        ca, sa = math.cos(-ang), math.sin(-ang)  # E's Ctx.to_board
        corners = [(fp["x"] + u * ca - v * sa, fp["y"] + u * sa + v * ca)
                   for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))]
        if fp["rot_mdeg"] % 90000 == 0:
            X0, Y0 = int(math.floor(min(c[0] for c in corners))), int(math.floor(min(c[1] for c in corners)))
            X1, Y1 = int(math.ceil(max(c[0] for c in corners))), int(math.ceil(max(c[1] for c in corners)))
            ring = [(X0, Y0), (X1, Y0), (X1, Y1), (X0, Y1)]
        else:
            ring = [(int(round(x)), int(round(y))) for x, y in corners]
        out.append({"fid": a["fid"], "ref": fp["ref"], "n": a["n"], "nx": a["nx"], "ny": a["ny"], "px": int(px),
                    "py": int(py), "off_grid": a["off_grid"], "ring": ring, "pads": sorted(a["idx"])})
        if robust:   # the rule as before returns this footprint with the same balls and pitch (so the same ring)?
            b0 = before.get(a["fid"])
            out[-1]["robust_only"] = b0 is None or (b0["idx"], b0["px"], b0["py"]) != (a["idx"], a["px"], a["py"])
    return out


def bga_connector(fp, ref):
    """Why a footprint is a connector (None if not): its reference prefix is one of FAB_BGA_CONN_PREFIXES, or its
    library id, description or keywords hold the word "connector" or "conn" (H43 J_SOM240_1: reference J, footprint
    Conn_Plug_Samtec_ADM6_4x60, a ball-terminated mezzanine connector)."""
    import re
    m = re.match(r"[A-Za-z]+", ref)
    if m and m.group(0).upper() in FAB_BGA_CONN_PREFIXES:
        return "connector (reference prefix %s)" % m.group(0).upper()
    for what, get in (("footprint id", fp.GetFPIDAsString), ("description", fp.GetLibDescription),
                      ("keywords", fp.GetKeywords)):
        try:
            t = str(get())
        except Exception:  # noqa: BLE001
            continue
        if re.search(r"(^|[^a-z])conn(ector|[^a-z]|$)", t.lower()):
            return "connector (%s %s)" % (what, t[:60])
    return None


def bga_round_share(pcbnew, fp, a, pads_m, kl):
    """Share of the array's ball sites (its on-grid pad positions) that carry a round or rounded-square SMD pad on
    KiCad layer kl: a circle, or an oval / rounded rectangle whose sides differ by at most 10 %. A site counts when
    any of its pads does (OLIMEX footprints put a square and a round pad on every ball: H15-H17)."""
    sites = {(pads_m[q]["x"], pads_m[q]["y"]) for q in a["pads"]}
    rnd = set()
    for pad in fp.Pads():
        if not pad.IsOnLayer(kl):
            continue
        p = pad.GetPosition()
        xy = (int(p.x), int(p.y))
        if xy not in sites or xy in rnd:
            continue
        sh, sz = pad.GetShape(kl), pad.GetSize(kl)
        w, h = int(sz.x), int(sz.y)
        if sh == pcbnew.PAD_SHAPE_CIRCLE or (sh in (pcbnew.PAD_SHAPE_OVAL, pcbnew.PAD_SHAPE_ROUNDRECT)
                                             and 0 < min(w, h) and max(w, h) <= 1.1 * min(w, h)):
            rnd.add(xy)
    return len(rnd) / float(len(sites)) if sites else 0.0


def bga_packages(pcbnew, b, fp_list, arrays, pads_m, fps_m, maxerr, n_cu, warn=None):
    """The BGA fan-out regions (user ruling 11-14 as amended: the BGA package's own area, never a whole module).
    An array of pin_arrays is a BGA package when
    - all its pads are SMD on one outer copper layer;
    - its footprint is not a connector (bga_connector: H43's SOM240 mezzanine connectors are ball-terminated, but
      the ruling says "BGA package");
    - more than FAB_BGA_ROUND_SHARE of its ball sites carry a round or rounded-square pad (bga_round_share);
    - no other footprint with a pad on that layer has its position inside the array's ball box: a module's land
      pattern or a connector field around other parts is not a package (H07 U19, the OSM-L module's own land
      pattern, holds 156 B.Cu footprints).
    Region: the axis-aligned box of the ball box and the footprint's courtyard on that side, grown by
    FAB_BGA_MARGIN_NM on every side. Sets a["not_bga"] (None, or why not), a["round_share"] and a["bga_ring"]."""
    on_layer = {}
    for p in pads_m:
        for l in p["layers"]:
            on_layer.setdefault(l, set()).add(p["fp"])
    m = FAB_BGA_MARGIN_NM
    for a in arrays:
        pads = [pads_m[q] for q in a["pads"]]
        why = None
        lays = {tuple(p["layers"]) for p in pads}
        if a.get("robust_only"):   # PCBR_ARRAYS_ROBUST (pin_arrays): an array only the robust rule finds
            why = "PCBR_ARRAYS_ROBUST only (the judge side's detector, the rule as before, does not return it)"
        elif any(p.get("attr") != "smd" for p in pads):
            why = "not all pads SMD"
        elif len(lays) != 1 or len(next(iter(lays))) != 1 or next(iter(lays))[0] not in (0, n_cu - 1):
            why = "pads not on one outer copper layer"
        else:
            layer = pads[0]["layers"][0]
            fp = fp_list[a["fid"]]
            why = bga_connector(fp, a["ref"])
            if not why:
                a["round_share"] = bga_round_share(pcbnew, fp, a, pads_m, pcbnew.F_Cu if layer == 0 else pcbnew.B_Cu)
                if a["round_share"] <= FAB_BGA_ROUND_SHARE:
                    why = "pads not round: %.0f %% of %d ball sites round or rounded-square" % (
                        100.0 * a["round_share"], len(a["pads"]))
            if not why:
                # net ties are copper, not parts (H02 NT24 sits inside the FPGA's ball box)
                inside = sorted(fps_m[f]["ref"] for f in on_layer.get(layer, ()) if f != a["fid"]
                                and not fps_m[f].get("nettie")
                                and point_in_ring((fps_m[f]["x"], fps_m[f]["y"]), a["ring"]))
                if inside:
                    why = "%d other footprints inside the ball box (%s)" % (len(inside), ", ".join(inside[:3]))
        a["not_bga"] = why
        if why:
            continue
        X0, Y0 = min(x for x, y in a["ring"]), min(y for x, y in a["ring"])
        X1, Y1 = max(x for x, y in a["ring"]), max(y for x, y in a["ring"])
        try:
            cl = pcbnew.F_CrtYd if layer == 0 else pcbnew.B_CrtYd
            c = courtyard_ps(pcbnew, b, fp_list[a["fid"]], cl, maxerr, warn, {})
            if c.OutlineCount():
                bb = c.BBox()
                X0, Y0 = min(X0, int(bb.GetX())), min(Y0, int(bb.GetY()))
                X1, Y1 = max(X1, int(bb.GetRight())), max(Y1, int(bb.GetBottom()))
        except Exception as ex:  # noqa: BLE001
            if warn:
                warn("BGA region %s: courtyard not read (%r), ball box only" % (a["ref"], ex))
        a["bga_ring"] = [(X0 - m, Y0 - m), (X1 + m, Y0 - m), (X1 + m, Y1 + m), (X0 - m, Y1 + m)]
    return [a for a in arrays if not a["not_bga"]]


def ps_polys(ps):
    """SHAPE_POLY_SET -> [poly] (poly = [outer ring, hole rings...]), rings cleaned (>= 3 points)."""
    out = []
    for i in range(ps.OutlineCount()):
        ol = ps.Outline(i)
        outer = ring_clean([(ol.CPoint(j).x, ol.CPoint(j).y) for j in range(ol.PointCount())])
        if len(outer) < 3:
            continue
        rings = [outer]
        for h in range(ps.HoleCount(i)):
            hl = ps.Hole(i, h)
            hr = ring_clean([(hl.CPoint(j).x, hl.CPoint(j).y) for j in range(hl.PointCount())])
            if len(hr) >= 3:
                rings.append(hr)
        out.append(rings)
    return out


def polys_to_shapes(polys, r):
    shapes = []
    for poly in polys:
        if len(poly) == 1 and ring_convex(poly[0]):
            shapes.append(("P", r, poly[0]))
        else:
            shapes.append(("G", r, poly))
    return shapes


def arc_from_3(s, m, e):
    """Circle through start, mid, end (ints) -> (cx, cy, R, a0, sweep) in floats, or None."""
    ox, oy = s
    ax, ay = 0.0, 0.0
    bx, by = m[0] - ox, m[1] - oy
    cx, cy = e[0] - ox, e[1] - oy
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-6:
        return None
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
    uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    R = math.hypot(ax - ux, ay - uy)
    a0 = math.atan2(ay - uy, ax - ux)
    am = math.atan2(by - uy, bx - ux)
    a1 = math.atan2(cy - uy, cx - ux)
    tau = 2 * math.pi
    sw = (a1 - a0) % tau
    swm = (am - a0) % tau
    sweep = sw if swm <= sw else sw - tau
    return ux + ox, uy + oy, R, a0, sweep


def arc_chords(s, m, e, sag=SAGITTA):
    """Chord chain for an arc through s, m, e (exact ints at both ends). Returns (pts, extra_r)."""
    a = arc_from_3(s, m, e)
    if a is None:
        return [tuple(s), tuple(e)], 0
    cx, cy, R, a0, sweep = a
    if R <= sag:
        n = max(1, int(math.ceil(abs(sweep) / (math.pi / 2))))
    else:
        half = math.acos(max(-1.0, 1.0 - sag / R))
        n = max(1, int(math.ceil(abs(sweep) / (2 * half))))
    pts = [tuple(s)]
    for i in range(1, n):
        an = a0 + sweep * i / n
        pts.append((int(round(cx + R * math.cos(an))), int(round(cy + R * math.sin(an)))))
    pts.append(tuple(e))
    pts = ring_clean(pts) if len(pts) > 2 else pts
    s_act = R * (1 - math.cos(abs(sweep) / (2 * n)))
    return pts, int(math.ceil(s_act)) + 1


def circle_chords(cx, cy, R, sag=SAGITTA):
    if R <= sag:
        n = 8
    else:
        half = math.acos(max(-1.0, 1.0 - sag / R))
        n = max(8, int(math.ceil(2 * math.pi / (2 * half))))
    pts = [(int(round(cx + R * math.cos(2 * math.pi * i / n))), int(round(cy + R * math.sin(2 * math.pi * i / n))))
           for i in range(n)]
    s_act = R * (1 - math.cos(math.pi / n))
    return ring_clean(pts), int(math.ceil(s_act)) + 1


EDGE_CHAIN_EPS = 20000  # nm: KiCad 9's chaining epsilon for Edge.Cuts outlines (BOARD::GetBoardPolygonOutlines)


def edge_loops(pcbnew, shapes, eps=EDGE_CHAIN_EPS):
    """Closed loops (point rings, nm) of Edge.Cuts PCB_SHAPEs: circles, rectangles, polygons and full-circle
    arcs (start == end: KiCad's CalcArcCenter takes the centre halfway between start and mid) close on their
    own; segments, arcs and beziers are chained end to end within `eps`. Open chains are dropped."""
    closed, opens = [], []
    for g in shapes:
        st = g.GetShape()
        if st == pcbnew.SHAPE_T_SEGMENT:
            a, e = g.GetStart(), g.GetEnd()
            if (a.x, a.y) != (e.x, e.y):
                opens.append([(int(a.x), int(a.y)), (int(e.x), int(e.y))])
        elif st == pcbnew.SHAPE_T_ARC:
            s, m, e = g.GetStart(), g.GetArcMid(), g.GetEnd()
            if (s.x, s.y) == (e.x, e.y):
                closed.append(circle_chords((s.x + m.x) / 2.0, (s.y + m.y) / 2.0, math.hypot(m.x - s.x, m.y - s.y) / 2.0)[0])
            else:
                opens.append(list(arc_chords((int(s.x), int(s.y)), (int(m.x), int(m.y)), (int(e.x), int(e.y)))[0]))
        elif st == pcbnew.SHAPE_T_CIRCLE:
            c = g.GetCenter()
            closed.append(circle_chords(c.x, c.y, float(g.GetRadius()))[0])
        elif st == pcbnew.SHAPE_T_RECTANGLE:
            closed.append(ring_clean([(int(c.x), int(c.y)) for c in g.GetRectCorners()]))
        elif st == pcbnew.SHAPE_T_POLY:
            for poly in ps_polys(g.GetPolyShape()):
                closed.extend(poly)
        elif st == pcbnew.SHAPE_T_BEZIER:
            try:
                g.RebuildBezierToSegmentsPointsList(SAGITTA)
            except Exception:  # noqa: BLE001
                pass
            pts = [(int(q.x), int(q.y)) for q in g.GetBezierPoints()]
            if len(pts) >= 2:
                opens.append(pts)

    def near(p, q):
        return abs(p[0] - q[0]) <= eps and abs(p[1] - q[1]) <= eps and math.hypot(p[0] - q[0], p[1] - q[1]) <= eps

    while opens:
        ch = opens.pop()
        grown = True
        while grown and not (len(ch) > 2 and near(ch[0], ch[-1])):
            grown = False
            for i, o in enumerate(opens):
                if near(ch[-1], o[0]):
                    ch = ch + o[1:]
                elif near(ch[-1], o[-1]):
                    ch = ch + o[::-1][1:]
                elif near(ch[0], o[-1]):
                    ch = o[:-1] + ch
                elif near(ch[0], o[0]):
                    ch = o[::-1][:-1] + ch
                else:
                    continue
                opens.pop(i)
                grown = True
                break
        if len(ch) > 2 and near(ch[0], ch[-1]):
            ring = ring_clean(ch[:-1])
            if len(ring) >= 3:
                closed.append(ring)
    return [r for r in closed if len(r) >= 3]


def ring_area(r):
    return 0.5 * sum(r[i][0] * r[(i + 1) % len(r)][1] - r[(i + 1) % len(r)][0] * r[i][1] for i in range(len(r)))


# -- S0 determinism (coordinator 11-14) ----------------------------------------------------------------------------
# Two runs of the same code on the same input gave different OUTLINE / FILL records (H24, H21; measured with 4 runs
# on H24, H21, H31, 0631). None of the differences is topological (same polygons, rings and holes, areas equal to
# 1e-6 mm2), and none is a rounding jitter a grid would absorb:
#  * FILL: a vertex lying on a straight edge of the fill sits at a different place along that edge (moved 7 um to
#    104 um, at most 1.5 nm off the edge), or an extra such vertex appears; next to corners KiCad also emits
#    clusters of vertices 1-8 nm apart, with one more or fewer member;
#  * OUTLINE: (a) where two Edge.Cuts shapes meet with a gap (H24: 0.4 um) KiCad keeps either shape's endpoint;
#    (b) an arc whose stored start / mid / end are not exactly concyclic (H21: 10 nm) is approximated from either
#    end, i.e. as SHAPE_ARC(s, m, e) or SHAPE_ARC(e, m, s).
# A 1 um grid snap removes neither the sliding vertices nor, reliably, (b) (10 nm jitter straddles a grid line on
# ~1% of coordinates). So: FILL rings drop vertices that lie within CANON_EPS_NM of the boundary kept around them
# (canon_ring); OUTLINE arcs are always the SHAPE_ARC(s, m, e) polyline and gap endpoints the smallest endpoint of
# their cluster (canon_outline). Every ring starts at its smallest vertex (x, then y), outer rings counter-
# clockwise by ring_area (> 0), holes the other way, holes and same-layer fill polygons sorted.
# Second round (D, 11-14 evening, 0237 / 0279 / 0373). The cause is KiCad's ConvertOutlineToPolygon: it starts each
# chain at the lowest *address* among the unused shapes, so the chain order, direction and start differ between
# processes. Effects: (c) an arc met from the far end after a gap is built as SHAPE_ARC(previous point, mid, start),
# a third polyline (0237 OUTLINE: 22 coordinates, 2.2 um); (d) courtyards: the same, inside each footprint's
# courtyard (0373: 3.6 um gap at an arc, 83 coordinates); (e) a courtyard drawn as two partly overlapping loops
# becomes either their union or the first loop with the second as a hole, decided by the second loop's first point
# (0279 U2: RPOLY with or without two 5 um holes). KiCad 9.0.8 chains endpoints closer than 10 um on Edge.Cuts
# (BOARD::GetOutlinesChainingEpsilon) and closer than 20 um in courtyards (measured). So: endpoints cluster
# transitively below those distances (_close_reps); OUTLINE arc runs are found by geometry and replaced by the
# SHAPE_ARC(s, m, e) polyline; courtyards at risk are rebuilt deterministically (courtyard_ps).
CANON_EPS_NM = 5          # far below the 5 um arc error KiCad's own fill and outline carry (m_MaxError)
CANON_ENDPOINT_TOL = 10000  # nm: Edge.Cuts chaining distance when BOARD::GetOutlinesChainingEpsilon is unavailable
CY_CHAIN_NM = 20000         # nm: KiCad 9 chains courtyard endpoints closer than this (measured 11-14: 19 um yes, 20 no)


def _seg_near(a, p, b, eps):
    """p within eps of the segment a-b (integer arithmetic)."""
    ux, uy = b[0] - a[0], b[1] - a[1]
    wx, wy = p[0] - a[0], p[1] - a[1]
    l2 = ux * ux + uy * uy
    t = wx * ux + wy * uy
    if l2 == 0 or t <= 0:
        return wx * wx + wy * wy <= eps * eps
    if t >= l2:
        return (p[0] - b[0]) ** 2 + (p[1] - b[1]) ** 2 <= eps * eps
    cr = wx * uy - wy * ux
    return cr * cr <= eps * eps * l2


def _collapse_clusters(r, eps):
    """Runs of consecutive vertices each within eps of the previous one (and the run within 4 eps in x and y)
    become their smallest vertex."""
    n = len(r)
    near = [(r[i][0] - r[i - 1][0]) ** 2 + (r[i][1] - r[i - 1][1]) ** 2 <= eps * eps for i in range(n)]
    if not any(near) or all(near):
        return r
    s = near.index(False)
    rr, nn = r[s:] + r[:s], near[s:] + near[:s]
    out = []
    i = 0
    while i < n:
        j = i + 1
        while j < n and nn[j]:
            j += 1
        cl = rr[i:j]
        if len(cl) > 1 and (max(p[0] for p in cl) - min(p[0] for p in cl) <= 4 * eps
                            and max(p[1] for p in cl) - min(p[1] for p in cl) <= 4 * eps):
            out.append(min(cl))
        else:
            out.extend(cl)
        i = j
    return out


def canon_ring(r, eps=CANON_EPS_NM, outer=True):
    """Canonical ring: clusters collapsed, then from the smallest vertex (a hull corner) every vertex dropped
    that lies within eps of the segment from the last kept vertex to a later one; orientation by `outer`."""
    r = ring_clean(r)
    if len(r) < 4:
        out = r
    else:
        r = ring_clean(_collapse_clusters(r, eps))
        n = len(r)
        if n < 4:
            out = r
        else:
            a = min(range(n), key=lambda i: r[i])
            pts = r[a:] + r[:a] + [r[a]]
            out = [pts[0]]
            i = 0
            while i < n:
                j = i + 1
                while j < n and all(_seg_near(pts[i], pts[k], pts[j + 1], eps) for k in range(i + 1, j + 1)):
                    j += 1
                if j < n:
                    out.append(pts[j])
                i = j
            if len(out) < 3:
                out = r
    return _canon_start(out, outer)


def _canon_start(r, outer=True):
    """Orientation (outer: ring_area > 0, holes < 0), then start at the smallest vertex."""
    if len(r) >= 3 and (ring_area(r) > 0) != outer:
        r = r[::-1]
    if r:
        a = min(range(len(r)), key=lambda i: r[i])
        r = r[a:] + r[:a]
    return r


def canon_poly(poly, eps=CANON_EPS_NM, simplify=True):
    """[outer, holes...]: rings canonical, holes sorted."""
    if not poly:
        return poly
    if simplify:
        rings = [canon_ring(poly[0], eps, True)] + [canon_ring(h, eps, False) for h in poly[1:]]
    else:
        rings = [_canon_start(ring_clean(poly[0]), True)] + [_canon_start(ring_clean(h), False) for h in poly[1:]]
    return [rings[0]] + sorted(rings[1:])


def canon_fills(fills):
    """[(layer, poly)]: each poly canonical; layers kept in their first-seen order, polygons sorted within a layer."""
    order, by = [], {}
    for li, poly in fills:
        if li not in by:
            order.append(li)
            by[li] = []
        by[li].append(canon_poly(poly))
    return [(li, p) for li in order for p in sorted(by[li])]


def _close_reps(pts, eps):
    """Endpoint clusters as KiCad's chaining sees them: points closer than eps (d < eps), transitively, are one
    cluster. -> {point: the smallest point (x, then y) of its cluster}."""
    pts = sorted(set(pts))
    par = {p: p for p in pts}

    def find(p):
        while par[p] != p:
            par[p] = par[par[p]]
            p = par[p]
        return p
    cell = max(1, int(eps))
    e2 = int(eps) * int(eps)
    grid = {}
    for p in pts:
        grid.setdefault((p[0] // cell, p[1] // cell), []).append(p)
    for p in pts:
        cx, cy = p[0] // cell, p[1] // cell
        for gx in (cx - 1, cx, cx + 1):
            for gy in (cy - 1, cy, cy + 1):
                for q in grid.get((gx, gy), ()):
                    if q < p and (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 < e2:
                        a, c = find(p), find(q)
                        if a != c:
                            par[max(a, c)] = min(a, c)
    return {p: find(p) for p in pts}


def _arc_polyline(pcbnew, b, s, m, e, me):
    """SHAPE_ARC(s, m, e).ConvertToPolyline(me) as points, s first. SHAPE_ARC has no python constructor in KiCad 9;
    a PCB_ARC keeps start / mid / end as given and its effective shape is SHAPE_ARC(start, mid, end)
    (ConvertToPolyline is what ConvertOutlineToPolygon uses)."""
    t = pcbnew.PCB_ARC(b)
    _KEEP_ALIVE.append(t)
    t.SetStart(pcbnew.VECTOR2I(*s))
    t.SetMid(pcbnew.VECTOR2I(*m))
    t.SetEnd(pcbnew.VECTOR2I(*e))
    t.SetWidth(0)
    ch = t.GetEffectiveShape().Cast().ConvertToPolyline(me)
    return [(int(ch.CPoint(i).x), int(ch.CPoint(i).y)) for i in range(ch.PointCount())]


def _dist_polyline(q, P):
    best = None
    for (ax, ay), (bx, by) in zip(P, P[1:]):
        ux, uy = bx - ax, by - ay
        l2 = ux * ux + uy * uy
        t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((q[0] - ax) * ux + (q[1] - ay) * uy) / l2))
        d = math.hypot(q[0] - ax - t * ux, q[1] - ay - t * uy)
        best = d if best is None or d < best else best
    return best if best is not None else math.hypot(q[0] - P[0][0], q[1] - P[0][1])


def _replace_arc_run(ring, a, c, P, tol):
    """The ring's run from vertex a to vertex c (either direction) whose interior (>= 1 vertex) lies within tol of
    the polyline P (a .. c) gets P's interior. -> (ring, found)."""
    n = len(ring)
    inner = P[1:-1]
    for u, v, new in ((a, c, inner), (c, a, inner[::-1])):
        for i in range(n):
            if ring[i] != u:
                continue
            k = 1
            while k < n and ring[(i + k) % n] != v:
                k += 1
            if k >= n or k == 1:
                continue
            run = [ring[(i + t) % n] for t in range(1, k)]
            if all(_dist_polyline(q, P) <= tol for q in run):
                rot = ring[i:] + ring[:i]  # u at 0, v at k
                return [u] + new + rot[k:], True
    return ring, False


def canon_outline(pcbnew, b, polys, me, warn=None):
    """OUTLINE polygons as KiCad builds them, made independent of KiCad's chaining order: each vertex that is an
    Edge.Cuts endpoint becomes the smallest endpoint of its cluster (endpoints closer than KiCad's chaining epsilon,
    transitively); then each Edge.Cuts arc's run (from one end to the other, interior within epsilon + 2 x error of
    the arc) becomes the SHAPE_ARC(start, mid, end) polyline, whichever way and from whichever point KiCad built it;
    rings canonical (no simplification), polygons sorted. Returns (polys, stats)."""
    st = {"arc_runs": 0, "arc_runs_changed": 0, "arc_runs_unmatched": 0, "endpoints_moved": 0}
    try:
        eps = int(b.GetOutlinesChainingEpsilon())
    except Exception:  # noqa: BLE001
        eps = CANON_ENDPOINT_TOL
    st["chaining_eps"] = eps
    shapes = [g for g in b.GetDrawings() if int(g.GetLayer()) == pcbnew.Edge_Cuts and g.GetClass() == "PCB_SHAPE"]
    for fp in b.GetFootprints():
        shapes += [g for g in fp.GraphicalItems() if int(g.GetLayer()) == pcbnew.Edge_Cuts and g.GetClass() == "PCB_SHAPE"]
    ends, arcs = [], []
    for g in shapes:
        k = g.GetShape()
        if k not in (pcbnew.SHAPE_T_SEGMENT, pcbnew.SHAPE_T_ARC, pcbnew.SHAPE_T_BEZIER):
            continue
        s, e = g.GetStart(), g.GetEnd()
        s, e = (int(s.x), int(s.y)), (int(e.x), int(e.y))
        if s == e:
            continue  # full-circle arc: a closed shape of its own
        ends += [s, e]
        if k == pcbnew.SHAPE_T_ARC:
            m = g.GetArcMid()
            try:
                P = _arc_polyline(pcbnew, b, s, (int(m.x), int(m.y)), e, me)
            except Exception as ex:  # noqa: BLE001
                if warn:
                    warn("canon_outline: arc polyline failed: %r" % (ex,))
                continue
            if len(P) > 2:
                arcs.append((s, e, P))
    rep = _close_reps(ends, eps) if ends else {}
    out = []
    for poly in polys:
        rings = []
        for ring in poly:
            moved = []
            for p in ring:
                q = rep.get(p, p)
                st["endpoints_moved"] += int(q != p)
                moved.append(q)
            ring = ring_clean(moved)
            for s, e, P in arcs:
                a, c = rep[s], rep[e]
                if a == c or a not in ring or c not in ring:
                    continue
                Pc = [a] + P[1:-1] + [c]
                new, hit = _replace_arc_run(ring, a, c, Pc, eps + 2 * me)
                st["arc_runs"] += int(hit)
                st["arc_runs_unmatched"] += int(not hit)
                if hit and canon_poly([new], simplify=False) != canon_poly([ring], simplify=False):
                    st["arc_runs_changed"] += 1
                ring = new
            rings.append(ring)
        out.append(canon_poly(rings, simplify=False))
    out.sort()
    return out, st


def courtyard_ps(pcbnew, b, fp, layer, me, warn=None, st=None):
    """The footprint's courtyard on `layer` (F_CrtYd / B_CrtYd) as a SHAPE_POLY_SET, independent of KiCad's chaining
    order (see the S0 determinism note above, (d) and (e)). KiCad's own cache (BuildCourtyardCaches: chaining below
    CY_CHAIN_NM, arcs at m_MaxError, then deflated by m_MaxError) where the drawing leaves KiCad no choice: open
    shapes (segments, arcs, beziers) chained exactly into loops of degree 2 without arcs, closed shapes, and no two
    loops that partly overlap. Otherwise rebuilt: endpoints snapped to their cluster's smallest point, arcs as
    segments of the SHAPE_ARC(start, mid, end) polyline, and one temporary footprint per group (a loop, plus the
    loops wholly inside it and inside nothing else), KiCad's cache of each group unioned. A drawing with a branch
    node or an open end is a malformed courtyard (KiCad's DRC reports it): empty. -> SHAPE_POLY_SET."""
    p = pcbnew
    st = {} if st is None else st
    shapes = [g for g in fp.GraphicalItems() if int(g.GetLayer()) == layer and g.GetClass() == "PCB_SHAPE"]
    OPEN = (p.SHAPE_T_SEGMENT, p.SHAPE_T_ARC, p.SHAPE_T_BEZIER)

    def xy(v):
        return (int(v.x), int(v.y))
    opn = [g for g in shapes if g.GetShape() in OPEN and xy(g.GetStart()) != xy(g.GetEnd())]
    closed = [g for g in shapes if g.GetShape() not in OPEN]
    ends = []
    for g in opn:
        ends += [xy(g.GetStart()), xy(g.GetEnd())]
    rep = _close_reps(ends, CY_CHAIN_NM) if ends else {}
    risk = set()
    if any(g.GetShape() == p.SHAPE_T_ARC for g in opn):
        risk.add("arc")
    if any(rep[q] != q for q in ends):
        risk.add("gap")
    # a segment / bezier shorter than the chaining distance is a corner of its own (KiCad chains through it)
    opn = [g for g in opn if g.GetShape() == p.SHAPE_T_ARC or rep[xy(g.GetStart())] != rep[xy(g.GetEnd())]]
    adj = {}
    for k, g in enumerate(opn):
        adj.setdefault(rep[xy(g.GetStart())], []).append(k)
        adj.setdefault(rep[xy(g.GetEnd())], []).append(k)
    if any(len(v) != 2 for v in adj.values()):
        st["courtyard_malformed"] = st.get("courtyard_malformed", 0) + 1
        if warn:
            warn("courtyard of %s on %s has a branch node or an open end: malformed, left empty"
                 % (fp.GetReference(), "F" if layer == p.F_CrtYd else "B"))
        return p.SHAPE_POLY_SET()

    def shape_pts(g):
        k = g.GetShape()
        s, e = xy(g.GetStart()), xy(g.GetEnd())
        if k == p.SHAPE_T_ARC:
            pts = _arc_polyline(p, b, s, xy(g.GetArcMid()), e, me)
        elif k == p.SHAPE_T_BEZIER:
            g.RebuildBezierToSegmentsPointsList(me)
            pts = [xy(v) for v in g.GetBezierPoints()] or [s, e]
        else:
            pts = [s, e]
        return [rep[s]] + pts[1:-1] + [rep[e]]

    loops = []  # (ring for the containment test, open shapes) / (ring, closed shape)
    seen = set()
    for n0 in sorted(adj):
        if n0 in seen:
            continue
        ring, used, n = [], [], n0
        while True:
            seen.add(n)
            nxt = [k for k in adj[n] if k not in used]
            if not nxt:
                break
            k = nxt[0]
            used.append(k)
            pts = shape_pts(opn[k])
            if pts[0] != n:
                pts = pts[::-1]
            ring += pts[:-1]
            n = pts[-1]
        loops.append((ring, [opn[k] for k in used], False))
    for g in closed:
        k = g.GetShape()
        if k == p.SHAPE_T_CIRCLE:
            c, r = xy(g.GetCenter()), int(g.GetRadius())
            ring = [(c[0] + r * math.cos(math.pi * i / 16), c[1] + r * math.sin(math.pi * i / 16)) for i in range(32)]
        elif k == p.SHAPE_T_RECTANGLE:
            ring = [xy(v) for v in g.GetRectCorners()]
        else:
            ps = g.GetPolyShape()
            ring = [xy(ps.Outline(0).CPoint(i)) for i in range(ps.Outline(0).PointCount())] if ps.OutlineCount() else []
        loops.append((ring, [g], True))
    nL = len(loops)
    inside = {}
    for i in range(nL):
        for j in range(nL):
            if i != j and loops[i][0] and len(loops[j][0]) >= 3:
                hits = [point_in_ring(q, loops[j][0]) for q in loops[i][0]]
                inside[i, j] = "all" if all(hits) else ("none" if not any(hits) else "part")
                if inside[i, j] == "part":
                    risk.add("overlap")
    if not risk:
        try:
            fp.BuildCourtyardCaches()
        except Exception:  # noqa: BLE001
            pass
        return p.SHAPE_POLY_SET(fp.GetCourtyard(layer))
    st["courtyard_rebuilt"] = st.get("courtyard_rebuilt", 0) + 1
    for r_ in risk:
        st["courtyard_rebuilt_" + r_] = st.get("courtyard_rebuilt_" + r_, 0) + 1
    depth = [sum(1 for j in range(nL) if inside.get((i, j)) == "all") for i in range(nL)]
    groups, gi = [], {}
    for i in range(nL):
        if depth[i] != 1:  # outer loops (0) and islands (2+) start groups
            gi[i] = len(groups)
            groups.append([i])
    for i in range(nL):
        if depth[i] == 1:
            par = [j for j in range(nL) if inside.get((i, j)) == "all"][0]
            if par in gi:
                groups[gi[par]].append(i)
            else:
                gi[i] = len(groups)
                groups.append([i])
    acc = p.SHAPE_POLY_SET()
    for grp in groups:
        tfp = p.FOOTPRINT(b)
        _KEEP_ALIVE.append(tfp)
        for i in grp:
            for g in loops[i][1]:
                if loops[i][2]:
                    d = g.Duplicate()
                    d = d.Cast() if hasattr(d, "Cast") else d
                    _KEEP_ALIVE.append(d)
                    tfp.Add(d)
                    continue
                pts = shape_pts(g)
                for a, c in zip(pts, pts[1:]):
                    if a == c:
                        continue
                    sg = p.PCB_SHAPE(tfp, p.SHAPE_T_SEGMENT)
                    sg.SetStart(p.VECTOR2I(*a))
                    sg.SetEnd(p.VECTOR2I(*c))
                    sg.SetLayer(layer)
                    sg.SetWidth(int(g.GetWidth()))
                    _KEEP_ALIVE.append(sg)
                    tfp.Add(sg)
        tfp.BuildCourtyardCaches()
        acc.Append(p.SHAPE_POLY_SET(tfp.GetCourtyard(layer)))
    if len(groups) > 1:
        _simplify(p, acc)
    return acc


def point_in_ring(pt, ring):
    """Even-odd point-in-polygon (boundary points either way)."""
    x, y = pt
    ins = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x1 + (y - y1) * (x2 - x1) / (y2 - y1) > x:
            ins = not ins
    return ins


def chain_to_K(pts, r, closed=False):
    out = []
    n = len(pts)
    m = n if closed else n - 1
    for i in range(m):
        a, b = pts[i], pts[(i + 1) % n]
        if a == b:
            continue
        out.append(("K", a[0], a[1], b[0], b[1], r))
    return out


# ----------------------------------------------------------------------------------------------
# custom rules on hard boards (ARCH A8, FORMAT.md Change 2026-11-14b): regions + compiled rule table

def ps_from_polys(pcbnew, polys):
    ps = pcbnew.SHAPE_POLY_SET()
    for poly in polys:
        ps.NewOutline()
        for (x, y) in poly[0]:
            ps.Append(int(x), int(y))
        for h in poly[1:]:
            hi = ps.NewHole()
            for (x, y) in h:
                ps.Append(int(x), int(y), -1, hi)  # last outline, hole hi
    return ps


def _simplify(pcbnew, ps):
    try:
        ps.Simplify()
    except TypeError:
        ps.Simplify(pcbnew.SHAPE_POLY_SET.PM_FAST)


def _layer_names(pcbnew, b, cu):
    out = []
    for l in cu:
        names = {str(b.GetLayerName(l))}
        for getter in (lambda: pcbnew.BOARD.GetStandardLayerName(l), lambda: pcbnew.LayerName(l)):
            try:
                names.add(str(getter()))
            except Exception:  # noqa: BLE001
                pass
        out.append(tuple(sorted(names)))
    return out


class HardRules:
    """The board's .kicad_dru compiled against this board: rule classes, regions (rule areas named
    in conditions, courtyards of referenced footprints), CRULE/CTERM items (oracle.RuleSet).

    Region ids: 0 = board, 1 = reserved for the courtyard neck-down region (dropped and the ids
    shifted by `finish_regions` when no class necks down), 2.. = rule regions in order of first use.
    `finish_regions` puts the pin-array neck-down regions (A10(1)) between the courtyard region and the
    rule regions, so the written order is: board, courtyard, arrays, rule regions."""

    def __init__(self, pcbnew, b, cu, lidx, dru_text, net_names, net_eff, warn):
        import oracle
        self.oracle = oracle
        self.p = pcbnew
        self.b = b
        self.cu = cu
        self.lidx = lidx
        self.warn = warn
        self.eps = int(b.GetDesignSettings().GetDRCEpsilon())
        self.regions = [{"mode": "I", "layers": "*", "name": "board", "polys": []},
                        {"mode": "E", "layers": "*", "name": "courtyard", "polys": []}]
        self.region_ps = [None, None]
        self.first_rule_rid = 2   # 1 after finish_regions drops the neck region
        self.cache = {}
        self.cy_stats = {}        # courtyard_ps counts
        zones_all = list(b.Zones())
        for fp in b.GetFootprints():
            zones_all.extend(list(fp.Zones()))
        self.named = [(str(z.GetZoneName()), z) for z in zones_all if str(z.GetZoneName())]
        self.fps = list(b.GetFootprints())
        nets = [("", "Default", ["Default"])]
        for i in range(1, len(net_names)):
            eff = net_eff[i] or "Default"
            nets.append((net_names[i], eff, [c.strip() for c in eff.split(",") if c.strip()]))
        self.ni = oracle.NetInfo(nets)
        self.dp_gap_skipped = []
        self.implicit_rules = self._implicit_dp_rules(pcbnew, b, nets)
        self.rules = self.implicit_rules + oracle.parse_dru(dru_text)
        self.rs = oracle.RuleSet(self.rules, self.ni, _layer_names(pcbnew, b, cu), self.area_regions,
                                 self.courtyard_region)
        self.compiled = self.rs.compile()   # also fixes the rule classes (coarsest partition)
        self.classes = self.rs.classes

    def _implicit_dp_rules(self, pcbnew, b, nets):
        """KiCad 9's implicit "netclass 'X' (diff pair)" rule (DRC_ENGINE::loadImplicitRules): for a
        net class X whose diff-pair gap is below its clearance, clearance min = the gap between items of
        the two nets of a coupled pair (condition A.hasExactNetclass('X') && AB.isCoupledDiffPair()),
        after the net-class clearance rules and before the custom rules. Probed 11-14 on H32
        (USB: clearance 0.1, dp gap 0.08): kicad-cli reports "netclass 'USB' (diff pair) 0.08 mm"
        at 0.06 / 0.075 mm and nothing at 0.085 mm; DDR3_DIFF (gap 0.2 > clearance 0.1) keeps 0.1.
        Values: the named class's own fields in the board's .kicad_pro (unset field -> no rule, as
        KiCad builds the rule from the named class), KiCad's effective class for composite names.
        Returned as parsed-rule dicts, so the pair compiles to CRULE/CTERM like a custom rule."""
        import json as _json
        ni = self.ni
        effs = []
        for i in range(1, len(nets)):
            j = ni.coupled(i)
            if j is not None and nets[i][1] not in effs:
                effs.append(nets[i][1])
        if not effs:
            return []
        own = {}
        dpu = {}
        try:
            pro = os.path.splitext(str(b.GetFileName()))[0] + ".kicad_pro"
            pj = _json.load(open(pro, encoding="utf-8"))
            for c in pj.get("net_settings", {}).get("classes", []):
                own[c.get("name")] = (c.get("clearance"), c.get("diff_pair_gap"))
            dpu = dp_default_classes(pj)
        except Exception as ex:  # noqa: BLE001
            self.warn("implicit diff-pair rules: .kicad_pro not read (%r); using KiCad's effective classes" % (ex,))
        ns = b.GetDesignSettings().m_NetSettings
        out = []
        for eff in effs:
            if dpu and all(p_.strip() in dpu for p_ in eff.split(",") if p_.strip()):
                self.dp_gap_skipped.append(eff)  # director 11-14: KiCad-default DP gap does not bind
                continue
            clr = gap = None
            if eff in own and "," not in eff:
                c_mm, g_mm = own[eff]
                if c_mm is not None and g_mm is not None:
                    clr, gap = int(round(c_mm * 1e6)), int(round(g_mm * 1e6))
            else:
                try:
                    rep = next(n[0] for n in nets[1:] if n[1] == eff)
                    nc = ns.GetEffectiveNetClass(rep)
                    clr, gap = int(nc.GetClearance()), int(nc.GetDiffPairGap())
                except Exception:  # noqa: BLE001
                    pass
            if clr is None or gap is None or not gap < clr or "'" in eff:
                continue
            out.append({"idx": -1 - len(out), "name": "netclass '%s' (diff pair)" % eff, "layer": None,
                        "cond": "A.hasExactNetclass('%s') && AB.isCoupledDiffPair()" % eff, "severity": None,
                        "implicit": True,
                        "constraints": [{"type": "clearance", "min": gap, "opt": None, "max": None, "args": []}]})
        return out

    def lrules(self, types=("length",)):
        """FORMAT.md Change 2026-11-14d item 20: one LRULE per DNF term of a length rule: k = the
        rule's index in the .kicad_dru, the term's fromTo patterns, and the nets for which its
        net-level literals hold. KiCad evaluates length rules on single items (B is null: a positive
        B literal kills the term, a negated one holds; AB.isCoupledDiffPair() is true for any net
        that matches the diff-pair suffix rule). -> (records, [not written {rule, why}])."""
        oracle = self.oracle
        ni = self.ni
        nall = frozenset(range(len(ni.nets)))
        out, skipped = [], []
        for it in self.rs.items:
            c, r = it["c"], it["rule"]
            if c["type"] not in types or r.get("implicit"):
                continue
            if it["err"]:
                skipped.append({"rule": r["name"], "why": it["err"]})
                continue
            try:
                terms = oracle.formula_dnf(it["formula"])
            except ValueError as ex:
                skipped.append({"rule": r["name"], "why": str(ex)})
                continue
            for t in terms:
                ns = nall - frozenset([0])
                ft, bad, dead = None, None, False
                for atom, pos in t:
                    k = atom[0]
                    if k == "CP":
                        s = frozenset(i for i in nall if i and oracle.match_dp_suffix(ni.nets[i][0])[0] != 0)
                        ns = (ns & s) if pos else (ns - s)
                    elif k in oracle.NET_ATOMS:
                        if atom[1] == "B":
                            dead = dead or pos
                            continue
                        s = self.rs._atom_set(atom)
                        ns = (ns & s) if pos else (ns - s)
                    elif k == "FT" and atom[1] == "A" and pos and ft is None:
                        ft = (atom[2], atom[3])
                    else:
                        bad = "%s%s" % ("" if pos else "!", atom)
                        break
                if bad:
                    skipped.append({"rule": r["name"], "why": "term literal not expressible: " + bad})
                    continue
                if dead or not ns:
                    continue
                prev = next((x for x in out if x["k"] == r["idx"] and x["type"] == c["type"]
                             and (x["from"], x["to"]) == (ft or (None, None))), None)
                if prev is not None:  # terms that differ only in their nets: one line
                    prev["nets"] = sorted(set(prev["nets"]) | ns)
                    continue
                out.append({"k": r["idx"], "type": c["type"], "layers": it["layers"], "min": c["min"],
                            "max": c["max"], "opt": c["opt"], "name": r["name"],
                            "from": ft[0] if ft else None, "to": ft[1] if ft else None, "nets": sorted(ns)})
        return out, skipped

    # -- region callbacks ------------------------------------------------------------------------
    def area_regions(self, name, mode):
        key = ("A", name, mode)
        if key in self.cache:
            return self.cache[key]
        p = self.p
        groups = {}
        for zn, z in self.named:
            if not (zn == name or self.oracle.wx_matches(zn, name)):
                continue
            zl = tuple(sorted(self.lidx[int(l)] for l in z.GetLayerSet().Seq() if int(l) in self.lidx))
            if zl:
                groups.setdefault(zl, []).append(z)
        rids = []
        arc_err = int(round(getattr(p, "ARC_LOW_DEF_MM", 0.02) * 1e6))
        for zl, zs in sorted(groups.items()):
            ps = p.SHAPE_POLY_SET()
            for z in zs:
                o = z.Outline().CloneDropTriangulation()
                try:
                    o.ClearArcs()
                except Exception:  # noqa: BLE001
                    pass
                if mode == "I":
                    # KiCad collidesWithArea: outline deflated by the DRC epsilon (touching does not count)
                    o.Deflate(self.eps, p.CORNER_STRATEGY_ALLOW_ACUTE_CORNERS, arc_err)
                ps.Append(o)
            if mode == "E":
                _simplify(p, ps)
            rid = len(self.regions)
            self.regions.append({"mode": mode, "layers": list(zl), "name": "area:%s" % name, "polys": ps_polys(ps)})
            self.region_ps.append((ps, set(zl)))
            rids.append(rid)
        if not rids:
            self.warn("rule area %r named in a condition does not exist (condition term is false)" % name)
        self.cache[key] = rids
        return rids

    def courtyard_region(self, refpat, sides):
        key = ("C", refpat, sides)
        if key in self.cache:
            return self.cache[key]
        p = self.p
        ps = p.SHAPE_POLY_SET()
        nfp = 0
        me = int(self.b.GetDesignSettings().m_MaxError)
        for fp in self.fps:
            if not self.oracle.wx_matches(str(fp.GetReference()), refpat):
                continue
            for side, cl in (("F", p.F_CrtYd), ("B", p.B_CrtYd)):
                if side not in sides:
                    continue
                c = courtyard_ps(p, self.b, fp, cl, me, self.warn, self.cy_stats)
                if c.OutlineCount():
                    ps.Append(c)
                    nfp += 1
        rid = None
        if nfp:
            rid = len(self.regions)
            self.regions.append({"mode": "I", "layers": "*", "name": "courtyard:%s" % refpat,
                                 "polys": sorted(canon_poly(x, simplify=False) for x in ps_polys(ps))})
            self.region_ps.append((ps, None))
        else:
            self.warn("courtyard of %r named in a condition not found (condition term is false)" % refpat)
        self.cache[key] = rid
        return rid

    # -- geometric membership --------------------------------------------------------------------
    def item_regions(self, shape=None, polyset=None, layers=None):
        """Region ids >= 2 the item touches (mode I) / lies in (mode E). shape: a KiCad SHAPE
        (GetEffectiveShape); polyset: SHAPE_POLY_SET (zone fill). layers: set of layer indices."""
        out = set()
        for rid in range(self.first_rule_rid, len(self.regions)):
            ps, rl = self.region_ps[rid]
            if rl is not None and layers is not None and not (set(layers) & rl):
                continue
            mode = self.regions[rid]["mode"]
            try:
                if polyset is not None:
                    inter = polyset.CloneDropTriangulation()
                    if mode == "I":
                        inter.BooleanIntersection(ps.CloneDropTriangulation())
                        hit = inter.OutlineCount() > 0 and inter.Area() > 0
                    else:
                        inter.BooleanSubtract(ps.CloneDropTriangulation())
                        hit = inter.OutlineCount() == 0 or inter.Area() <= 0
                else:
                    if mode == "I":
                        hit = bool(ps.Collide(shape, 0))
                    else:
                        sp = self.p.SHAPE_POLY_SET()
                        shape.TransformToPolygon(sp, 1000, self.p.ERROR_OUTSIDE)
                        sp.BooleanSubtract(ps.CloneDropTriangulation())
                        hit = sp.OutlineCount() == 0
            except Exception as ex:  # noqa: BLE001
                self.warn("region test failed (rid %d): %r" % (rid, ex))
                hit = False
            if hit:
                out.add(rid)
        return out

    def regions_in(self, ctypes):
        """Region ids used by R literals of compiled rules of these types."""
        out = set()
        for r in self.compiled:
            if r["type"] not in ctypes or not r["ok"]:
                continue
            for t in r["terms"]:
                for lits in (t[1], t[3]):
                    if lits == "*":
                        continue
                    for l in lits:
                        if l.lstrip("!").startswith("R"):
                            out.add(int(l.lstrip("!")[1:]))
        return out

    def finish_regions(self, keep_neck, neck_polys, extra=()):
        """Drop the reserved neck region or fill it, then insert the `extra` regions (the pin-array neck-down
        regions, A10(1)) right behind it, so every rule region keeps a higher id (higher priority) than they.
        Rule region ids shift accordingly. Returns rid map old -> new (extra regions not in it)."""
        extra = list(extra)
        if keep_neck and not extra:
            self.regions[1]["polys"] = neck_polys
            return {i: i for i in range(len(self.regions))}
        head = [self.regions[0]]
        m = {0: 0}
        if keep_neck:
            self.regions[1]["polys"] = neck_polys
            head.append(self.regions[1])
            m[1] = 1
        shift = len(head) + len(extra) - 2
        for i in range(2, len(self.regions)):
            m[i] = i + shift
        self.regions = head + extra + self.regions[2:]
        self.region_ps = [None] * (len(head) + len(extra)) + self.region_ps[2:]
        self.first_rule_rid = len(head) + len(extra)
        if not shift:
            return m

        def lit(l):
            neg = l.startswith("!")
            body = l[1:] if neg else l
            if body.startswith("R"):
                body = "R%d" % m[int(body[1:])]
            return ("!" if neg else "") + body

        for r in self.compiled:
            r["terms"] = [(t[0], t[1] if t[1] == "*" else tuple(lit(l) for l in t[1]),
                           t[2], t[3] if t[3] == "*" else tuple(lit(l) for l in t[3])) for t in r["terms"]]
        return m


def _json_default(o):
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    raise TypeError(type(o))


def _pick_width(kopt, kmin, kmax):
    """Even routing width: opt clamped into [kmin, kmax] (as Oracle.track)."""
    from oracle import even_up
    w = max(kopt, kmin)
    if kmax is not None and w > kmax:
        w = kmax
    w = even_up(w)
    if kmax is not None and w > kmax:
        w -= 2
    if w < kmin:
        w = kmin
    return w


def hard_rows(o, hr, ds, cu, class_names, rep_net, human_min_w, span_list, via_recs, hclr_board, h2h_board,
              eclr, profiles_m, trows, vrows, oracle_rep, warn, rep, href=True, necks=True, imp_cls=frozenset(),
              bga_rows=None, class_w=None, class_rmin=None, class_clr=None, implausible=False, class_dru_min=None):
    """TRACKRULE / VIARULE rows of a board with custom rules. Clearances are KiCad's implicit values
    (this board was loaded without its .kicad_dru); windows and padstacks follow the compiled
    single-item rules (track_width per layer, via_diameter / hole_size without layer), region 0 and
    one row per rule region that changes them. Returns any_neck.
    href False (leak-free): necks by the user ruling of 11-14 (fab_neck: max(fab floor, rule minimum); none for the
    classes in imp_cls; none when `necks` is False), route widths at least the fab floor, the BGA-floor neck rows
    appended to `bga_rows` (rid 1, for the array regions); padstacks from the rules and net classes only (no human
    common padstack), blind / buried / micro spans only where a padstack is defined."""
    import oracle
    from oracle import even_up, UNBOUNDED
    comp = hr.compiled
    bmin = int(ds.m_TrackMinWidth)
    t_regions = sorted(r for r in hr.regions_in(("track_width",)) if r >= 2)
    v_regions = sorted(r for r in hr.regions_in(("via_diameter", "hole_size", "annular_width")) if r >= 2)
    any_neck = False
    nl = len(cu)

    def window(ci, li, rset, imp):
        s = oracle.resolve_single(comp, "track_width", {"cls": ci, "kind": "track", "regions": rset}, li)
        dmin = s["min"] if s["min"] is not None else imp["dmin"]
        dmax = s["max"] if s["max"] is not None else imp["kmax"]
        kmin = dmin if s["min"] is not None else max(bmin, dmin)
        kopt = s["opt"] if s["opt"] is not None else imp["kopt"]
        w = _pick_width(kopt, kmin, dmax)
        if not href and designer_unset(w, implausible):  # amended ruling 11-14: unmakeable value = unset, floor
            rep.setdefault("class_width_unset", []).append(
                {"class": class_names[ci], "layer": li, "regions": sorted(rset), "was": w})
            w = FAB_FLOOR_NM
        # director 11-14: an impedance / pair class may neck anywhere down to the matched DRU rule's own minimum
        # when that minimum is below its opt width (dru_ok; never below the board minimum or the vendor floor)
        dru_ok = s["min"] is not None and is_neck(max(int(s["min"]), bmin, FAB_FLOOR_NM), w)
        return kmin, dmin, dmax, w, tuple(s["rules"]), dru_ok

    def dw_min(ci, dmin, w, kmin, floor=FAB_FLOOR_NM, imp_ok=False):
        """TRACKRULE dw_min (the floor of pair.rs's fallback width): KiCad's DRC minimum under PCBR_HUMAN_REF;
        leak-free the smallest allowed width, min(w, max(rule minimum, floor)), and w itself where no neck is
        allowed (impedance / pair classes outside a BGA region, PCBR_NECKS=0)."""
        if href:
            return dmin
        if not necks or (ci in imp_cls and not imp_ok):
            return max(int(dmin or 0), w)
        return max(int(dmin or 0), min(w, neck_or_w(even_up(max(int(kmin or 0), bmin, floor)), w)))

    def profile(ci, w, net_item, layer):
        for pid, p in enumerate(profiles_m):
            if p["cls"] == ci and p["width"] == w and p.get("_layer0") == layer:
                return pid
        profiles_m.append({"cls": ci, "width": w, "clr": o.track_clearance(net_item, cu[layer], w), "_layer0": layer})
        return len(profiles_m) - 1

    def neck_of(ci, kmin, kmax, w, floor=FAB_FLOOR_NM, imp_ok=False):
        if not href:  # user ruling 11-14: max(fab floor, the rule minimum floored at the board's own minimum width)
            if not necks or (ci in imp_cls and not imp_ok):  # impedance / pair classes: BGA regions only (imp_ok)
                return None
            return fab_neck(max(kmin, bmin), floor, kmax, w)
        hm = human_min_w.get(ci)
        if hm is None:
            return None
        nw = even_up(max(kmin, hm, bmin))  # never below the board's own minimum width (E's M4a request)
        if kmax is not None and nw > kmax:
            nw = kmax
        return nw if nw < w else None

    mclr = int(ds.m_MinClearance)

    def neck_profile(ci, neck, net_item, layer):
        """The neck-down profile; its clearance never below the board's own minimum clearance."""
        pid = profile(ci, neck, net_item, layer)
        if profiles_m[pid]["clr"] < mclr:
            profiles_m[pid]["clr"] = mclr
            rep.setdefault("neck_clr_raised_to_board_min", []).append(class_names[ci])
        return pid

    # human padstacks per span (and per span + rule region) for blind / buried / micro spans
    def common(pairs):
        cnt = {}
        for x in pairs:
            cnt[x] = cnt.get(x, 0) + 1
        return max(sorted(cnt), key=lambda k: cnt[k]) if cnt else None

    hp_span = {}
    hp_span_region = {}
    for vr in (via_recs if href else ()):
        hp_span.setdefault(vr["sid"], []).append((vr["dia"], vr["drill"]))
        for r in vr.get("_regions", ()):
            hp_span_region.setdefault((vr["sid"], r), []).append((vr["dia"], vr["drill"]))

    disallow = [r for r in comp if r["ok"] and r["type"] == "disallow"]
    span_tok = {"through": ("via", "through_via"), "blind": ("via", "buried_via", "blind_via"),
                "buried": ("via", "buried_via"), "micro": ("via", "micro_via")}
    forbidden = []

    for ci, cname in enumerate(class_names):
        net_item, netname = rep_net.get(ci, (None, ""))
        per_layer = [o.track(net_item, netname, l) for l in cu]
        base = []
        groups = {}
        g_rules = {}
        for li in range(nl):
            kmin, dmin, dmax, w, rules_, dru_ok = window(ci, li, set(), per_layer[li])
            base.append((kmin, dmin, dmax, w, dru_ok))
            groups.setdefault((kmin, dmin, dmax, w, dru_ok), []).append(li)
            g_rules.setdefault((kmin, dmin, dmax, w, dru_ok), rules_)
        for (kmin, dmin, dmax, w, dru_ok), lis in sorted(groups.items(), key=lambda kv: kv[1][0]):
            pid_opt = profile(ci, w, net_item, lis[0])
            imp_dru = (not href) and dru_ok and ci in imp_cls  # impedance / pair class, DRU minimum below opt
            neck = neck_of(ci, kmin, dmax, w, imp_ok=imp_dru)
            if dru_ok and class_dru_min is not None:  # both sides, every class: the judge applies it to imp nets
                for li in lis:
                    class_dru_min[(ci, li)] = max(int(kmin or 0), bmin)
            if imp_dru and neck is not None:
                rep.setdefault("imp_dru_neck", []).append({"class": cname, "layers": lis, "route_w": w, "neck": neck,
                                                           "dru_min": kmin,
                                                           "rules": list(g_rules[(kmin, dmin, dmax, w, dru_ok)])})
            wmax = dmax if dmax is not None else UNBOUNDED
            if class_w is not None:
                for li in lis:
                    class_w[(ci, li)] = w
                    if class_rmin is not None:
                        class_rmin[(ci, li)] = max(int(kmin or 0), bmin)
                    if class_clr is not None:
                        class_clr[ci] = min(class_clr.get(ci, profiles_m[pid_opt]["clr"]), profiles_m[pid_opt]["clr"])
            row = {"cls": ci, "layers": lis, "rid": 0, "w_min": w, "w_max": max(wmax, w),
                   "clr": profiles_m[pid_opt]["clr"], "hclr": hclr_board, "eclr": eclr, "pid_opt": pid_opt,
                   "pid_neck": -1, "drc_wmin": dw_min(ci, dmin, w, kmin, imp_ok=imp_dru), "drc_wmax": wmax}
            trows.append(row)
            if neck is not None:
                trows.append(dict(row, rid=1, w_min=neck, pid_neck=neck_profile(ci, neck, net_item, lis[0])))
                any_neck = True
            # BGA fan-out rows (amended ruling 11-14): every class, impedance / pair classes included (their only neck)
            nb = neck_of(ci, kmin, dmax, w, FAB_FLOOR_BGA_NM, imp_ok=True) if (not href and bga_rows is not None) else None
            if nb is not None:  # its profile is made only if the board has a BGA region (pid -2 until then)
                bga_rows.append(dict(row, rid=1, w_min=nb, pid_neck=-2,
                                     drc_wmin=dw_min(ci, dmin, w, kmin, FAB_FLOOR_BGA_NM, imp_ok=True),
                                     _neck_clr=max(o.track_clearance(net_item, cu[lis[0]], nb), mclr)))
            oracle_rep.append({"class": cname, "layers": lis, "kmin": kmin, "dmin": dmin, "kmax": dmax,
                               "route_w": w, "clr": row["clr"], "neck": neck,
                               "human_min_w": human_min_w.get(ci) if href else None,
                               "neck_src": "human" if href else "rules"})
        # rule regions that change the window (e.g. track_width inside a courtyard / area)
        for rid in t_regions:
            rg = {}
            for li in range(nl):
                kmin, dmin, dmax, w, rules_, dru_ok = window(ci, li, {rid}, per_layer[li])
                if (kmin, dmin, dmax, w, dru_ok) == base[li]:
                    continue
                rg.setdefault((kmin, dmin, dmax, w, dru_ok), []).append(li)
            for (kmin, dmin, dmax, w, dru_ok), lis in sorted(rg.items(), key=lambda kv: kv[1][0]):
                w0 = base[lis[0]][3]
                pid_r = profile(ci, w, net_item, lis[0])
                imp_dru = (not href) and dru_ok and ci in imp_cls
                if class_w is not None:
                    for li in lis:
                        class_w[(ci, li)] = min(class_w.get((ci, li), w), w)
                        if class_rmin is not None:
                            class_rmin[(ci, li)] = min(class_rmin.get((ci, li), 1 << 62), max(int(kmin or 0), bmin))
                neck = neck_of(ci, kmin, dmax, w, imp_ok=imp_dru)
                if dru_ok and class_dru_min is not None:
                    # the judge has no rule regions: the smallest over region 0 and the rule regions (as cw)
                    for li in lis:
                        class_dru_min[(ci, li)] = min(class_dru_min.get((ci, li), 1 << 62), max(int(kmin or 0), bmin))
                if imp_dru and neck is not None:
                    rep.setdefault("imp_dru_neck", []).append({"class": cname, "layers": lis, "rid": rid,
                                                               "route_w": w, "neck": neck, "dru_min": kmin})
                pid_neck = neck_profile(ci, neck, net_item, lis[0]) if neck is not None else -1
                use0 = (dmin is None or w0 >= dmin) and (dmax is None or w0 <= dmax)
                wmax = dmax if dmax is not None else UNBOUNDED
                pid_opt = profile(ci, w0, net_item, lis[0]) if use0 else pid_r
                if pid_neck < 0 and w < profiles_m[pid_opt]["width"]:
                    pid_neck = pid_r
                w_min = min(profiles_m[pid_opt]["width"], profiles_m[pid_neck]["width"] if pid_neck >= 0 else 1 << 62)
                trows.append({"cls": ci, "layers": lis, "rid": rid, "w_min": w_min,
                              "w_max": max(wmax, profiles_m[pid_opt]["width"]), "clr": profiles_m[pid_opt]["clr"],
                              "hclr": hclr_board, "eclr": eclr, "pid_opt": pid_opt, "pid_neck": pid_neck,
                              "drc_wmin": dmin if href else max(int(dmin or 0),
                                                                min(w_min, dw_min(ci, dmin, w, kmin, imp_ok=imp_dru))),
                              "drc_wmax": wmax})
        # vias
        for sid, sp in enumerate(span_list):
            span_layers = cu[sp["top"]:sp["bot"] + 1]
            span_idx = set(range(sp["top"], sp["bot"] + 1))
            item = {"cls": ci, "kind": "via", "regions": set()}
            bad = None
            for r in disallow:
                toks = set(a.lower() for a in r["args"])
                if not (toks & set(span_tok[sp["kind"]])):
                    continue
                if r["layers"] is not None and not (span_idx & set(r["layers"])):
                    continue
                if oracle.rule_matches(r, item, None, None):
                    bad = r["rule"]
            if bad is not None:
                forbidden.append({"class": cname, "span": sid, "rule": bad})
                continue
            if not href and not class_via_defined(o, netname, sp["kind"]):
                sd0 = oracle.resolve_single(comp, "via_diameter", item)
                sh0 = oracle.resolve_single(comp, "hole_size", item)
                if sd0["opt"] is None or sh0["opt"] is None:
                    rep.setdefault("spans_not_offered", []).append({"class": cname, "span": sid, "kind": sp["kind"],
                                                                    "why": "net class via size unset, no DRU opt"})
                    continue
            imp = o.via(net_item, netname, cu[sp["top"]], cu[sp["bot"]], sp["kind"], span_layers)

            def padstack(rset, hp_list):
                sd = oracle.resolve_single(comp, "via_diameter", dict(item, regions=rset))
                sh = oracle.resolve_single(comp, "hole_size", dict(item, regions=rset))
                dmin, dmax = sd["min"] or 0, sd["max"]
                hmin, hmax = sh["min"] or 0, sh["max"]
                dia = sd["opt"] if sd["opt"] is not None else imp["dia"]
                drill = sh["opt"] if sh["opt"] is not None else imp["drill"]
                hp = common(hp_list or [])
                if hp is not None and (sp["kind"] != "through" or rset):
                    hd, hh = hp
                    if hd >= dmin and (dmax is None or hd <= dmax) and hh >= hmin and (hmax is None or hh <= hmax):
                        dia, drill = hd, hh
                dia, drill = max(dia, dmin), max(drill, hmin)
                if dmax is not None:
                    dia = min(dia, dmax)
                if hmax is not None:
                    drill = min(drill, hmax)
                return even_up(dia), even_up(drill), (sd["rules"], sh["rules"])

            dia, drill, why = padstack(set(), hp_span.get(sid))
            vrows.append({"cls": ci, "sid": sid, "rid": 0, "dia": dia, "drill": drill, "clr": imp["clr"],
                          "hclr": hclr_board, "h2h": h2h_board, "eclr": eclr})
            oracle_rep.append({"class": cname, "span": sid, "via": [dia, drill, imp["clr"]], "rules": why})
            for rid in v_regions:
                d2, h2, why2 = padstack({rid}, hp_span_region.get((sid, rid)))
                if (d2, h2) != (dia, drill):
                    vrows.append({"cls": ci, "sid": sid, "rid": rid, "dia": d2, "drill": h2, "clr": imp["clr"],
                                  "hclr": hclr_board, "h2h": h2h_board, "eclr": eclr})
    for p in profiles_m:
        p.pop("_layer0", None)
    if forbidden:
        rep["spans_forbidden"] = forbidden
        warn("%d (class, span) pairs forbidden by disallow rules (no VIARULE)" % len(forbidden))
    return any_neck


def net_constraints(hr, net_names, net_cls, pads_m, fps_m):
    """Per-net table of the rules the checker does not use (length, skew, diff_pair_gap,
    diff_pair_uncoupled, via_count, ...): for every net, the rule items that match it in file order
    (KiCad: the last one wins), fromTo resolved against the net's pads ('REF-PAD' patterns)."""
    import oracle
    types = ("length", "skew", "diff_pair_gap", "diff_pair_uncoupled", "via_count")
    pads_of = {}
    for p in pads_m:
        if p["net"] > 0:
            pads_of.setdefault(p["net"], []).append("%s-%s" % (fps_m[p["fp"]]["ref"], p["num"]))
    rules_out = []
    nets_out = {}
    ncls = len(hr.classes["names"])
    for src, it in enumerate(hr.rs.items):
        c = it["c"]
        if c["type"] not in types:
            continue
        rec = hr.compiled[src]
        rules_out.append({"src": src, "rule": rec["rule"], "type": c["type"], "min": c["min"], "opt": c["opt"],
                          "max": c["max"], "args": c["args"], "layers": rec["layers"], "fromto": rec["fromto"],
                          "severity": rec["severity"], "cond": rec["cond"]})
        f = it["formula"]
        # per-net (not per-class) evaluation when the value can differ inside a rule class
        has_ft = rec["fromto"] is not None or any(a[0] == "CP" for a in oracle.formula_atoms(f))
        per_class = {}
        for i in range(1, len(net_names)):
            ci = net_cls[i]
            if not has_ft and ci in per_class:
                v = per_class[ci]
            else:
                def val(atom, i=i):
                    if atom[0] in oracle.NET_ATOMS:
                        return hr.ni.atom(i, atom)
                    if atom[0] == "FT":
                        pr = pads_of.get(i, [])
                        return (any(oracle.kicad_str_eq(x, atom[2]) for x in pr) and
                                any(oracle.kicad_str_eq(x, atom[3]) for x in pr))
                    if atom[0] == "CP" and c["type"] in ("length", "skew"):
                        # KiCad evaluates length/skew rules on single items: isCoupledDiffPair is
                        # then true for any net whose name matches the diff-pair suffix rule
                        return oracle.match_dp_suffix(net_names[i])[0] != 0
                    return None
                v = oracle.formula_eval(f, val)
                if not has_ft:
                    per_class[ci] = v
            if v is False:
                continue
            d = nets_out.setdefault(net_names[i], {})
            d.setdefault(c["type"], []).append({"src": src, "certain": v is True})
    for name, d in nets_out.items():
        for typ, lst in d.items():
            win = [x for x in lst if x["certain"]]
            d[typ] = {"matches": lst, "winner": win[-1]["src"] if win else None}
    return {"rules": rules_out, "nets": nets_out, "classes": ncls,
            "note": "per net and type: rule items (src = index in rules) whose condition holds for the net "
                    "(certain) or depends on item position (not certain), file order; KiCad uses the last match."}


# ----------------------------------------------------------------------------------------------
# the KiCad side

def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _toplevel_spans(text):
    """(start, end, head word) of each depth-1 s-expression of a KiCad file (strings with \\ escapes skipped)."""
    out = []
    depth, i, n, start = 0, 0, len(text), None
    while i < n:
        ch = text[i]
        if ch == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif ch == "(":
            depth += 1
            if depth == 2:
                start = i
        elif ch == ")":
            if depth == 2 and start is not None:
                j = start + 1
                while j < n and text[j] not in " \t\r\n()":
                    j += 1
                out.append((start, i + 1, text[start + 1:j]))
                start = None
            depth -= 1
        i += 1
    return out


def _toplevel_census(path):
    c = {}
    for _, _, w in _toplevel_spans(open(path, encoding="utf-8").read()):
        c[w] = c.get(w, 0) + 1
    return c


def _cut_toplevel(path, words):
    """Remove the depth-1 blocks whose head word is in `words` (with their line's indentation and newline)."""
    text = open(path, encoding="utf-8").read()
    cut = {}
    pieces, pos = [], 0
    for s, e, w in _toplevel_spans(text):
        if w not in words:
            continue
        ls = s
        while ls > 0 and text[ls - 1] in " \t":
            ls -= 1
        le = e
        if le < len(text) and text[le] == "\n":
            le += 1
        pieces.append(text[pos:ls])
        pos = le
        cut[w] = cut.get(w, 0) + 1
    if cut:
        pieces.append(text[pos:])
        with open(path + ".tmp", "w", encoding="utf-8", newline="") as f:
            f.write("".join(pieces))
        os.replace(path + ".tmp", path)
    return cut


NULL_UUID = "00000000-0000-0000-0000-000000000000"
UUID_NS = "6f1d3c2e-8a4b-4c55-9d7e-1b2a3c4d5e6f"  # namespace of the replacement UUIDs (uuid5)


def _xy_(v):
    return (int(v.x), int(v.y))


def _shape_key(pcbnew, g):
    """Content of a PCB_SHAPE / text item: class, layer, shape geometry, width, text."""
    k = [g.GetClass(), int(g.GetLayer())]
    for f in ("GetShape", "GetStart", "GetEnd", "GetArcMid", "GetCenter", "GetBezierC1", "GetBezierC2", "GetWidth",
              "IsFilled", "GetText", "GetTextPos", "GetPosition"):
        try:
            v = getattr(g, f)()
        except Exception:  # noqa: BLE001
            continue
        k.append(_xy_(v) if hasattr(v, "x") else (str(v) if not isinstance(v, (int, bool)) else v))
    try:
        if g.GetShape() == pcbnew.SHAPE_T_POLY:
            k.append(ps_polys(g.GetPolyShape()))
    except Exception:  # noqa: BLE001
        pass
    return k


def _zone_key(z):
    k = [tuple(int(l) for l in z.GetLayerSet().Seq()), str(z.GetNetname()), bool(z.GetIsRuleArea()),
         str(z.GetZoneName())]
    for f in ("GetAssignedPriority", "GetDoNotAllowTracks", "GetDoNotAllowVias", "GetDoNotAllowPads",
              "GetDoNotAllowCopperPour", "GetDoNotAllowFootprints", "GetMinThickness", "GetLocalClearance"):
        try:
            k.append(str(getattr(z, f)()))
        except Exception:  # noqa: BLE001
            pass
    k.append(ps_polys(z.Outline()))
    return k


def _pad_key(p):
    lays = tuple(int(l) for l in p.GetLayerSet().Seq())
    k = [str(p.GetNumber()), str(p.GetNetname()), _xy_(p.GetPosition()), lays]
    for f in ("GetSize", "GetDrillSize", "GetOrientationDegrees", "GetShape", "GetAttribute", "GetRoundRectRadiusRatio",
              "GetOffset"):
        v = None
        for args in ((), (lays[0],) if lays else None):  # KiCad 9 padstacks: some getters take a layer
            if args is None:
                continue
            try:
                v = getattr(p, f)(*args)
                break
            except Exception:  # noqa: BLE001
                continue
        if v is not None:
            k.append(_xy_(v) if hasattr(v, "x") else str(v))
    try:
        k.append(ps_polys(p.GetEffectivePolygon(lays[0]) if lays else p.GetEffectivePolygon()))
    except Exception:  # noqa: BLE001
        pass
    return k


def _item_content_key(pcbnew, kind, it, parent_ref):
    """Content only (never file index or load order): record type, layer set, geometry, net, and the footprint ref
    for items inside a footprint. Every field S0 reads from the item is in it."""
    if kind == "footprint":
        k = [str(it.GetReference()), str(it.GetValue()), str(it.GetFPIDAsString()), int(it.GetLayer()),
             _xy_(it.GetPosition()), str(it.GetOrientationDegrees())]
        k.append(sorted(repr(_pad_key(p)) for p in it.Pads()))
        k.append(sorted(repr(_shape_key(pcbnew, g)) for g in it.GraphicalItems()))
        k.append(sorted(repr(_zone_key(z)) for z in it.Zones()))
    elif kind == "pad":
        k = [parent_ref] + _pad_key(it)
    elif kind in ("fp_item", "drawing"):
        k = [parent_ref] + _shape_key(pcbnew, it)
    elif kind in ("fp_zone", "zone"):
        k = [parent_ref] + _zone_key(it)
    elif kind == "group":
        k = [str(it.GetName()), sorted(str(m.m_Uuid.AsString()) for m in it.GetItems())]
    else:  # tracks, arcs, vias (judge side)
        lays = tuple(int(l) for l in it.GetLayerSet().Seq())
        k = [it.GetClass(), lays, str(it.GetNetname()), _xy_(it.GetStart()), _xy_(it.GetEnd())]
        if it.GetClass() == "PCB_VIA":  # KiCad 9 padstack: a via's width is per layer; GetWidth() raises (H11, H14)
            ws = []
            for l in lays:
                if not pcbnew.IsCopperLayer(l):
                    continue
                try:
                    ws.append((l, int(it.GetWidth(l))))
                except Exception:  # noqa: BLE001
                    ws.append((l, None))
            k.append(ws)
        else:
            k.append(int(it.GetWidth()))
        for f in ("GetMid", "GetDrillValue", "GetViaType"):
            try:
                v = getattr(it, f)()
                k.append(_xy_(v) if hasattr(v, "x") else str(v))
            except Exception:  # noqa: BLE001
                pass
    return "%s|%r" % (kind, k)


def unique_uuids(pcbnew, b, legacy=False):
    """S0 order channel (G's H15 leak arms, coordinator 11-14): KiCad sorts items by UUID when it saves and breaks
    ties by item address, so items sharing a UUID (null, or duplicated by the board's author) come out of `strip` in
    an order that moves with whatever else was loaded (H15: 17 null-UUID keepouts permuted by the amount of human
    copper). Every item whose UUID is null or shared with another item (all members of the sharing group; walk:
    footprints with their pads, graphics and zones, board graphics, zones, groups, tracks) gets
    uuid5(UUID_NS, sha1(content key) + "|" + k). The content key (_item_content_key) is the record type, layer set,
    geometry, net and, inside a footprint, the footprint's ref: never the file index or the load order. k = 0 for
    the first item with that key in the walk (the source file's order), 1 for the next one with the same key, ...
    The key leaves out some fields S0 reads (a pad's local clearance, for one), so items with one key are not always
    alike in board.pcbr; k still gives them one order on every run, as the walk is the file's order. Groups are keyed
    after their members. Also keeps the fill pass's zone / pad lookup by UUID one-to-one.
    legacy (run_strip on a board file older than LEGACY_FORMAT; S0 determinism 11-22, H17): a UUID KiCad made up at
    load counts as null too. Such a file (KiCad 5) has no UUID for pads or footprint graphics and at most a 32-bit
    tstamp for other items (KiCad holds it as LEGACY_TSTAMP + 8 hex digits); KiCad gives every other item a random UUID
    at each load, and its save orders pads equal in number, position, copper size and shape and layer set, the texts
    of one footprint layer and the dimensions of one layer by UUID alone. H17's HSIC_E1 and WP_Enable1 each hold two
    pads "1" at one place on one net, one with a local clearance of 0.0508 mm and one without: two box runs of S0
    wrote their CU P records with the clearances 106680 / 50800 swapped. Counted under "legacy_load_uuids" as well as
    under their kinds. -> {kind: items given a new UUID}."""
    import hashlib as _hl
    import uuid as _uuid
    ns = _uuid.UUID(UUID_NS)
    fixed = {}

    def items():
        for fp in b.GetFootprints():
            ref = str(fp.GetReference())
            yield "footprint", fp, ""
            for p in fp.Pads():
                yield "pad", p, ref
            for g in fp.GraphicalItems():
                yield "fp_item", g, ref
            for z in fp.Zones():
                yield "fp_zone", z, ref
        for d in b.GetDrawings():
            yield "drawing", d, ""
        for z in b.Zones():
            yield "zone", z, ""
        for t in b.GetTracks():
            yield "track", t, ""
        try:
            for g in b.Groups():
                yield "group", g, ""
        except Exception:  # noqa: BLE001
            pass

    walk = list(items())
    count = {}
    for _kind, it, _ref in walk:
        u = str(it.m_Uuid.AsString())
        count[u] = count.get(u, 0) + 1

    def keeps(u):  # the item keeps its UUID: unique, not null, and (legacy file) one the file holds
        return count.get(u, 0) == 1 and u != NULL_UUID and not (legacy and not u.startswith(LEGACY_TSTAMP))

    taken = {u for u in count if keeps(u)}
    nth = {}
    for kind, it, ref in walk:
        u = str(it.m_Uuid.AsString())
        if keeps(u):
            continue
        if count.get(u, 0) == 1 and u != NULL_UUID:
            fixed["legacy_load_uuids"] = fixed.get("legacy_load_uuids", 0) + 1
        h = _hl.sha1(_item_content_key(pcbnew, kind, it, ref).encode("utf-8")).hexdigest()
        k = nth.get(h, 0)
        new = str(_uuid.uuid5(ns, "%s|%d" % (h, k)))
        while new in taken:
            k += 1
            new = str(_uuid.uuid5(ns, "%s|%d" % (h, k)))
        if nth.get(h):
            fixed["identical_" + kind] = fixed.get("identical_" + kind, 0) + 1
        nth[h] = k + 1
        it.m_Uuid.Clone(pcbnew.KIID(new))
        taken.add(new)
        fixed[kind] = fixed.get(kind, 0) + 1
    return fixed


# S0 determinism 11-22 (unique_uuids' legacy rule): KiCad 9 holds a KiCad 5 tstamp (32 bits) as this prefix + 8 hex
# digits (KIID's legacy form); board files whose format version is below LEGACY_FORMAT (KiCad 5 writes 20171130) hold
# no other UUIDs
LEGACY_TSTAMP = "00000000-0000-0000-0000-0000"
LEGACY_FORMAT = 20200000


def board_file_version(pcb):
    """The format version (`(version N)`) in a .kicad_pcb file's header; None when the file or the field cannot be
    read (then strip treats the board as a current-format one, as before)."""
    import re
    try:
        with open(pcb, encoding="utf-8", errors="replace") as f:
            head = f.read(4096)
    except OSError:
        return None
    m = re.search(r"\(version\s+(\d+)\)", head)
    return int(m.group(1)) if m else None


def run_strip(pcb, outdir, dru=None):
    """The strip step (leak guard): the human board without its routing, as the only S0 input of routing.
    Removes tracks, arcs, vias, tuning-pattern generators and teardrop zones, clears every zone fill (outlines,
    keepouts, footprints, pads, outline, graphics, net classes and the board's own rules stay) and writes
    <outdir>\\input.kicad_pcb, input.kicad_pro (DRC exclusions dropped: they name the human's items) and
    input.kicad_dru (the --dru file, else the board's own). Prints the removed counts (judge-side information:
    the pipeline logs them; nothing is written next to the input). PCBR_S0_OWNRULES=1 on a board with no .kicad_pro
    of its own: also <outdir>\\_ownrules_strip\\ (ownrules_keep, the director's remedy (a) 11-20)."""
    import kquiet  # noqa: F401  (must precede pcbnew: no modal wx dialogs)
    import pcbnew
    os.makedirs(outdir, exist_ok=True)
    stem = os.path.splitext(pcb)[0]
    b = pcbnew.LoadBoard(pcb)
    removed = board_copper(pcbnew, b)
    gone = []
    try:
        for g in list(b.Groups()):  # detach routing items from groups before they leave the board
            try:
                for it in list(g.GetItems()):
                    if it.Type() in (pcbnew.PCB_TRACE_T, pcbnew.PCB_ARC_T, pcbnew.PCB_VIA_T):
                        g.RemoveItem(it)
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    tracks = list(b.GetTracks())
    gone.extend(tracks)
    for t in tracks:
        b.Remove(t)
    # tuning-pattern generators: KiCad 9 python returns them as bare SwigPyObjects (no PCB_GENERATOR wrapper), so
    # b.Remove() cannot take them; their top-level `(generated ...)` blocks are cut from the saved file below
    tds = []
    for z in list(b.Zones()):
        try:
            if z.IsTeardropArea():
                tds.append(z)
        except Exception:  # noqa: BLE001
            pass
    gone.extend(tds)
    for z in tds:
        b.Remove(z)
    _KEEP_ALIVE.extend(gone)
    # after the routing items are gone, so the replacement UUIDs cannot depend on the human copper; on a KiCad 5 file
    # also the UUIDs KiCad made up at this load (S0 determinism 11-22: unique_uuids' legacy rule)
    ver = board_file_version(pcb)
    removed["uuids_replaced"] = unique_uuids(pcbnew, b, legacy=ver is not None and ver < LEGACY_FORMAT)
    zones = list(b.Zones())
    for fp in b.GetFootprints():
        zones.extend(list(fp.Zones()))
    nf = 0
    for z in zones:
        try:
            if z.IsFilled():
                nf += 1
        except Exception:  # noqa: BLE001
            pass
        z.UnFill()
    removed["zone_fills"] = nf
    left = board_copper(pcbnew, b)
    left.pop("generators", None)
    if any(left.values()):
        raise LeakError("strip left routing copper: %r" % (left,))
    out_pcb = os.path.join(outdir, STRIP_STEM + ".kicad_pcb")
    pcbnew.SaveBoard(out_pcb, b)
    # (KiCad 9 drops a generator whose member tracks are gone when it saves; any left is cut here)
    removed["generators_cut_from_file"] = _cut_toplevel(out_pcb, ("generated",)).get("generated", 0)
    census = _toplevel_census(out_pcb)
    bad = {k: census.get(k, 0) for k in ("segment", "arc", "via", "generated") if census.get(k)}
    if bad:
        raise LeakError("strip: top-level routing items left in %s: %r" % (out_pcb, bad))
    # PCBR_S0_OWNRULES=1 (remedy (a), the director 11-20): on a board with no .kicad_pro of its own, the project file
    # KiCad has just written beside the stripped board is kept (exclusions emptied) before it is removed below
    kept = ownrules_keep(outdir, out_pcb) if ownrules_on() and not os.path.exists(stem + ".kicad_pro") else None
    for ext in (".kicad_prl", ".kicad_pro", ".kicad_dru"):
        p_ = os.path.join(outdir, STRIP_STEM + ext)
        if os.path.exists(p_):
            os.remove(p_)
    dropped = 0
    if os.path.exists(stem + ".kicad_pro"):
        pro = json.load(open(stem + ".kicad_pro", encoding="utf-8"))
        ds_ = pro.get("board", {}).get("design_settings", {})
        if "drc_exclusions" in ds_:
            dropped = len(ds_.get("drc_exclusions") or [])
            ds_["drc_exclusions"] = []
        with open(os.path.join(outdir, STRIP_STEM + ".kicad_pro"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(pro, f, indent=2)
            f.write("\n")
    src_dru = dru or (stem + ".kicad_dru")
    if os.path.exists(src_dru):
        shutil.copyfile(src_dru, os.path.join(outdir, STRIP_STEM + ".kicad_dru"))
    removed["drc_exclusions"] = dropped
    msg = {"strip": out_pcb, "removed": removed,
           "sha256": {STRIP_STEM + e: _sha256(os.path.join(outdir, STRIP_STEM + e))
                      for e in (".kicad_pcb", ".kicad_pro", ".kicad_dru")
                      if os.path.exists(os.path.join(outdir, STRIP_STEM + e))}}
    if kept is not None:
        msg["ownrules_kept"] = kept
    print(json.dumps(msg))
    return 0


def board_spans(pcbnew, b, cu, pro, warn):
    """Interim, leak-free baseline (coordinator 11-14): the via spans the board's own settings offer, never the
    spans the human used.
    - through: always;
    - KiCad 9 layer-pair presets (.kicad_pro board.layer_pairs, enabled entries): one span each; two adjacent copper
      layers make a micro span, others blind (an outer layer in it) or buried;
    - the project's allow_blind_buried_vias / allow_microvias (pre-KiCad-7 board-setup permissions, still in the
      file; KiCad 9 has no such setting) only forbid: false drops the spans of that kind (an adjacent pair whose
      micro span is forbidden stays as a blind / buried span when those are not);
    - a permission without layer pairs offers nothing; recorded (spans_permitted_without_pairs), a question for
      Fable (design\\FABLE_QUEUE.md).
    Returns (span_list, notes)."""
    nl = len(cu)
    lidx = {int(l): i for i, l in enumerate(cu)}
    spans = [{"top": 0, "bot": nl - 1, "kind": "through"}]
    rules = (pro or {}).get("board", {}).get("design_settings", {}).get("rules", {}) or {}
    allow_bb = rules.get("allow_blind_buried_vias")
    allow_mu = rules.get("allow_microvias")
    notes = {"allow_blind_buried_vias": allow_bb, "allow_microvias": allow_mu, "layer_pairs": [], "dropped": []}
    seen = {(0, nl - 1)}
    for lp in ((pro or {}).get("board", {}).get("layer_pairs") or []):
        try:
            t_, b_ = lidx.get(int(lp.get("topLayer"))), lidx.get(int(lp.get("bottomLayer")))
        except (TypeError, ValueError):
            continue
        notes["layer_pairs"].append([lp.get("topLayer"), lp.get("bottomLayer"), lp.get("enabled", True)])
        if t_ is None or b_ is None or t_ == b_ or not lp.get("enabled", True):
            continue
        top, bot = min(t_, b_), max(t_, b_)
        if (top, bot) in seen:
            continue
        outer = top == 0 or bot == nl - 1
        kind = "micro" if bot == top + 1 and allow_mu is not False else ("blind" if outer else "buried")
        if kind != "micro" and allow_bb is False:
            notes["dropped"].append([top, bot, kind, "allow_blind_buried_vias false"])
            continue
        seen.add((top, bot))
        spans.append({"top": top, "bot": bot, "kind": kind})
    if not notes["layer_pairs"] and nl > 2 and (allow_bb or allow_mu):
        notes["spans_permitted_without_pairs"] = [k for k, v in (("blind/buried", allow_bb), ("micro", allow_mu)) if v]
        warn("board permits %s vias but defines no layer pairs: only through spans offered (interim, leak-free "
             "baseline)" % "/".join(notes["spans_permitted_without_pairs"]))
    rest = sorted(spans[1:], key=lambda s: (s["top"], s["bot"], s["kind"]))
    return [spans[0]] + rest, notes


def class_via_defined(o, netname, kind):
    """Interim, leak-free baseline: a blind / buried / micro span is offered to a class only where the board defines
    its padstack, i.e. the class's (effective net class) via diameter and drill (blind / buried) or micro-via
    diameter and drill (micro) are > 0; hard boards also accept a DRU via_diameter + hole_size opt (hard_rows).
    Through is always offered (Oracle.via: net class, DRU window, board minimums)."""
    if kind == "through":
        return True
    try:
        nc = o.netclass(netname)
        if kind == "micro":
            return int(nc.GetuViaDiameter()) > 0 and int(nc.GetuViaDrill()) > 0
        return int(nc.GetViaDiameter()) > 0 and int(nc.GetViaDrill()) > 0
    except Exception:  # noqa: BLE001
        return False


# -- PCBR_S0_OWNRULES (the director's ruling 11-20: design rules are user input, not copper; default off) --------------
# Off (unset, or any value but "1"): nothing below runs and router S0 is byte-identical to d5eef2f's.
# On, router S0 only (`one` without PCBR_HUMAN_REF=1; `ref` never reads the switch): S0 routes by the rules it is judged
# by. A stripped input with a <stem>.kicad_pro of its own (strip writes the board's own .kicad_pro beside it) loads that
# file, as before ("board .kicad_pro"). A stripped input with none (the seven KiCad 5 boards H14 H15 H16 H17 H18 H22
# H24): strip's SaveBoard writes their setup and net classes into the .kicad_pro beside input.kicad_pcb, the board's
# own rule text stored another way, with no copper in it (the director's ruling on the seven, 11-20, remedy (a)). Strip
# keeps that file through harness/kpro.py project_text (drc_exclusions emptied, nothing else changed) as
# <strip outdir>\_ownrules_strip\strip_saved.kicad_pro with strip_saved.json (its sha256 and the stripped board's), then
# removes KiCad's file as before; no switch-off step reads the folder (it exists only with the switch on). `one` stages
# the kept file, checked to be strip's save of this very input (the recorded sha256s; the input has no top-level
# segment / arc / via / generated block), as <outdir>\_ownrules\s0_own.kicad_pro. Without a kept file (an input strip
# did not make with the switch on): the project file harness/ownpro.py kicad_write_own makes of the stripped input, in
# this process, then project_text ("derived": KiCad's defaults on the seven; the gate fails it). Never the original
# board (the director's tightening, 11-20). The file is staged as the board's project file: the load copy, bare.kicad_pro
# (pass 2 and the router side's later KiCad loads) and every project read of this process use it; the board's own
# .kicad_dru is used as before. Nothing under a judge dir or pins/ is opened. ingest_report.json gains `own_rules`: the
# source, the staged file's sha256 and the values KiCad compiled from it (board minimums, every net class, the class of
# every net). py\ownrules_check.py, a gate run before an arm (never from a run), compares them with the pin's
# own.kicad_pro (the judge's project file on a board with its own) item by item and exits non-zero on any mismatch.
OWNRULES_ENV = "PCBR_S0_OWNRULES"
OWNRULES_DIR = "_ownrules"                  # <outdir>\_ownrules\: this step's folder, made fresh on every run
OWNRULES_PRO = "s0_own.kicad_pro"           # kpro.project_text of KiCad's write: the project file S0 loads
OWNRULES_RAW = "kicad_written.kicad_pro"    # kicad_write_own's ref.kicad_pro, KiCad 9.0.8's bytes as written
OWNRULES_SRC_BOARD = "board .kicad_pro"
OWNRULES_SRC_DERIVED = "derived: kicad_write_own + kpro.project_text"
OWNRULES_SRC_STRIP = "strip: KiCad's save of the stripped board + kpro.project_text"
OWNRULES_KEEP_DIR = "_ownrules_strip"       # <strip outdir>\_ownrules_strip\: strip's kept file (switch on only)
OWNRULES_KEPT = "strip_saved.kicad_pro"     # kpro.project_text of the .kicad_pro KiCad wrote beside the stripped board
OWNRULES_KEPT_REC = "strip_saved.json"      # its record: sha256s (KiCad's bytes, the kept file, the stripped board)
OWNRULES_COPPER_WORDS = ("segment", "arc", "via", "generated")   # routing copper at the top level of a .kicad_pcb


def ownrules_on(env=None):
    """PCBR_S0_OWNRULES=1 (the director's ruling 11-20); unset or any other value: off."""
    return (os.environ if env is None else env).get(OWNRULES_ENV, "").strip() == "1"


def _copper_refuse(pcb, what):
    census = _toplevel_census(pcb)
    bad = {w: census[w] for w in OWNRULES_COPPER_WORDS if census.get(w)}
    if bad:
        raise LeakError("%s holds routing copper %r: PCBR_S0_OWNRULES %s" % (os.path.basename(pcb), bad, what))


def ownrules_keep(outdir, out_pcb, kp=None):
    """strip under PCBR_S0_OWNRULES=1 on a board with no .kicad_pro of its own (remedy (a), the director 11-20): the
    .kicad_pro KiCad wrote beside the stripped board when strip saved it (<outdir>\\input.kicad_pro) through
    harness/kpro.py project_text (drc_exclusions emptied: they carry coordinates and UUIDs; nothing else changed),
    kept as <outdir>\\_ownrules_strip\\strip_saved.kicad_pro, made fresh, with strip_saved.json. Called after the
    stripped board's census and before strip removes KiCad's file; KiCad's own bytes are not kept. RuntimeError when
    KiCad wrote no project file. `kp`: the kpro module (tests).
    -> {source, kept_file, pro_sha256, kicad_written_sha256, input_sha256, exclusions_emptied}"""
    import hashlib
    if kp is None:
        import kpro as kp
    src = os.path.join(outdir, STRIP_STEM + ".kicad_pro")
    if not os.path.isfile(src):
        raise RuntimeError("strip (PCBR_S0_OWNRULES): KiCad wrote no %s beside the stripped board" % os.path.basename(src))
    _copper_refuse(out_pcb, "keeps only the project file of the board strip has stripped of copper")
    with open(src, "rb") as f:
        data = f.read()
    text, n = kp.project_text(data)
    kd = os.path.join(outdir, OWNRULES_KEEP_DIR)
    if os.path.isdir(kd):
        shutil.rmtree(kd)   # this step's own folder from an earlier strip: kept fresh every time
    os.makedirs(kd)
    pro = os.path.join(kd, OWNRULES_KEPT)
    with open(pro + ".tmp", "wb") as f:
        f.write(text)
    os.replace(pro + ".tmp", pro)
    rec = {"source": OWNRULES_SRC_STRIP, "kept_file": OWNRULES_KEEP_DIR + "/" + OWNRULES_KEPT,
           "pro_sha256": _sha256(pro), "kicad_written_sha256": hashlib.sha256(data).hexdigest(),
           "input_sha256": _sha256(out_pcb), "exclusions_emptied": n}
    with open(os.path.join(kd, OWNRULES_KEPT_REC), "w", encoding="utf-8", newline="\n") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    return rec


def stage_kept_project(pcb, outdir, kp=None):
    """`one` under PCBR_S0_OWNRULES=1, an input with no .kicad_pro and strip's kept file beside it
    (<input dir>\\_ownrules_strip\\): LeakError unless the record names this input (its sha256) and the kept file is
    the one strip wrote (its sha256), or when the input holds routing copper; then project_text of the kept file
    (strip emptied the exclusions: 0 here) staged as <outdir>\\_ownrules\\s0_own.kicad_pro, made fresh.
    -> {source, pro, pro_file, pro_sha256, kept_file, kept_sha256, kicad_written_sha256, input_sha256,
        exclusions_emptied (strip's), exclusions_emptied_here}"""
    if kp is None:
        import kpro as kp
    kd = os.path.join(os.path.dirname(os.path.abspath(pcb)), OWNRULES_KEEP_DIR)
    kept, recp = os.path.join(kd, OWNRULES_KEPT), os.path.join(kd, OWNRULES_KEPT_REC)
    try:
        rec = json.load(open(recp, encoding="utf-8"))
    except (OSError, ValueError) as ex:
        raise LeakError("PCBR_S0_OWNRULES: strip's record %s unreadable (%r)" % (OWNRULES_KEPT_REC, ex))
    if rec.get("input_sha256") != _sha256(pcb):
        raise LeakError("PCBR_S0_OWNRULES: %s is not strip's save of this input (the stripped board's sha256 differs)"
                        % OWNRULES_KEPT)
    if rec.get("pro_sha256") != _sha256(kept):
        raise LeakError("PCBR_S0_OWNRULES: %s changed since strip kept it" % OWNRULES_KEPT)
    _copper_refuse(pcb, "stages only the project file of the board strip has stripped of copper")
    with open(kept, "rb") as f:
        data = f.read()
    text, n = kp.project_text(data)
    od = os.path.join(outdir, OWNRULES_DIR)
    if os.path.isdir(od):
        shutil.rmtree(od)   # this step's own folder from an earlier run
    os.makedirs(od)
    pro = os.path.join(od, OWNRULES_PRO)
    with open(pro + ".tmp", "wb") as f:
        f.write(text)
    os.replace(pro + ".tmp", pro)
    return {"source": OWNRULES_SRC_STRIP, "pro": pro, "pro_file": OWNRULES_DIR + "/" + OWNRULES_PRO,
            "pro_sha256": _sha256(pro), "kept_file": OWNRULES_KEEP_DIR + "/" + OWNRULES_KEPT,
            "kept_sha256": rec.get("pro_sha256"), "kicad_written_sha256": rec.get("kicad_written_sha256"),
            "input_sha256": rec.get("input_sha256"), "exclusions_emptied": rec.get("exclusions_emptied"),
            "exclusions_emptied_here": n}


def derive_own_project(pcb, outdir, kp=None):
    """PCBR_S0_OWNRULES on a stripped input with no .kicad_pro (KiCad's Python, pcbnew imported by the caller): the
    project file of `pcb` made by harness/ownpro.py kicad_write_own in the fresh folder <outdir>\\_ownrules\\derive,
    then harness/kpro.py project_text, written as <outdir>\\_ownrules\\s0_own.kicad_pro. KiCad's own write is kept as
    kicad_written.kicad_pro; the folder's copy of the input (ref.kicad_pcb) and KiCad's .kicad_prl are removed after.
    LeakError, before any load, when `pcb` holds routing copper (a top-level segment, arc, via or generated block): the
    only input of the derivation is the board strip has stripped of copper. `kp`: the kpro module (tests).
    -> {source, pro, pro_sha256, kicad_written_sha256, input_sha256, kicad_version, exclusions_emptied}"""
    if kp is None:
        import kpro as kp
    census = _toplevel_census(pcb)
    bad = {w: census[w] for w in OWNRULES_COPPER_WORDS if census.get(w)}
    if bad:
        raise LeakError("%s holds routing copper %r: PCBR_S0_OWNRULES derives the project file only from the board strip "
                        "has stripped of copper" % (os.path.basename(pcb), bad))
    od = os.path.join(outdir, OWNRULES_DIR)
    if os.path.isdir(od):
        shutil.rmtree(od)   # this step's own folder from an earlier run: the derivation is made fresh every time
    os.makedirs(od)
    work = os.path.join(od, "derive")   # kicad_write_own's fresh folder
    info = kp.kicad_write_own(pcb, work)
    raw = os.path.join(od, OWNRULES_RAW)
    os.replace(info["ref_kicad_pro"], raw)
    with open(raw, "rb") as f:
        data = f.read()
    text, n = kp.project_text(data)
    pro = os.path.join(od, OWNRULES_PRO)
    with open(pro + ".tmp", "wb") as f:
        f.write(text)
    os.replace(pro + ".tmp", pro)
    shutil.rmtree(work, ignore_errors=True)
    return {"source": OWNRULES_SRC_DERIVED, "pro": pro, "pro_file": OWNRULES_DIR + "/" + OWNRULES_PRO,
            "pro_sha256": _sha256(pro), "kicad_written_sha256": _sha256(raw), "input_sha256": _sha256(pcb),
            "kicad_version": info.get("kicad_version"), "exclusions_emptied": n}


def ownrules_stage(pcb, outdir, pro_path, href, kp=None, derive=None, stage_kept=None):
    """The project file router S0 loads under PCBR_S0_OWNRULES=1. -> (own_rules block, pro_path).
    PCBR_HUMAN_REF=1 (the input is the human board): not applied, pro_path unchanged. The board's own .kicad_pro
    (pro_path exists): kept ("board .kicad_pro"). None: strip's kept file when there is one (stage_kept_project,
    the director's remedy (a)), else derived from the stripped input (derive_own_project)."""
    if kp is None:
        import kpro as kp
    blk = {"switch": True, "ruling": "the director 11-20: design rules are user input, not copper"}
    if href:
        blk.update(applied=False, source=None,
                   why="PCBR_HUMAN_REF=1: the input is the human board; the project file is derived only from the board "
                       "strip has stripped of copper")
        return blk, pro_path
    if os.path.exists(pro_path):
        blk.update(applied=True, source=OWNRULES_SRC_BOARD, pro_file=os.path.basename(pro_path),
                   source_sha256=_sha256(pro_path), pro_sha256=kp.function_sha256(pro_path))
        return blk, pro_path
    kd = os.path.join(os.path.dirname(os.path.abspath(pcb)), OWNRULES_KEEP_DIR)
    if os.path.exists(os.path.join(kd, OWNRULES_KEPT)) or os.path.exists(os.path.join(kd, OWNRULES_KEPT_REC)):
        d = (stage_kept or stage_kept_project)(pcb, outdir, kp)
    else:
        d = (derive or derive_own_project)(pcb, outdir, kp)
    pro = d.pop("pro")
    blk.update(applied=True, **d)
    return blk, pro


_OWN_CLASS_GETTERS = (("clearance", "GetClearance"), ("track_width", "GetTrackWidth"),
                      ("via_diameter", "GetViaDiameter"), ("via_drill", "GetViaDrill"),
                      ("microvia_diameter", "GetuViaDiameter"), ("microvia_drill", "GetuViaDrill"),
                      ("diff_pair_width", "GetDiffPairWidth"), ("diff_pair_gap", "GetDiffPairGap"))
_OWN_BOARD_ATTRS = (("min_clearance", "m_MinClearance"), ("min_track_width", "m_TrackMinWidth"),
                    ("min_via_diameter", "m_ViasMinSize"), ("min_through_drill", "m_MinThroughDrill"),
                    ("min_via_annular_width", "m_ViasMinAnnularWidth"), ("min_hole_clearance", "m_HoleClearance"),
                    ("min_hole_to_hole", "m_HoleToHoleMin"), ("min_copper_edge_clearance", "m_CopperEdgeClearance"),
                    ("min_microvia_diameter", "m_MicroViasMinSize"), ("min_microvia_drill", "m_MicroViasMinDrill"))


def _own_class_values(nc):
    out = {"name": str(nc.GetName())}
    for k, g in _OWN_CLASS_GETTERS:
        try:
            out[k] = int(getattr(nc, g)())
        except Exception:  # noqa: BLE001  (a value KiCad does not give)
            out[k] = None
    return out


def own_rules_values(o, ds, pro_json, class_names, rep_net, net_names):
    """The values KiCad compiled from the project file S0 loaded (nm): board minimums (BOARD_DESIGN_SETTINGS), every
    net class the file defines (Default first, then the file's order), S0's classes (each by its representative net's
    effective class) and the effective class of every net."""
    board = {}
    for k, a in _OWN_BOARD_ATTRS:
        try:
            board[k] = int(getattr(ds, a))
        except Exception:  # noqa: BLE001
            board[k] = None
    ns = ds.m_NetSettings
    classes = {"Default": _own_class_values(ns.GetDefaultNetclass())}
    for c in ((pro_json or {}).get("net_settings") or {}).get("classes") or []:
        name = str(c.get("name"))
        if name in classes:
            continue
        try:
            nc = ns.GetNetClassByName(name)
        except Exception as ex:  # noqa: BLE001
            classes[name] = {"name": None, "error": repr(ex)[:200]}
            continue
        classes[name] = _own_class_values(nc)
    s0_classes = {}
    for ci, cname in enumerate(class_names):
        rn = rep_net.get(ci, (None, ""))[1]
        try:
            nc = o.netclass(rn) if rn else ns.GetDefaultNetclass()
            s0_classes[cname] = dict(_own_class_values(nc), rep_net=rn or None)
        except Exception as ex:  # noqa: BLE001
            s0_classes[cname] = {"rep_net": rn or None, "error": repr(ex)[:200]}
    net_nc = {}
    for i in range(1, len(net_names)):
        try:
            net_nc[net_names[i]] = str(o.netclass(net_names[i]).GetName())
        except Exception:  # noqa: BLE001
            net_nc[net_names[i]] = None
    return {"units": "nm", "board": board, "classes": classes, "s0_classes": s0_classes, "net_netclass": net_nc}


def run_one(pcb, outdir, bid=None, dru_override=None, judge=False, orig_sha=None):
    """Router S0 (judge=False) or the judge side (`ref`, judge=True); see the module docstring."""
    kicad_threads = kicad_one_thread()  # before pcbnew (S0 determinism)
    import kquiet  # noqa: F401  (must precede pcbnew: no modal wx dialogs)
    import pcbnew
    import kboard
    from oracle import Oracle, ceil_half, even_up, UNBOUNDED

    t0 = time.time()
    NECK_TOL_DROPPED.clear()
    # href: every human-derived input on (the judge side always; router S0 only under PCBR_HUMAN_REF=1, for
    # measurement). Without it this is the leak-free router S0: its input must be the stripped board.
    href = judge or human_ref()
    if not href:
        try:
            check_router_call(sys.argv[1:], os.environ, own=[pcb])
        except LeakError as ex:
            sys.stderr.write("S0 leak guard: %s\n" % ex)
            return 3
    os.makedirs(outdir, exist_ok=True)
    rep = {"id": bid, "pcb": pcb if href else os.path.basename(pcb), "warnings": [], "counts": {},
           "human_ref": href, "judge_side": judge, "kicad_threads": kicad_threads}
    warn = rep["warnings"].append
    cnt = rep["counts"]

    def bump(k, n=1):
        cnt[k] = cnt.get(k, 0) + n

    stem = os.path.splitext(pcb)[0]
    dru = dru_override or (stem + ".kicad_dru")
    dru_text = open(dru, encoding="utf-8", errors="replace").read() if os.path.exists(dru) else ""
    # The one project file this process reads and loads beside its board. Router S0 (`one`): <stem>.kicad_pro, as
    # before (strip's input.kicad_pro; the router's inputs do not change with this rule). The judge side (`ref`): the
    # board's own, kpro.own_project: <stem>.kicad_pro, else the judge dir's pinned own.kicad_pro, the one KiCad 9.0.8
    # wrote on its first load of the original (RULES_GAPS.md 11-16 16:5x, reading (iii)); neither: NoOwnProject.
    import kpro
    pro_path = kpro.own_project(pcb, outdir) if judge else stem + ".kicad_pro"
    # PCBR_S0_OWNRULES=1 (router S0 only; the director's ruling 11-20): a stripped input with no .kicad_pro of its own
    # loads the project file strip kept of KiCad's save of the stripped board (ownrules_stage); off: not read, nothing
    # changes
    own_rules = None
    if not judge and ownrules_on():
        t_own = time.time()
        try:
            own_rules, pro_path = ownrules_stage(pcb, outdir, pro_path, href, kpro)
        except LeakError as ex:
            sys.stderr.write("S0 leak guard: %s\n" % ex)
            return 3
        own_rules["derive_s"] = round(time.time() - t_own, 2)

    def copy_project(newstem, where=outdir):
        # MERGED.md Q1 1.2 / 1.3 (judge repo harness\kpro.py, the one project-file function): the .kicad_pro with
        # board.design_settings.drc_exclusions emptied (a byte copy when the list is empty); the rule file in force
        # (the board's own, or --dru) byte for byte, and a stale copy removed when there is none
        kpro.write_project(pro_path, os.path.join(where, newstem + ".kicad_pro"))
        kpro.copy_rule_file(dru if dru_text else None, os.path.join(where, newstem + ".kicad_dru"))

    if href:  # judge-side copy of the human board (calibration, human DRC)
        shutil.copyfile(pcb, os.path.join(outdir, "ref.kicad_pcb"))
        copy_project("ref")
    try:
        pro_json = json.load(open(pro_path, encoding="utf-8")) if os.path.exists(pro_path) else {}
    except Exception as ex:  # noqa: BLE001
        pro_json = {}
        warn("unreadable .kicad_pro: %r" % (ex,))
    rep["rule_file"] = dru if dru_text else None
    rep["custom_rules"] = "(rule" in dru_text
    # hard boards (M0b): custom rules are compiled into CRULE/CTERM; every value KiCad's engine gives
    # (oracle rows, pad/zone clearances) must then be KiCad's IMPLICIT value, so this pass loads a
    # copy of the board without its .kicad_dru; `ingest.py fill` (second KiCad process) loads the bare
    # board with the rules for the zone fill and checks the compiled table against the engine.
    hard = rep["custom_rules"]
    # MERGED.md Q1 1.3: this process loads a copy of the board beside the one function's project file, never the
    # original in place: hard boards a copy without its .kicad_dru (as before), every other board a copy with the
    # board's own .kicad_dru byte for byte (what a load in place read)
    if hard:
        nod = os.path.join(outdir, "_nodru")
        os.makedirs(nod, exist_ok=True)
        load_path = os.path.join(nod, "ref.kicad_pcb")
        shutil.copyfile(pcb, load_path)
        kpro.write_project(pro_path, os.path.join(nod, "ref.kicad_pro"))
        for ext in (".kicad_dru", ".kicad_prl"):
            if os.path.exists(os.path.join(nod, "ref" + ext)):
                os.remove(os.path.join(nod, "ref" + ext))
    else:
        lod = os.path.join(outdir, "_load")
        os.makedirs(lod, exist_ok=True)
        load_path = os.path.join(lod, "load.kicad_pcb")
        shutil.copyfile(pcb, load_path)
        kpro.write_project(pro_path, os.path.join(lod, "load.kicad_pro"))
        kpro.copy_rule_file(stem + ".kicad_dru", os.path.join(lod, "load.kicad_dru"))
        if os.path.exists(os.path.join(lod, "load.kicad_prl")):
            os.remove(os.path.join(lod, "load.kicad_prl"))

    t_load = time.time()
    b = pcbnew.LoadBoard(load_path)
    rep["load_s"] = round(time.time() - t_load, 2)
    copper_in = board_copper(pcbnew, b)
    if not href and any(copper_in.values()):
        sys.stderr.write("S0 leak guard: the input holds routing copper %r; router S0 reads only the stripped "
                         "board (ingest.py strip); PCBR_HUMAN_REF=1 lifts the guard for measurement\n" % (copper_in,))
        return 3
    if href and not judge and not (copper_in["tracks"] or copper_in["arcs"] or copper_in["vias"]):
        # PCBR_HUMAN_REF=1 on a copper-free board would read "the human has no vias" everywhere (vcap 0)
        sys.stderr.write("PCBR_HUMAN_REF=1 needs the human board; this input has no routing copper\n")
        return 4
    # null / shared UUIDs (none left on a stripped input; the judge side's human board may hold them): pass 2 finds
    # zones and pads by UUID in bare.kicad_pcb
    for k_, v_ in unique_uuids(pcbnew, b).items():
        cnt["uuids_replaced_" + k_] = v_
    ds = b.GetDesignSettings()
    o = Oracle(pcbnew, b)
    # director 11-14 (KiCad-default DP values do not bind): a net class of the .kicad_pro whose diff-pair width and
    # gap are both KiCad's factory defaults while its own track width is not KiCad's default track width has its DP
    # values unset; its diff-pair nets route at the class track width (Oracle.track_window), and its implicit
    # coupled-pair clearance (the DP gap) is not written. Both sides (the judge uses the same values).
    o.dp_unset = dp_default_classes(pro_json)
    if o.dp_unset:
        rep["dp_defaults_unset"] = o.dp_unset
    cu = list(b.GetEnabledLayers().CuStack())
    nl = len(cu)
    lidx = {int(l): i for i, l in enumerate(cu)}
    F_CU, B_CU = cu[0], cu[-1]

    # -- nets (dense ids by net code) ------------------------------------------------------------
    nets_by_code = b.GetNetInfo().NetsByNetcode()
    codes = net_code_order(nets_by_code)
    nid_of = {0: 0}
    net_items = {0: None}
    net_names = [""]
    for c in codes:
        nid_of[c] = len(net_names)
        net_items[nid_of[c]] = nets_by_code[c]
        net_names.append(str(nets_by_code[c].GetNetname()))

    def nid(item):
        return nid_of.get(int(item.GetNetCode()), 0)

    zones_all = list(b.Zones())
    for fp in b.GetFootprints():
        zones_all.extend(list(fp.Zones()))
    copper_zones = [z for z in zones_all if not z.GetIsRuleArea()]
    zone_nets = set(nid(z) for z in copper_zones if nid(z) > 0)

    hr = None
    if hard:
        t_r = time.time()
        net_eff = [""] + [str(o.netclass(net_names[i]).GetName()) for i in range(1, len(net_names))]
        hr = HardRules(pcbnew, b, cu, lidx, dru_text, net_names, net_eff, warn)
        rep["rules_compile_s"] = round(time.time() - t_r, 2)
        rep["dru_rules"] = len(hr.rules)
        rep["dru_items"] = len(hr.compiled)
        rep["dru_net_atoms"] = len(hr.rs.net_atoms)
        unc = [{"rule": r["rule"], "type": r["type"], "why": r["why"]} for r in hr.compiled if not r["ok"]]
        rep["dru_not_written"] = unc
        for r in unc:
            if r["type"] in oracle_checker_types() and not (r["why"] or "").startswith("never matches"):
                warn("custom %s rule %r not compilable for the checker (%s): needs a decision" %
                     (r["type"], r["rule"], r["why"]))
    via_rule_regions = set()
    if hr is not None:
        via_rule_regions = set(r for r in hr.regions_in(("via_diameter", "hole_size", "annular_width")) if r >= 2)

    # -- human copper (before strip) -------------------------------------------------------------
    segs, arcs, vias = [], [], []
    for t in b.GetTracks():
        tt = t.Type()
        if tt == pcbnew.PCB_VIA_T:
            vias.append(t)
        elif tt == pcbnew.PCB_ARC_T:
            arcs.append(t)
        else:
            segs.append(t)
    wl_kicad = sum(t.GetLength() for t in segs + arcs)
    widths = [t.GetWidth() for t in segs + arcs]
    net_wl = {}
    for t in segs + arcs:
        nn = net_names[nid(t)]
        net_wl[nn] = net_wl.get(nn, 0.0) + t.GetLength()
    b.BuildConnectivity()
    try:
        human_unconnected = b.GetConnectivity().GetUnconnectedCount(False)
    except Exception:
        human_unconnected = b.GetConnectivity().GetUnconnectedCount()

    # spans. Leak-free (interim, leak-free baseline): the board's own settings (board_spans). PCBR_HUMAN_REF / judge
    # side: through + the spans the human used (the pre-guard rule; the judge's board.pcbr must hold every human via).
    if href:
        span_list = [{"top": 0, "bot": nl - 1, "kind": "through"}]
    else:
        span_list, rep["spans_from_settings"] = board_spans(pcbnew, b, cu, pro_json, warn)
    span_key = {(s["top"], s["bot"], s["kind"]): i for i, s in enumerate(span_list)}
    via_recs = []
    for v in vias:
        vt = v.GetViaType()
        top, bot = lidx.get(int(v.TopLayer()), 0), lidx.get(int(v.BottomLayer()), nl - 1)
        if top > bot:
            top, bot = bot, top
        if vt == pcbnew.VIATYPE_THROUGH or (top == 0 and bot == nl - 1 and vt != pcbnew.VIATYPE_MICROVIA):
            kind = "through"
            top, bot = 0, nl - 1
        elif vt == pcbnew.VIATYPE_MICROVIA:
            kind = "micro"
        else:
            kind = "blind" if (top == 0 or bot == nl - 1) else "buried"
        key = (top, bot, kind)
        if key not in span_key:
            span_key[key] = len(span_list)
            span_list.append({"top": top, "bot": bot, "kind": kind})
        try:
            dia = int(v.GetWidth(v.TopLayer()))
        except Exception:
            dia = int(v.GetWidth())
        p = v.GetPosition()
        rec_v = {"net": nid(v), "sid": span_key[key], "x": int(p.x), "y": int(p.y), "dia": dia,
                 "drill": int(v.GetDrillValue()), "flags": "H", "_top": top, "_bot": bot}
        # per-layer padstack (KiCad 9): lands only on flashed layers ("remove unconnected layers"),
        # diameter per layer in FRONT_INNER_BACK / CUSTOM mode. Routes V gets the largest land and,
        # when some span layer has no land, the appended flashed layer set.
        span_ls = list(range(top, bot + 1)) if kind != "through" else list(range(nl))
        fl, dias = [], set()
        for li_ in span_ls:
            l = cu[li_]
            try:
                f_ok = bool(v.FlashLayer(l))
            except Exception:  # noqa: BLE001
                f_ok = True
            if f_ok:
                fl.append(li_)
                try:
                    dias.add(int(v.GetWidth(l)))
                except Exception:  # noqa: BLE001
                    pass
        if dias:
            rec_v["dia"] = max(dias)
            if len(dias) > 1:
                bump("human_via_per_layer_diameters")
        if len(fl) != len(span_ls):
            rec_v["flashed"] = fl
            bump("human_via_unflashed_layers")
        if via_rule_regions:
            try:
                rr = hr.item_regions(shape=v.GetEffectiveShape(cu[fl[0] if fl else top]), layers=set(span_ls))
                rec_v["_regions"] = sorted(rr & via_rule_regions)
            except Exception as ex:  # noqa: BLE001
                warn("via region test failed: %r" % (ex,))
        via_recs.append(rec_v)
    if len(span_list) > 1:  # stable order: through first, then by (top, bot, kind)
        rest = sorted(span_list[1:], key=lambda s: (s["top"], s["bot"], s["kind"]))
        remap = {}
        for new_i, s in enumerate([span_list[0]] + rest):
            remap[span_key[(s["top"], s["bot"], s["kind"])]] = new_i
        span_list = [span_list[0]] + rest
        for vr in via_recs:
            vr["sid"] = remap[vr["sid"]]

    human_tracks = []
    human_arcs = []
    for t in segs:
        n = nid(t)  # net-0 human copper is kept (FORMAT.md Change 2026-11-14 item 1)
        if n == 0:
            bump("human_net0_tracks")
        a, e = t.GetStart(), t.GetEnd()
        if a.x == e.x and a.y == e.y:
            bump("human_zero_length_skipped")
            continue
        li = lidx.get(int(t.GetLayer()))
        if li is None:
            bump("human_noncopper_skipped")
            continue
        human_tracks.append({"net": n, "layer": li, "pid": -1, "width": int(t.GetWidth()), "flags": "H",
                             "a": (int(a.x), int(a.y)), "b": (int(e.x), int(e.y))})
    for t in arcs:
        n = nid(t)
        li = lidx.get(int(t.GetLayer()))
        if li is None:
            bump("human_noncopper_skipped")
            continue
        s, m, e = t.GetStart(), t.GetMid(), t.GetEnd()
        # hard boards: chords within 100 nm (inside A7's eps; B's calibration exporter does the same)
        # and an ARC record so that length.rs counts the true arc length (Change 2026-11-14b item 15)
        pts, _ = arc_chords((int(s.x), int(s.y)), (int(m.x), int(m.y)), (int(e.x), int(e.y)),
                            sag=SAG_HARD if hard else SAGITTA)
        t0_ = len(human_tracks)
        for a2, b2 in zip(pts[:-1], pts[1:]):
            if a2 != b2:
                human_tracks.append({"net": n, "layer": li, "pid": -1, "width": int(t.GetWidth()), "flags": "H",
                                     "a": a2, "b": b2})
        if hard and len(human_tracks) > t0_:
            human_arcs.append({"t0": t0_, "n": len(human_tracks) - t0_, "xm": int(m.x), "ym": int(m.y)})
        bump("human_arcs")

    # -- footprints, pads ------------------------------------------------------------------------
    pcls = {pcbnew.PAD_ATTRIB_PTH: "pth", pcbnew.PAD_ATTRIB_SMD: "smd", pcbnew.PAD_ATTRIB_CONN: "conn",
            pcbnew.PAD_ATTRIB_NPTH: "npth"}
    SH = {"circle": pcbnew.PAD_SHAPE_CIRCLE, "rect": pcbnew.PAD_SHAPE_RECTANGLE, "oval": pcbnew.PAD_SHAPE_OVAL,
          "trap": pcbnew.PAD_SHAPE_TRAPEZOID, "rr": pcbnew.PAD_SHAPE_ROUNDRECT,
          "chamf": pcbnew.PAD_SHAPE_CHAMFERED_RECT, "custom": pcbnew.PAD_SHAPE_CUSTOM}

    try:
        max_err = int(ds.m_MaxError)
    except Exception:  # noqa: BLE001
        max_err = 5000

    def kicad_pad_poly(pad, lid, err, loc):
        ps = pcbnew.SHAPE_POLY_SET()
        pad.TransformShapeToPolygon(ps, lid, 0, err, loc)
        return ps_polys(ps)

    def pad_shapes(pad, lid):
        shp = pad.GetShape(lid)
        pos = pad.GetPosition()
        deg = pad.GetOrientation().AsDegrees()
        sz = pad.GetSize(lid)
        sx, sy = int(sz.x), int(sz.y)
        off = pad.GetOffset(lid)
        ox, oy = rot(off.x, off.y, deg)
        cx, cy = pos.x + ox, pos.y + oy

        def tr(lx, ly):
            rx, ry = rot(lx + off.x, ly + off.y, deg)
            return pos.x + rx, pos.y + ry

        def circle(r):
            (c,), ex = snap([(cx, cy)])
            return [("C", c[0], c[1], int(r) + (0 if ex else 1))]

        def capsule(hx, hy, r):  # local half-extent of the core segment along x or y
            pts, ex = snap([tr(-hx, -hy), tr(hx, hy)])
            return [("K", pts[0][0], pts[0][1], pts[1][0], pts[1][1], int(r) + (0 if ex else 1))]

        def rect(hx, hy, r):
            pts, ex = snap([tr(-hx, -hy), tr(hx, -hy), tr(hx, hy), tr(-hx, hy)])
            return [("P", int(r) + (0 if ex else 1), pts)]

        if shp == SH["circle"]:
            return circle(ceil_half(sx))
        if shp == SH["oval"]:
            if sx == sy:
                return circle(ceil_half(sx))
            if sx > sy:
                return capsule((sx - sy) / 2.0, 0.0, ceil_half(sy))
            return capsule(0.0, (sy - sx) / 2.0, ceil_half(sx))
        if shp == SH["rect"]:
            return rect(sx / 2.0, sy / 2.0, 0)
        if shp == SH["rr"]:
            rr = int(pad.GetRoundRectCornerRadius(lid))
            rr = max(0, min(rr, min(sx, sy) // 2))
            hx, hy = sx / 2.0 - rr, sy / 2.0 - rr
            if hx <= 0.5 and hy <= 0.5:
                return circle(max(rr, ceil_half(max(sx, sy))))
            if hx <= 0.5:
                return capsule(0.0, hy, rr if hx == 0 else rr + 1)
            if hy <= 0.5:
                return capsule(hx, 0.0, rr if hy == 0 else rr + 1)
            return rect(hx, hy, rr)
        if shp in (SH["chamf"], SH["custom"]):
            # FORMAT.md Change 2026-11-14c item 17: KiCad's DRC shape of these pads is the polygon
            # with ERROR_INSIDE at the board's maxError (B measured 6 um too big at rounded corners
            # with the old outside approximation on OSM-L)
            polys = kicad_pad_poly(pad, lid, max_err, pcbnew.ERROR_INSIDE)
            bump("pad_shape_polygon_inside")
            return polys_to_shapes(polys, 0)
        # trapezoid (straight edges only): KiCad's own polygon, ERROR_OUTSIDE 1 um, + 1 nm rounding
        polys = kicad_pad_poly(pad, lid, POLY_ERR, pcbnew.ERROR_OUTSIDE)
        bump("pad_shape_polygon")
        return polys_to_shapes(polys, 1)

    def grow(s, m):
        k = s[0]
        if k == "C":
            return ("C", s[1], s[2], max(0, s[3] + m)), s[3] + m >= 0
        if k == "K":
            return ("K", s[1], s[2], s[3], s[4], max(0, s[5] + m)), s[5] + m >= 0
        r = s[1] + m
        if r >= 0:
            return (k, r, s[2]), True
        return s, False  # cannot shrink a polygon core: keep the larger aperture (stricter)

    selfcheck_bad = []
    fps_m, pads_m, holes_m = [], [], []
    pad_uuids = []        # pid -> KiCad uuid
    pad_index = {}        # id(kicad pad) -> pid
    pads_by_net = {}      # nid -> [(pid, fid)]
    fp_list = list(b.GetFootprints())
    hclr_board = o.hole_clearance()
    h2h_board = o.hole_to_hole()
    npth_slot_edges = []
    pad_gmasks = []
    # PCBR_DRCFIX=1, router side only (`one`, not `ref`): each GMASK record names its KiCad mask item (FORMAT.md Change
    # 2026-11-21), the key of checkMaskAperture's first-net owner: a copper-less pad on one mask side, or one mask
    # graphic / text with all its glyphs and outline pieces
    gm_item_on = (not judge) and os.environ.get("PCBR_DRCFIX", "").strip() == "1"
    gm_item_n = [0]

    def gm_item():
        gm_item_n[0] += 1
        return {"item": gm_item_n[0] - 1} if gm_item_on else {}

    def allows_mask_bridges(fp):
        try:
            return bool(fp.AllowSolderMaskBridges())
        except Exception:  # noqa: BLE001
            try:
                return bool(fp.GetAttributes() & pcbnew.FP_ALLOW_SOLDERMASK_BRIDGES)
            except Exception:  # noqa: BLE001
                return False

    def opt_nm(getter):
        try:
            v = getter()
        except Exception:  # noqa: BLE001
            return None
        return None if v is None else int(v)

    def pad_hole_clearance(pad, fp):
        """KiCad 9 DRC_ENGINE::EvalRules: a local clearance override (the pad's, else its footprint's) is the
        HOLE_CLEARANCE constraint too, floored at the board's hole clearance (A16 11-14: PW 0513 REF**_2 NPTH
        "焊盘 间距 1.6500 mm" against our tracks, board hole clearance 0)."""
        ov = opt_nm(pad.GetLocalClearance)
        if ov is None:
            ov = opt_nm(fp.GetLocalClearance)
        if ov is None or ov <= hclr_board:
            return hclr_board
        bump("pad_hole_clearance_override")
        return ov

    for fid, fp in enumerate(fp_list):
        pos = fp.GetPosition()
        try:
            tie = bool(fp.IsNetTie())
        except Exception:  # noqa: BLE001
            tie = False
        fps_m.append({"ref": str(fp.GetReference()), "x": int(pos.x), "y": int(pos.y),
                      "rot_mdeg": int(round(fp.GetOrientation().AsDegrees() * 1000)),
                      "side": "B" if fp.IsFlipped() else "F", "vip": False, "nettie": tie})
        if tie:
            bump("net_tie_footprints")
        for pad in fp.Pads():
            attr = pcls.get(pad.GetAttribute(), "smd")
            n = nid(pad)
            dsz0 = pad.GetDrillSize()
            flashed = []
            for l in cu:
                if not pad.IsOnLayer(l):
                    continue
                if attr in ("pth", "npth") and not pad.FlashLayer(l):
                    continue
                if attr == "npth":  # an NPTH pad no larger than its drill has no copper (M0a, B)
                    sz = pad.GetSize(l)
                    if max(sz.x, sz.y) <= max(dsz0.x, dsz0.y):
                        continue
                flashed.append(l)
            if attr == "pth" and not flashed:
                flashed = list(cu)
                bump("pth_unflashed_everywhere_written_on_all_layers")
            p = pad.GetPosition()
            pid = len(pads_m)
            hclr_pad = pad_hole_clearance(pad, fp)
            if True:
                if not flashed:
                    bump("pad_without_copper")
                cu_recs = []
                for l in flashed:
                    shapes = pad_shapes(pad, l)
                    clr = pad_copper_clearance(pcbnew, pad, l)
                    for s in shapes:
                        cu_recs.append({"layer": lidx[int(l)], "clr": clr, "hclr": hclr_pad, "shape": s})
                    # self-check: KiCad's own polygon (ERROR_INSIDE) lies inside our exact shapes
                    try:
                        # chamfered / custom pads ARE KiCad's ERROR_INSIDE polygon at maxError (item 17):
                        # check them at that error; the exact shapes at 500 nm
                        err_chk = max_err if pad.GetShape(l) in (SH["chamf"], SH["custom"]) else 500
                        kp = kicad_pad_poly(pad, l, err_chk, pcbnew.ERROR_INSIDE)
                        bad = 0
                        for poly in kp:
                            for (x, y) in poly[0]:
                                if not any(pcbr_io.point_in_shape(s, x, y, 3.0) for s in shapes):
                                    bad += 1
                        if bad:
                            selfcheck_bad.append({"fp": str(fp.GetReference()), "pad": str(pad.GetNumber()),
                                                  "layer": int(l), "shape": int(pad.GetShape(l)), "bad_vertices": bad})
                    except Exception as ex:  # noqa: BLE001
                        warn("pad self-check failed: %r" % (ex,))
                masks = []
                for li_mask, cu_l, mask_l in ((0, F_CU, pcbnew.F_Mask), (nl - 1, B_CU, pcbnew.B_Mask)):
                    # FORMAT.md Change 2026-11-14 item 7: MASK only on an outer layer where the pad has copper.
                    # A pad on a mask layer without copper on that side still opens the mask there (A16 11-14:
                    # PW 0674 mask-only pads "B.Mask 上 U1 的焊盘 [<no net>]", 0513 IC4): KiCad's checkMaskAperture
                    # lets the first net that reaches it own it, as for a graphic aperture, so it is written as
                    # a GMASK of the pad's footprint (item 26), not as a MASK owned by the pad's net.
                    if not pad.IsOnLayer(mask_l):
                        continue
                    copperless = cu_l not in flashed
                    if copperless:
                        # KiCad's isNullAperture: an NPTH circle / oval pad no larger than its drill has none
                        sz = pad.GetSize(cu_l)
                        if attr == "npth" and pad.GetShape(cu_l) in (SH["circle"], SH["oval"]) \
                                and sz.x <= dsz0.x and sz.y <= dsz0.y:
                            continue
                    if allows_mask_bridges(fp):
                        # checkMaskAperture ignores the apertures of such footprints entirely (as item 26 for GMASK)
                        bump("mask_skipped_fp_allows_bridges")
                        continue
                    try:
                        m = int(pad.GetSolderMaskExpansion(cu_l))
                    except Exception:
                        m = int(pad.GetSolderMaskExpansion())
                    gi = gm_item() if copperless else {}
                    for s in pad_shapes(pad, cu_l):
                        g, ok = grow(s, m)
                        if not ok:
                            bump("mask_negative_margin_kept_unshrunk")
                        if copperless:
                            pad_gmasks.append(dict({"oid": fid, "layer": li_mask, "shape": g}, **gi))
                            bump("pad_aperture_gmask_records")
                        else:
                            masks.append({"layer": li_mask, "shape": g})
                pads_m.append({"fp": fid, "num": str(pad.GetNumber()), "net": n, "x": int(p.x), "y": int(p.y),
                               "attr": attr, "layers": sorted(lidx[int(l)] for l in flashed), "cu": cu_recs,
                               "mask": masks})
                pad_uuids.append(str(pad.m_Uuid.AsString()))  # pass 2 (THERMAL records) finds pads by uuid
                # KiCad's free pad (net "unconnected-(...)", pin type "free"): the first net whose
                # track or via collides with it may use it without a clearance or short error
                # (11-14: H06 BGA NC balls under tracks, no KiCad error, 35 + 34 pcbr hits)
                try:
                    if pad.IsFreePad():
                        pads_m[-1]["free"] = True
                        bump("free_pads")
                except Exception:  # noqa: BLE001
                    pass
                # FORMAT.md item 28 (ARCH A14): KiCad's pad-to-die length, which its matched-length DRC adds
                # to every length / skew total holding the pad (M6, H13: 22 skew hits without it)
                if hasattr(pad, "GetPadToDieLength"):
                    die = int(pad.GetPadToDieLength())
                    if die:
                        pads_m[-1]["die"] = die
                        bump("die_pads")
                else:
                    bump("die_getter_missing")
                if hard:  # zone-connection overrides of the pad (else its footprint), thermal overrides
                    zc_lab = None
                    try:
                        zc = int(pad.GetLocalZoneConnection())
                        if zc < 0:
                            zc = int(fp.GetLocalZoneConnection())
                        zc_lab = ZCONN_LABEL.get(zc)
                    except Exception:  # noqa: BLE001
                        pass
                    tg = ts = None
                    try:
                        tg = pad.GetLocalThermalGapOverride()
                        ts = pad.GetLocalThermalSpokeWidthOverride()
                    except Exception:  # noqa: BLE001
                        pass
                    pads_m[-1].update({"zconn": zc_lab, "th_gap": -1 if tg is None else int(tg),
                                       "th_spoke": -1 if ts is None else int(ts)})
                    if zc_lab:
                        bump("pad_zone_connection_override")
                pad_index[id(pad)] = pid
                pads_by_net.setdefault(n, []).append((pid, fid))
            if attr in ("pth", "npth"):
                dsz = pad.GetDrillSize()
                dx, dy = int(dsz.x), int(dsz.y)
                if dx > 0 and dy > 0:
                    deg = pad.GetOrientation().AsDegrees()
                    if dx == dy:
                        hs = ("C", int(p.x), int(p.y), ceil_half(dx))
                    else:
                        if dx > dy:
                            hx, hy, r = (dx - dy) / 2.0, 0.0, ceil_half(dy)
                        else:
                            hx, hy, r = 0.0, (dy - dx) / 2.0, ceil_half(dx)
                        ax_, ay_ = rot(-hx, -hy, deg)
                        bx_, by_ = rot(hx, hy, deg)
                        pts, ex = snap([(p.x + ax_, p.y + ay_), (p.x + bx_, p.y + by_)])
                        hs = ("K", pts[0][0], pts[0][1], pts[1][0], pts[1][1], r + (0 if ex else 1))
                    holes_m.append({"pid": pid, "net": n if attr == "pth" else 0,
                                    "plated": attr == "pth", "ltop": 0, "lbot": nl - 1, "hclr": hclr_pad,
                                    "h2h": h2h_board, "shape": hs})
                    if attr == "npth" and dx != dy:
                        # FORMAT.md item 23: KiCad 9's edge-clearance test adds every slotted NPTH hole as an
                        # Edge.Cuts item (round NPTH holes are left to hole clearance)
                        npth_slot_edges.append(hs)
                        bump("npth_slot_edge_records")
    rep["pad_selfcheck_bad"] = selfcheck_bad[:50]
    cnt["pad_selfcheck_bad"] = len(selfcheck_bad)

    # FP vip. Leak-free (interim, leak-free baseline): only a footprint field says so (fp_field_vip: VIA_IN_PAD / VIP =
    # 1, yes, true, allowed); default no via-in-pad. KiCad 9 has no pad, footprint or board-setup property for it.
    # PCBR_HUMAN_REF / judge side: the footprints on whose pads the human put a via (pre-guard rule).
    if not href:
        for fid in fp_field_vip(fp_list, warn):
            fps_m[fid]["vip"] = True
            bump("fp_vip_from_field")
    vip_vias = 0
    for vr in (via_recs if href else ()):
        hit = False
        for pid, fid in pads_by_net.get(vr["net"], ()):
            for c in pads_m[pid]["cu"]:
                if c["layer"] not in (0, nl - 1) or not (vr["_top"] <= c["layer"] <= vr["_bot"]):
                    continue
                if pcbr_io.core_dist(c["shape"], vr["x"], vr["y"]) <= pcbr_io.shape_radius(c["shape"]) + vr["dia"] / 2.0:
                    fps_m[fid]["vip"] = True
                    hit = True
        vip_vias += 1 if hit else 0
    cnt["human_via_in_pad"] = vip_vias

    # -- copper graphics, edges ------------------------------------------------------------------
    default_clr = int(ds.m_NetSettings.GetDefaultNetclass().GetClearance())

    def shape_prims(g, r_line, for_edge):
        """PCB_SHAPE -> primitives (K chains for strokes; C/P/G for filled copper)."""
        st = g.GetShape()
        out = []
        if st == pcbnew.SHAPE_T_SEGMENT:
            a, e = g.GetStart(), g.GetEnd()
            if a.x == e.x and a.y == e.y:
                out.append(("C", int(a.x), int(a.y), max(r_line, 0)))
            else:
                out.append(("K", int(a.x), int(a.y), int(e.x), int(e.y), r_line))
        elif st == pcbnew.SHAPE_T_RECTANGLE:
            pts = [(int(c.x), int(c.y)) for c in g.GetRectCorners()]
            if g.IsFilled() and not for_edge:
                out.append(("P", r_line, ring_clean(pts)))
            else:
                out.extend(chain_to_K(pts, r_line, closed=True))
        elif st == pcbnew.SHAPE_T_ARC:
            s, m, e = g.GetStart(), g.GetArcMid(), g.GetEnd()
            if (s.x, s.y) == (e.x, e.y):
                # a full-circle arc (start == end; KiCad draws a circle) gives a zero-length chord, i.e. no EDGE / copper
                # record. Only PW 0547's four Edge.Cuts circles (they cross the board) are like this; as circular EDGE
                # chains they leave 13 nets open in S3 (11-14), and PW's profile ignores copper_edge_clearance: kept.
                bump("arc_full_circle_skipped")
            pts, extra = arc_chords((int(s.x), int(s.y)), (int(m.x), int(m.y)), (int(e.x), int(e.y)))
            out.extend(chain_to_K(pts, r_line + extra))
        elif st == pcbnew.SHAPE_T_CIRCLE:
            c = g.GetCenter()
            R = float(g.GetRadius())
            if g.IsFilled() and not for_edge:
                out.append(("C", int(c.x), int(c.y), int(math.ceil(R)) + r_line))
            else:
                pts, extra = circle_chords(c.x, c.y, R)
                out.extend(chain_to_K(pts, r_line + extra, closed=True))
        elif st == pcbnew.SHAPE_T_POLY:
            polys = ps_polys(g.GetPolyShape())
            if g.IsFilled() and not for_edge:
                out.extend(polys_to_shapes(polys, r_line))
            else:
                for poly in polys:
                    for ring in poly:
                        out.extend(chain_to_K(ring, r_line, closed=True))
        elif st == pcbnew.SHAPE_T_BEZIER:
            try:
                g.RebuildBezierToSegmentsPointsList(SAGITTA)
            except Exception:
                pass
            pts = [(int(q.x), int(q.y)) for q in g.GetBezierPoints()]
            out.extend(chain_to_K(ring_clean(pts) if len(pts) > 2 else pts, r_line + SAGITTA))
            bump("bezier")
        else:
            bump("graphic_shape_unknown")
        return out

    graphics_m, edges_m, gmasks_m = [], [], []
    gmasks_m.extend(pad_gmasks)  # copper-less pad apertures first (pad loop above)
    # Margin strokes are edges only for the edge relation (A16 on, or the project sets it to error): with the
    # relation off the checker still keeps EDGE's physical minimum, which must not apply to a drawing layer
    try:
        _ps = json.load(open(pro_path, encoding="utf-8")).get("board", {}).get(
            "design_settings", {}).get("rule_severities", {}) or {}
    except Exception:  # noqa: BLE001
        _ps = {}
    edge_rel_on = a16_mode() != "0" or \
        SEV_CODE.get(str(_ps.get("copper_edge_clearance", "error")), 2) == 2

    items = [(g, -1) for g in b.GetDrawings()]
    for fid, fp in enumerate(fp_list):
        items.extend((g, fid) for g in fp.GraphicalItems())
        try:
            items.extend((f, fid) for f in fp.GetFields() if f.IsVisible())
        except Exception:
            pass

    def outline_face(g):
        """The face of a text drawn in an outline (TrueType / OpenType) font; None for KiCad's built-in stroke
        font. KiCad renders an outline face from the font the machine's fontconfig finds for it (another font when
        the face is not installed), unless the board embeds its fonts, so its polygons can differ by machine."""
        if g.GetClass() not in ("PCB_TEXT", "PCB_FIELD", "PCB_TEXTBOX"):
            return None
        try:  # the face the file names (GetFont() is an unwrapped object in KiCad 9's python)
            n = str(g.GetFontName()) if hasattr(g, "GetFontName") else ""
        except Exception:  # noqa: BLE001
            return None
        return n if n and n != "KiCad Font" else None
    gm_font_recs = []   # GMASK records rendered from an outline font (index in the GMASK records, owner, face)
    cu_font_n = {}      # face -> copper graphic records rendered from an outline font
    for g, fid in items:
        try:
            lay = int(g.GetLayer())
        except Exception:
            continue
        cls = g.GetClass()
        if lay == pcbnew.Margin and cls == "PCB_SHAPE" and not edge_rel_on:
            bump("margin_shapes_skipped_edge_relation_off")  # PCBR_A16=0 and the project ignores edge clearance
            continue
        if lay in (pcbnew.Edge_Cuts, pcbnew.Margin) and cls == "PCB_SHAPE":
            # KiCad 9's copper_edge_clearance test takes the shapes of Edge.Cuts AND Margin (A16 11-14: PW 0432,
            # 0463, 0634, KiCad "Margin 上的 线段" vs our tracks, 0 pcbr hits without them); Margin is no outline.
            # KiCad zeroes the stroke of Edge.Cuts shapes only (queueBoardEdge); Margin strokes keep their width
            # (0432: 2 mm Margin lines, KiCad flags a track 0.766 mm from the centreline at clearance 0)
            w = int(g.GetWidth())
            r = ceil_half(w) if (EDGE_USE_WIDTH or lay == pcbnew.Margin) else 0
            prims = shape_prims(g, r, True)
            edges_m.extend(prims)
            if lay == pcbnew.Margin:
                bump("margin_edge_records", len(prims))
            continue
        if lay in (pcbnew.F_Mask, pcbnew.B_Mask):
            # FORMAT.md item 26: a mask opening drawn as a graphic (shape or text strokes, as KiCad's mask
            # test sees it), facing outer copper layer 0 / n-1; none for footprints allowing mask bridges
            if fid >= 0 and allows_mask_bridges(fp_list[fid]):
                bump("gmask_skipped_fp_allows_bridges")
                continue
            ml = 0 if lay == pcbnew.F_Mask else nl - 1
            if cls == "PCB_SHAPE":
                prims = shape_prims(g, ceil_half(g.GetWidth()), False)
            else:
                ps = pcbnew.SHAPE_POLY_SET()
                try:
                    if cls in ("PCB_TEXT", "PCB_FIELD") and not bool(g.IsKnockout()):
                        g.TransformTextToPolySet(ps, 0, POLY_ERR, pcbnew.ERROR_OUTSIDE)
                    else:
                        g.TransformShapeToPolygon(ps, lay, 0, POLY_ERR, pcbnew.ERROR_OUTSIDE)
                except Exception as ex:  # noqa: BLE001
                    warn("mask item %s not exported: %r" % (cls, ex))
                    continue
                prims = polys_to_shapes(ps_polys(ps), 1)
            face = outline_face(g)
            gi = gm_item()
            for s in prims:
                if face is not None:
                    gm_font_recs.append({"index": len(gmasks_m), "owner": fid, "face": face})
                gmasks_m.append(dict({"oid": fid, "layer": ml, "shape": s}, **gi))
            bump("gmask_records", len(prims))
            bump("gmask_items_" + cls)
            continue
        if lay not in lidx:
            continue
        li = lidx[lay]
        if cls == "PCB_SHAPE":
            n = nid(g) if hasattr(g, "GetNetCode") else 0
            try:
                clr = int(g.GetOwnClearance(lay))
            except Exception:
                clr = default_clr
            prims = shape_prims(g, ceil_half(g.GetWidth()), False)
            bump("copper_graphics")
        else:
            n = 0
            clr = default_clr
            ps = pcbnew.SHAPE_POLY_SET()
            is_text = cls in ("PCB_TEXT", "PCB_FIELD")
            knock = False
            try:
                knock = bool(g.IsKnockout())
            except Exception:  # noqa: BLE001
                pass
            try:
                if is_text and not knock:
                    # KiCad's copper DRC tests a text's strokes (GetEffectiveShape), not its box; a text
                    # is no connected item, so the clearance against it is the other item's own (clr 0).
                    # TransformShapeToPolygon gives the bounding box (11-14: false clearance hits on
                    # H08, H41, H43 against vias between the text lines).
                    g.TransformTextToPolySet(ps, 0, POLY_ERR, pcbnew.ERROR_OUTSIDE)
                    clr = 0
                else:
                    g.TransformShapeToPolygon(ps, lay, 0, POLY_ERR, pcbnew.ERROR_OUTSIDE)
            except Exception as ex:  # noqa: BLE001
                warn("copper item %s not exported: %r" % (cls, ex))
                continue
            prims = polys_to_shapes(ps_polys(ps), 1)
            bump("copper_text_strokes" if is_text and not knock else "copper_text_or_other")
            face = outline_face(g)
            if face is not None and prims:
                cu_font_n[face] = cu_font_n.get(face, 0) + len(prims)
        for s in prims:
            graphics_m.append({"oid": fid, "layer": li, "net": n, "clr": clr, "hclr": hclr_board, "shape": s})
    if gm_font_recs or cu_font_n:
        # coordinator 11-15 (E0 check, H12 / H37): these records follow the machine's fonts, so a PC / box byte
        # comparison of board.pcbr skips exactly the GMASK records listed here (a separate relaxed row) and a
        # reported row is routed, judged and human-calibrated on one machine. Routing is unchanged.
        import re as re_
        emb = None  # the board-level (embedded_fonts yes|no) of the file (KiCad 9's python has no getter for it)
        try:
            with open(pcb, encoding="utf-8", errors="replace") as f_:
                m_ = re_.findall(r"^\t\(embedded_fonts (yes|no)\)", f_.read(), re_.M)
            emb = (m_[-1] == "yes") if m_ else None
        except OSError:
            pass
        per_owner, order = {}, {}
        for i, gm in enumerate(gmasks_m):
            order[i] = per_owner.get(gm["oid"], 0)
            per_owner[gm["oid"]] = order[i] + 1
        nf = {}
        for r_ in gm_font_recs:
            r_["order"] = order[r_["index"]]
            nf[r_["face"]] = nf.get(r_["face"], 0) + 1
        rep["gmask_outline_fonts"] = nf
        rep["gmask_outline_font_records"] = gm_font_recs
        rep["copper_outline_fonts"] = cu_font_n
        rep["outline_fonts_embedded"] = emb
        rep["outline_font_note"] = (
            "records rendered from an outline font face as this machine resolves it (substituted when the face is "
            "absent)%s; index = position among the GMASK records, order = position among its owner's GMASK records"
            % (" ; the board embeds its fonts, so these do not depend on the machine" if emb else ""))
    for z in zones_all:
        if not z.GetIsRuleArea() and (z.IsOnLayer(pcbnew.F_Mask) or z.IsOnLayer(pcbnew.B_Mask)):
            bump("mask_zones_not_exported")
            warn("zone on a mask layer not exported as GMASK (net %r)" % (z.GetNetname(),))
    edges_m.extend(npth_slot_edges)  # after the Edge.Cuts / Margin shapes (FORMAT.md item 23)

    outline = pcbnew.SHAPE_POLY_SET()
    ok_outline = b.GetBoardPolygonOutlines(outline)
    if not ok_outline:
        warn("GetBoardPolygonOutlines reported a malformed outline")
    # C's PW-679 census 11-14 (0547 kitspace_Oak): Edge.Cuts = a rectangle (corners 2.5 um apart) plus four
    # full-circle arcs crossing it; KiCad's builder returns two of the circles (314 mm2 of a 6188 mm2 board), so
    # 229 of 237 pads lay outside OUTLINE and S3 blocked 49 nets. When pads lie outside KiCad's outline, the
    # outline is rebuilt from the Edge.Cuts loops (edge_loops: the largest loop, loops wholly inside it as holes)
    # and taken if it holds fewer pads outside and is at least 1.5x the area. Scan of PW-679: 0547 only.
    pad_pts = [pcbnew.VECTOR2I(int(p.GetPosition().x), int(p.GetPosition().y)) for p in b.GetPads()]
    n_out = sum(1 for q in pad_pts if not outline.Contains(q))
    if n_out:
        try:
            eshapes = [g for g in b.GetDrawings() if int(g.GetLayer()) == pcbnew.Edge_Cuts and g.GetClass() == "PCB_SHAPE"]
            for fp in fp_list:
                eshapes += [g for g in fp.GraphicalItems()
                            if int(g.GetLayer()) == pcbnew.Edge_Cuts and g.GetClass() == "PCB_SHAPE"]
            loops = edge_loops(pcbnew, eshapes)
            if loops:
                outer = max(loops, key=lambda r: abs(ring_area(r)))
                o_ps = ps_from_polys(pcbnew, [[outer]])
                holes = [r for r in loops if r is not outer and abs(ring_area(r)) < abs(ring_area(outer))
                         and all(o_ps.Contains(pcbnew.VECTOR2I(int(x), int(y))) for x, y in r)]
                alt = ps_from_polys(pcbnew, [[outer] + holes])
                _simplify(pcbnew, alt)
                a_out = sum(1 for q in pad_pts if not alt.Contains(q))
                info = {"kicad_outlines": outline.OutlineCount(), "kicad_area_mm2": round(float(outline.Area()) * 1e-12, 2),
                        "kicad_pads_outside": n_out, "loops": len(loops), "holes": len(holes),
                        "rebuilt_area_mm2": round(float(alt.Area()) * 1e-12, 2), "rebuilt_pads_outside": a_out,
                        "pads": len(pad_pts)}
                if a_out < n_out and float(alt.Area()) >= 1.5 * float(outline.Area()):
                    outline = alt
                    info["used"] = True
                    bump("outline_rebuilt")
                    warn("board outline rebuilt from the Edge.Cuts loops: %r" % (info,))
                rep["outline_check"] = info
        except Exception as ex:  # noqa: BLE001
            warn("outline rebuild failed: %r" % (ex,))
    outline_m, rep["canon_outline"] = canon_outline(pcbnew, b, ps_polys(outline), int(ds.m_MaxError), warn)
    try:
        board_area = float(outline.Area())
    except Exception:
        board_area = 0.0

    # -- keepouts, zones -------------------------------------------------------------------------
    keepouts_m = []
    for z in zones_all:
        if not z.GetIsRuleArea():
            continue
        flags = ""
        # KiCad 9.0.8's swig has GetDoNotAllowCopperPour, not GetDoNotAllowZoneFills (fix 11-14, F): before, no
        # KEEPOUT carried flag Z, which relation 8 (thermal spokes) needs (B's calib_hard tries both names)
        for f, getters in (("T", ("GetDoNotAllowTracks",)), ("V", ("GetDoNotAllowVias",)), ("P", ("GetDoNotAllowPads",)),
                           ("Z", ("GetDoNotAllowZoneFills", "GetDoNotAllowCopperPour")),
                           ("F", ("GetDoNotAllowFootprints",))):
            g = next((getattr(z, n) for n in getters if hasattr(z, n)), None)
            if g is None:
                bump("keepout_getter_missing_" + f)
                continue
            if g():
                flags += f
        zl = sorted(lidx[int(l)] for l in z.GetLayerSet().Seq() if int(l) in lidx)
        if not zl:
            continue
        for poly in ps_polys(z.Outline()):
            keepouts_m.append({"flags": flags or "-", "layers": zl, "poly": poly})
    # S0 order channel (G's H15 leak arms, coordinator 11-14): KEEPOUT ids by geometry, never by file order or UUID
    keepouts_m.sort(key=lambda k_: (k_["layers"], k_["flags"], canon_poly(k_["poly"], simplify=False)))

    def ps_union(polys_sets):
        acc = pcbnew.SHAPE_POLY_SET()
        for ps in polys_sets:
            acc.Append(ps)
        try:
            acc.Simplify()
        except TypeError:
            acc.Simplify(pcbnew.SHAPE_POLY_SET.PM_FAST)
        return acc

    def ps_and(a, bset):
        try:
            a.BooleanIntersection(bset)
        except TypeError:
            a.BooleanIntersection(bset, pcbnew.SHAPE_POLY_SET.PM_FAST)

    def fill_pieces(ps):
        """Zone fill (SHAPE_POLY_SET) -> [(poly, r)]: small polygons whole (r 0), large ones clipped
        to a global FILL_CELL grid (r 2: clipped vertices are rounded by the polygon clipper)."""
        out = []
        for i in range(ps.OutlineCount()):
            one = pcbnew.SHAPE_POLY_SET()
            one.AddOutline(ps.Outline(i))
            nv = ps.Outline(i).PointCount()
            for h in range(ps.HoleCount(i)):
                one.AddHole(ps.Hole(i, h))
                nv += ps.Hole(i, h).PointCount()
            if nv < FILL_CELL_MIN_VERTS:
                out.extend((poly, 0) for poly in ps_polys(one))
                continue
            bb = one.BBox()
            x0 = (bb.GetLeft() // FILL_CELL) * FILL_CELL
            y0 = (bb.GetTop() // FILL_CELL) * FILL_CELL
            y1 = bb.GetBottom() + 1

            def rect_ps(ax, ay, bx, by):
                rect = pcbnew.SHAPE_POLY_SET()
                rect.NewOutline()
                for (x, y) in ((ax, ay), (bx, ay), (bx, by), (ax, by)):
                    rect.Append(int(x), int(y))
                return rect

            for cx in range(x0, bb.GetRight() + 1, FILL_CELL):  # column strip first, then its cells
                strip = one.CloneDropTriangulation()
                ps_and(strip, rect_ps(cx, y0 - 1, cx + FILL_CELL, y1 + FILL_CELL))
                if not strip.OutlineCount():
                    continue
                sb = strip.BBox()
                for cy in range((sb.GetTop() // FILL_CELL) * FILL_CELL, sb.GetBottom() + 1, FILL_CELL):
                    piece = strip.CloneDropTriangulation()
                    ps_and(piece, rect_ps(cx, cy, cx + FILL_CELL, cy + FILL_CELL))
                    if piece.OutlineCount():  # r 2: two clips, each rounds cut vertices to the nm
                        out.extend((poly, 2) for poly in ps_polys(piece))
        return out

    zone_cu = []
    zrec = {}  # copper_zones index -> ZONE record id (zones without copper layers get no record)
    for zi, z in enumerate(copper_zones):
        if any(int(l) in lidx for l in z.GetLayerSet().Seq()):
            zrec[zi] = len(zrec)
    if hard and href:  # fill copper of the source (refilled human) board, for calibration (board_cal.pcbr)
        t_z = time.time()
        for zi, z in enumerate(copper_zones):
            if zi not in zrec:
                continue
            for l in z.GetLayerSet().Seq():
                if int(l) not in lidx:
                    continue
                try:
                    fl_ = z.GetFilledPolysList(l)
                except Exception:  # noqa: BLE001
                    continue
                if fl_ is None or not fl_.OutlineCount():
                    continue
                try:
                    zclr = int(z.GetOwnClearance(l))
                except Exception:  # noqa: BLE001
                    zclr = int(ds.m_MinClearance)
                for poly, r in fill_pieces(fl_):
                    zone_cu.append({"zid": zrec[zi], "layer": lidx[int(l)], "net": nid(z), "clr": zclr,
                                    "hclr": hclr_board, "shape": ("G", r, poly)})
        cnt["zone_cu_pieces"] = len(zone_cu)
        rep["zone_cu_s"] = round(time.time() - t_z, 2)

    # strip routing, unfill zones (bare board); bare fill for FILL records.
    # KiCad 9 python pitfall: if the proxy of a Remove()d item is garbage-collected, swig's type
    # table breaks and every later wrapped return is a bare SwigPyObject. Keep them alive.
    _KEEP_ALIVE.extend(segs + arcs + vias)
    for t in segs + arcs + vias:
        b.Remove(t)
    for z in copper_zones:
        z.UnFill()
    fills = {}
    if copper_zones and hard and human_ref() and not judge:
        # coordinator 11-15: the OLD arm (PCBR_HUMAN_REF=1) of the pipeline runs `one` and no pass 2, so a board with
        # custom rules and zones gets no FILL / THERMAL records there (by design: the old pipeline). `ingest.py fill`
        # removes the label when it does run.
        rep["old_arm_no_fill"] = True
    if copper_zones and not hard:  # hard boards: the bare fill needs the custom rules (`ingest.py fill`)
        fill_fail = None
        try:
            pcbnew.ZONE_FILLER(b).Fill(b.Zones())
            for zi, z in enumerate(copper_zones):
                for l in z.GetLayerSet().Seq():
                    if int(l) in lidx:
                        try:
                            fp_ = z.GetFilledPolysList(l)
                            fills.setdefault(zi, []).extend((lidx[int(l)], poly) for poly in ps_polys(fp_))
                        except Exception as ex:  # noqa: BLE001
                            fill_fail = fill_fail or "fill export failed: %r" % (ex,)
        except Exception as ex:  # noqa: BLE001
            fill_fail = "bare fill failed: %r" % (ex,)
        if fill_fail:
            # coordinator 11-15: a fill that raises fails S0 as a crash does; no board.pcbr is left that a reader could
            # take for a complete one (an earlier run's copy is moved aside too)
            for name in ("board.pcbr", "board_neck.pcbr"):
                if os.path.exists(os.path.join(outdir, name)):
                    os.replace(os.path.join(outdir, name), os.path.join(outdir, name + ".before_fill"))
            sys.stderr.write("ingest one: KiCad's zone fill failed (%s); no board.pcbr written, S0 failed\n" % fill_fail)
            return FILL_FAILED_RC
        for z in copper_zones:
            z.UnFill()
        fills = {zi: canon_fills(v) for zi, v in fills.items()}  # S0 determinism (canon_ring)
    conn_map = {}
    for cname_, label in (("ZONE_CONNECTION_NONE", "none"), ("ZONE_CONNECTION_THERMAL", "thermal"),
                          ("ZONE_CONNECTION_FULL", "solid"), ("ZONE_CONNECTION_THT_THERMAL", "tht")):
        if hasattr(pcbnew, cname_):
            conn_map[getattr(pcbnew, cname_)] = label
    zones_m = []
    for zi, z in enumerate(copper_zones):
        zl = sorted(lidx[int(l)] for l in z.GetLayerSet().Seq() if int(l) in lidx)
        if not zl:
            continue
        lc = z.GetLocalClearance()
        zones_m.append({"net": nid(z), "layers": zl, "prio": int(z.GetAssignedPriority()),
                        "clr": int(lc) if lc is not None else 0, "min_width": int(z.GetMinThickness()),
                        "connect": conn_map.get(z.GetPadConnection(), "thermal"),
                        "th_gap": int(z.GetThermalReliefGap()), "th_spoke": int(z.GetThermalReliefSpokeWidth()),
                        "min_spokes": int(ds.m_MinResolvedSpokes), "outline": ps_polys(z.Outline()),
                        "fills": fills.get(zi, []), "_uuid": str(z.m_Uuid.AsString())})

    # -- layers and roles (§4.3) -----------------------------------------------------------------
    ltypes = {pcbnew.LT_SIGNAL: "signal", pcbnew.LT_POWER: "power", pcbnew.LT_MIXED: "mixed",
              pcbnew.LT_JUMPER: "jumper"}
    # A layer's role comes only from the stackup type and the zone-area rule below: routing reads placement, pads,
    # zones, rules, stackup and the net list, never the human's copper (coordinator 11-14, integrity fix; E found
    # the human-copper override admitting H01 L2GND / H02 U1 In2 to our escapes). The 08:20 decision's override (a
    # plane layer on which the human routes signal-net tracks becomes role S) is kept only as a measurement under
    # PCBR_ROLE_HUMAN=1. Without it the would-be changes are still recorded, as judge-side information that
    # nothing may read for routing: ingest_report `judge_side_layer_role_changes`, counter
    # `judge_side_plane_layers_with_human_signal`.
    # Leak guard: the router S0's input has no human tracks, so these are computed on the judge side (`ref`) only.
    # The override is applied only by router S0 under PCBR_HUMAN_REF=1. The judge side (`ref`) never applies it,
    # whatever the environment: its board.pcbr stays the pre-guard default S0's (472f575..44fc221), so the judge's
    # numbers (S0h trim, pcbr check counts) are the same in both arms and the same as before the guard.
    role_human = human_ref() and not judge
    sig_on = {}
    for ht in human_tracks:
        if ht["net"] > 0 and ht["net"] not in zone_nets:
            c_ = sig_on.setdefault(ht["layer"], [0, 0.0])
            c_[0] += 1
            c_[1] += math.hypot(ht["a"][0] - ht["b"][0], ht["a"][1] - ht["b"][1]) / 1e6
    # PCBR_ROLES=merged (LAYERS_MERGED.md section 1 with SIGNOFF_LB.md round 6, part P1; py\layer_roles.py), on a
    # board with an inner copper layer: roles, classes and records from the stripped board's own facts (types, zone
    # outlines by priority, the compiled custom rules, the stack-up). Default `interim`: the rule below, unchanged.
    # judge_side_layer_role_changes is computed against whichever roles are in force; the PCBR_HUMAN_REF override
    # (router side only) counts its layers as opened planes, and the classes are recomputed on that state.
    lres = None
    if layer_roles.mode() == "merged" and nl > 2:
        # zones are clipped to the OUTLINE polygons (canon_outline), not to KiCad's own outline: that one follows
        # KiCad's chaining order and moved by up to a micron from run to run on the same file (H24: three board
        # areas within 22 ppm, so the LCLASS / LSHARE values changed between runs)
        l_out = ps_from_polys(pcbnew, outline_m)
        _simplify(pcbnew, l_out)
        l_area = float(l_out.Area()) if l_out.OutlineCount() else 0.0
        lres, lfacts, lrows, lrep, lthick = layer_roles.s0_roles(
            pcbnew, b, cu, [ltypes.get(b.GetLayerType(l), "signal") for l in cu], copper_zones, nid, l_out,
            l_area, hr, pads_m, pcb, keepouts_m, net_names)
    layers_m = []
    role_changes = []
    for i, l in enumerate(cu):
        lt = ltypes.get(b.GetLayerType(l), "signal")
        role = "S"
        why = ""
        if lres is not None:
            role, why = lres["role"][i], "merged rule, step %s" % lres["step"][i]
        elif 0 < i < nl - 1:
            if lt == "power":
                role, why = "P", "type power"
            elif board_area > 0:
                zs = [z.Outline() for z in copper_zones if z.IsOnLayer(l)]
                if zs:
                    u = ps_union(zs)
                    try:
                        u.BooleanIntersection(outline)
                    except TypeError:
                        u.BooleanIntersection(outline, pcbnew.SHAPE_POLY_SET.PM_FAST)
                    if float(u.Area()) >= 0.5 * board_area:
                        role, why = "P", "zones cover %.0f%% of the board" % (100.0 * float(u.Area()) / board_area)
        if role == "P" and i in sig_on:
            role_changes.append({"layer": i, "name": str(b.GetLayerName(l)), "type": lt, "was": "P",
                                 "was_why": why, "role": "S", "human_signal_tracks": sig_on[i][0],
                                 "human_signal_mm": round(sig_on[i][1], 3), "applied": role_human})
            if role_human:
                role = "S"
        layers_m.append({"kicad_id": int(l), "name": str(b.GetLayerName(l)), "type": lt, "role": role})
    if lres is not None:
        layer_roles.apply_override(lres, lfacts, [c_["layer"] for c_ in role_changes if c_["applied"]])
        rep["layer_roles"] = layer_roles.s0_report(lres, lfacts, lrows, lthick, [la["name"] for la in layers_m],
                                                   net_names, lrep)
        rep["disallow_track_not_interpreted"] = lrows["not_interpreted"]
        cnt["disallow_track_not_interpreted"] = len(lrows["not_interpreted"])
    rep["judge_side_layer_role_changes"] = role_changes
    rep["role_human"] = role_human
    cnt["judge_side_plane_layers_with_human_signal"] = len(role_changes)
    cnt["layers_made_routable"] = len(role_changes) if role_human else 0

    # -- classes, profiles, rule rows (oracle) ---------------------------------------------------
    if hr is not None:  # rule classes refined by the compiled custom rules (net-level atoms)
        class_names = list(hr.classes["names"])
        net_cls = list(hr.classes["net_cls"])
        rep_net = {ci: (net_items[ri], net_names[ri]) for ci, ri in enumerate(hr.classes["reps"])}
    else:
        class_names = ["Default"]
        net_cls = [0]
        rep_net = {}
        for i in range(1, len(net_names)):
            nc = o.netclass(net_names[i])
            cname = str(nc.GetName())
            if cname not in class_names:
                class_names.append(cname)
            ci = class_names.index(cname)
            net_cls.append(ci)
            rep_net.setdefault(ci, (net_items[i], net_names[i]))
    rep_net.setdefault(0, (None, ""))
    # KiCad diff-pair nets take the board's DP width (coordinator 11-14 after H03: class Default track 0.12, DP width
    # 0.10, the human's pairs at 0.10). The class width of a net is resolved as KiCad resolves it: a matching DRU
    # track_width rule wins (compiled rules, unchanged), else KiCad's implicit "netclass 'X' (diff pair)" opt = the
    # class DP width for a diff-pair net (Oracle.track_window; KiCad-default DP values unset by dp_default_classes),
    # else the class track width. A class holding both diff-pair and single-ended nets whose DP width differs from its
    # track width is split on both sides: its diff-pair nets move to "<name>~dp" (same rules, CTERM class sets
    # widened), represented by a diff-pair net, so its rows carry the DP width.
    dp_split = {}
    dp_ids = {i for i in range(1, len(net_names)) if o.in_diff_pair(net_names[i])}
    for ci in sorted({net_cls[i] for i in dp_ids}):
        members = [i for i in range(1, len(net_names)) if net_cls[i] == ci]
        moved = [i for i in members if i in dp_ids]
        if len(moved) == len(members):
            if rep_net.get(ci, (None, ""))[1] not in {net_names[i] for i in moved}:
                rep_net[ci] = (net_items[moved[0]], net_names[moved[0]])
            continue
        nc_ = o.netclass(net_names[moved[0]])
        dpw_ = int(nc_.GetTrackWidth()) if o.dp_is_unset(nc_) else int(nc_.GetDiffPairWidth())
        if dpw_ == int(nc_.GetTrackWidth()):
            continue  # same width either way: nothing to split
        cj = len(class_names)
        class_names.append(class_names[ci] + "~dp")
        moved_names = set(net_names[i] for i in moved)
        for i in moved:
            net_cls[i] = cj
        rep_net[cj] = (net_items[moved[0]], net_names[moved[0]])
        if rep_net.get(ci, (None, ""))[1] in moved_names:
            keep_i = next(i for i in members if i not in dp_ids)
            rep_net[ci] = (net_items[keep_i], net_names[keep_i])
        dp_split[ci] = cj
    if dp_split and hr is not None:
        def _widen_dp(s):
            if s == "*":
                return s
            s2 = set(s)
            for a_, b_ in dp_split.items():
                if a_ in s2:
                    s2.add(b_)
            return tuple(sorted(s2))
        for r in hr.compiled:
            if r.get("terms"):
                r["terms"] = [(_widen_dp(t[0]), t[1], _widen_dp(t[2]), t[3]) for t in r["terms"]]
    if dp_split:
        rep["dp_class_splits"] = {class_names[a_]: {"to": class_names[b_], "nets": sum(1 for i in range(1, len(net_names))
                                                                                     if net_cls[i] == b_)}
                                  for a_, b_ in dp_split.items()}
    # Impedance-controlled nets (user ruling 11-14 rule 3), from the board files only; logged on both sides (the
    # judge reads the list from its own report), used by the router side only.
    cons = net_constraints(hr, net_names, net_cls, pads_m, fps_m) if hr is not None else None
    kcls = [""] + [str(o.netclass(net_names[i]).GetName()) for i in range(1, len(net_names))]
    pro_classes = {}
    try:
        for c_ in json.load(open(pro_path, encoding="utf-8")).get("net_settings", {}).get("classes", []):
            pro_classes[c_.get("name")] = c_
    except Exception as ex:  # noqa: BLE001
        warn("impedance nets: .kicad_pro net classes not read (%r)" % (ex,))
    try:
        pcb_text = open(pcb, encoding="utf-8", errors="replace").read()
    except OSError:
        pcb_text = ""
    imp = impedance_nets(hr, cons, net_names, kcls, pro_classes, pcb_text)
    vip_decl = board_via_protection(pcb_text)
    pcb_text = None
    imp_ids = set(imp["ids"])
    necks = necks_on() and not href
    split = {}
    if necks and imp_ids:
        # a class holding both kinds of net is split: its impedance / pair nets move to a new class "<name>~imp" with
        # the same rules (CTERM class sets widened to it), so that the class's other nets keep their necks
        for ci in sorted({net_cls[i] for i in imp_ids}):
            members = [i for i in range(1, len(net_names)) if net_cls[i] == ci]
            moved = [i for i in members if i in imp_ids]
            if len(moved) == len(members):
                continue
            cj = len(class_names)
            class_names.append(class_names[ci] + "~imp")
            moved_names = set(net_names[i] for i in moved)
            for i in moved:
                net_cls[i] = cj
            rep_net[cj] = (net_items[moved[0]], net_names[moved[0]])
            if rep_net.get(ci, (None, ""))[1] in moved_names:
                keep_i = next(i for i in members if i not in imp_ids)
                rep_net[ci] = (net_items[keep_i], net_names[keep_i])
            split[ci] = cj

        def _widen(s):
            if s == "*":
                return s
            s2 = set(s)
            for a_, b_ in split.items():
                if a_ in s2:
                    s2.add(b_)
            return tuple(sorted(s2))
        if split and hr is not None:
            for r in hr.compiled:
                if r.get("terms"):
                    r["terms"] = [(_widen(t[0]), t[1], _widen(t[2]), t[3]) for t in r["terms"]]
    imp_cls = frozenset(net_cls[i] for i in imp_ids) if necks else frozenset()
    imp["classes"] = sorted({class_names[net_cls[i]] for i in imp_ids})
    imp["split_classes"] = {class_names[a_]: class_names[b_] for a_, b_ in split.items()}
    imp["net_class"] = {net_names[i]: class_names[net_cls[i]] for i in sorted(imp_ids)}
    rep["impedance"] = imp
    cnt["impedance_nets"] = len(imp_ids)
    cnt["impedance_class_splits"] = len(split)
    class_w = {}  # (class, layer) -> the class / rule width (rid 0 and DRU rule regions; no neck): the judge's check
    class_rmin = {}  # (class, layer) -> the board's rule minimum width (board setup, DRC / DRU minimum)
    class_clr = {}   # class -> its own (designer) clearance, region 0, smallest over layers
    class_dru_min = {}  # (impedance / pair class, layer) -> the DRU min it may neck to anywhere (director 11-14)
    fab_impl = implausible_settings(board_settings(o, ds, class_names, rep_net, hr))
    rep["width_rule"] = ("human (PCBR_HUMAN_REF)" if href else
                         "fab floor, designer values stand; impedance / pair nets neck only in BGA regions, or "
                         "anywhere to a matched DRU rule's own min below opt (user ruling 11-14 as amended, "
                         "director 11-14)" if necks else
                         "class widths only (PCBR_NECKS=0)")
    # Neck width. Leak-free (user ruling 11-14 as amended, "designer values stand"): max(fab floor, the board's rule
    # minimum: KiCad's DRC minimum for the class and layer, board setup, DRU min-width rules) where that is below the
    # class width; the BGA floor inside BGA fan-out regions; a class holding an impedance-controlled net necks only
    # there; none at all under PCBR_NECKS=0. Class widths and clearances stay as the board gives them, apart from
    # unmakeable values (designer_unset), which get the floor. PCBR_HUMAN_REF / judge side: the human's narrowest
    # width per class (pre-guard rule), human_min_w.
    human_min_w = {} if href else None
    for ht in (human_tracks if href else ()):
        ci = net_cls[ht["net"]]
        human_min_w[ci] = min(human_min_w.get(ci, ht["width"]), ht["width"])
    eclr = o.edge_clearance()
    profiles_m, trows, vrows = [], [], []
    guide_rows = []
    oracle_rep = []
    any_neck = False
    bga_rows = []  # leak-free: neck rows at the BGA floor, copied into the array regions (user ruling 11-14)
    if hr is not None:
        any_neck = hard_rows(o, hr, ds, cu, class_names, rep_net, human_min_w, span_list, via_recs,
                             hclr_board, h2h_board, eclr, profiles_m, trows, vrows, oracle_rep, warn, rep, href=href,
                             necks=necks, imp_cls=imp_cls, bga_rows=bga_rows, class_w=class_w, class_rmin=class_rmin,
                             class_clr=class_clr, implausible=fab_impl, class_dru_min=class_dru_min)
    for ci, cname in (enumerate(class_names) if hr is None else ()):
        net_item, netname = rep_net.get(ci, (None, ""))
        per_layer = []
        for l in cu:
            per_layer.append(o.track(net_item, netname, l))
        groups = {}
        for li, tr in enumerate(per_layer):
            key = (tr["kmin"], tr["dmin"], tr["kmax"], tr["route_w"], tr["clr"])
            groups.setdefault(key, []).append(li)
        for (kmin, dmin, kmax, w, clr), lis in sorted(groups.items(), key=lambda kv: kv[1][0]):
            rmin = max(int(kmin or 0), int(ds.m_TrackMinWidth))
            for li in lis:
                class_w[(ci, li)] = w
                class_rmin[(ci, li)] = rmin
            class_clr[ci] = min(class_clr.get(ci, clr), clr)
            if not href and designer_unset(w, fab_impl):  # amended ruling 11-14: unmakeable value = unset, floor
                rep.setdefault("class_width_unset", []).append({"class": cname, "layers": lis, "was": w})
                w = FAB_FLOOR_NM
            pid_opt = len(profiles_m)
            profiles_m.append({"cls": ci, "width": w, "clr": clr})
            hm = human_min_w.get(ci) if href else None
            neck = neck_bga = None
            # PCBWorld guide_v3 per-net width classes (guide_W<mm>; C's PW-679 census 11-14: 0151, 0169, 0592
            # blocked where the guide width does not fit): neck at KiCad's DRC minimum (TRACKRULE dw_min), never
            # below the board's own minimum (kmin = max(both)). Where the rows go depends on PCBR_GUIDE_NECK (see the
            # guide_W block after the array regions): off (default) none in board.pcbr, pads around blocked pads,
            # all in the region-0 row (f53db47); the region-0 variant always goes to board_neck.pcbr.
            # Other classes: at the human's narrowest width, courtyards and pin arrays only (as before).
            guide = cname.startswith("guide_W")
            if not href:
                # leak-free, user ruling 11-14 as amended (designer values stand): the neck is max(fab floor, the
                # rule minimum kmin = max(board minimum, KiCad's DRC minimum)) where that is below the class width;
                # the BGA floor in the BGA fan-out regions; an impedance / pair class necks only there; none at all
                # under PCBR_NECKS=0
                if necks:
                    if ci not in imp_cls:
                        neck = fab_neck(rmin, FAB_FLOOR_NM, kmax, w)
                    neck_bga = fab_neck(rmin, FAB_FLOOR_BGA_NM, kmax, w)
            elif hm is not None or guide:
                # never below the board's own minimum width (E's M4a request 11-14)
                nw = even_up(kmin if guide else max(kmin, hm, int(ds.m_TrackMinWidth)))
                if kmax is not None and nw > kmax:
                    nw = kmax
                if nw < w:
                    neck = nw
            pid_neck = -1
            if neck is not None:
                pid_neck = len(profiles_m)
                nclr = o.track_clearance(net_item, cu[lis[0]], neck)
                if nclr < int(ds.m_MinClearance):  # nor below the board's minimum clearance
                    nclr = int(ds.m_MinClearance)
                    rep.setdefault("neck_clr_raised_to_board_min", []).append(cname)
                profiles_m.append({"cls": ci, "width": neck, "clr": nclr})
                any_neck = any_neck or not guide
            wmax = kmax if kmax is not None else UNBOUNDED
            # dw_min, the floor of pair.rs's fallback width: KiCad's DRC minimum under PCBR_HUMAN_REF; leak-free the
            # smallest allowed width min(w, max(rmin, fab floor)), and the route width itself where no neck is allowed
            dwm = dmin if href else max(int(dmin or 0), w if (not necks or ci in imp_cls)
                                        else min(w, neck_or_w(even_up(max(rmin, FAB_FLOOR_NM)), w)))
            row = {"cls": ci, "layers": lis, "rid": 0, "w_min": w, "w_max": max(wmax, w), "clr": clr,
                   "hclr": hclr_board, "eclr": eclr, "pid_opt": pid_opt, "pid_neck": -1,
                   "drc_wmin": dwm, "drc_wmax": wmax}
            if neck is not None and guide:
                guide_rows.append(dict(row, w_min=neck, pid_neck=pid_neck))  # rid set with the guide_pads region
                bump("guide_neck_rows")
            trows.append(row)
            if neck is not None and not guide:
                trows.append(dict(row, rid=1, w_min=neck, pid_neck=pid_neck))
            if neck_bga is not None and not guide:
                # its profile is made only if the board has a BGA region (pid -2 until then)
                bga_rows.append(dict(row, rid=1, w_min=neck_bga, pid_neck=pid_neck if neck_bga == neck else -2,
                                     drc_wmin=max(int(dmin or 0), min(w, neck_or_w(even_up(max(rmin, FAB_FLOOR_BGA_NM)),
                                                                                    w))),
                                     _neck_clr=max(o.track_clearance(net_item, cu[lis[0]], neck_bga),
                                                   int(ds.m_MinClearance))))
            oracle_rep.append({"class": cname, "layers": lis, "kmin": kmin, "kopt": per_layer[lis[0]]["kopt"],
                               "kmax": kmax, "route_w": w, "clr": clr, "neck": neck, "human_min_w": hm,
                               "neck_src": "human" if href and not guide else "rules"})
        for sid, sp in enumerate(span_list):
            span_layers = cu[sp["top"]:sp["bot"] + 1]
            if not href and not class_via_defined(o, netname, sp["kind"]):
                # interim, leak-free baseline: the board defines no padstack for this span type and class
                rep.setdefault("spans_not_offered", []).append({"class": cname, "span": sid, "kind": sp["kind"],
                                                                "why": "net class via size unset"})
                continue
            vr = o.via(net_item, netname, cu[sp["top"]], cu[sp["bot"]], sp["kind"], span_layers)
            vrows.append({"cls": ci, "sid": sid, "rid": 0, "dia": vr["dia"], "drill": vr["drill"], "clr": vr["clr"],
                          "hclr": hclr_board, "h2h": h2h_board, "eclr": eclr})
            oracle_rep.append({"class": cname, "span": sid, "via": [vr["dia"], vr["drill"], vr["clr"]]})
    rep["oracle"] = oracle_rep
    rep["oracle_log"] = o.log
    rep["oracle_check"] = o.check  # values from net class + board setup; KiCad's decoded constraints only checked

    regions_m = [{"mode": "I", "layers": "*", "name": "board", "polys": []}]
    if any_neck:
        cys = []
        cy_st = {}
        try:
            for fp in fp_list:
                for cl in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
                    c = courtyard_ps(pcbnew, b, fp, cl, int(ds.m_MaxError), warn, cy_st)
                    if c.OutlineCount():
                        cys.append(c)
        except Exception as ex:  # noqa: BLE001
            warn("courtyards unavailable: %r" % (ex,))
        cy_polys = sorted(canon_poly(x, simplify=False) for x in ps_polys(ps_union(cys))) if cys else []
        cnt["courtyard_polys"] = len(cy_polys)
        cnt.update(cy_st)
        if cy_polys:
            regions_m.append({"mode": "E", "layers": "*", "name": "courtyard", "polys": cy_polys})
    # A10(1) (E, M4a 11-14): neck-down over each pin array's pad box, whatever the courtyards cover. One
    # REGION per array (mode E, all layers; plan_escape.find_arrays' rule), right after the courtyard region
    # and before the rule regions, carrying a copy of every region-0 neck-down row (the rows of region 1).
    neck_rows = [r for r in trows if r["rid"] == 1]
    # the array regions' rows: the region-1 neck rows; leak-free, a BGA package's region carries the BGA-floor neck
    # where there is one instead (amended ruling 11-14; impedance / pair classes neck only there)
    plain_src = {(r["cls"], tuple(r["layers"])): r for r in neck_rows}
    bga_src = dict(plain_src)
    for r in bga_rows:
        k_ = (r["cls"], tuple(r["layers"]))
        if k_ not in bga_src or r["w_min"] < bga_src[k_]["w_min"]:
            bga_src[k_] = r
    plain_rows = list(plain_src.values())
    bga_arr_rows = list(bga_src.values())
    arr_rows = bga_arr_rows if bga_rows else plain_rows
    bga_nofit = None   # PCBR_VIP=nofit: the candidates (section 1); None when the BGA regions failed
    try:  # the BGA fan-out regions of the fab floor, reported on both sides (the judge reads them)
        # rung H ARRAYS_ROBUST (PCBR_ARRAYS_ROBUST=1): the router side's arrays by the robust rule; the judge side's
        # (`ref`) by the rule as before whatever the switch (pin_arrays judge=True)
        all_arrays = pin_arrays(pads_m, fps_m, judge=judge)
        if not judge and escape_robust():
            rep["arrays_robust"] = {"robust_only": [a["ref"] for a in all_arrays if a["robust_only"]]}
        bga_list = bga_packages(pcbnew, b, fp_list, all_arrays, pads_m, fps_m, int(ds.m_MaxError), len(cu), warn)
        bga_nofit = bga_list
        rep["fab_bga_regions"] = [{"ref": a["ref"], "box": a["bga_ring"], "ball_box": a["ring"],
                                   "pitch_nm": [a["px"], a["py"]], "round_share": round(a["round_share"], 3)}
                                  for a in bga_list]
        rep["arrays_not_bga"] = [{"ref": a["ref"], "why": a["not_bga"]} for a in all_arrays if a["not_bga"]]
    except Exception as ex:  # noqa: BLE001
        if arr_rows:
            raise
        all_arrays = []
        rep["fab_bga_regions_error"] = repr(ex)[:300]
    # via-in-pad (director 11-14). (a) Default: only where the board file declares it: a footprint field (above) or
    # the board setup's filled + capped vias (board_via_protection), never from the human's vias. (b) PCBR_VIP=1
    # (default off): every BGA package footprint (its pads are the array's pads, inside its BGA region) may take a
    # filled + capped via-in-pad. Switch off, no declaration: FP vip as before (board.pcbr unchanged).
    # (c) PCBR_VIP=nofit (user ruling 11-20, design\VIP_NOFIT_RULE_20261120.md section 6): the switch is on, but only
    # the packages of S0's own no-fit list are labelled (vip_nofit_block, after the rules are final).
    vip_mode = os.environ.get("PCBR_VIP", "0") if not href else "0"   # any other value: off, as before
    if not href:
        vip_log = {"fp_field": sorted(fps_m[i]["ref"] for i in range(len(fps_m)) if fps_m[i]["vip"]),
                   "board_setup": vip_decl, "board_setup_all_fps": 0, "switch": vip_mode in ("1", "nofit"),
                   "bga_packages": []}
        if vip_decl["filled_capped"]:
            for f_ in fps_m:
                if not f_["vip"]:
                    f_["vip"] = True
                    vip_log["board_setup_all_fps"] += 1
        if vip_mode == "1":
            for a_ in all_arrays:
                if a_.get("not_bga"):
                    continue
                was = fps_m[a_["fid"]]["vip"]
                fps_m[a_["fid"]]["vip"] = True
                vip_log["bga_packages"].append({"ref": a_["ref"], "pads": len(a_["pads"]), "was_vip": bool(was),
                                                "label": VIP_POFV_LABEL})
        rep["via_in_pad"] = vip_log
        cnt["vip_bga_packages"] = len(vip_log["bga_packages"])
    # PCBR_BGA_MINVIA=1 (director 11-14, default off): the BGA package regions are written for the VIAMIN records
    # even on a board without neck rows
    minvia = (not href) and os.environ.get("PCBR_BGA_MINVIA", "0") == "1"
    arrays = all_arrays if (arr_rows or (minvia and any(not a_.get("not_bga") for a_ in all_arrays))) else []
    for a in arrays:  # leak-free only: a BGA package's region and rows (PCBR_HUMAN_REF / judge side: as before)
        a["is_bga"] = (not href) and not a.get("not_bga")
    if any(a["is_bga"] for a in arrays):
        for r in bga_arr_rows:
            if r["pid_neck"] == -2:
                pid = next((i for i, p in enumerate(profiles_m) if p["cls"] == r["cls"] and p["width"] == r["w_min"]
                            and p["clr"] == r["_neck_clr"]), None)
                if pid is None:
                    pid = len(profiles_m)
                    profiles_m.append({"cls": r["cls"], "width": r["w_min"], "clr": r["_neck_clr"]})
                r["pid_neck"] = pid
    for r in plain_rows + bga_arr_rows:
        r.pop("_neck_clr", None)
    arr_regions = [{"mode": "E", "layers": "*", "name": "array:%s" % a["ref"],
                    "polys": [[a["bga_ring"] if a["is_bga"] else a["ring"]]]} for a in arrays]
    keep = len(regions_m) > 1
    if any_neck and not keep:
        trows = [r for r in trows if r["rid"] != 1]
        warn("no courtyards: courtyard neck-down rows dropped%s" % (" (pin-array rows kept)" if arrays else ""))
    if hr is not None:  # rule regions follow region 1 (neck) and the array regions; ids shift as needed
        rid_map = hr.finish_regions(keep, regions_m[1]["polys"] if keep else [], arr_regions)
        for r in trows + vrows:
            r["rid"] = rid_map[r["rid"]]
        regions_m = hr.regions
        for k_, v_ in hr.cy_stats.items():
            cnt["rule_" + k_] = v_
    else:
        regions_m = regions_m + arr_regions
    # S0 determinism (coordinator 11-14): RPOLY canonical like FILL (vertices within CANON_EPS_NM of the kept
    # boundary dropped, start at the smallest vertex, outer / hole orientation, holes and polygons sorted)
    regions_m = [dict(rg, polys=sorted(canon_poly(p_) for p_ in rg["polys"])) for rg in regions_m]
    first_arr = 1 + (1 if keep else 0)
    for k, a in enumerate(arrays):
        a["rid"] = first_arr + k
        for r in (bga_arr_rows if a["is_bga"] else plain_rows):
            trows.append(dict(r, rid=a["rid"]))
    if not href:
        # user ruling 11-14 as amended (designer values stand): the board's clearances stay; only an unmakeable one
        # (designer_unset) gets the floor, 0.0762 mm in the BGA regions, 0.0889 mm elsewhere (TRACKRULE and PROFILE
        # clearances; VIARULE unchanged: the ruling names track-track, track-pad, track-zone)
        arr_rids = {a["rid"] for a in arrays if a["is_bga"]}
        bga_pids = {r["pid_neck"] for r in trows if r["rid"] in arr_rids}
        other_pids = ({r["pid_opt"] for r in trows} | {r["pid_neck"] for r in trows if r["rid"] not in arr_rids}
                      | {g["pid_neck"] for g in guide_rows})
        n_r = n_p = 0
        for r in trows + guide_rows:
            f_ = FAB_FLOOR_BGA_NM if r["rid"] in arr_rids else FAB_FLOOR_NM
            if designer_unset(r["clr"], fab_impl):
                r["clr_rules"] = r["clr"]  # the rules' value, for the engine check of pass 2
                r["clr"] = f_
                n_r += 1
        for pid, p in enumerate(profiles_m):
            f_ = FAB_FLOOR_BGA_NM if (pid in bga_pids and pid not in other_pids) else FAB_FLOOR_NM
            if designer_unset(p["clr"], fab_impl):
                p["clr"] = f_
                n_p += 1
        cnt["trackrule_clr_unset_floor"] = n_r
        cnt["profile_clr_unset_floor"] = n_p
        cnt["bga_neck_rows"] = sum(1 for r in trows if r["rid"] in arr_rids and r["pid_neck"] >= 0)
        cnt["bga_neck_rows_impedance"] = sum(1 for r in trows if r["rid"] in arr_rids and r["pid_neck"] >= 0
                                             and r["cls"] in imp_cls)
        cnt["bga_regions"] = len(arr_rids)
    # BGA escape vias at the class's minimum padstack (director 11-14), and the leak-free through padstacks for the
    # judge (both sides): fab_via {class: {rule, min, verdict}}
    fab_via = {}
    sid_t = next((i for i, sp in enumerate(span_list) if sp["kind"] == "through"), None)
    if sid_t is not None:
        import oracle as _orc
        sp_t = span_list[sid_t]
        chk_was, o.do_check = o.do_check, False
        for ci in range(len(class_names)):
            net_item_, netname_ = rep_net.get(ci, (None, None))
            try:
                imp_ = o.via(net_item_, netname_ or "", cu[sp_t["top"]], cu[sp_t["bot"]], "through",
                             cu[sp_t["top"]:sp_t["bot"] + 1])
            except Exception as ex:  # noqa: BLE001
                warn("fab_via %s: %r" % (class_names[ci], ex))
                continue
            dia_, drill_ = imp_["dia"], imp_["drill"]
            dmin_, hmin_, amin_ = int(ds.m_ViasMinSize), int(ds.m_MinThroughDrill), int(ds.m_ViasMinAnnularWidth)
            src_ = "board setup"
            if hr is not None:
                item_ = {"cls": ci, "kind": "via", "regions": set()}
                sd_ = _orc.resolve_single(hr.compiled, "via_diameter", item_)
                sh_ = _orc.resolve_single(hr.compiled, "hole_size", item_)
                sa_ = _orc.resolve_single(hr.compiled, "annular_width", item_)
                dia_ = max(sd_["opt"] if sd_["opt"] is not None else dia_, sd_["min"] or 0)
                drill_ = max(sh_["opt"] if sh_["opt"] is not None else drill_, sh_["min"] or 0)
                if sd_["max"] is not None:
                    dia_ = min(dia_, sd_["max"])
                if sh_["max"] is not None:
                    drill_ = min(drill_, sh_["max"])
                dia_, drill_ = even_up(dia_), even_up(drill_)
                if sd_["min"] is not None or sh_["min"] is not None or sa_["min"] is not None:
                    src_ = "DRU via rule (%s)" % ", ".join(sorted({str(x) for x in sd_["rules"] + sh_["rules"]
                                                                   + sa_["rules"]}))
                dmin_ = sd_["min"] if sd_["min"] is not None else dmin_
                hmin_ = sh_["min"] if sh_["min"] is not None else hmin_
                amin_ = sa_["min"] if sa_["min"] is not None else amin_
            mdia_, mdrill_, ver_ = via_min_padstack(hmin_, dmin_, amin_)
            gain_ = mdia_ is not None and mdia_ <= dia_ and mdrill_ <= drill_ and (mdia_, mdrill_) != (dia_, drill_)
            fab_via[class_names[ci]] = {"rule": [dia_, drill_], "min": None if mdia_ is None else [mdia_, mdrill_],
                                        "inputs": {"drill": hmin_, "dia": dmin_, "annular": amin_, "source": src_},
                                        "verdict": ver_ + ([] if gain_ or mdia_ is None else ["no gain"]),
                                        "usable": bool(gain_)}
        o.do_check = chk_was
        for ci in range(len(class_names)):  # the judge's via_below_class: every through padstack the rules give
            if class_names[ci] in fab_via:
                fab_via[class_names[ci]]["rule_padstacks"] = sorted(
                    {(r["dia"], r["drill"]) for r in vrows if r["cls"] == ci and r["sid"] == sid_t})
    rep["fab_via"] = fab_via
    viamin_m = []
    if minvia:
        rule_cls = {r["cls"] for r in vrows if r["sid"] == sid_t and r["rid"] == 0}
        for a in arrays:
            if not a["is_bga"]:
                continue
            for ci in sorted(rule_cls):
                fv = fab_via.get(class_names[ci])
                if fv and fv["usable"]:
                    viamin_m.append({"cls": ci, "sid": sid_t, "rid": a["rid"], "dia": fv["min"][0],
                                     "drill": fv["min"][1]})
        rep["bga_minvia"] = {
            "on": True, "records": len(viamin_m),
            "regions": [{"ref": a["ref"], "rid": a["rid"], "box": a["bga_ring"]} for a in arrays if a["is_bga"]],
            "per_class": {class_names[ci]: {"viarule": fab_via.get(class_names[ci], {}).get("rule"),
                                            "min": fab_via.get(class_names[ci], {}).get("min"),
                                            "verdict": fab_via.get(class_names[ci], {}).get("verdict"),
                                            "written": any(r["cls"] == ci for r in viamin_m)}
                          for ci in sorted(rule_cls)}}
    if NECK_TOL_DROPPED:
        rep["neck_within_tol"] = [{"class_w_nm": w_, "neck_nm": n_, "tol_nm": neck_tol(w_)}
                                  for w_, n_ in sorted(NECK_TOL_DROPPED)]
    if o.dp_unset:
        rep["dp_defaults_applied"] = {"width_to_class_track_width": sorted(o.dp_applied),
                                      "implicit_gap_rule_not_written": sorted(hr.dp_gap_skipped) if hr is not None
                                      else []}
    rep["fab_rule"] = {
        "rule": "user ruling 11-14 as amended (designer values stand)",
        "floor_nm": FAB_FLOOR_NM, "floor_bga_nm": FAB_FLOOR_BGA_NM, "unmakeable_nm": FAB_UNMAKEABLE_NM,
        "designer_min_nm": FAB_DESIGNER_MIN_NM, "bga_margin_nm": FAB_BGA_MARGIN_NM, "neck_tol_min_nm": NECK_TOL_MIN_NM,
        "pair_neck_tol_nm": FAB_PAIR_NECK_TOL_NM, "implausible_settings": fab_impl,
        "board_min_width_nm": int(ds.m_TrackMinWidth), "board_min_clearance_nm": int(ds.m_MinClearance),
        "class_width_nm": {class_names[c]: {str(li): w for (c2, li), w in sorted(class_w.items()) if c2 == c}
                           for c in sorted({c for c, _ in class_w})},
        "class_rule_min_nm": {class_names[c]: {str(li): w for (c2, li), w in sorted(class_rmin.items()) if c2 == c}
                              for c in sorted({c for c, _ in class_rmin})},
        "class_clearance_nm": {class_names[c]: v for c, v in sorted(class_clr.items())},
        # impedance / pair classes whose matched DRU track_width rule sets a min below opt: they may neck to it
        # anywhere (never below the board minimum or the vendor floor, director 11-14)
        "class_dru_min_nm": {class_names[c]: {str(li): w for (c2, li), w in sorted(class_dru_min.items()) if c2 == c}
                             for c in sorted({c for c, _ in class_dru_min})},
        # the same rule for the pair gap: routed at opt, necked only to a DRU diff_pair_gap min below opt
        # (anywhere) or inside a BGA region (judge pair_gap_neck)
        "pair_gap_nm": pair_gap_windows(o, rep["impedance"].get("pairs", []), cons, len(cu)),
        "net_class": {net_names[i]: class_names[net_cls[i]] for i in range(1, len(net_names))}}
    imp_c = sorted({net_cls[i] for i in imp_ids})
    rep["impedance"]["class_min_width_nm"] = {class_names[c]: {str(li): w for (c2, li), w in sorted(class_w.items()) if c2 == c}
                                              for c in imp_c}
    if arrays:
        cnt["array_regions"] = len(arrays)
        rep["array_regions"] = [{"rid": a["rid"], "ref": a["ref"], "grid": "%dx%d" % (a["nx"], a["ny"]), "n": a["n"],
                                 "pitch": [a["px"], a["py"]], "box": a["ring"]} for a in arrays]
    # guide_W necks (coordinator 11-14, after G's isolation of f53db47: 16 PW-679 losses, 14 gains, all from the
    # region-0 neck). board.pcbr: PCBR_GUIDE_NECK = off (default; no guide neck, as before f53db47) | pads (only
    # around pads a guide-width track cannot leave) | all (f53db47's region-0 neck). Whenever a guide class has a
    # neck, the `all` variant is also written as board_neck.pcbr (same model otherwise) for the pipeline's
    # two-variant S3 (D's hook: route both, keep the better by our own measure).
    guide_mode = os.environ.get("PCBR_GUIDE_NECK", "off")
    rep["guide_neck_mode"] = guide_mode if guide_rows else None
    trows_neck = regions_neck = None
    if guide_rows and hr is None:
        trows_neck = [dict(r) for r in trows]
        for g in guide_rows:
            for r in trows_neck:
                if r["rid"] == 0 and r["cls"] == g["cls"] and r["layers"] == g["layers"]:
                    r.update(w_min=g["w_min"], pid_neck=g["pid_neck"])
        regions_neck = list(regions_m)
    if guide_rows and hr is None and guide_mode == "all":
        trows = [dict(r) for r in trows_neck]
    elif guide_rows and hr is None and guide_mode == "pads":
        # Only around pads that a guide-width track cannot leave (guide_blocked_pads): each such pad's bounding box
        # grown by its footprint's pad pitch (nearest other pad centre), clamped to [0.5, 1.5] mm, single pads 0.5.
        blocked = guide_blocked_pads(pads_m, net_cls, guide_rows, profiles_m)
        rep["guide_blocked_pads"] = [{"ref": fps_m[pads_m[pi]["fp"]]["ref"], "num": pads_m[pi]["num"],
                                      "net": net_names[pads_m[pi]["net"]]} for pi in blocked][:100]
        cnt["guide_blocked_pads"] = len(blocked)
        sets = []
        kp = [pad for fp in fp_list for pad in fp.Pads()]  # pads_m order (pad loop above)
        for pi in blocked:
            pad = kp[pi]
            fp = pad.GetParentFootprint()
            me = pad.GetPosition()
            dmin = min((math.hypot(me.x - q.GetPosition().x, me.y - q.GetPosition().y) for q in fp.Pads()
                        if (q.GetPosition().x, q.GetPosition().y) != (me.x, me.y)), default=None)
            grow_d = int(min(max(dmin if dmin is not None else 500_000, 500_000), 1_500_000))
            bb = pad.GetBoundingBox()
            x0, y0 = int(bb.GetX()) - grow_d, int(bb.GetY()) - grow_d
            x1, y1 = int(bb.GetRight()) + grow_d, int(bb.GetBottom()) + grow_d
            sets.append(ps_from_polys(pcbnew, [[[(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]]))
        gp = ps_polys(ps_union(sets)) if sets else []
        if gp:
            gid = len(regions_m)
            regions_m.append({"mode": "E", "layers": "*", "name": "guide_pads", "polys": gp})
            for r in guide_rows:
                trows.append(dict(r, rid=gid))
            cnt["guide_pad_region_polys"] = len(gp)

    # -- nets ------------------------------------------------------------------------------------
    n_vias = len(vias)
    nets_m = [{"name": "", "cls": 0, "vcap": 0, "kind": "X"}]
    for i in range(1, len(net_names)):
        # vcap. Leak-free (interim, leak-free baseline, coordinator 11-14): -1 (unlimited), the value every net got on
        # boards where the human has vias; DRU via_count caps below. PCBR_HUMAN_REF / judge side: 0 on boards where the
        # human has no via (pre-guard rule).
        nets_m.append({"name": net_names[i], "cls": net_cls[i], "vcap": 0 if (href and n_vias == 0) else -1,
                       "kind": "Z" if i in zone_nets else "S"})
    diffpairs = []  # `cons` (net_constraints) was computed with the classes (impedance nets)
    if hr is not None:
        import oracle as _oracle
        # DRU via_count caps -> NET vcap (FORMAT.md §1.6)
        for i in range(1, len(nets_m)):
            s = _oracle.resolve_single(hr.compiled, "via_count", {"cls": net_cls[i], "kind": "via", "regions": set()})
            if s["max"] is not None:
                cap = int(s["max"])
                nets_m[i]["vcap"] = cap if nets_m[i]["vcap"] < 0 else min(cap, nets_m[i]["vcap"])
                bump("nets_vcap_from_via_count")
        # name-detected differential pairs (KiCad MatchDpSuffix + partner exists), P first
        nid_by_name = {net_names[i]: i for i in range(1, len(net_names))}
        for i in range(1, len(net_names)):
            pol, comp, _base = hr.ni.partner(net_names[i])
            if pol > 0 and comp in nid_by_name:
                diffpairs.append((i, nid_by_name[comp]))

    tented = bool(getattr(ds, "m_TentViasFront", True)) and bool(getattr(ds, "m_TentViasBack", True))
    rules = [("min_clearance", ds.m_MinClearance), ("min_track_width", ds.m_TrackMinWidth),
             ("min_via_diameter", ds.m_ViasMinSize), ("min_through_drill", ds.m_MinThroughDrill),
             ("min_uvia_diameter", ds.m_MicroViasMinSize), ("min_uvia_drill", ds.m_MicroViasMinDrill),
             ("min_annular", getattr(ds, "m_ViasMinAnnularWidth", 0)),
             ("copper_edge_clearance", ds.m_CopperEdgeClearance), ("hole_clearance", ds.m_HoleClearance),
             ("hole_to_hole", ds.m_HoleToHoleMin), ("mask_to_copper", ds.m_SolderMaskToCopperClearance),
             ("via_mask_margin", -1 if tented else ds.m_SolderMaskExpansion),
             # KiCad's solder_mask_min_width: the web its mask test requires between two apertures (an untented via's
             # aperture vs a pad's, A16 change request B2; board.rs ignores the key until it is used)
             ("mask_min_web", int(getattr(ds, "m_SolderMaskMinWidth", 0) or 0)),
             # A7 / FORMAT.md Change 2026-11-14 item 4: ours min(kicad_eps/5, 100), human copper kicad_eps
             ("eps", min(int(ds.GetDRCEpsilon()) // 5, 100)), ("kicad_eps", int(ds.GetDRCEpsilon()))]
    if href:  # the human's via count and WL (S3 / S5 via price): PCBR_HUMAN_REF / judge side only (leak guard)
        rules += [("human_vias", n_vias), ("human_wl", int(round(wl_kicad)))]
    # DRC severities of the relations the checker models (informational RULE keys sev_<type>:
    # 0 ignore, 1 warning, 2 error; the judge counts errors only). From the .kicad_pro.
    sev = {}
    try:
        pro = json.load(open(pro_path, encoding="utf-8"))
        sev = pro.get("board", {}).get("design_settings", {}).get("rule_severities", {}) or {}
    except Exception as ex:  # noqa: BLE001
        warn("no rule severities: %r" % (ex,))
    a16 = a16_mode() != "0"
    # PCBR_DRCFIX=1, router side only: holes_co_located's severity too (check.rs reports co-located drills under the
    # switch; KiCad's default is a warning, some projects make it an error)
    sev_keys = SEV_KEYS + (("holes_co_located",) if gm_item_on else ())
    for k in sev_keys:
        if k in sev:
            v = SEV_CODE.get(str(sev[k]), 2)
            if a16 and k in A16_KEYS:
                rules.append(("proj_sev_" + k, v))  # informational: board.rs reads sev_* only
                if v != 2:
                    bump("a16_enforced_" + k)
                v = 2
            rules.append(("sev_" + k, v))
    rep["severities"] = {k: sev.get(k) for k in sev_keys if k in sev}
    rep["a16"] = a16_mode()
    # FORMAT.md item 16 (M6's change request, API.md 11-14): KiCad 9 counts via heights in matched lengths.
    # calib_hard.length_rules gives the lines from the file's `(stackup ...)`; a file without one gets KiCad's
    # default stack-up (tune_kicad.default_stackup_rules, BOARD_STACKUP::BuildDefaultStackupList), as M6's copies.
    try:
        import calib_hard
        import tune_kicad
        lr = [x for x in calib_hard.length_rules(b, cu) if x.startswith("RULE len_")]
        if nl > 1 and not any(x.startswith("RULE len_d_") for x in lr):
            lr += tune_kicad.default_stackup_rules(pcb, nl)
            bump("len_default_stackup")
        for x in lr:
            _, k, v = x.split()
            rules.append((k, int(v)))
        bump("len_rules", len(lr))
    except Exception as ex:  # noqa: BLE001
        warn("no length rules (FORMAT item 16): %r" % (ex,))

    # SOURCE: the input's file name only on the router side, so board.pcbr (and the hash every routes file carries)
    # does not depend on the work dir (leak test: two runs must be byte-identical)
    model = {"name": bid or os.path.basename(stem), "source": pcb if href else os.path.basename(pcb),
             "rules": rules, "layers": layers_m,
             "spans": span_list, "regions": regions_m, "classes": class_names, "profiles": profiles_m,
             "trackrules": trows, "viarules": vrows, "pairclr": [], "nets": nets_m, "fps": fps_m, "pads": pads_m,
             "graphics": graphics_m, "gmasks": gmasks_m, "holes": holes_m, "outline": outline_m, "edges": edges_m,
             "keepouts": keepouts_m, "zones": zones_m}
    if minvia:  # PCBR_BGA_MINVIA=1 only (switch off: no VIAMIN record, board.pcbr unchanged)
        model["viamin"] = viamin_m
    if hr is not None:
        default_nc = int(ds.m_NetSettings.GetDefaultNetclass().GetClearance())
        model["class_nc_clr"] = [int(o.netclass(rep_net[ci][1]).GetClearance()) if rep_net[ci][1] else default_nc
                                 for ci in range(len(class_names))]
        model["crules"] = [r for r in hr.compiled if r["ok"]]
        if not href:
            # user ruling 11-14 as amended (designer values stand): the checker's clearance rules (a matching CRULE
            # replaces the implicit clearance, check.rs clr_pair) and net-class clearances keep the board's values;
            # only an unmakeable one (designer_unset) gets the 0.0889 mm floor. CRULEs carry no BGA region, so the
            # 0.0762 mm BGA floor is not used there (conservative). The rules' own values stay for pass 2's engine
            # check (class_nc_clr_rules, _compiled_all).
            model["class_nc_clr_rules"] = list(model["class_nc_clr"])
            model["class_nc_clr"] = [FAB_FLOOR_NM if designer_unset(v, fab_impl) else int(v)
                                     for v in model["class_nc_clr"]]
            n_cr = 0
            n_cw = 0
            for k_, r in enumerate(model["crules"]):
                if r["type"] == "clearance" and r["min"] is not None and designer_unset(r["min"], fab_impl):
                    model["crules"][k_] = dict(r, min=FAB_FLOOR_NM, min_rules=r["min"])
                    n_cr += 1
                elif r["type"] == "track_width" and r["max"] is not None and designer_unset(r["max"], fab_impl):
                    # an unmakeable DRU width maximum would forbid the floor itself (unset widths get the floor)
                    model["crules"][k_] = dict(r, max=FAB_FLOOR_NM, max_rules=r["max"])
                    n_cw += 1
            cnt["crule_clr_unset_floor"] = n_cr
            cnt["crule_wmax_unset_floor"] = n_cw
            if os.environ.get("PCBR_PAIR_CLASSGAP", "0") == "1":
                # PCBR_PAIR_CLASSGAP=1 (coordinator 11-15, B's record; default off, board.pcbr unchanged): per S0
                # class holding a KiCad diff pair, its effective net class's diff-pair gap as an opt-only
                # diff_pair_gap CRULE named "implicit:class_dp <class>", appended after the DRU rows (CRULE ids
                # stay as they are); KiCad's DRC never checks it. None for a class whose DP values do not bind.
                cg_rows = []
                for ci in sorted({net_cls[i] for p_ in diffpairs for i in p_}):
                    nm_ = next(net_names[i] for p_ in diffpairs for i in p_ if net_cls[i] == ci)
                    nc_ = o.netclass(nm_)
                    if o.dp_is_unset(nc_) or int(nc_.GetDiffPairGap()) <= 0:
                        continue
                    cg_rows.append({"type": "diff_pair_gap", "layers": None, "min": None,
                                    "opt": int(nc_.GetDiffPairGap()), "max": None,
                                    "rule": "implicit:class_dp", "args": [str(nc_.GetName())],
                                    "terms": [((ci,), "*", "*", "*")], "ok": True, "implicit_class_dp": True})
                model["crules"].extend(cg_rows)
                rep["pair_classgap_rows"] = [{"class": class_names[r["terms"][0][0][0]], "kicad_class": r["args"][0],
                                              "gap": r["opt"]} for r in cg_rows]
        model["diffpairs"] = diffpairs
        model["lrules"], rep["lrules_not_written"] = hr.lrules()
        cnt["lrules"] = len(model["lrules"])
        cnt["crules"] = len(model["crules"])
        cnt["cterms"] = sum(len(r["terms"]) for r in model["crules"])
        cnt["diffpairs"] = len(diffpairs)
        cnt["rule_classes"] = len(class_names)
        cnt["rule_regions"] = len(regions_m) - 1
    if lres is not None:  # PCBR_ROLES=merged: FORMAT.md Change 2026-11-14i records (LAYERS_MERGED.md 1.6, P2 writer)
        model["layer_roles"] = layer_roles.s0_records(lres, lfacts, lrows, model.get("crules"), len(class_names),
                                                      imp_ids)
        rep["class_bans"] = [{"rule": model["crules"][bn["k"]]["rule"], "crule": bn["k"], "layers": bn["layers"],
                              "classes": [class_names[c_] for c_ in bn["classes"]]}
                             for bn in model["layer_roles"]["bans"]]
        cnt["class_bans"] = len(model["layer_roles"]["bans"])
        cnt["protected_nets"] = len(model["layer_roles"]["protected"])
    if not href and vip_mode == "nofit":
        # PCBR_VIP=nofit (design\VIP_NOFIT_RULE_20261120.md section 6): S0's own no-fit list from the stripped board
        # and the rules S0 compiled (py\nofit_list.py); the grant is a VIPIN record per listed footprint and class
        # (FP vip as declared); the via_in_pad block gets mode "nofit", the POFV-labelled bga_packages, the records
        # and the in-pad padstack per class
        vip_nofit_block(pcbnew, fp_list, pads_m, fps_m, bga_nofit, vip_log, cnt, model=model, ctx_nofit=dict(
            net_cls=net_cls, class_names=class_names, vrows=vrows, sid_t=sid_t, hr=hr,
            rid_map=rid_map if hr is not None else None,
            regions=regions_m, ds=ds, fab_impl=fab_impl, cu=cu, nl=nl, fab_via=fab_via,
            nc_clr=model.get("class_nc_clr_rules"), opt_nm=opt_nm, warn=warn, n_cu=len(cu), orig_sha=orig_sha))
    for f in fps_m:
        f["vip"] = bool(f["vip"])
    board_path = os.path.join(outdir, "board.pcbr")
    model_main = model
    if trows_neck is not None and guide_mode == "off":
        # without the guide necks board.pcbr is f53db47^'s: their (unused) profiles are left out, ids compacted
        drop = {g["pid_neck"] for g in guide_rows}
        if not any(r["pid_neck"] in drop or r["pid_opt"] in drop for r in trows):
            keep_ids = [i for i in range(len(profiles_m)) if i not in drop]
            remap = {old: new for new, old in enumerate(keep_ids)}
            model_main = dict(model, profiles=[profiles_m[i] for i in keep_ids],
                              trackrules=[dict(r, pid_opt=remap[r["pid_opt"]],
                                               pid_neck=remap[r["pid_neck"]] if r["pid_neck"] >= 0 else -1) for r in trows])
    h = pcbr_io.write_board(board_path, model_main)
    if trows_neck is not None:
        # the guide-neck variant (see the guide_W block): only TRACKRULE / REGION differ from board.pcbr
        rep["board_neck_hash"] = pcbr_io.write_board(os.path.join(outdir, "board_neck.pcbr"),
                                                     dict(model, trackrules=trows_neck, regions=regions_neck))
        cnt["board_neck_written"] = 1
    elif os.path.exists(os.path.join(outdir, "board_neck.pcbr")):  # a stale variant (e.g. a PCBR_NECKS=0 rerun)
        os.remove(os.path.join(outdir, "board_neck.pcbr"))

    vias_out = [{k: v for k, v in vr.items() if not k.startswith("_")} for vr in via_recs]
    if href:  # judge side (or PCBR_HUMAN_REF=1): the human's copper
        pcbr_io.write_routes(os.path.join(outdir, "human.routes"),
                             {"stage": "human", "tracks": human_tracks, "vias": vias_out, "open": [], "arcs": human_arcs,
                              "stats": {"tracks": len(human_tracks), "vias": len(vias_out)}}, h)
    if hr is not None and href:
        # calibration board: the same + the source board's zone fill copper (CU Z)
        model["zone_cu"] = zone_cu
        h_cal = pcbr_io.write_board(os.path.join(outdir, "board_cal.pcbr"), model)
        pcbr_io.write_routes(os.path.join(outdir, "human_cal.routes"),
                             {"stage": "human", "tracks": human_tracks, "vias": vias_out, "open": [],
                              "arcs": human_arcs, "stats": {"tracks": len(human_tracks), "vias": len(vias_out)}}, h_cal)
        del model["zone_cu"]
    if hr is not None:
        cons["board_pcbr_hash"] = h
        with open(os.path.join(outdir, "constraints.json"), "w", encoding="utf-8") as f:
            json.dump(cons, f, indent=1)
        # pass-2 input (ingest.py fill): the model without zone copper, zone uuids, class facts
        model2 = dict(model)
        model2["_class_reps"] = [rep_net[ci][1] for ci in range(len(class_names))]
        model2["_compiled_all"] = hr.compiled
        model2["_net_cls"] = net_cls
        model2["_pad_uuids"] = pad_uuids
        model2["_pad_labels"] = ["%s-%s" % (fps_m[p["fp"]]["ref"], p["num"]) for p in pads_m]
        with open(os.path.join(outdir, "model.json"), "w", encoding="utf-8") as f:
            json.dump(model2, f, default=_json_default)

    # -- bare board + stats ----------------------------------------------------------------------
    bare_path = os.path.join(outdir, "bare.kicad_pcb")
    pcbnew.SaveBoard(bare_path, b)
    copy_project("bare")
    bare_st = kboard.stats(b)
    with open(os.path.join(outdir, "bare_stats.json"), "w", encoding="utf-8") as f:
        json.dump(bare_st, f, indent=1)

    # -- human stats -----------------------------------------------------------------------------
    wm = pcbr_io.wl_metrics(model, human_tracks, vias_out)
    net_vias = {}
    for vr in via_recs:
        nn = net_names[vr["net"]]
        net_vias[nn] = net_vias.get(nn, 0) + 1
    via_types = {}
    for vr in via_recs:
        k = span_list[vr["sid"]]["kind"]
        via_types[k] = via_types.get(k, 0) + 1
    nets_with_pads = set(net_names[p["net"]] for p in pads_m if p["net"] > 0)
    hs = {
        "id": bid, "pcb": pcb, "ingest_version": INGEST_VERSION,
        "copper_layers": nl, "footprints": len(fp_list), "pads": len(pads_m),
        "nets_with_pads": len(nets_with_pads),
        "segments": len(segs), "arcs": len(arcs), "vias": n_vias, "via_types": via_types,
        "via_in_pad": vip_vias,
        "wirelength_mm": wl_kicad * 1e-6,
        "wl_trim_mm": (wl_kicad - wm["trim_saved"]) * 1e-6,
        "wl_center_mm": (wl_kicad + wm["center_add"]) * 1e-6,
        "trim": {"saved_mm": wm["trim_saved"] * 1e-6, "ends_in_pad": wm["ends_in_pad"],
                 "ends_trimmed": wm["ends_trimmed"], "segs_dropped": wm["segs_dropped"],
                 "center_add_mm": wm["center_add"] * 1e-6, "chord_wl_mm": wm["wl"] * 1e-6},
        "min_track_width_mm": (min(widths) * 1e-6) if widths else None,
        "unconnected": human_unconnected,
        "connections": bare_st.get("unconnected"),
        "nets_with_vias": sum(1 for v in net_vias.values() if v > 0),
        "net_vias": net_vias,
        "net_wl_mm": {k: v * 1e-6 for k, v in net_wl.items()},
        "zone_nets": sorted(net_names[i] for i in zone_nets),
        "zones": len(copper_zones), "rule_areas": len(zones_all) - len(copper_zones),
        "custom_rules": rep["custom_rules"],
        "spans": span_list,
        "classes": {class_names[r["cls"]]: {"route_w": profiles_m[r["pid_opt"]]["width"] if r["pid_opt"] >= 0 else r["w_min"],
                                            "clr": r["clr"]} for r in trows if r["rid"] == 0},
        "board_pcbr_hash": h,
        "pcbr_counts": {"pads": len(pads_m), "holes": len(holes_m), "graphics": len(graphics_m),
                        "edges": len(edges_m), "keepouts": len(keepouts_m), "zones": len(zones_m),
                        "profiles": len(profiles_m), "classes": len(class_names), "regions": len(regions_m)},
        "ingest_one_s": round(time.time() - t0, 2),
    }
    if hr is not None:
        hs.update({"rule_file": rep["rule_file"], "rule_classes": len(class_names), "crules": cnt.get("crules"),
                   "dru_not_written": len(rep.get("dru_not_written", [])), "diffpairs": len(diffpairs),
                   "zone_cu_pieces": cnt.get("zone_cu_pieces", 0),
                   "human_via_unflashed_layers": cnt.get("human_via_unflashed_layers", 0),
                   "pass": 1})
    # the human DRC (batch mode, kicad-cli after this process) does not depend on this code: keep it
    # when `one` is re-run on the same board (pipeline.py S0)
    hp = os.path.join(outdir, "human_stats.json")
    if href and os.path.exists(hp):
        try:
            old = json.load(open(hp, encoding="utf-8"))
            if old.get("pcb") == pcb:
                for k, v in old.items():
                    if k.startswith("drc_") or k == "ingest_s":
                        hs[k] = v
        except Exception:  # noqa: BLE001
            pass
    try:   # the load copy (hard: _nodru; else _load, MERGED.md Q1 1.3) is not kept
        shutil.rmtree(os.path.join(outdir, "_nodru" if hard else "_load"))
    except Exception:  # noqa: BLE001
        pass
    if href:
        with open(hp + ".tmp", "w", encoding="utf-8") as f:
            json.dump(hs, f, indent=1)
        os.replace(hp + ".tmp", hp)
    # router-side statistics: nothing human-derived (the keys of human_stats.json that only read the input)
    s0 = {k: hs[k] for k in ("id", "ingest_version", "copper_layers", "footprints", "pads", "nets_with_pads",
                             "connections", "zone_nets", "zones", "rule_areas", "custom_rules", "spans", "classes",
                             "board_pcbr_hash", "pcbr_counts")}
    s0.update({"input": os.path.basename(pcb) if not href else pcb, "human_ref": href, "judge_side": judge,
               "spans_not_offered": len(rep.get("spans_not_offered", [])),
               "necks": sum(1 for r in oracle_rep if r.get("neck") is not None),
               "ingest_one_s": round(time.time() - t0, 2)})
    if hr is not None:
        s0.update({"rule_file": os.path.basename(rep["rule_file"] or "") or None, "rule_classes": len(class_names),
                   "crules": cnt.get("crules"), "dru_not_written": len(rep.get("dru_not_written", [])),
                   "diffpairs": len(diffpairs), "pass": 1})
    with open(os.path.join(outdir, "s0_stats.json"), "w", encoding="utf-8") as f:
        json.dump(s0, f, indent=1)
    if not href:
        for name in ("human.routes", "human_stats.json", "human_cal.routes", "board_cal.pcbr", "ref.kicad_pcb",
                     "ref.kicad_pro", "ref.kicad_dru"):  # stale judge files of an earlier pre-guard run
            if os.path.exists(os.path.join(outdir, name)):
                os.remove(os.path.join(outdir, name))
                bump("stale_judge_files_removed")
    if own_rules is not None:   # PCBR_S0_OWNRULES=1: what S0 compiled from the project file it loaded
        own_rules["values"] = own_rules_values(o, ds, pro_json, class_names, rep_net, net_names)
        rep["own_rules"] = own_rules
    rep["seconds"] = round(time.time() - t0, 2)
    with open(os.path.join(outdir, "ingest_report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    if href:
        print(json.dumps({"id": bid, "ok": True, "vias": n_vias, "wl_mm": round(wl_kicad * 1e-6, 2),
                          "wl_trim_mm": round(hs["wl_trim_mm"], 2), "pads": len(pads_m),
                          "selfcheck_bad": len(selfcheck_bad), "s": rep["seconds"]}))
    else:
        print(json.dumps({"id": bid, "ok": True, "pads": len(pads_m), "spans": len(span_list),
                          "selfcheck_bad": len(selfcheck_bad), "s": rep["seconds"]}))
    return 0


# ----------------------------------------------------------------------------------------------
# pass 2 of a hard board (KiCad python): bare fill with the custom rules + engine check

def _synthetic_track(pcbnew, b, net_item, layer, a, e, width):
    from oracle import SYNTHETIC_ALIVE
    t = pcbnew.PCB_TRACK(b)
    SYNTHETIC_ALIVE.append(t)  # never freed: KiCad caches per-item facts by address (oracle.py)
    t.SetStart(pcbnew.VECTOR2I(int(a[0]), int(a[1])))
    t.SetEnd(pcbnew.VECTOR2I(int(e[0]), int(e[1])))
    t.SetWidth(int(width))
    t.SetLayer(layer)
    if net_item is not None:
        t.SetNet(net_item)
    return t


_NPTH_PTH_TWIN = {}


def pad_copper_clearance(pcbnew, pad, layer):
    """KiCad's own copper clearance of a pad on `layer`. PAD::GetOwnClearance answers the HOLE clearance
    for an NPTH pad, but KiCad's copper DRC tests NPTH pad copper (pad larger than its drill) with the
    CLEARANCE constraint (probed 11-14 on H02 J18: kicad-cli reports "netclass 'Default' 0.1 mm" against
    a via, with the board's hole clearance 0.2 mm). A PTH twin of the pad (same footprint parent, net,
    local overrides; never freed, see oracle.SYNTHETIC_ALIVE) gives the CLEARANCE value."""
    if pad.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH:
        return int(pad.GetOwnClearance(layer))
    key = str(pad.m_Uuid.AsString())  # python wrappers are short-lived: key by the item, not id()
    tw = _NPTH_PTH_TWIN.get(key)
    if tw is None:
        from oracle import SYNTHETIC_ALIVE
        try:
            tw = pad.Duplicate(False)
        except TypeError:
            tw = pad.Duplicate()
        if hasattr(tw, "Cast"):
            tw = tw.Cast()
        tw.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        SYNTHETIC_ALIVE.append(tw)
        _NPTH_PTH_TWIN[key] = tw
    return int(tw.GetOwnClearance(layer))


def thermal_records(pcbnew, b, m, by_uuid, lidx):
    """FORMAT.md Change 2026-11-14e item 22: THERMAL records of a filled bare board (pass 2: no tracks, no vias,
    zones just filled with the board's rules). Geometry and selection as py\\calib_thermal.py (B, M0b; KiCad 9
    ZONE_FILLER::buildThermalSpokes), whose helpers are used: every (pad, zone, layer) with thermal connection
    (pad override, else footprint, else zone; `tht` = thermal for PTH pads only), pad flashed on the layer, spoke
    width (pad override, else zone) capped at the pad's smaller size and >= the zone min width, pad box grown by
    gap + maxError touching the zone box, custom pads skipped (as calib_thermal); `avail` = the bare fill holds
    the spoke at m (5 points across the spoke width). min_spokes = the zone's (board m_MinResolvedSpokes).
    -> (records, counts)."""
    import calib_thermal as ct
    max_err = int(b.GetDesignSettings().m_MaxError)
    INH = int(getattr(pcbnew, "ZONE_CONNECTION_INHERITED", -1))
    THERM = int(pcbnew.ZONE_CONNECTION_THERMAL)
    THT = int(getattr(pcbnew, "ZONE_CONNECTION_THT_THERMAL", 3))
    pid_of = {u: i for i, u in enumerate(m.get("_pad_uuids", []))}
    labels = m.get("_pad_labels", [])
    pads_by_net = {}
    for fp in b.GetFootprints():
        for p in fp.Pads():
            if p.GetNetCode() > 0:
                pads_by_net.setdefault(int(p.GetNetCode()), []).append(p)
    recs = []
    cnt = {"custom": 0, "narrow_spoke": 0, "no_cross": 0, "no_pid": 0, "label_mismatch": 0, "spokes": 0, "avail": 0}
    for zid, zm in enumerate(m["zones"]):
        z = by_uuid.get(zm.get("_uuid"))
        if z is None or z.GetNetCode() <= 0:
            continue
        zbb = z.GetBoundingBox()
        zmin = int(z.GetMinThickness())
        for L in z.GetLayerSet().CuStack():
            if int(L) not in lidx:
                continue
            fl = None
            for p in pads_by_net.get(int(z.GetNetCode()), ()):
                if not p.IsOnLayer(L) or not p.FlashLayer(L):
                    continue
                conn = int(p.GetLocalZoneConnection())
                if conn == INH:
                    fp = p.GetParentFootprint()
                    conn = int(fp.GetLocalZoneConnection()) if fp is not None else INH
                if conn == INH:
                    conn = int(z.GetPadConnection())
                if conn == THT:
                    conn = THERM if p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH else -2
                if conn != THERM:
                    continue
                gap = p.GetLocalThermalGapOverride()
                gap = int(z.GetThermalReliefGap()) if gap is None else int(gap)
                sw = p.GetLocalThermalSpokeWidthOverride()
                sw = int(z.GetThermalReliefSpokeWidth()) if sw is None else int(sw)
                sz = p.GetSize(L)
                sw = min(sw, int(min(sz.x, sz.y)))
                if sw < zmin:
                    cnt["narrow_spoke"] += 1
                    continue
                bb = p.GetBoundingBox()
                bb.Inflate(gap + max_err)
                if not bb.Intersects(zbb):
                    continue
                shp = p.GetShape(L)
                if shp == pcbnew.PAD_SHAPE_CUSTOM:
                    cnt["custom"] += 1
                    continue
                pid = pid_of.get(str(p.m_Uuid.AsString()))
                if pid is None:
                    cnt["no_pid"] += 1
                    continue
                lab = "%s-%s" % (p.GetParentFootprint().GetReference(), p.GetNumber())
                if pid < len(labels) and labels[pid] != lab:
                    cnt["label_mismatch"] += 1
                infl = gap + max_err + zmin // 2
                hx, hy = sz.x / 2.0 + infl, sz.y / 2.0 + infl
                ang = p.GetThermalSpokeAngle().AsDegrees()
                deg = p.GetOrientation().AsDegrees()
                circ = shp == pcbnew.PAD_SHAPE_CIRCLE or (shp == pcbnew.PAD_SHAPE_OVAL and sz.x == sz.y)
                sp = p.ShapePos(L)
                outline = pcbnew.SHAPE_POLY_SET()
                p.TransformShapeToPolygon(outline, L, gap // 2, max_err, pcbnew.ERROR_OUTSIDE)
                orings = ct.ps_rings(outline)
                if fl is None:
                    fl = z.GetFilledPolysList(L)
                spokes = []
                for dx, dy, ix, iy in ct.spokes_from_origin(hx, hy, 0.0 if circ else ang, sw // 2):
                    def tr(x, y):
                        if circ:
                            x, y = ct.rot(x, y, ang)
                        x, y = ct.rot(x, y, deg)
                        return (sp.x + x, sp.y + y)
                    c = tr(0.0, 0.0)
                    t = tr(ix, iy)
                    mm = ct.seg_poly_cross(c, t, orings)
                    if mm is None:
                        cnt["no_cross"] += 1
                        mm = c
                    ax, ay = t[0] - c[0], t[1] - c[1]
                    ln = math.hypot(ax, ay) or 1.0
                    sx, sy = -ay / ln, ax / ln
                    hit = False
                    if fl is not None and fl.OutlineCount():
                        for f in (-0.4, -0.2, 0.0, 0.2, 0.4):
                            q = pcbnew.VECTOR2I(int(round(mm[0] + f * sw * sx)), int(round(mm[1] + f * sw * sy)))
                            if fl.Contains(q):
                                hit = True
                                break
                    spokes.append({"c": [int(round(c[0])), int(round(c[1]))], "m": [int(round(mm[0])), int(round(mm[1]))],
                                   "t": [int(round(t[0])), int(round(t[1]))], "avail": hit})
                    cnt["spokes"] += 1
                    cnt["avail"] += 1 if hit else 0
                recs.append({"pid": pid, "zid": zid, "layer": lidx[int(L)], "gap": gap, "spoke_w": sw,
                             "min_spokes": int(zm.get("min_spokes", 2)), "spokes": spokes})
    recs.sort(key=lambda r: (r["pid"], r["zid"], r["layer"]))
    return recs, cnt


def run_fill(outdir):
    """Load <outdir>\\bare.kicad_pcb WITH its .kicad_dru: zone fill -> FILL records; check the
    compiled rule table against KiCad's engine on synthetic tracks/vias (every net x layer off the
    board, every class at a probe point inside each rule region, every class x span via); rewrite
    board.pcbr / human.routes (new hash), patch human_stats.json, ingest_report.json."""
    kicad_threads = kicad_one_thread()  # before pcbnew (S0 determinism)
    import kquiet  # noqa: F401
    import pcbnew
    import oracle
    t0 = time.time()
    m = json.load(open(os.path.join(outdir, "model.json"), encoding="utf-8"))
    rp = os.path.join(outdir, "ingest_report.json")
    rep = json.load(open(rp, encoding="utf-8"))
    rep["kicad_threads_fill"] = kicad_threads
    rep.pop("old_arm_no_fill", None)  # pass 2 runs: the board gets its fill
    # coordinator 11-15 (G: KiCad 9.0.8 rc -11 in this pass on H02, H13, H07): pass 1's board.pcbr has no FILL /
    # THERMAL records. It is moved aside before KiCad fills, so a fill that dies or raises leaves no board.pcbr that a
    # reader could take for a complete one; the final file is written at the end and the moved copy removed. This
    # pass reads model.json and bare.kicad_pcb only, so a retry in the same directory is safe.
    bp = os.path.join(outdir, "board.pcbr")
    if os.path.exists(bp):
        os.replace(bp, bp + ".before_fill")
    b = pcbnew.LoadBoard(os.path.join(outdir, "bare.kicad_pcb"))
    load_s = time.time() - t0
    ds = b.GetDesignSettings()
    cu = list(b.GetEnabledLayers().CuStack())
    lidx = {int(l): i for i, l in enumerate(cu)}
    zones = list(b.Zones())
    for fp in b.GetFootprints():
        zones.extend(list(fp.Zones()))
    copper = [z for z in zones if not z.GetIsRuleArea()]
    by_uuid = {str(z.m_Uuid.AsString()): z for z in copper}
    t_f = time.time()
    fill_err = None
    try:
        filler = pcbnew.ZONE_FILLER(b)
        try:
            filler.Fill(copper)
        except Exception:  # noqa: BLE001  (older swig: only the board's zone container)
            filler.Fill(b.Zones())
    except Exception as ex:  # noqa: BLE001
        fill_err = repr(ex)
    fill_s = time.time() - t_f
    nfill = 0
    for zm in m["zones"]:
        zm["fills"] = []
        z = by_uuid.get(zm.get("_uuid"))
        if z is None:
            continue
        for l in z.GetLayerSet().Seq():
            if int(l) not in lidx:
                continue
            try:
                for poly in ps_polys(z.GetFilledPolysList(l)):
                    zm["fills"].append((lidx[int(l)], poly))
                    nfill += 1
            except Exception as ex:  # noqa: BLE001
                fill_err = fill_err or "fill export failed: %r" % (ex,)
        zm["fills"] = canon_fills(zm["fills"])  # S0 determinism (canon_ring)
    if fill_err is not None:
        # coordinator 11-15: a fill that raises fails as a crash does (ingest._crash_rc counts FILL_FAILED_RC, so
        # _fill_pass and pipeline.py retry it within FILL_TRIES, then "fill pass failed"); no board.pcbr is written
        sys.stderr.write("ingest fill: KiCad's zone fill failed (%s); no board.pcbr written\n" % fill_err)
        return FILL_FAILED_RC
    # -- thermal spokes from the bare fill (FORMAT.md item 22; D's M3 request 11-14) --------------
    t_th = time.time()
    th_err = None
    th_cnt = {}
    try:
        m["thermals"], th_cnt = thermal_records(pcbnew, b, m, by_uuid, lidx)
    except Exception as ex:  # noqa: BLE001
        import traceback
        th_err = traceback.format_exc()[-1500:]
        m["thermals"] = []
        rep.setdefault("warnings", []).append("THERMAL records not written: %r" % (ex,))
    th_cnt = dict(th_cnt, records=len(m["thermals"]), s=round(time.time() - t_th, 2), error=th_err)

    # -- engine check ----------------------------------------------------------------------------
    comp = m["_compiled_all"]
    for r in comp:
        r["terms"] = [tuple(t) for t in r["terms"]]
    nc_clr = m.get("class_nc_clr_rules", m["class_nc_clr"])  # the rules' values (before the fab floor)
    net_cls = m["_net_cls"]
    nets = b.GetNetInfo().NetsByNetcode()
    item_of = {str(n.GetNetname()): n for c, n in nets.items() if int(c) > 0}
    imp_clr = {}
    for r in m["trackrules"]:
        if r["rid"] == 0:
            for li in (range(len(cu)) if r["layers"] == "*" else r["layers"]):
                imp_clr[(r["cls"], li)] = r.get("clr_rules", r["clr"])  # before the fab floor (user ruling 11-14)
    bmin = int(ds.m_TrackMinWidth)
    bb = b.GetBoardEdgesBoundingBox()
    off = (int(bb.GetLeft()) - 20_000_000, int(bb.GetTop()) - 20_000_000)
    has_b_terms = set()
    for k, r in enumerate(comp):
        if any(t[2] != "*" or t[3] != "*" for t in r["terms"]):
            has_b_terms.add(k)

    def predict(ci, li, rset):
        it = {"cls": ci, "kind": "track", "regions": rset}
        M = [r for r in comp if r["type"] == "clearance" and oracle.rule_matches(r, it, None, li)]
        if M:
            v = None
            for r in M:
                if r["min"] is not None:
                    v = r["min"]
            clr = v if v is not None else nc_clr[ci]
        else:
            clr = imp_clr.get((ci, li))
        s = oracle.resolve_single(comp, "track_width", it, li)
        return clr, s

    mism = {"clearance": [], "width_min": [], "width_max": [], "width_opt": []}
    n_chk = 0
    t_c = time.time()
    rule_names_b = set(comp[k]["rule"] for k in has_b_terms)
    name_to_nid = {n["name"]: k for k, n in enumerate(m["nets"])}
    for name, ni_ in item_of.items():
        nid_ = name_to_nid.get(name)
        if nid_ is None:
            continue
        ci = net_cls[nid_]
        t = _synthetic_track(pcbnew, b, ni_, cu[0], off, (off[0] + 1_000_000, off[1]), 100_000)
        for li, l in enumerate(cu):
            t.SetLayer(l)
            n_chk += 1
            eng = int(t.GetOwnClearance(l))
            pc, s = predict(ci, li, set())
            if pc is not None and eng != pc:
                mism["clearance"].append({"net": name, "layer": li, "class": m["classes"][ci], "kicad": eng, "ours": pc})
            mom = oracle.minoptmax(t.GetWidthConstraint())
            if mom is not None:
                pmin = s["min"] if s["min"] is not None else bmin
                if mom["min"] is not None and mom["min"] != pmin:
                    mism["width_min"].append({"net": name, "layer": li, "kicad": mom["min"], "ours": pmin})
                if s["max"] is not None and mom["max"] != s["max"]:
                    mism["width_max"].append({"net": name, "layer": li, "kicad": mom["max"], "ours": s["max"]})
                if s["opt"] is not None and mom["opt"] != s["opt"]:
                    mism["width_opt"].append({"net": name, "layer": li, "kicad": mom["opt"], "ours": s["opt"]})
    # probes inside rule regions
    probes = []
    reg_ps = {}
    for rid, rg in enumerate(m["regions"]):
        if rid == 0 or not rg["polys"]:
            continue
        reg_ps[rid] = ps_from_polys(pcbnew, rg["polys"])
    for rid, rg in enumerate(m["regions"]):
        if rid == 0 or not (rg["name"].startswith("area:") or rg["name"].startswith("courtyard:")):
            continue
        pt = None
        for poly in rg["polys"]:
            ring = poly[0]
            cx = sum(p[0] for p in ring) / len(ring)
            cy = sum(p[1] for p in ring) / len(ring)
            for cand in [(cx, cy)] + [((cx + x) / 2.0, (cy + y) / 2.0) for x, y in ring[:16]]:
                v = pcbnew.VECTOR2I(int(cand[0]), int(cand[1]))
                if reg_ps[rid].Contains(v):
                    pt = (int(cand[0]), int(cand[1]))
                    break
            if pt:
                break
        if pt is None:
            probes.append({"region": rid, "name": rg["name"], "probe": None})
            continue
        lays = list(range(len(cu))) if rg["layers"] == "*" else rg["layers"]
        li = lays[0]
        member = set()
        for r2, ps in reg_ps.items():
            l2 = m["regions"][r2]["layers"]
            if l2 != "*" and li not in l2:
                continue
            if m["regions"][r2]["mode"] == "E" and (r2 == 1 or m["regions"][r2]["name"].startswith("array:")):
                continue  # neck-down regions (courtyard, pin arrays) are not rule areas
            if ps.Contains(pcbnew.VECTOR2I(pt[0], pt[1])):
                member.add(r2)
        bad = 0
        nn = 0
        for ci in range(len(m["classes"])):
            rep_name = m["_class_reps"][ci]
            ni_ = item_of.get(rep_name)
            t = _synthetic_track(pcbnew, b, ni_, cu[li], pt, (pt[0] + 1000, pt[1]), 100_000)
            eng = int(t.GetOwnClearance(cu[li]))
            pc, s = predict(ci, li, member)
            mom = oracle.minoptmax(t.GetWidthConstraint())
            nn += 1
            ok = (pc is None or eng == pc)
            if mom is not None and s["min"] is not None and mom["min"] != s["min"]:
                ok = False
            if mom is not None and s["opt"] is not None and mom["opt"] != s["opt"]:
                ok = False
            if not ok:
                bad += 1
                if len(mism.setdefault("region_probe", [])) < 40:
                    mism["region_probe"].append({"region": rid, "class": m["classes"][ci], "layer": li,
                                                 "kicad_clr": eng, "ours_clr": pc, "kicad_w": mom,
                                                 "ours_w": {k: s[k] for k in ("min", "opt", "max")}})
        probes.append({"region": rid, "name": rg["name"], "probe": pt, "layer": li, "member": sorted(member),
                       "classes": nn, "mismatch": bad})
    # vias: every class x span, off the board
    via_m = []
    vt = {"through": pcbnew.VIATYPE_THROUGH, "blind": pcbnew.VIATYPE_BLIND_BURIED,
          "buried": pcbnew.VIATYPE_BLIND_BURIED, "micro": pcbnew.VIATYPE_MICROVIA}
    for ci in range(len(m["classes"])):
        ni_ = item_of.get(m["_class_reps"][ci])
        for sid, sp in enumerate(m["spans"]):
            v = pcbnew.PCB_VIA(b)
            oracle.SYNTHETIC_ALIVE.append(v)
            v.SetPosition(pcbnew.VECTOR2I(off[0], off[1]))
            v.SetViaType(vt[sp["kind"]])
            v.SetLayerPair(cu[sp["top"]], cu[sp["bot"]])
            if ni_ is not None:
                v.SetNet(ni_)
            it = {"cls": ci, "kind": "via", "regions": set()}
            for kind, getter in (("via_diameter", v.GetWidthConstraint), ("hole_size", v.GetDrillConstraint)):
                mom = oracle.minoptmax(getter())
                s = oracle.resolve_single(comp, kind, it)
                if mom is None:
                    continue
                for f in ("min", "max"):
                    if s[f] is not None and mom[f] != s[f]:
                        via_m.append({"class": m["classes"][ci], "span": sid, "type": kind, "field": f,
                                      "kicad": mom[f], "ours": s[f]})
    mism["via"] = via_m
    check_s = time.time() - t_c
    summary = {k: len(v) for k, v in mism.items()}
    summary.update({"net_layer_checks": n_chk, "rules_with_B_terms": sorted(rule_names_b),
                    "region_probes": probes})
    # -- write final files -----------------------------------------------------------------------
    for k in [k for k in m if k.startswith("_")]:
        del m[k]
    h = pcbr_io.write_board(bp, m)
    if os.path.exists(bp + ".before_fill"):
        os.remove(bp + ".before_fill")
    if os.path.exists(os.path.join(outdir, "human.routes")):  # judge side / PCBR_HUMAN_REF only
        hr_ = pcbr_io.read_routes(os.path.join(outdir, "human.routes"))
        pcbr_io.write_routes(os.path.join(outdir, "human.routes"), hr_, h)
    cp = os.path.join(outdir, "constraints.json")
    if os.path.exists(cp):
        cons = json.load(open(cp, encoding="utf-8"))
        cons["board_pcbr_hash"] = h
        with open(cp, "w", encoding="utf-8") as f:
            json.dump(cons, f, indent=1)
    for name in ("human_stats.json", "s0_stats.json"):
        hp = os.path.join(outdir, name)
        if not os.path.exists(hp):
            continue
        hs = json.load(open(hp, encoding="utf-8"))
        hs["board_pcbr_hash"] = h
        hs["pass"] = 2
        hs["fill_polys"] = nfill
        hs["ingest_fill_s"] = round(time.time() - t0, 2)
        hs["engine_check"] = {k: v for k, v in summary.items() if k != "region_probes"}
        hs["thermal_records"] = th_cnt.get("records")
        with open(hp + ".tmp", "w", encoding="utf-8") as f:
            json.dump(hs, f, indent=1)
        os.replace(hp + ".tmp", hp)
    rep["fill"] = {"load_s": round(load_s, 2), "fill_s": round(fill_s, 2), "check_s": round(check_s, 2),
                   "fill_polys": nfill, "error": fill_err}
    rep["engine_check"] = summary
    rep["thermal"] = th_cnt
    rep["engine_mismatch_examples"] = {k: v[:30] for k, v in mism.items()}
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1)
    print(json.dumps({"fill_polys": nfill, "fill_s": round(fill_s, 1), "thermals": th_cnt.get("records"),
                      "thermal_error": bool(th_err),
                      "check": {k: v for k, v in summary.items() if k not in ("region_probes", "rules_with_B_terms")},
                      "s": round(time.time() - t0, 1)}))
    return 0


# ----------------------------------------------------------------------------------------------
# K0 validation (KiCad python): compiled rule table vs KiCad's per-pair values of runs\k0

def run_k0check(k0dir, outdir):
    """Recompute KiCad's required value of every pair K0 measured (pairs_result.json) from the
    compiled table (ARCH A8 resolution) with implicit values from a rule-less copy of base.kicad_pcb."""
    import kquiet  # noqa: F401
    import pcbnew
    import oracle
    from oracle import Oracle
    t0 = time.time()
    os.makedirs(outdir, exist_ok=True)
    nod = os.path.join(outdir, "_nodru")
    os.makedirs(nod, exist_ok=True)
    shutil.copyfile(os.path.join(k0dir, "base.kicad_pcb"), os.path.join(nod, "base.kicad_pcb"))
    shutil.copyfile(os.path.join(k0dir, "base.kicad_pro"), os.path.join(nod, "base.kicad_pro"))
    dru_text = open(os.path.join(k0dir, "base.kicad_dru"), encoding="utf-8").read()
    b = pcbnew.LoadBoard(os.path.join(nod, "base.kicad_pcb"))
    ds = b.GetDesignSettings()
    o = Oracle(pcbnew, b)
    cu = list(b.GetEnabledLayers().CuStack())
    lidx = {int(l): i for i, l in enumerate(cu)}
    lname = {str(b.GetLayerName(l)): i for i, l in enumerate(cu)}
    nets_by_code = b.GetNetInfo().NetsByNetcode()
    codes = net_code_order(nets_by_code)
    net_names, nid_of, net_items = [""], {0: 0}, {0: None}
    for c in codes:
        nid_of[c] = len(net_names)
        net_items[len(net_names)] = nets_by_code[c]
        net_names.append(str(nets_by_code[c].GetNetname()))
    nid_by_name = {n: i for i, n in enumerate(net_names)}
    net_eff = [""] + [str(o.netclass(net_names[i]).GetName()) for i in range(1, len(net_names))]
    warns = []
    hr = HardRules(pcbnew, b, cu, lidx, dru_text, net_names, net_eff, warns.append)
    hr.finish_regions(False, [])
    comp = hr.compiled
    cls = hr.classes
    default_nc = int(ds.m_NetSettings.GetDefaultNetclass().GetClearance())
    nc_clr = [int(o.netclass(net_names[ri]).GetClearance()) if ri else default_nc for ri in cls["reps"]]
    items = {}
    for t in b.GetTracks():
        items[str(t.m_Uuid.AsString())] = t
    for fp in b.GetFootprints():
        for p in fp.Pads():
            items[str(p.m_Uuid.AsString())] = p
        for z in fp.Zones():
            items[str(z.m_Uuid.AsString())] = z
    for z in b.Zones():
        items[str(z.m_Uuid.AsString())] = z
    pcls = {pcbnew.PAD_ATTRIB_PTH: "pth", pcbnew.PAD_ATTRIB_SMD: "smd", pcbnew.PAD_ATTRIB_CONN: "conn",
            pcbnew.PAD_ATTRIB_NPTH: "npth"}
    P = json.load(open(os.path.join(k0dir, "pairs_result.json"), encoding="utf-8"))
    res = {"n": 0, "ok": 0, "by_kind": {}, "miss": []}
    for r in P:
        if r.get("kicad_req_nm") is None:
            continue
        kind = r["kind"]
        li = lname.get(r["layer"])
        if li is None:
            continue
        L = cu[li]
        tn = nid_by_name.get(r["T_net"], 0)
        stub = _synthetic_track(pcbnew, b, net_items.get(tn), L, r["stub_a"], r["stub_b"], r["stub_w"])
        a = {"cls": cls["net_cls"][tn], "kind": "track",
             "regions": hr.item_regions(shape=stub.GetEffectiveShape(L), layers={li})}
        own_a = int(stub.GetOwnClearance(L))
        F = items.get(r.get("F_uuid"))
        if kind == "edge":
            bitem = {"cls": None, "kind": "edge", "regions": set()}
            v, why = oracle.resolve_pair(comp, "edge_clearance", a, bitem, li, int(ds.m_CopperEdgeClearance),
                                         board_value=int(ds.m_CopperEdgeClearance))
        else:
            if F is None:
                res["miss"].append({"idx": r["idx"], "why": "F not found"})
                continue
            fn = nid_of.get(int(F.GetNetCode()), 0)
            ft = F.Type()
            if ft == pcbnew.PCB_PAD_T:
                fk, pa = "pad", pcls.get(F.GetAttribute())
            elif ft == pcbnew.PCB_VIA_T:
                fk, pa = "via", None
            elif ft == pcbnew.PCB_ZONE_T:
                fk, pa = "zone", None
            else:
                fk, pa = "track", None
            flays = set(lidx[int(l)] for l in F.GetLayerSet().Seq() if int(l) in lidx)
            if fk == "zone":
                regs = hr.item_regions(polyset=F.GetFilledPolysList(L), layers=flays)
            else:
                regs = hr.item_regions(shape=F.GetEffectiveShape(L), layers=flays)
            bitem = {"cls": cls["net_cls"][fn], "kind": fk, "padattr": pa, "regions": regs}
            if kind == "hole":
                hc = int(ds.m_HoleClearance)
                v, why = oracle.resolve_pair(comp, "hole_clearance", a, bitem, li, hc, board_value=hc)
            else:
                own_b = pad_copper_clearance(pcbnew, F, L) if ft == pcbnew.PCB_PAD_T else int(F.GetOwnClearance(L))
                v, why = oracle.resolve_pair(comp, "clearance", a, bitem, li, max(own_a, own_b),
                                             nc_clr_of=lambda it: nc_clr[it["cls"]])
        k = r["kicad_req_nm"]
        bk = res["by_kind"].setdefault(kind + ":" + str(r.get("fcls")), [0, 0])
        bk[0] += 1
        res["n"] += 1
        if v == k:
            res["ok"] += 1
            bk[1] += 1
        else:
            res["miss"].append({"idx": r["idx"], "kind": kind, "fcls": r.get("fcls"), "layer": r["layer"],
                                "ours": v, "rule": why, "kicad": k, "kicad_rule": r.get("kicad_rule"),
                                "T_class": r.get("T_class"), "F_class": r.get("F_class"),
                                "a_regions": sorted(a["regions"]), "b": {kk: (sorted(vv) if isinstance(vv, set) else vv)
                                                                         for kk, vv in bitem.items()}})
    res["seconds"] = round(time.time() - t0, 1)
    res["warnings"] = warns
    res["crules"] = sum(1 for r in comp if r["ok"])
    res["regions"] = [(i, rg["mode"], rg["name"], len(rg["polys"])) for i, rg in enumerate(hr.regions)]
    res["classes"] = len(cls["names"])
    with open(os.path.join(outdir, "k0check.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, default=_json_default)
    print(json.dumps({"board": os.path.basename(k0dir), "pairs": res["n"], "exact": res["ok"],
                      "by_kind": res["by_kind"], "s": res["seconds"]}))
    try:
        shutil.rmtree(nod)
    except Exception:  # noqa: BLE001
        pass
    return 0


# ----------------------------------------------------------------------------------------------
# batch driver (any python): one KiCad process at a time

def _kicad_env():
    from kicad_env import kicad_env
    env = kicad_env()
    env["OPENBLAS_NUM_THREADS"] = "1"
    return env


def free_mem_gb():
    """Available physical memory (GB): Windows GlobalMemoryStatusEx, Linux MemAvailable (plat.py);
    99.0 when it cannot be read."""
    return plat.free_mem_gb(default=99.0)


def _peak_gb(popen):
    """Peak working set (GB) of a finished/finishing child process (plat.py: Windows psapi; on
    Linux VmHWM, None once the child is reaped), or None."""
    return plat.popen_peak_gb(popen)


def _run_kicad(args, errp, timeout, step=None):
    """One KiCad-python step (this file) through router kicad_step.run (JUDGE_MERGED 2.1: every KiCad process; a start
    outside it raises KicadLaunchOutsideStep, coordinator 11-17 12:5x on J's line 34; v2 F7 fix, before: its own
    subprocess.Popen): up to 3 starts whatever the cause (2.4), the records in <errp's folder>\\kicad_steps.jsonl, the
    stderr appended to errp. Step names as pipeline.py's: strip, pass1 (`one`), ref, fill (`step` for ref_fill).
    -> (rc, stdout, peak GB: None, the helper does not measure it, seconds); rc is the last start's when the step
    failed; a step whose last start hit the time limit raises subprocess.TimeoutExpired, as before."""
    import kicad_step
    from kicad_env import KICAD_PY
    step = step or {"one": "pass1"}.get(args[0], args[0])
    t0 = time.time()
    argv = [KICAD_PY, os.path.abspath(__file__)] + list(args)
    log = os.path.join(os.path.dirname(os.path.abspath(errp)), "kicad_steps.jsonl")
    rc, out, err = 0, "", ""
    with kicad_step.context(None, log=log):
        try:
            out, err = kicad_step.run(step, argv, reports=[], timeout=timeout, env=_kicad_env())
        except kicad_step.KicadStepError as e:
            last = ((e.record or {}).get("tries") or [{}])[-1]
            with open(errp, "a", encoding="utf-8", errors="replace") as ef:
                ef.write("%s\n" % e)
            if last.get("timeout"):
                raise subprocess.TimeoutExpired(argv, timeout)
            return (last.get("rc") if last.get("rc") is not None else 1), "", None, round(time.time() - t0, 2)
    with open(errp, "a", encoding="utf-8", errors="replace") as ef:
        ef.write(err or "")
    return 0, out, None, round(time.time() - t0, 2)


def _stderr_tail(errp):
    tail = [ln for ln in open(errp, encoding="utf-8", errors="replace").read().splitlines()
            if not ln.startswith("swig/python detected a memory leak")]
    return "\n".join(tail[-14:])[-1800:]


def pcbr_exe():
    """The pcbr binary S0 runs (`pcbr length` for PAIRGEO): $PCBR_EXE, else router\\rs\\target\\release\\pcbr."""
    return os.environ.get("PCBR_EXE") or os.path.join(os.path.dirname(HERE), "rs", "target", "release", "pcbr" + plat.EXE)


def _mode(d):
    """Key with the most weight (ties: the smaller key)."""
    return max(d.items(), key=lambda kv: (kv[1], -kv[0]))[0]


def pair_geo_lines(board_p, routes_p, exe=None):
    """FORMAT.md item 29 (ARCH A15; syntax agreed with B 11-14): `PAIRGEO <dpid> <layer> <wP> <wN> <gap>`, one per
    DIFFPAIR and copper layer on which the human has a track of either net. wP / wN: the net's human width there
    with the most track length (ties: the narrower; as drawn, chords of arcs by chord length, = pair_m5.human_widths).
    gap: the human's coupled gap there, raw (no rule window): the 1 um bin trunc((gap + 500) / 1000) with the most
    coupled length (ties: the smaller), as pair.rs human_gaps, then the exact nm value with the most length inside
    that bin (ties: the smaller). The coupled pieces are pcbr's length::diff_pair on the human copper (`pcbr length`
    DPGAP rows: KiCad 9's coupling and obstacle test). -1 = none. -> (lines, stats)."""
    dps = []
    with open(board_p, encoding="ascii") as f:
        for ln in f:
            if ln.startswith("DIFFPAIR "):
                t = ln.split()
                dps.append((int(t[1]), int(t[2]), int(t[3])))
    if not dps:
        return [], {"pairs": 0}
    pair_nets = set()
    for _, p, n in dps:
        pair_nets.update((p, n))
    wacc = {}
    with open(routes_p, encoding="ascii") as f:
        for ln in f:
            if not ln.startswith("T "):
                continue
            t = ln.split()
            net, layer, w = int(t[1]), int(t[2]), int(t[4])
            if net not in pair_nets:
                continue
            x1, y1, x2, y2 = (int(v) for v in t[6:10])
            d = wacc.setdefault((net, layer), {})
            d[w] = d.get(w, 0.0) + math.hypot(x2 - x1, y2 - y1)
    rep = board_p + ".length.txt"
    exe = exe or pcbr_exe()
    p = subprocess.run([exe, "length", board_p, routes_p, "--report", rep], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=3600)
    if p.returncode != 0 or not os.path.exists(rep):
        raise RuntimeError("pcbr length rc=%s: %s %s" % (p.returncode, p.stdout[-600:], p.stderr[-600:]))
    gacc = {}
    n_pieces = 0
    with open(rep, encoding="utf-8") as f:
        for ln in f:
            if ln.startswith("DPGAP "):
                t = ln.split()
                pn, layer, gap, ln_n = (int(t[1]), int(t[2])), int(t[5]), int(t[6]), int(t[7])
                gb = gacc.setdefault((pn, layer), {})
                gb[gap] = gb.get(gap, 0) + ln_n
                n_pieces += 1
    os.remove(rep)

    def tbin(g):  # Rust integer division (truncation toward zero), as human_gaps
        q = abs(g + 500) // 1000
        return q if g + 500 >= 0 else -q
    lines = []
    st = {"pairs": len(dps), "pairs_with_copper": 0, "lines": 0, "lines_with_gap": 0, "dpgap_pieces": n_pieces}
    for dpid, pn_p, pn_n in dps:
        layers = sorted({la for (net, la) in wacc if net in (pn_p, pn_n)})
        if layers:
            st["pairs_with_copper"] += 1
        for la in layers:
            wp = _mode(wacc[(pn_p, la)]) if (pn_p, la) in wacc else -1
            wn = _mode(wacc[(pn_n, la)]) if (pn_n, la) in wacc else -1
            g = gacc.get(((pn_p, pn_n), la))
            gap = -1
            if g:
                bins = {}
                for v, wt in g.items():
                    bins[tbin(v)] = bins.get(tbin(v), 0) + wt
                bb = _mode(bins)
                gap = _mode({v: wt for v, wt in g.items() if tbin(v) == bb})
                st["lines_with_gap"] += 1
            lines.append("PAIRGEO %d %d %d %d %d" % (dpid, la, wp, wn, gap))
    st["lines"] = len(lines)
    return lines, st


def _insert_after_diffpairs(path, lines):
    """Insert `lines` after the last DIFFPAIR record of a board.pcbr (dropping old PAIRGEO lines) -> new hash."""
    with open(path, encoding="ascii") as f:
        txt = f.read().split("\n")
    txt = [x for x in txt if not x.startswith("PAIRGEO ")]
    last = max(i for i, x in enumerate(txt) if x.startswith("DIFFPAIR "))
    txt[last + 1:last + 1] = lines
    with open(path + ".tmp", "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(txt))
    os.replace(path + ".tmp", path)
    return pcbr_io.fnv1a64_file(path)


def _set_routes_source(path, h):
    """Rewrite only the SOURCE line of a routes file (the board it belongs to got a new hash)."""
    with open(path, encoding="ascii") as f:
        txt = f.read().split("\n")
    k = next(i for i, x in enumerate(txt[:5]) if x.startswith("SOURCE "))
    txt[k] = "SOURCE %s" % h.lower()
    with open(path + ".tmp", "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(txt))
    os.replace(path + ".tmp", path)


def pair_geo(outdir):
    """S0 pass 3 (venv, after `fill`): PAIRGEO records (FORMAT.md item 29) into board.pcbr and board_cal.pcbr, from
    the human copper; then the new hashes into human.routes / human_cal.routes (SOURCE line only), constraints.json
    and human_stats.json. Re-running `fill` alone drops them (it rewrites board.pcbr from model.json)."""
    bp = os.path.join(outdir, "board.pcbr")
    with open(bp, encoding="ascii") as f:
        if not any(x.startswith("DIFFPAIR ") for x in f):
            return {"pairs": 0}
    lines, st = pair_geo_lines(bp, os.path.join(outdir, "human.routes"))
    h = _insert_after_diffpairs(bp, lines)
    _set_routes_source(os.path.join(outdir, "human.routes"), h)
    for name in ("constraints.json", "human_stats.json", "s0_stats.json"):
        p = os.path.join(outdir, name)
        if os.path.exists(p):
            d = json.load(open(p, encoding="utf-8"))
            d["board_pcbr_hash"] = h
            with open(p + ".tmp", "w", encoding="utf-8") as f:
                json.dump(d, f, indent=1)
            os.replace(p + ".tmp", p)
    cal = os.path.join(outdir, "board_cal.pcbr")
    if os.path.exists(cal) and os.path.exists(os.path.join(outdir, "human_cal.routes")):
        _set_routes_source(os.path.join(outdir, "human_cal.routes"), _insert_after_diffpairs(cal, lines))
    return st


def judge_dir_for(outdir):
    """Judge-side directory of a router S0 directory: <root>\\boards\\<id> -> <root>\\judge\\<id>, any other
    <dir> -> <dir>.judge (never inside the router's directory)."""
    d = os.path.normpath(os.path.abspath(outdir))
    parent, name = os.path.split(d)
    if os.path.basename(parent).lower() == "boards":
        return os.path.join(os.path.dirname(parent), "judge", name)
    return d + ".judge"


FILL_TRIES = 3  # coordinator 11-14: KiCad segfaults (rc=-11) in the fill pass on 2 of G's 95 batch-ht runs (H13, H07)
# coordinator 11-15: the exit status of a KiCad zone fill that raised a Python exception (ZONE_FILLER, or reading a
# zone's filled polygons back). `fill` (pass 2) and `one` (pass 1 on a board without custom rules) return it and
# write no board.pcbr; _crash_rc counts it as a crash, so the fill pass is retried within FILL_TRIES.
FILL_FAILED_RC = 75


def _crash_rc(rc):
    """A fill run worth running again: a process killed by a signal (POSIX: rc < 0), a Windows NTSTATUS fault
    (0xC0000000 and up, e.g. access violation 0xC0000005), or FILL_FAILED_RC (KiCad's zone fill raised). Any other
    error exit (a Python exception elsewhere: rc 1) is not retried."""
    return isinstance(rc, int) and (rc < 0 or rc >= 0xC0000000 or rc == FILL_FAILED_RC)


def _fill_pass(outdir, errp, timeout, st, step="fill"):
    """`fill` (pass 2) when `one` / `ref` left a model.json (custom rules). Returns an error string or None.
    The fill runs as one kicad_step.run step (`step`: fill, or ref_fill on the judge side), which starts it again
    whatever the cause, at most 3 starts (JUDGE_MERGED 2.4; coordinator 11-17 12:5x, J's line 34). Before, this loop
    ran it up to FILL_TRIES times on a crash only (_crash_rc); it now makes one call, so the starts stay at 3. The
    fill reads only model.json / bare.kicad_pcb, which it does not change, and writes its outputs at the end. A failed
    pass leaves no board.pcbr (run_fill moves pass 1's copy to board.pcbr.before_fill)."""
    mp = os.path.join(outdir, "model.json")
    if not os.path.exists(mp):
        return None
    tries = []
    for k in range(1):
        rc, out, peak, secs = _run_kicad(["fill", outdir], errp, timeout, step=step)
        tries.append({"rc": rc, "s": secs})
        if rc == 0 or not _crash_rc(rc) or k == FILL_TRIES - 1:
            break
        with open(errp, "a", encoding="utf-8", errors="replace") as ef:
            ef.write("ingest: fill pass crashed or failed rc=%s (run %d of at most %d); running it again\n"
                     % (rc, k + 1, FILL_TRIES))
    st.update({"rc_fill": rc, "pass2_s": secs, "pass2_peak_gb": peak})
    if len(tries) > 1:
        st["fill_attempts"] = tries
    if rc != 0:
        with open(errp, "a", encoding="utf-8", errors="replace") as ef:
            ef.write("ingest: fill pass failed rc=%s after %d run(s); no board.pcbr (pass 1's copy without FILL / "
                     "THERMAL records is board.pcbr.before_fill); S0 failed\n" % (rc, len(tries)))
        st["tail"] = _stderr_tail(errp)
        return "fill pass failed rc=%s" % rc
    try:  # swig leak messages share stdout (unbuffered C stdio): find our JSON line
        ln = [x for x in out.splitlines() if '{"fill_polys"' in x][-1]
        st["engine_check"] = json.loads(ln[ln.index('{"fill_polys"'):]).get("check")
    except Exception:  # noqa: BLE001
        pass
    return None


def ingest_router(pcb, outdir, bid, timeout=900, dru=None):
    """Router S0, leak-free: `strip` (human board -> <outdir>\\input\\input.kicad_pcb), `one` on the stripped input,
    `fill` for a board with custom rules. No PAIRGEO, no human DRC. Returns a status dict."""
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()
    st = {"id": bid, "ok": False, "side": "router"}
    errp = os.path.join(outdir, "ingest.stderr.txt")
    open(errp, "w").close()
    for name in ("model.json", "s0_stats.json"):
        if os.path.exists(os.path.join(outdir, name)):
            os.remove(os.path.join(outdir, name))
    indir = os.path.join(outdir, STRIP_STEM)
    try:
        rc, out, peak, secs = _run_kicad(["strip", pcb, indir] + (["--dru", dru] if dru else []), errp, timeout)
        st.update({"rc_strip": rc, "strip_s": secs})
        if rc != 0:
            st.update(error="strip failed rc=%s" % rc, tail=_stderr_tail(errp))
            return st
        try:
            ln = [x for x in out.splitlines() if '{"strip"' in x][-1]
            st["strip"] = json.loads(ln[ln.index('{"strip"'):])
        except Exception:  # noqa: BLE001
            pass
        inp = os.path.join(indir, STRIP_STEM + ".kicad_pcb")
        one_args = ["one", inp, outdir, "--id", bid]
        if os.environ.get("PCBR_VIP", "0") == "nofit":
            # the layer gate's board identity (vip_layer_gate): the sha256 of the original this S0 strips; switch off:
            # the argv as before
            import hashlib
            with open(pcb, "rb") as f_:
                one_args += ["--orig-sha", hashlib.sha256(f_.read()).hexdigest()]
        rc, out, peak, secs = _run_kicad(one_args, errp, timeout)
        st.update({"rc": rc, "pass1_s": secs, "pass1_peak_gb": peak})
        if rc != 0 or not os.path.exists(os.path.join(outdir, "s0_stats.json")):
            st.update(error="ingest failed rc=%s" % rc, tail=_stderr_tail(errp))
            return st
        err = _fill_pass(outdir, errp, timeout, st)
        if err:
            st["error"] = err
            return st
    except subprocess.TimeoutExpired:
        st["error"] = "ingest timeout"
        return st
    sp = os.path.join(outdir, "s0_stats.json")
    s0 = json.load(open(sp, encoding="utf-8"))
    s0["ingest_s"] = round(time.time() - t0, 2)
    for k in ("strip_s", "pass1_s", "pass2_s", "pass1_peak_gb", "pass2_peak_gb"):
        if k in st:
            s0[k] = st[k]
    with open(sp + ".tmp", "w", encoding="utf-8") as f:
        json.dump(s0, f, indent=1)
    os.replace(sp + ".tmp", sp)
    rp = os.path.join(outdir, "ingest_report.json")
    rep = json.load(open(rp, encoding="utf-8")) if os.path.exists(rp) else {}
    st.update({"ok": True, "s": s0["ingest_s"], "pads": s0["pads"], "connections": s0["connections"],
               "spans": len(s0.get("spans", [])), "spans_not_offered": s0.get("spans_not_offered"),
               "necks": s0.get("necks"), "selfcheck_bad": rep.get("counts", {}).get("pad_selfcheck_bad"),
               "warnings": rep.get("warnings", [])})
    return st


def ingest_board(pcb, outdir, bid, timeout=900, with_drc=True, dru=None, judge_dir=None, judge=True):
    """Both sides of S0 for one board. Router side into <outdir>: leak-free `ingest_router` by default; under
    PCBR_HUMAN_REF=1 the pre-guard `one` on the human board (+ PAIRGEO), for measurement. Judge side (judge=True) into
    judge_dir (default judge_dir_for(outdir)): `ref` on the human board (+ fill, PAIRGEO, human DRC). Returns the
    router side's status with the judge side's under "judge"."""
    jd = judge_dir or judge_dir_for(outdir)
    js = None
    if judge:
        js = ingest_side(pcb, jd, bid, timeout=timeout, with_drc=with_drc, dru=dru, mode="ref")
    if not human_ref():
        st = ingest_router(pcb, outdir, bid, timeout=timeout, dru=dru)
    else:
        st = ingest_side(pcb, outdir, bid, timeout=timeout, with_drc=with_drc and not judge, dru=dru, mode="one")
        if st.get("ok") and js and js.get("ok"):  # the pre-guard human_stats.json carried the human DRC
            hj = json.load(open(os.path.join(jd, "human_stats.json"), encoding="utf-8"))
            hp = os.path.join(outdir, "human_stats.json")
            hs = json.load(open(hp, encoding="utf-8"))
            hs.update({k: v for k, v in hj.items() if k.startswith("drc_")})
            with open(hp + ".tmp", "w", encoding="utf-8") as f:
                json.dump(hs, f, indent=1)
            os.replace(hp + ".tmp", hp)
    if js is not None:
        st["judge"] = js
        st["judge_dir"] = jd
        for k in ("vias", "wl_mm", "wl_trim_mm", "human_unconnected", "human_drc_errors"):
            if k in js:
                st[k] = js[k]
        if not js.get("ok"):
            st["ok"] = False
            st["error"] = "judge side: %s" % js.get("error")
    return st


def ingest_side(pcb, outdir, bid, timeout=900, with_drc=True, dru=None, mode="ref"):
    """The pre-guard S0 on the human board: `ref` (judge side) or `one` under PCBR_HUMAN_REF=1, `fill` for a board
    with custom rules, PAIRGEO, then the human DRC. Returns a status dict."""
    import evaluate
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()
    st = {"id": bid, "ok": False, "side": "judge" if mode == "ref" else "router-human-ref"}
    errp = os.path.join(outdir, "ingest.stderr.txt")
    open(errp, "w").close()
    mp = os.path.join(outdir, "model.json")
    if os.path.exists(mp):
        os.remove(mp)
    try:
        args = [mode, pcb, outdir, "--id", bid] + (["--dru", dru] if dru else [])
        rc, out, peak, secs = _run_kicad(args, errp, timeout)
        st.update({"rc": rc, "pass1_s": secs, "pass1_peak_gb": peak})
        if rc != 0 or not os.path.exists(os.path.join(outdir, "human_stats.json")):
            st["error"] = "ingest failed rc=%s" % rc
            st["tail"] = _stderr_tail(errp)
            return st
        if os.path.exists(mp):
            err = _fill_pass(outdir, errp, timeout, st, step="ref_fill" if mode == "ref" else "fill")
            if err:
                st["error"] = err
                return st
    except subprocess.TimeoutExpired:
        st["error"] = "ingest timeout"
        return st
    if os.path.exists(mp):
        # pass 3: PAIRGEO (FORMAT.md item 29). A failure leaves the files as pass 2 wrote them (no PAIRGEO)
        try:
            st["pairgeo"] = pair_geo(outdir)
        except Exception as ex:  # noqa: BLE001
            st["pairgeo_error"] = repr(ex)[:800]
    hp = os.path.join(outdir, "human_stats.json")
    hs = json.load(open(hp, encoding="utf-8"))
    for k in ("pairgeo", "pairgeo_error"):
        if k in st:
            hs[k] = st[k]
    hs["ingest_kicad_s"] = round(time.time() - t0, 2)
    for k in ("pass1_s", "pass2_s", "pass1_peak_gb", "pass2_peak_gb"):
        if k in st:
            hs[k] = st[k]
    if with_drc:
        try:
            ddir = os.path.join(outdir, "human_drc")
            os.makedirs(ddir, exist_ok=True)
            t_d = time.time()
            d = evaluate.run_drc(os.path.join(outdir, "ref.kicad_pcb"), workdir=ddir)
            hs["drc_s"] = round(time.time() - t_d, 2)
            hs["drc_errors"] = d["drc_errors"]
            hs["drc_warnings"] = d["drc_warnings"]
            hs["drc_unconnected"] = d["unconnected"]
            hs["drc_by_type"] = d["by_type"]
            hs["drc_route_errors"] = d["drc_route_errors"]
            hs["drc_route_by_type"] = d["route_by_type"]
            hs["drc_capped_types"] = d["capped_types"]
        except Exception as ex:  # noqa: BLE001
            hs["drc_error"] = repr(ex)
            st["drc_error"] = repr(ex)
    hs["ingest_s"] = round(time.time() - t0, 2)
    with open(hp + ".tmp", "w", encoding="utf-8") as f:
        json.dump(hs, f, indent=1)
    os.replace(hp + ".tmp", hp)
    sp = os.path.join(outdir, "s0_stats.json")
    if os.path.exists(sp):
        s0 = json.load(open(sp, encoding="utf-8"))
        s0["ingest_s"] = hs["ingest_s"]
        s0["board_pcbr_hash"] = hs.get("board_pcbr_hash", s0.get("board_pcbr_hash"))
        with open(sp + ".tmp", "w", encoding="utf-8") as f:
            json.dump(s0, f, indent=1)
        os.replace(sp + ".tmp", sp)
    rp = os.path.join(outdir, "ingest_report.json")
    rep = json.load(open(rp, encoding="utf-8")) if os.path.exists(rp) else {}
    st.update({"ok": True, "s": hs["ingest_s"], "vias": hs["vias"], "wl_mm": round(hs["wirelength_mm"], 2),
               "wl_trim_mm": round(hs["wl_trim_mm"], 2), "pads": hs["pads"], "connections": hs["connections"],
               "human_unconnected": hs["unconnected"], "human_drc_errors": hs.get("drc_errors"),
               "selfcheck_bad": rep.get("counts", {}).get("pad_selfcheck_bad"),
               "warnings": rep.get("warnings", [])})
    return st


def _done_file(d, name, want_href):
    hp = os.path.join(d, name)
    if not (os.path.exists(hp) and os.path.exists(os.path.join(d, "board.pcbr"))):
        return False
    try:
        hs = json.load(open(hp, encoding="utf-8"))
    except Exception:
        return False
    if name == "s0_stats.json" and bool(hs.get("human_ref")) != want_href:
        return False
    return hs.get("ingest_version") == INGEST_VERSION and "ingest_s" in hs


def done_ok(outdir, judge_dir=None, judge=True):
    """Router side done in the current mode (leak-free, or PCBR_HUMAN_REF=1) and, with judge, the judge side."""
    href = human_ref()
    ok = _done_file(outdir, "human_stats.json" if href else "s0_stats.json", href)
    if ok and href:
        ok = _done_file(outdir, "s0_stats.json", True)
    if ok and judge:
        ok = _done_file(judge_dir or judge_dir_for(outdir), "human_stats.json", True)
    return ok


def load_board_list(path, layers=None, only=None):
    boards = json.load(open(path, encoding="utf-8"))
    if layers:
        boards = [x for x in boards if int(x.get("layers", 0)) == layers]
    if only:
        keep = set(only)
        boards = [x for x in boards if x["id"] in keep]
    return boards


def main_batch(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="ingest.py batch")
    ap.add_argument("boards")
    ap.add_argument("root")
    ap.add_argument("--layers", type=int, default=None)
    ap.add_argument("--only", default=None)
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--no-judge", action="store_true", help="router side only (no <root>\\judge\\<id>)")
    a = ap.parse_args(argv)
    boards = load_board_list(a.boards, a.layers, a.only.split(",") if a.only else None)
    bdir = os.path.join(a.root, "boards")
    os.makedirs(bdir, exist_ok=True)
    logp = os.path.join(a.root, "ingest_log.jsonl")
    n_ok = n_fail = n_skip = 0
    for x in boards:
        od = os.path.join(bdir, x["id"])
        if not a.redo and done_ok(od, judge=not a.no_judge):
            n_skip += 1
            continue
        st = ingest_board(x["pcb"], od, x["id"], timeout=a.timeout, judge=not a.no_judge)
        with open(logp, "a", encoding="utf-8") as f:
            f.write(json.dumps(st) + "\n")
        if st["ok"]:
            n_ok += 1
        else:
            n_fail += 1
        print(json.dumps({k: st.get(k) for k in ("id", "ok", "s", "pads", "spans", "necks", "vias", "wl_mm",
                                                 "selfcheck_bad", "human_drc_errors", "error")}), flush=True)
    print("done ok=%d failed=%d skipped=%d" % (n_ok, n_fail, n_skip))
    return 0 if n_fail == 0 else 1


K9_ROOT = plat.data("boards", "hardtier_k9")  # C:\Users\notin\pcb-route-data\boards\hardtier_k9 on the PC


def ht_source(bid, k9=K9_ROOT):
    """Hard-tier board id (e.g. H24_tinyfpga-ex) -> (refilled human board, rule file).
    Board = <k9>\\<slug>\\ref_refill.kicad_pcb (KiCad 9 conversion, zones refilled by kboard.refill);
    rules = <slug>\\constraints\\hard.kicad_dru (the judge's file: board rules verbatim + length /
    skew / diff-pair rules) when present, else the board's own ref_refill.kicad_dru."""
    slug = bid[1:] if bid[:1] in "Hh" and bid[1:2].isdigit() else bid
    d = os.path.join(k9, slug)
    pcb = os.path.join(d, "ref_refill.kicad_pcb")
    if not os.path.exists(pcb):
        pcb = os.path.join(d, "ref.kicad_pcb")
    hard = os.path.join(d, "constraints", "hard.kicad_dru")
    return pcb, (hard if os.path.exists(hard) else None)


def main_batch_ht(argv):
    """Hard-tier batch: ingest.py batch-ht <boards.json> <root> [--k9 DIR] [--only ID,..] [--redo]
    [--no-drc] [--min-free-gb G] [--timeout S]. Boards come from the K9 conversions (ht_source)."""
    import argparse
    ap = argparse.ArgumentParser(prog="ingest.py batch-ht")
    ap.add_argument("boards")
    ap.add_argument("root")
    ap.add_argument("--k9", default=K9_ROOT)
    ap.add_argument("--only", default=None)
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--no-drc", action="store_true")
    ap.add_argument("--min-free-gb", type=float, default=0.0,
                    help="wait (up to 30 min) until this much RAM is free; default 5 GB headroom (machine cap "
                         "26 of 31 GB) + 15 x board file size (measured peak working set: 0.35 GB at 36 MB)")
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--no-judge", action="store_true", help="router side only (no <root>\\judge\\<id>)")
    a = ap.parse_args(argv)
    boards = load_board_list(a.boards, None, a.only.split(",") if a.only else None)
    bdir = os.path.join(a.root, "boards")
    os.makedirs(bdir, exist_ok=True)
    logp = os.path.join(a.root, "ingest_log.jsonl")
    n_ok = n_fail = n_skip = 0
    for x in boards:
        bid = x["id"]
        od = os.path.join(bdir, bid)
        if not a.redo and done_ok(od, judge=not a.no_judge):
            n_skip += 1
            continue
        pcb, dru = ht_source(bid, a.k9)
        if not os.path.exists(pcb):
            st = {"id": bid, "ok": False, "error": "no K9 board %s" % pcb}
        else:
            need = a.min_free_gb or (5.0 + 15.0 * os.path.getsize(pcb) / float(1 << 30))
            waited = 0
            while free_mem_gb() < need and waited < 1800:
                time.sleep(30)
                waited += 30
            free = free_mem_gb()
            if free < need:
                st = {"id": bid, "ok": False, "error": "not enough free memory (%.1f GB < %.1f GB)" % (free, need)}
            else:
                st = ingest_board(pcb, od, bid, timeout=a.timeout, with_drc=not a.no_drc, dru=dru,
                                  judge=not a.no_judge)
                st["free_gb_at_start"] = round(free, 1)
                st["src"] = pcb
                st["rule_file"] = dru
        with open(logp, "a", encoding="utf-8") as f:
            f.write(json.dumps(st) + "\n")
        n_ok += 1 if st["ok"] else 0
        n_fail += 0 if st["ok"] else 1
        print(json.dumps({k: st.get(k) for k in ("id", "ok", "s", "pass1_s", "pass2_s", "pass1_peak_gb", "pads",
                                                 "spans", "necks", "vias", "human_drc_errors", "engine_check",
                                                 "error")}), flush=True)
    print("done ok=%d failed=%d skipped=%d" % (n_ok, n_fail, n_skip))
    return 0 if n_fail == 0 else 1


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    if argv[1] in ("one", "ref"):
        pcb, outdir = argv[2], argv[3]
        bid = argv[argv.index("--id") + 1] if "--id" in argv else os.path.basename(os.path.dirname(pcb))
        dru = os.path.abspath(argv[argv.index("--dru") + 1]) if "--dru" in argv else None
        osha = argv[argv.index("--orig-sha") + 1] if "--orig-sha" in argv else None   # PCBR_VIP=nofit's layer gate
        return run_one(os.path.abspath(pcb), os.path.abspath(outdir), bid, dru, judge=argv[1] == "ref", orig_sha=osha)
    if argv[1] == "strip":
        dru = os.path.abspath(argv[argv.index("--dru") + 1]) if "--dru" in argv else None
        return run_strip(os.path.abspath(argv[2]), os.path.abspath(argv[3]), dru)
    if argv[1] == "fill":
        return run_fill(os.path.abspath(argv[2]))
    if argv[1] == "k0check":
        return run_k0check(os.path.abspath(argv[2]), os.path.abspath(argv[3]))
    if argv[1] == "full":  # any python: both sides (router: strip + one + fill; judge: ref + fill + PAIRGEO), no DRC
        pcb, outdir = os.path.abspath(argv[2]), os.path.abspath(argv[3])
        bid = argv[argv.index("--id") + 1] if "--id" in argv else os.path.basename(os.path.dirname(pcb))
        dru = os.path.abspath(argv[argv.index("--dru") + 1]) if "--dru" in argv else None
        jd = os.path.abspath(argv[argv.index("--judge") + 1]) if "--judge" in argv else None
        st = ingest_board(pcb, outdir, bid, timeout=3600, with_drc=False, dru=dru, judge_dir=jd,
                          judge="--no-judge" not in argv)
        print(json.dumps(st))
        return 0 if st["ok"] else 1
    if argv[1] == "batch":
        return main_batch(argv[2:])
    if argv[1] == "batch-ht":
        return main_batch_ht(argv[2:])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
