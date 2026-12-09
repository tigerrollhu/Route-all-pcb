"""PCBR_S0_OWNRULES (ingest.ownrules_stage, py\\ownrules_check.py; the director's ruling 11-20). Fakes only: no KiCad, no
pcbr, no box. Runs from a tree that holds router\\py and harness (kpro.py, ownpro.py), as every router test.

  venv python -B -I router/py/test_ownrules.py [--tmp <dir>]

A. ingest: the switch's values; derive_own_project with a stand-in kicad_write_own (fresh folder, the stripped input as
   its only input, kpro.project_text's bytes staged, KiCad's write kept, the folder's copy removed, a rerun made fresh;
   routing copper in the input refused before any call); ownrules_stage's source choice (board .kicad_pro / derived /
   PCBR_HUMAN_REF); own_rules_values on stand-in KiCad objects; run_one's hook (router side only, before the first load
   and copy, the block only when on). Remedy (a) (the director 11-20): ownrules_keep (KiCad's save of the stripped board
   through project_text, exclusions emptied and nothing else changed, made fresh, its record; no KiCad file or routing
   copper refused); the kept file staged byte for byte ahead of the derivation, the board's own file still first; the
   stage's leak guard (an input or a kept file strip did not write); run_strip calls the keep only with the switch on.
B. pipeline.run_board with fake processes (test_s3_rounds' fakes): S0's signature gains |ownrules with the switch on
   and only then; S0 is not reused across the switch (also with --from-stage S3); the switch reaches `one`'s env.
C. ownrules_check: equal inputs pass; each kind of difference is a gated mismatch; exit codes; provenance; the source
   the ruling gives each board and strip's kept file (its sha256, its exclusions).
"""
import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import time
import traceback

ARGS = sys.argv[1:]
TMPBASE = ARGS[ARGS.index("--tmp") + 1] if "--tmp" in ARGS else None
PY = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
FAIL = []
NCHK = [0]
T0 = time.time()


def check(name, cond, info=None):
    NCHK[0] += 1
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if info is not None:
            print("     " + str(info)[:1200])
    return cond


if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_ownrules", TMPBASE)
TMP = tempfile.mkdtemp(prefix="ownrules_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)

import ingest  # noqa: E402
import kpro  # noqa: E402  (the harness's, through ingest's sys.path)
import ownrules_check as OC  # noqa: E402


def wbytes(p, b):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b)


def rbytes(p):
    with open(p, "rb") as f:
        return f.read()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def pro_bytes(clearance=0.1, excl=(), classes=None, patterns=None, rules=None):
    obj = {"board": {"design_settings": {"drc_exclusions": list(excl),
                                         "rules": rules or {"min_clearance": 0.0, "min_track_width": 0.1,
                                                            "min_via_diameter": 0.4, "min_through_hole_diameter": 0.2},
                                         "rule_severities": {"clearance": "error"}},
                     "layer_pairs": []},
           "net_settings": {"classes": classes or [{"name": "Default", "clearance": clearance, "track_width": 0.15,
                                                    "via_diameter": 0.5, "via_drill": 0.25, "microvia_diameter": 0.3,
                                                    "microvia_drill": 0.1, "diff_pair_width": 0.2,
                                                    "diff_pair_gap": 0.25, "priority": -1}],
                            "netclass_patterns": patterns if patterns is not None else [],
                            "netclass_assignments": None}}
    return (json.dumps(obj, indent=2) + "\n").encode("utf-8")


# ================================================================ A. ingest
check("A1. ownrules_on: only '1' (spaces stripped) is on",
      [ingest.ownrules_on(e) for e in ({}, {"PCBR_S0_OWNRULES": ""}, {"PCBR_S0_OWNRULES": "0"},
                                       {"PCBR_S0_OWNRULES": "true"}, {"PCBR_S0_OWNRULES": " 1 "})]
      == [False, False, False, False, True])
check("A2. the switch is not a judge-side key (REF_ENV_KEYS) nor caught by the leak guard's words",
      "PCBR_S0_OWNRULES" not in ingest.REF_ENV_KEYS
      and not any(w in "PCBR_S0_OWNRULES" for w in ingest.JUDGE_ENV_WORDS))

STRIPPED = "(kicad_pcb\n\t(version 20241229)\n\t(setup\n\t\t(pad_to_mask_clearance 0)\n\t)\n" \
           "\t(net 0 \"\")\n\t(footprint \"R\"\n\t\t(pad \"1\" smd rect)\n\t)\n\t(zone (net 1))\n)\n"
RAW_PRO = pro_bytes(excl=["x1", "x2"])


class FakeKp:
    """kpro stand-in: kicad_write_own writes KiCad's 'ref.kicad_pro' (RAW_PRO); project_text / function_sha256 are the
    harness's own."""

    def __init__(self, raw=RAW_PRO):
        self.calls, self.raw = [], raw
        self.project_text = kpro.project_text
        self.function_sha256 = kpro.function_sha256

    def kicad_write_own(self, pcb, outdir):
        fresh = not os.path.exists(outdir) or not os.listdir(outdir)
        self.calls.append({"pcb": pcb, "outdir": outdir, "fresh": fresh})
        if not fresh:
            raise RuntimeError("not a fresh folder")
        os.makedirs(outdir, exist_ok=True)
        shutil.copyfile(pcb, os.path.join(outdir, "ref.kicad_pcb"))
        wbytes(os.path.join(outdir, "ref.kicad_pro"), self.raw)
        wbytes(os.path.join(outdir, "ref.kicad_prl"), b"{}")
        return {"kicad_version": "9.0.8 (stand-in)", "ref_kicad_pro": os.path.join(outdir, "ref.kicad_pro")}


