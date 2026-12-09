"""FX-SEVEN: link 1's byte copy and link 2's Q1 function output of own.kicad_pro are byte-equal on the seven boards
(the director's ruling of 11-16 on RULES_GAPS 16:5x reading (iii), addition 2) against expected.json. Light: no KiCad.

  venv python -B -I tools/fixtures/seven/run_fx.py [--work DIR] [--pin-dir DIR]

Per board <id> of expected.json: the file <id>.own.kicad_pro here (or, with --pin-dir, <pin-dir>\\<id>\\own.kicad_pro, a
pin's set dir; then the 11-16 sha256 prefix case is not asserted) goes into a judge dir beside a stand-in original that
ownpro.SEVEN knows by its sha256 (this process only); then harness/ownpro.py own_project + copy_own (link 1) and
harness/kpro.py write_board_files (link 2) each write a project file, and their bytes are compared. Everything is
written under --work (default a new temp folder); nothing is deleted.
"""
import hashlib
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(R, "harness"))
EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_seven_")
PIN = ARGV[ARGV.index("--pin-dir") + 1] if "--pin-dir" in ARGV else None
RES = []
ERR = {}


def case(name, got, want):
    RES.append((name, got == want, got, want))


def rb(p):
    with open(p, "rb") as f:
        return f.read()


try:
    import ownpro  # noqa: E402
except ImportError as e:
    ownpro, ERR["ownpro"] = None, repr(e)
try:
    import kpro  # noqa: E402
except ImportError as e:
    kpro, ERR["kpro"] = None, repr(e)

W = EXP["per board"]
for bid in EXP["boards"]:
    src = os.path.join(PIN, bid, "own.kicad_pro") if PIN else os.path.join(HERE, "%s.own.kicad_pro" % bid)
    data = rb(src)
    got = {}
    k0 = "the file is the one of the 11-16 17:11 generation (sha256 prefix above)"
    got[k0] = True if PIN else hashlib.sha256(data).hexdigest().startswith(EXP["sha256"][bid])
    d = os.path.join(WORK, bid)
    orig = os.path.join(d, "boards", "%s.kicad_pcb" % bid)
    jd = os.path.join(d, "judge")
    for p in (orig, os.path.join(jd, "own.kicad_pro")):
        os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(orig, "w", encoding="utf-8", newline="\n") as f:
        f.write("(kicad_pcb (version 20171130) (fx_seven %s))\n" % bid)
    with open(os.path.join(jd, "own.kicad_pro"), "wb") as f:
        f.write(data)
    l1 = l2 = None
    k1 = "own_project accepts it (one of the seven, drc_exclusions an empty list)"
    try:
        ownpro.SEVEN["FX_" + bid] = hashlib.sha256(rb(orig)).hexdigest()
        own = ownpro.own_project(orig, jd)
        got[k1] = os.path.normcase(own) == os.path.normcase(os.path.join(jd, "own.kicad_pro"))
        l1 = rb(ownpro.copy_own(own, os.path.join(d, "l1.kicad_pro")))
    except Exception as e:  # noqa: BLE001
        got[k1] = "error %r" % (e,)
    k2 = "link 1 (ownpro.copy_own) bytes = the file's bytes"
    got[k2] = l1 == data
    k3 = "link 2 (kpro.write_board_files) bytes = link 1's bytes, exclusions_emptied 0"
    try:
        os.makedirs(os.path.join(d, "l2"), exist_ok=True)
        r = kpro.write_board_files(os.path.splitext(orig)[0], os.path.join(d, "l2"), "board", judge_dir=jd)
        l2 = rb(os.path.join(d, "l2", "board.kicad_pro"))
        got[k3] = l2 == l1 and l1 is not None and r.get("exclusions_emptied") == 0
    except Exception as e:  # noqa: BLE001
        got[k3] = "error %r" % (e,)
    k4 = "kpro.project_text(file) = the file's bytes"
    try:
        got[k4] = kpro.project_text(data)[0] == data
    except Exception as e:  # noqa: BLE001
        got[k4] = "error %r" % (e,)
    for k in W:
        case("%s: %s" % (bid, k), got.get(k), W[k])

bad = [x for x in RES if not x[1]]
for name, ok, got_, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got_, want)))
if ERR:
    print("errors: %s" % ERR)
print("FX-SEVEN %s: %d cases, %d failed (work %s%s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), WORK,
                                                       "; pin dir %s" % PIN if PIN else ""))
sys.exit(1 if bad else 0)