A = os.path.join(TMP, "A")
inp = os.path.join(A, "wd", "input", "input.kicad_pcb")
wbytes(inp, STRIPPED.encode())
outdir = os.path.join(A, "wd")
fk = FakeKp()
d = ingest.derive_own_project(inp, outdir, fk)
od = os.path.join(outdir, ingest.OWNRULES_DIR)
want_text, want_n = kpro.project_text(RAW_PRO)
check("A3. derive: kicad_write_own called once, on the stripped input, in a fresh folder under the work dir",
      len(fk.calls) == 1 and fk.calls[0]["pcb"] == inp and fk.calls[0]["fresh"]
      and os.path.normcase(fk.calls[0]["outdir"]).startswith(os.path.normcase(od)), fk.calls)
check("A4. derive: s0_own.kicad_pro = kpro.project_text(KiCad's write) (exclusions emptied: 2)",
      rbytes(os.path.join(od, ingest.OWNRULES_PRO)) == want_text and want_n == 2 and d["exclusions_emptied"] == 2
      and json.loads(want_text)["board"]["design_settings"]["drc_exclusions"] == [])
check("A5. derive: KiCad's write kept as kicad_written.kicad_pro; the derive folder (ref.kicad_pcb, .kicad_prl) removed",
      rbytes(os.path.join(od, ingest.OWNRULES_RAW)) == RAW_PRO and not os.path.exists(os.path.join(od, "derive"))
      and sorted(os.listdir(od)) == sorted([ingest.OWNRULES_PRO, ingest.OWNRULES_RAW]), os.listdir(od))
check("A6. derive: the record (source, sha256s, version, the staged path)",
      d["source"] == ingest.OWNRULES_SRC_DERIVED and d["pro_sha256"] == sha(want_text)
      and d["kicad_written_sha256"] == sha(RAW_PRO) and d["input_sha256"] == sha(STRIPPED.encode())
      and d["kicad_version"] == "9.0.8 (stand-in)" and d["pro"] == os.path.join(od, ingest.OWNRULES_PRO)
      and d["pro_file"] == "_ownrules/s0_own.kicad_pro", d)
wbytes(os.path.join(od, "stale.txt"), b"old")
fk2 = FakeKp(raw=pro_bytes(clearance=0.2))
d2 = ingest.derive_own_project(inp, outdir, fk2)
check("A7. derive again in the same work dir: a fresh folder, the new write staged, nothing of the old run left",
      fk2.calls[0]["fresh"] and not os.path.exists(os.path.join(od, "stale.txt"))
      and json.loads(rbytes(os.path.join(od, ingest.OWNRULES_PRO)))["net_settings"]["classes"][0]["clearance"] == 0.2
      and d2["pro_sha256"] != d["pro_sha256"])
for word in ("segment", "via", "arc", "generated"):
    cp = os.path.join(A, "cu_" + word, "input.kicad_pcb")
    wbytes(cp, STRIPPED.replace("\t(net 0", "\t(%s (start 0 0) (end 1 1))\n\t(net 0" % word).encode())
    fk3 = FakeKp()
    try:
        ingest.derive_own_project(cp, os.path.join(A, "cu_" + word), fk3)
        got = "no error"
    except ingest.LeakError as ex:
        got = str(ex)
    check("A8. derive refuses an input with a top-level %s (LeakError), before any kicad_write_own call" % word,
          word in got and "copper" in got and not fk3.calls
          and not os.path.exists(os.path.join(A, "cu_" + word, ingest.OWNRULES_DIR)), got)
fp_via = os.path.join(A, "fpvia", "input.kicad_pcb")
wbytes(fp_via, STRIPPED.replace("(pad \"1\" smd rect)", "(pad \"1\" smd rect (via_note \"x\"))").encode())
fk4 = FakeKp()
ingest.derive_own_project(fp_via, os.path.join(A, "fpvia"), fk4)
check("A9. derive: a non-top-level token is not routing copper (footprint contents are not counted)", len(fk4.calls) == 1)

# ownrules_stage: the source choice
calls = []


def fake_derive(pcb, out, kp):
    calls.append((pcb, out))
    return {"source": ingest.OWNRULES_SRC_DERIVED, "pro": os.path.join(out, "_ownrules", "s0_own.kicad_pro"),
            "pro_file": "_ownrules/s0_own.kicad_pro", "pro_sha256": "p", "kicad_written_sha256": "k",
            "input_sha256": "i", "kicad_version": "v", "exclusions_emptied": 0}


S = os.path.join(TMP, "S")
own_pro = os.path.join(S, "input", "input.kicad_pro")
blk, pp = ingest.ownrules_stage(os.path.join(S, "input", "input.kicad_pcb"), os.path.join(S, "wd"), own_pro, False,
                                FakeKp(), fake_derive)
check("A10. stage, no .kicad_pro beside the input: derived; pro_path = the derived file; block without the path",
      pp.endswith(os.path.join("_ownrules", "s0_own.kicad_pro")) and len(calls) == 1 and blk["applied"] is True
      and blk["source"] == ingest.OWNRULES_SRC_DERIVED and "pro" not in blk and blk["switch"] is True, blk)
wbytes(own_pro, RAW_PRO)
calls.clear()
blk, pp = ingest.ownrules_stage(os.path.join(S, "input", "input.kicad_pcb"), os.path.join(S, "wd"), own_pro, False,
                                FakeKp(), fake_derive)
check("A11. stage, the board's own .kicad_pro: kept (source 'board .kicad_pro'), pro_sha256 = the function's file",
      pp == own_pro and not calls and blk["source"] == ingest.OWNRULES_SRC_BOARD and blk["pro_file"] == "input.kicad_pro"
      and blk["pro_sha256"] == sha(want_text) and blk["source_sha256"] == sha(RAW_PRO), blk)
testkeep.remove(own_pro)
blk, pp = ingest.ownrules_stage("human.kicad_pcb", os.path.join(S, "wd"), own_pro, True, FakeKp(), fake_derive)
check("A12. stage under PCBR_HUMAN_REF=1: not applied, pro_path unchanged, nothing derived",
      pp == own_pro and not calls and blk["applied"] is False and blk["source"] is None, blk)

# remedy (a) (the director 11-20): strip keeps the .kicad_pro KiCad wrote beside the stripped board; `one` stages it
K = os.path.join(TMP, "K")
kin = os.path.join(K, "wd", "input")
kpcb = os.path.join(kin, "input.kicad_pcb")
wbytes(kpcb, STRIPPED.encode())
KICAD_SAVED = pro_bytes(clearance=0.0762, excl=["err1 x=1 y=2 uuid-a", "err2 uuid-b", "err3"])
wbytes(os.path.join(kin, "input.kicad_pro"), KICAD_SAVED)
kd = os.path.join(kin, ingest.OWNRULES_KEEP_DIR)
wbytes(os.path.join(kd, "stale.txt"), b"old")
rec = ingest.ownrules_keep(kin, kpcb, kpro)
kept_text, kept_n = kpro.project_text(KICAD_SAVED)
kept_obj, saved_obj = json.loads(rbytes(os.path.join(kd, ingest.OWNRULES_KEPT))), json.loads(KICAD_SAVED)
saved_obj["board"]["design_settings"]["drc_exclusions"] = []
check("A17. keep: the kept file = kpro.project_text(KiCad's save), its exclusions emptied (3) and nothing else changed",
      rbytes(os.path.join(kd, ingest.OWNRULES_KEPT)) == kept_text and kept_n == 3 and rec["exclusions_emptied"] == 3
      and kept_obj == saved_obj and kept_obj["board"]["design_settings"]["drc_exclusions"] == []
      and b"uuid-a" not in rbytes(os.path.join(kd, ingest.OWNRULES_KEPT)))
check("A18. keep: made fresh; the folder holds the kept file and its record only (KiCad's bytes are not kept); "
      "KiCad's input.kicad_pro is left for strip to remove",
      sorted(os.listdir(kd)) == sorted([ingest.OWNRULES_KEPT, ingest.OWNRULES_KEPT_REC])
      and os.path.exists(os.path.join(kin, "input.kicad_pro")), os.listdir(kd))
check("A19. keep: the record (source, the kept file, sha256s of the kept file, KiCad's bytes and the stripped board)",
      rec == json.loads(rbytes(os.path.join(kd, ingest.OWNRULES_KEPT_REC)))
      and rec["source"] == ingest.OWNRULES_SRC_STRIP and rec["kept_file"] == "_ownrules_strip/strip_saved.kicad_pro"
      and rec["pro_sha256"] == sha(kept_text) and rec["kicad_written_sha256"] == sha(KICAD_SAVED)
      and rec["input_sha256"] == sha(STRIPPED.encode()), rec)
nokin = os.path.join(K, "nopro", "input")
wbytes(os.path.join(nokin, "input.kicad_pcb"), STRIPPED.encode())
try:
    ingest.ownrules_keep(nokin, os.path.join(nokin, "input.kicad_pcb"), kpro)
    got = "no error"
except RuntimeError as ex:
    got = str(ex)
cuin = os.path.join(K, "cu", "input")
wbytes(os.path.join(cuin, "input.kicad_pcb"), STRIPPED.replace("\t(net 0", "\t(via (at 0 0))\n\t(net 0").encode())
wbytes(os.path.join(cuin, "input.kicad_pro"), KICAD_SAVED)
try:
    ingest.ownrules_keep(cuin, os.path.join(cuin, "input.kicad_pcb"), kpro)
    got2 = "no error"
except ingest.LeakError as ex:
    got2 = str(ex)
check("A20. keep: no project file written by KiCad -> RuntimeError; a stripped board with routing copper -> LeakError, "
      "nothing kept",
      "wrote no input.kicad_pro" in got and "copper" in got2
      and not os.path.exists(os.path.join(cuin, ingest.OWNRULES_KEEP_DIR)), (got, got2))
calls.clear()
kwd = os.path.join(K, "wd")
blk, pp = ingest.ownrules_stage(kpcb, kwd, os.path.join(kin, "no_such.kicad_pro"), False, kpro, fake_derive)
check("A21. stage, no .kicad_pro of its own and strip's kept file: the kept file staged byte for byte as "
      "_ownrules/s0_own.kicad_pro, nothing derived",
      not calls and blk["source"] == ingest.OWNRULES_SRC_STRIP and pp == os.path.join(kwd, "_ownrules", "s0_own.kicad_pro")
      and rbytes(pp) == kept_text and blk["pro_sha256"] == sha(kept_text) == blk["kept_sha256"]
      and blk["exclusions_emptied"] == 3 and blk["exclusions_emptied_here"] == 0 and blk["applied"] is True
      and blk["input_sha256"] == sha(STRIPPED.encode()) and blk["kicad_written_sha256"] == sha(KICAD_SAVED)
      and "pro" not in blk, blk)
wbytes(os.path.join(kin, "input.kicad_pro"), KICAD_SAVED)
blk_b, pp_b = ingest.ownrules_stage(kpcb, kwd, os.path.join(kin, "input.kicad_pro"), False, kpro, fake_derive)
check("A22. stage: the board's own .kicad_pro still wins over a kept file", blk_b["source"] == ingest.OWNRULES_SRC_BOARD
      and pp_b == os.path.join(kin, "input.kicad_pro"), blk_b)
testkeep.remove(os.path.join(kin, "input.kicad_pro"))


def stage_err(mutate):
    d_ = os.path.join(K, "g%d" % len(os.listdir(K)))
    i_ = os.path.join(d_, "input")
    shutil.copytree(kin, i_)
    mutate(i_)
    try:
        ingest.ownrules_stage(os.path.join(i_, "input.kicad_pcb"), d_, os.path.join(i_, "x.kicad_pro"), False, kpro,
                              fake_derive)
        return "no error"
    except ingest.LeakError as ex:
        return str(ex)


calls.clear()
e1 = stage_err(lambda i_: wbytes(os.path.join(i_, "input.kicad_pcb"), STRIPPED.replace("R", "Q").encode()))
e2 = stage_err(lambda i_: wbytes(os.path.join(i_, ingest.OWNRULES_KEEP_DIR, ingest.OWNRULES_KEPT), RAW_PRO))
e3 = stage_err(lambda i_: testkeep.remove(os.path.join(i_, ingest.OWNRULES_KEEP_DIR, ingest.OWNRULES_KEPT_REC)))
check("A23. stage's leak guard: an input that is not the board strip saved, a kept file changed since strip, a kept file "
      "without its record: LeakError (run_one: status 3), nothing derived instead",
      "not strip's save of this input" in e1 and "changed since strip kept it" in e2 and "unreadable" in e3 and not calls,
      (e1, e2, e3))
ssrc = inspect.getsource(ingest.run_strip)
i_census = ssrc.index('raise LeakError("strip: top-level routing items left')
i_keep = ssrc.index("kept = ownrules_keep(outdir, out_pcb) if ownrules_on() and not os.path.exists(stem + \".kicad_pro\")"
                    " else None")
i_rm = ssrc.index('for ext in (".kicad_prl", ".kicad_pro", ".kicad_dru"):')
check("A24. run_strip: the keep only with the switch on and no .kicad_pro of the original, after the stripped board's "
      "census, before KiCad's side files are removed; the message key only when kept (switch off: as before)",
      i_census < i_keep < i_rm and ssrc.count("ownrules_on()") == 1 and "if kept is not None:" in ssrc
      and 'msg["ownrules_kept"] = kept' in ssrc)
check("A25. the check tool's source names and kept path are ingest's",
      OC.SRC_BOARD == ingest.OWNRULES_SRC_BOARD and OC.SRC_STRIP == ingest.OWNRULES_SRC_STRIP
      and OC.KEPT_FILE == ingest.OWNRULES_KEEP_DIR + "/" + ingest.OWNRULES_KEPT)


class NC:
    def __init__(self, name, base):
        self.name, self.v = name, base

    def GetName(self):
        return self.name

    def __getattr__(self, g):
        m = {"GetClearance": 0, "GetTrackWidth": 1, "GetViaDiameter": 2, "GetViaDrill": 3, "GetuViaDiameter": 4,
             "GetuViaDrill": 5, "GetDiffPairWidth": 6, "GetDiffPairGap": 7}
        if g in m:
            return lambda: self.v + m[g]
        raise AttributeError(g)


class NS:
    def GetDefaultNetclass(self):
        return NC("Default", 100)

    def GetNetClassByName(self, n):
        return NC(n, 200 if n == "Power" else 300)


class DS:
    m_NetSettings = NS()
    m_MinClearance, m_TrackMinWidth, m_ViasMinSize, m_MinThroughDrill = 1, 2, 3, 4
    m_ViasMinAnnularWidth, m_HoleClearance, m_HoleToHoleMin, m_CopperEdgeClearance = 5, 6, 7, 8
    m_MicroViasMinSize, m_MicroViasMinDrill = 9, 10


class O:
    def netclass(self, n):
        return NC("Power", 200) if n.startswith("P") else NC("Default", 100)


pj = {"net_settings": {"classes": [{"name": "Default"}, {"name": "Power"}, {"name": "Sig"}]}}
v = ingest.own_rules_values(O(), DS(), pj, ["Default", "Power"], {0: (None, ""), 1: (None, "P1")}, ["", "N1", "P1"])
check("A13. own_rules_values: board minimums, the file's classes (Default first), S0's classes, every net's class",
      v["board"] == {"min_clearance": 1, "min_track_width": 2, "min_via_diameter": 3, "min_through_drill": 4,
                     "min_via_annular_width": 5, "min_hole_clearance": 6, "min_hole_to_hole": 7,
                     "min_copper_edge_clearance": 8, "min_microvia_diameter": 9, "min_microvia_drill": 10}
      and list(v["classes"]) == ["Default", "Power", "Sig"] and v["classes"]["Power"]["clearance"] == 200
      and v["classes"]["Sig"]["diff_pair_gap"] == 307 and v["classes"]["Default"]["track_width"] == 101
      and v["s0_classes"]["Power"]["rep_net"] == "P1" and v["s0_classes"]["Default"]["name"] == "Default"
      and v["net_netclass"] == {"N1": "Default", "P1": "Power"} and v["units"] == "nm", v)

src = inspect.getsource(ingest.run_one)
i_pro = src.index('pro_path = kpro.own_project(pcb, outdir) if judge else stem + ".kicad_pro"')
i_hook = src.index("if not judge and ownrules_on():")
i_stage = src.index("ownrules_stage(pcb, outdir, pro_path, href, kpro)")
firsts = [src.index(s) for s in ('copy_project("ref")', "kpro.write_project(pro_path", "pcbnew.LoadBoard(load_path)",
                                 "pro_json = json.load(open(pro_path")]
check("A14. run_one: the hook (router side only) right after pro_path, before every copy, read and load of the project",
      i_pro < i_hook < i_stage < min(firsts) and src.count("ownrules_on()") == 1, (i_pro, i_hook, i_stage, firsts))
check("A15. run_one: the block only when the switch is on (own_rules None otherwise), written before the report",
      "if own_rules is not None:" in src and src.index('rep["own_rules"] = own_rules') < src.index(
          'open(os.path.join(outdir, "ingest_report.json"), "w"') and "own_rules = None" in src)
check("A16. run_one: a LeakError of the derivation ends S0 with the leak guard's status 3",
      "except LeakError as ex:" in src[i_stage - 200:i_stage + 300] and "return 3" in src[i_stage:i_stage + 300])

# ================================================================ B. pipeline.run_board with fake processes
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402
import test_s1_escape as TE  # noqa: E402

kicad_step.USER_CFG_WIN = False
FIXED_MT = 4.1e9
SYN = os.path.join(TMP, "synth")
os.makedirs(SYN, exist_ok=True)
BOARD = TE.synth_board(os.path.join(SYN, "board.pcbr"))
ORIG = os.path.join(TMP, "orig.kicad_pcb")
with open(ORIG, "w") as f:
    f.write("(kicad_pcb)")


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    os.utime(path, (FIXED_MT, FIXED_MT))


def fnv(path):
    import pcbr_io
    return pcbr_io.fnv1a64_file(path).lower()


def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    return "pcbr " + str(cmd[1])


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Fake:
    """subprocess.run stand-in (test_s3_rounds' Fake without the rounds): S0 / S0j copy the synthetic board."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((s, list(cmd), dict(kw)))
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            _write(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
        elif s in ("one", "ref"):
            d_ = cmd[4]
            os.makedirs(d_, exist_ok=True)
            shutil.copyfile(BOARD, os.path.join(d_, "board.pcbr"))
            os.utime(os.path.join(d_, "board.pcbr"), (FIXED_MT, FIXED_MT))
            if s == "one":
                _write(os.path.join(d_, "bare.kicad_pcb"), "(kicad_pcb)")
                _write(os.path.join(d_, "s0_stats.json"), json.dumps({"pads": 1}))
            else:
                _write(os.path.join(d_, "human.routes"), "PCBR-ROUTES 1\n")
                _write(os.path.join(d_, "human_stats.json"), json.dumps({"vias": 1}))
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            _write(cmd[3], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\nOPEN 4 open\nSTAT seconds_work %.3f\n"
                   "STAT open_connections 1\nEND\n" % (fnv(cmd[2]), 0.9 * tl))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            _write(cmd[4], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE opt\nSTAT seconds_work %.3f\nOPEN 4 open\nEND\n"
                   % (fnv(cmd[2]), 0.9 * tl))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    rp = routes_path or os.path.join(wd, "opt.routes")
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": 1, "c1_complete": False,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": False,
            "drc_route_errors": 0, "wl_exact_mm": 1.0, "vias": 0, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp)}


WD = os.path.join(TMP, "B", "boards", "b")


def run(env=None, from_stage=None):
    fake = Fake()
    saved = dict(os.environ)
    real = (subprocess.run, P.kicad_lock, SG.signoff, P._env_kicad)
    os.environ.update(env or {})
    # the fake processes need no KiCad configuration: S0's env is this process's (harness kicad_env() is not asked)
    subprocess.run, P.kicad_lock, SG.signoff, P._env_kicad = fake, _nolock, fake_signoff, lambda: dict(os.environ)
    err = None
    try:
        P.run_board(ORIG, WD, board_id="b", pcbr=os.path.join(TMP, "pcbr_fake"), threads=4, ingest=P.INGEST,
                    from_stage=from_stage)
    except Exception:  # noqa: BLE001
        err = traceback.format_exc()
    finally:
        subprocess.run, P.kicad_lock, SG.signoff, P._env_kicad = real
        os.environ.clear()
        os.environ.update(saved)
    st = json.load(open(os.path.join(WD, "stages.json"), encoding="utf-8")) if os.path.exists(
        os.path.join(WD, "stages.json")) else {}
    s0 = [c for c in fake.calls if c[0] in ("strip", "one")]
    return {"err": err, "sig0": (st.get("S0") or {}).get("sig"), "ok0": (st.get("S0") or {}).get("ok"), "s0": s0,
            "calls": fake.calls}


r1 = run()
check("B1. switch off: S0 runs (strip, one), its signature has no ownrules token, the env carries no switch",
      r1["err"] is None and [c[0] for c in r1["s0"]] == ["strip", "one"] and r1["ok0"]
      and "ownrules" not in r1["sig0"].split("|") and r1["sig0"].endswith("|L0")
      and all("PCBR_S0_OWNRULES" not in (c[2].get("env") or {}) for c in r1["s0"]), r1["err"] or r1["sig0"])
r2 = run({"PCBR_S0_OWNRULES": "1"})
check("B2. switch on after an off run: S0 runs again (the off S0 is not reused), sig = off sig + '|ownrules' before |L0",
      r2["err"] is None and [c[0] for c in r2["s0"]] == ["strip", "one"]
      and r2["sig0"] == r1["sig0"][:-len("|L0")] + "|ownrules|L0", (r1["sig0"], r2["sig0"], r2["err"]))
check("B3. switch on: strip and one get PCBR_S0_OWNRULES=1 in their env (ingest reads it in KiCad's Python)",
      all((c[2].get("env") or {}).get("PCBR_S0_OWNRULES") == "1" for c in r2["s0"]))
r3 = run({"PCBR_S0_OWNRULES": "1"})
check("B4. switch on again: the switch-on S0 is reused (fresh)", r3["err"] is None and not r3["s0"], r3["s0"])
r4 = run(None, from_stage="S3")
check("B5. --from-stage S3 with the switch off after an on run: S0 is not kept across the switch, it runs again",
      r4["err"] is None and [c[0] for c in r4["s0"]] == ["strip", "one"] and r4["sig0"] == r1["sig0"], r4["s0"])
r5 = run(None, from_stage="S3")
check("B6. --from-stage S3, switch off again: S0 kept as before (no rerun)", r5["err"] is None and not r5["s0"])
r6 = run({"PCBR_S0_OWNRULES": "true"})
check("B7. PCBR_S0_OWNRULES=true is off: the switch-off S0 is reused, no token",
      r6["err"] is None and not r6["s0"] and r6["sig0"] == r1["sig0"])

# ================================================================ C. ownrules_check
C = os.path.join(TMP, "C")
CL_PIN = [{"name": "Default", "clearance": 0.1, "track_width": 0.12, "via_diameter": 0.45, "via_drill": 0.2,
           "microvia_diameter": 0.3, "microvia_drill": 0.1, "diff_pair_width": 0.2, "diff_pair_gap": 0.25,
           "diff_pair_via_gap": 0.25, "priority": -1, "bus_width": 12},
          {"name": "Power", "clearance": 0.2, "track_width": 0.3, "via_diameter": 0.6, "via_drill": 0.3,
           "microvia_diameter": 0.3, "microvia_drill": 0.1, "diff_pair_width": 0.2, "diff_pair_gap": 0.25,
           "diff_pair_via_gap": 0.25, "priority": -1, "bus_width": 12}]
PAT = [{"netclass": "Power", "pattern": "GND"}, {"netclass": "Power", "pattern": "+3V3"}]
RULES = {"min_clearance": 0.0, "min_track_width": 0.1, "min_via_diameter": 0.4, "min_through_hole_diameter": 0.2,
         "min_hole_clearance": 0.25}
PIN = pro_bytes(classes=CL_PIN, patterns=PAT, rules=RULES, excl=["e1"])


def nm(x):
    return int(round(x * 1e6))


def values_of(classes, rules):
    b = {k: nm(rules.get(rk, OC.KICAD_DEFAULT_RULES.get(rk))) for k, rk in OC.BOARD_RULE.items()}
    cl = {c["name"]: dict({f: nm(c[f]) for f in OC.CLASS_FIELDS}, name=c["name"]) for c in classes}
    return {"units": "nm", "board": b, "classes": cl, "s0_classes": {},
            "net_netclass": {"GND": "Power", "+3V3": "Power", "SIG": "Default"}}


def make_s0(name, pro, values, source=ingest.OWNRULES_SRC_DERIVED, sha_override=None):
    d_ = os.path.join(C, name)
    text, _ = kpro.project_text(pro)
    wbytes(os.path.join(d_, "bare.kicad_pro"), text)
    wbytes(os.path.join(d_, "_ownrules", "s0_own.kicad_pro"), text)
    own = {"switch": True, "applied": True, "source": source, "pro_sha256": sha_override or sha(text),
           "values": values}
    wbytes(os.path.join(d_, "ingest_report.json"), json.dumps({"own_rules": own}).encode())
    return d_


pin_path = os.path.join(C, "pin", "own.kicad_pro")
wbytes(pin_path, PIN)
good = make_s0("good", PIN, values_of(CL_PIN, RULES))
r = OC.check_board({"id": "g", "s0": good, "ref": pin_path, "ref_kind": "pin own.kicad_pro"})
check("C1. equal project and values: no gated mismatch (exclusions emptied on the reference side as the judge loads it)",
      r["error"] is None and r["mismatches"] == 0, [x for x in r["rows"] if x["gated"] and not x["equal"]][:5])
check("C2. the rows cover rules, severities, layer pairs, class fields, patterns, assignments, compiled values, nets",
      all(any(x["item"].startswith(p) for x in r["rows"]) for p in (
          "rules.min_track_width", "rule_severities.clearance", "layer_pairs", "classes.Power.clearance",
          "netclass_patterns", "netclass_assignments", "values.board.min_through_drill", "values.classes.Power.via_drill",
          "values.net_netclass", "bare.kicad_pro sha256")))


def mism(s0dir, ref=pin_path):
    rr = OC.check_board({"id": "x", "s0": s0dir, "ref": ref})
    return sorted(x["item"] for x in rr["rows"] if x["gated"] and not x["equal"])


RULES2 = dict(RULES, min_track_width=0.0)
m = mism(make_s0("rule", pro_bytes(classes=CL_PIN, patterns=PAT, rules=RULES2), values_of(CL_PIN, RULES)))
check("C3. a rule differs in the file: that rule's row", m == ["rules.min_track_width"], m)
CL2 = [dict(CL_PIN[0], clearance=0.2), CL_PIN[1]]
m = mism(make_s0("cls", pro_bytes(classes=CL2, patterns=PAT, rules=RULES), values_of(CL_PIN, RULES)))
check("C4. a class field differs in the file: that field's row", m == ["classes.Default.clearance"], m)
m = mism(make_s0("nocls", pro_bytes(classes=CL_PIN[:1], patterns=PAT, rules=RULES), values_of(CL_PIN, RULES)))
check("C5. a class missing from S0's file: one row per field of the reference's class (cosmetic fields not gated)",
      m == sorted("classes.Power." + f for f in CL_PIN[1] if f not in ("name", "bus_width")), m)
m = mism(make_s0("pat", pro_bytes(classes=CL_PIN, patterns=PAT[:1], rules=RULES), values_of(CL_PIN, RULES)))
check("C6. a net class pattern missing: the patterns row", m == ["netclass_patterns"], m)
vb = values_of(CL_PIN, RULES)
vb["board"]["min_through_drill"] = 300000
m = mism(make_s0("vb", PIN, vb))
check("C7. a compiled board minimum differs: its row", m == ["values.board.min_through_drill (rules.min_through_hole_diameter)"],
      m)
vc = values_of(CL_PIN, RULES)
vc["classes"]["Power"]["via_diameter"] = 1
del vc["classes"]["Default"]
m = mism(make_s0("vc", PIN, vc))
check("C8. a compiled class value differs, a class not compiled: their rows",
      m == ["values.classes.Default", "values.classes.Power.via_diameter"], m)
vn = values_of(CL_PIN, RULES)
vn["net_netclass"]["GND"] = "Default"
rr = OC.check_board({"id": "x", "s0": make_s0("vn", PIN, vn), "ref": pin_path})
row_n = [x for x in rr["rows"] if x["item"].startswith("values.net_netclass")][0]
check("C9. a net in another class than the file gives it: the nets row, with the net named",
      not row_n["equal"] and row_n["detail"] == [{"net": "GND", "s0": "Default", "ref": "Power"}], row_n)
m = mism(make_s0("sha", PIN, values_of(CL_PIN, RULES), sha_override="0" * 64))
check("C10. bare.kicad_pro not the recorded pro_sha256: the staging rows",
      m == ["_ownrules/s0_own.kicad_pro sha256 = pro_sha256", "bare.kicad_pro sha256 = own_rules.pro_sha256"], m)
RULES3 = dict(RULES)
del RULES3["min_hole_clearance"]
ref3 = os.path.join(C, "ref3.kicad_pro")
wbytes(ref3, pro_bytes(classes=CL_PIN, patterns=PAT, rules=RULES3))
v3 = values_of(CL_PIN, RULES3)
m = mism(make_s0("dflt", pro_bytes(classes=CL_PIN, patterns=PAT, rules=RULES3), v3), ref3)
check("C11. a rule the reference lacks: compiled value checked against KiCad 9.0.8's default (250000 nm), equal",
      m == [] and v3["board"]["min_hole_clearance"] == 250000, m)
check("C12. net_class_of: patterns (exact, wildcard), assignments, Default",
      OC.net_class_of(json.loads(PIN), "GND") == "Power" and OC.net_class_of(json.loads(PIN), "X") == "Default"
      and OC.net_class_of({"net_settings": {"netclass_patterns": [{"netclass": "D", "pattern": "DDR*"}]}}, "DDR3_A0") == "D"
      and OC.net_class_of({"net_settings": {"netclass_assignments": {"N": ["A", "B"]}}}, "N") == "A,B")
DQ = {"net_settings": {"netclass_patterns": [{"netclass": "HB", "pattern": "/DRAM/DQ[1]|[0-9]"},
                                             {"netclass": "HB", "pattern": "/DRAM/DQ[8-9]"},
                                             {"netclass": "LB", "pattern": "/DRAM/DQ[0-7]"},
                                             {"netclass": "A", "pattern": "/DRAM/SA*"}, {"netclass": "U", "pattern": "*D+*"}]}}
check("C12b. KiCad's matcher: a regex anchored at the start (H32's '/DRAM/DQ[1]|[0-9]': DQ1 both, DQ10 HB, DQ0 LB), "
      "else a whole-name wildcard",
      [OC.net_class_of(DQ, n) for n in ("/DRAM/DQ1", "/DRAM/DQ10", "/DRAM/DQ0", "/DRAM/DQ9", "/DRAM/SA12", "/USB/D+")]
      == ["HB,LB", "HB", "LB", "HB", "A", "U"])
no_blk = os.path.join(C, "noblk")
wbytes(os.path.join(no_blk, "ingest_report.json"), b"{}")
wbytes(os.path.join(no_blk, "bare.kicad_pro"), PIN)
spec_ok = os.path.join(C, "spec_ok.json")
wbytes(spec_ok, json.dumps([{"id": "g", "s0": good, "ref": pin_path}]).encode())
spec_bad = os.path.join(C, "spec_bad.json")
wbytes(spec_bad, json.dumps([{"id": "g", "s0": good, "ref": pin_path},
                             {"id": "r", "s0": os.path.join(C, "rule"), "ref": pin_path}]).encode())
spec_err = os.path.join(C, "spec_err.json")
wbytes(spec_err, json.dumps([{"id": "n", "s0": no_blk, "ref": pin_path}]).encode())
rc = []
for sp in (spec_ok, spec_bad, spec_err):
    p_ = subprocess.run([sys.executable, "-I", os.path.join(PY, "ownrules_check.py"), sp, "--md",
                         os.path.join(C, os.path.basename(sp) + ".md")], capture_output=True, text=True)
    rc.append((p_.returncode, p_.stderr))
check("C13. exit codes: 0 all equal, 1 any mismatch (named on stderr), 2 a board without the block",
      [x[0] for x in rc] == [0, 1, 2] and "MISMATCH rules.min_track_width" in rc[1][1] and "no own_rules" in rc[2][1], rc)
ORIG5 = ("(kicad_pcb (version 20171130) (host pcbnew 5.1.6)\n  (setup\n    (trace_min 0.1)\n    (via_min_size 0.4)\n"
         "    (via_min_drill 0.25)\n    (pcbplotparams\n      (x 1))\n  )\n"
         "  (net_class Default \"desc\"\n    (clearance 0.1)\n    (trace_width 0.12)\n    (via_dia 0.45)\n"
         "    (via_drill 0.2)\n    (uvia_dia 0.3)\n    (uvia_drill 0.1)\n    (add_net SIG)\n  )\n"
         "  (net_class Power \"\"\n    (clearance 0.2)\n    (trace_width 0.3)\n    (via_dia 0.6)\n    (via_drill 0.3)\n"
         "    (uvia_dia 0.3)\n    (uvia_drill 0.1)\n    (add_net +3V3)\n    (add_net GND)\n  )\n)\n")
orig5 = os.path.join(C, "k5", "b.kicad_pcb")
wbytes(orig5, ORIG5.encode())
r = OC.check_board({"id": "g", "s0": good, "ref": pin_path, "orig": orig5})
prov = {x["item"]: x["provenance"] for x in r["rows"]}
check("C14. provenance on a KiCad 5 board: setup tokens, net_class fields, KiCad defaults, unexplained values",
      prov["rules.min_track_width"] == "board text: (setup (trace_min 0.1))"
      and prov["rules.min_through_hole_diameter"] == "board text: (setup (via_min_drill 0.25)) -- value differs"
      and prov["rules.min_hole_clearance"] == "KiCad default (no setup token)"
      and prov["classes.Power.via_drill"] == "board text: (net_class Power (via_drill 0.3))"
      and prov["classes.Default.diff_pair_gap"] == "KiCad default (the class has no diff_pair_gap)"
      and prov["netclass_patterns"].endswith("the same (class, net) set") is False
      and "1 add_net lines not a pattern" in prov["netclass_patterns"], prov)
RULES4 = dict(RULES, min_clearance=0.05)
ref4 = os.path.join(C, "ref4.kicad_pro")
wbytes(ref4, pro_bytes(classes=CL_PIN, patterns=PAT + [{"netclass": "Default", "pattern": "SIG"}], rules=RULES4))
r = OC.check_board({"id": "g", "s0": good, "ref": ref4, "orig": orig5})
prov = {x["item"]: x["provenance"] for x in r["rows"]}
check("C15. provenance: a value with no rule text that is not KiCad's default is 'unexplained'; patterns = add_net set",
      prov["rules.min_clearance"].startswith("unexplained") and prov["netclass_patterns"].endswith("the same (class, net) set"),
      prov)
check("C15a. provenance of a field of a class whose name holds a dot",
      OC.provenance("classes.DDR_LM1.0.clearance", 0.1, {"setup": {}, "classes": {"DDR_LM1.0": {"clearance": "0.1"}},
                                                         "nets": {}}, False)
      == "board text: (net_class DDR_LM1.0 (clearance 0.1))")
check("C15b. KiCad 5 net names in KiCad's new overbar notation (the reader's conversion)",
      [OC.new_overbar(s) for s in ("/Eth/~ETH_INT", "~RST~X", "A~~B", "~", "~CS N", "~{done}")]
      == ["/Eth/~{ETH_INT}", "~{RST}X", "A~B", "~", "~{CS} N", "~{done}"]
      and OC.board_text_rules('  (net_class D ""\n    (add_net "/E/~INT")\n  )\n')["nets"] == {"/E/~{INT}": "D"})
orig6 = os.path.join(C, "k6", "b.kicad_pcb")
wbytes(orig6, b"(kicad_pcb (version 20241229))")
wbytes(os.path.join(C, "k6", "b.kicad_pro"), PIN)
r = OC.check_board({"id": "g", "s0": good, "ref": pin_path, "orig": orig6})
prov = {x["item"]: x["provenance"] for x in r["rows"]}
check("C16. provenance on a board with its own .kicad_pro: the file's text, or KiCad's default for an absent key",
      prov["rules.min_track_width"] == "board .kicad_pro text" and prov["classes.Power.clearance"] == "board .kicad_pro text")


def make_kept(name, kept_bytes=None, source=ingest.OWNRULES_SRC_STRIP):
    """an S0 dir staged from strip's kept file (remedy (a)): input\\_ownrules_strip\\strip_saved.kicad_pro = s0_own"""
    d_ = make_s0(name, PIN, values_of(CL_PIN, RULES), source=source)
    text, _ = kpro.project_text(PIN)
    wbytes(os.path.join(d_, "input", ingest.OWNRULES_KEEP_DIR, ingest.OWNRULES_KEPT),
           text if kept_bytes is None else kept_bytes)
    rp = os.path.join(d_, "ingest_report.json")
    rj = json.loads(rbytes(rp))
    rj["own_rules"]["kept_sha256"] = sha(text)
    wbytes(rp, json.dumps(rj).encode())
    return d_


kgood = make_kept("kgood")
r = OC.check_board({"id": "k", "s0": kgood, "ref": pin_path, "orig": orig5})
items = {x["item"]: x for x in r["rows"]}
check("C17. strip's kept file on a KiCad 5 board: source gated (= strip's kept file), the kept file = the staged one, "
      "its exclusions empty; all equal",
      r["mismatches"] == 0 and items["own_rules.source"]["gated"] and items["own_rules.source"]["equal"]
      and items["input/_ownrules_strip/strip_saved.kicad_pro sha256 = own_rules.kept_sha256 = pro_sha256"]["equal"]
      and items["kept file's drc_exclusions (empty or absent)"]["equal"],
      [x for x in r["rows"] if x["gated"] and not x["equal"]][:5])
m = mism(make_kept("ktamp", kept_bytes=PIN))
check("C18. a kept file that is not the staged one (here: exclusions not emptied): the kept-file rows",
      m == ["input/_ownrules_strip/strip_saved.kicad_pro sha256 = own_rules.kept_sha256 = pro_sha256",
            "kept file's drc_exclusions (empty or absent)"], m)
rr = OC.check_board({"id": "d", "s0": good, "ref": pin_path, "orig": orig5})
rs = [x for x in rr["rows"] if x["item"] == "own_rules.source"][0]
check("C19. a board with no .kicad_pro of its own whose S0 derived its file (not strip's kept one): the source row fails",
      rs["gated"] and not rs["equal"] and rs["ref"] == ingest.OWNRULES_SRC_STRIP, rs)
rr = OC.check_board({"id": "b", "s0": kgood, "ref": pin_path, "orig": orig6})
rs = [x for x in rr["rows"] if x["item"] == "own_rules.source"][0]
check("C20. a board with its own .kicad_pro staged from a kept file: the source row fails (its own file is the source)",
      not rs["equal"] and rs["ref"] == ingest.OWNRULES_SRC_BOARD, rs)

testkeep.rmtree(TMP, ignore_errors=True)
print("TEST_OWNRULES %s: %d checks, %d failed (%.1f s)" % ("PASS" if not FAIL else "FAIL", NCHK[0], len(FAIL),
                                                            time.time() - T0))
sys.exit(1 if FAIL else 0)
