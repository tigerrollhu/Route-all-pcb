"""STITCH fixtures (PCBR_S6_STITCH=1, off by default; py\\s6_local.py, pipeline.stitch_loop; design
D:\\fuether\\pcb-route\\design\\H_H10_FINISH_FABLE.md §3, §4.4).

  venv python test_s6_stitch.py [<router py dir>] --tmp <dir on D:> [--old <c47b5d0's py\\pipeline.py>] [--quick]

Engine cases run s6_local.run on synthetic scenes: the test hook PCBR_TEST_S6L_SCENE gives the scene as JSON instead of
out.kicad_pcb (pcbnew is never imported), board.pcbr is a synthetic 4-layer board (F.Cu S, In1 P, In2 P, B.Cu S; track
200 um / clearance 200 um; VIARULE 500 / 200; board minimum via 450 / 150). KScene's island-aware clustering runs on a
fake pcbnew of axis-aligned rectangles. Pipeline cases run run_board with pcbr faked (subprocess.run), signoff.signoff
faked (a judge that counts the stitches present in the signed file) and the engine started by kicad_step.run as the
KiCad step "s6_stitch", with the venv python as KiCad's python.

  T1  off: run_board of the parent's pipeline.py (c47b5d0) = this one on the stored boards with the switch unset, and
      with '0', '', 'true', '2'; s6_local never imported or started; the module constant
  T2  one via: a pad on a top-layer island over a same-net plane; U 1 -> 0 through the pipeline
  T3  two vias: two islands on one layer, an other-net track between: 2 vias and a track on B.Cu
  T4  track: islands meeting along a line and at a point (zero-area contact: two clusters, a real track across), a
      ball beside own-net copper; the clustering rule on fake pcbnew (line and point contact: 2 clusters; overlap: 1)
  T5  rule: only the board's minimum via fits: no stitch, listed via-rule
  T6  no-split: the only via sites cut another net's neck: refused no-split; without the neck: stitched
  T7  keep rule: a round not better (U not lower, or routing errors higher) leaves the earlier files in place
  T8  zone text: the KiCad list in English and in zh_CN gives the same result
  T9  old loop: with the switch on it runs with the parent's gate (a routing error left: runs; the board clean after the
      stitch: not; off: as before); F7 (fix 5): STITCH leaving U > 0 runs it, kept only when better; B4 its budget
  T10 determinism: two runs (separate processes) give equal s6l json bytes, equal to the in-process run
  T11 pour islands (H03 VDDQ on B.Cu, H31 GND, the director's 11-22 cases): a same-net pour cut into islands by other
      copper; STITCH restores the joins (2 vias + F.Cu track without a plane; 1 via each over a plane, joined
      clusters not stitched twice); an orphan island is not stitched; U 3 -> 0 through the pipeline
  T12 check: a stitch a new `pcbr check` item names is dropped, the rest signed; the engine failing keeps the board
  F1-F6 the 11-23 fixes (review 乙-1..4, fix 2's stubs and isolated copper); B1-B3 fix 3's budget (B3 with fix 4);
  G1  fix 4 (H25): a new check key that names no stitch: the batch halved, the bad item refused, the rest kept
  G2  fix 4: a batch not kept (a DRC type up) signed off again in halves; the good half kept, the bad item refused
  V22 STITCH v2.2 (--old / --base 379ef37): B = PCBR_S6_STITCH=1 alone equals 379ef37's run_board with the same switch
      on every pipeline case above (each on_run case is run three times: 379ef37, B, A); A = B +
      PCBR_S6_STITCH_FALLBACK=1 equals B on all of them (the engine failing in T12 included) but for its S6 signature
      part (|stitch|fb22e); off with the key set is 379ef37's off. Failures injected by monkeypatching the sign-off (a
      KiCad step 'apply' or 'drc' failing all its attempts through kicad_step.run on SEQ_PROG, each attempt's cause
      chosen: signal (a real crash), exit, no_report, timeout, a mix, a changed input, no_rerun; a KicadStepError built
      as kicad_step / evaluate.py:634 build it: row_starts_used, no attempt list, an inner step's re-raise; a
      KicadRunStop, a PinError, a ValueError of our own code), the fake `pcbr check` (OSError, LeakError, rc 3 without
      a report) or the engine's scene (T12's missing scene; spoiled after round 1). A round, group or clean sign-off
      failing on a KiCad step whose every attempt crashed (KicadStepError, cause signal, a status in the explicit
      crash set STITCH_CRASH_RCS, stop tries_used / no_rerun; the coordinator 11-23 ~10:3xZ, the director ~15:2xZ;
      the set's cases built with POSIX and Windows statuses alike): A falls back to the best sign-off so far (the first; a group kept before in the round; round
      1's after round 1 was kept): its row, its files byte for byte (drc\\ included), opt.routes its routes file (S5's in
      opt_s6pre.routes), the stitches kept before kept, a failed DRC step's evidence moved to kicad_fail\\ (review
      乙-1), the record's `fallback` (name '<step>@<label>', round, kind, rcs, cause, tries, exception, the sign-off
      restored, the failed round's batch dropped, causes, stop_cause); B and 379ef37 write the failure row (ruling 5).
      Every other KicadStepError (an exit / no_report / timeout attempt, a mix, a status outside the crash set such as
      SIGKILL / SIGTERM / CTRL_C_EXIT, input_changed, row_starts_used, no attempt list) and every other exception of a sign-off (ValueError, PinError), the first sign-off failing, the
      old loop's sign-off failing after
      a fallback, the engine and `pcbr check` failing: as v2.1 (A = B = 379ef37, or the failure row); KicadRunStop
      and LeakError end the board in A as in B

Deletes nothing: every case writes into a fresh folder under --tmp (PCBR_TEST_KEEP=1 sets aside what the production
code removes in its own work dirs)."""
import glob
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import time

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]


def _opt(name):
    if name in sys.argv:
        v = sys.argv[sys.argv.index(name) + 1]
        if v in ARGS:
            ARGS.remove(v)
        return v
    return None


OLD = _opt("--old")
TMPBASE = _opt("--tmp")
QUICK = "--quick" in sys.argv
PY = ARGS[0] if ARGS else os.path.dirname(os.path.abspath(__file__))
GITS = (r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe", r"D:\Codex-Managed\03_Runtimes\PortableGit\cmd\git.exe")
BASE = _opt("--base") or "c47b5d0"
if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_s6_stitch", TMPBASE)
TMP = tempfile.mkdtemp(prefix="st_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")   # never the PC's shared lock
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK", "PCBR_TEST_KEEP")]:
    os.environ.pop(k)
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"
sys.path.insert(0, PY)
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402

kicad_step.USER_CFG_WIN = False   # as in the router's own tests: the user's own KiCad config check is off; never the user's own
kicad_step.RETRY_WAIT_S = 0.2
if not os.path.isdir(P.HARNESS):
    sys.path.append(os.path.join(P.plat.WIN_ROOT, "harness"))
import kicad_env  # noqa: E402
import s6_local as S  # noqa: E402  (imported here for the engine cases; T1 checks pipeline never imports it)

SW = "PCBR_S6_STITCH"
DATA = r"C:\Users\notin\pcb-route-data\runs"
FAIL = []
T0 = time.time()
NCHK = [0]


def check(name, cond, detail=None):
    NCHK[0] += 1
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if detail is not None:
            print("       %s" % (str(detail)[:1500],), flush=True)
    return cond


def git(*a):
    for g in GITS:
        if os.path.exists(g):
            p = subprocess.run([g, "-C", PY] + list(a), capture_output=True, text=True, encoding="utf-8", errors="replace")
            return p.stdout if p.returncode == 0 else None
    return None


def load_module(path, name, env=None):
    saved = dict(os.environ)
    try:
        for k, v in (env or {}).items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        spec_ = importlib.util.spec_from_file_location(name, path)
        m = importlib.util.module_from_spec(spec_)
        spec_.loader.exec_module(m)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    m.HERE, m.INGEST, m.HARNESS = P.HERE, P.INGEST, P.HARNESS
    return m


if not OLD:
    src = git("show", "%s:py/pipeline.py" % BASE)
    if src:
        OLD = os.path.join(TMP, "pipeline_old.py")
        with open(OLD, "w", encoding="utf-8", newline="") as f:
            f.write(src)
old = load_module(OLD, "pipeline_old") if OLD else None
P_ON = load_module(P.__file__, "pipeline_on", {SW: "1"})
FBK = "PCBR_S6_STITCH_FALLBACK"   # v2.2 (A)
OLD_ON = load_module(OLD, "pipeline_old_on", {SW: "1"}) if OLD else None   # v2.1 as committed (379ef37 with --old)
P_FB = load_module(P.__file__, "pipeline_fb", {SW: "1", FBK: "1"})


# ================================================================ the synthetic board and scenes
MM = 1000000


def mm(v):
    return int(round(v * MM))


BOARD_PCBR = """PCBR 1
BOARD stitchfx
SOURCE fixture
RULE min_clearance 200000
RULE min_track_width 100000
RULE min_via_diameter 450000
RULE min_through_drill 150000
RULE min_annular 100000
RULE copper_edge_clearance 300000
RULE hole_clearance 250000
RULE hole_to_hole 250000
LAYER 0 0 F.Cu signal S
LAYER 1 4 In1.Cu power P
LAYER 2 6 In2.Cu power P
LAYER 3 2 B.Cu signal S
SPAN 0 0 3 through
CLASS 0 Default
PROFILE 0 0 200000 200000
TRACKRULE 0 * 0 100000 1073741824 200000 250000 300000 0 -1
VIARULE 0 0 0 500000 200000 200000 250000 250000 300000
NET 0 % 0 0 X
NET 1 GND 0 -1 Z
NET 2 VCC 0 -1 Z
NET 3 SIG 0 -1 S
NET 4 VDDQ 0 -1 Z
FP 0 U1 15000000 15000000 0 F 0
PAD 0 0 1 1 15000000 15000000 smd 0
PAD 1 0 2 2 16000000 15000000 smd 0
PAD 2 0 3 3 17000000 15000000 smd 0
OUTLINE 1 4 0 0 30000000 0 30000000 30000000 0 30000000
END
"""
BOARD = os.path.join(TMP, "board.pcbr")
with open(BOARD, "w", encoding="ascii", newline="\n") as f:
    f.write(BOARD_PCBR)
ROUTES0 = "PCBR-ROUTES 1\nSOURCE 00000000000000ab\nSTAGE opt\nOPEN 1 open\nEND\n"
NAMES = {1: "GND", 2: "VCC", 3: "SIG", 4: "VDDQ"}


def R(x0, y0, x1, y1):
    return [[mm(x0), mm(y0)], [mm(x1), mm(y0)], [mm(x1), mm(y1)], [mm(x0), mm(y1)]]


class Scene:
    """a JScene file (s6_local.JScene) plus KiCad's unconnected list for it"""

    def __init__(self):
        self.items, self.keepouts, self.cl, self.unc = [], [], {}, []

    def add(self, **kw):
        self.items.append(kw)
        return len(self.items) - 1

    def pad(self, code, x, y, half, layers, uuid, smd=True, hole=None):
        d = dict(kind="pad", code=code, layers=list(layers), rings={str(L): [R(x - half, y - half, x + half, y + half)] for L in layers},
                 uuid=uuid, ref=uuid, x=mm(x), y=mm(y), smd=smd, clr=200000)
        if hole:
            d["hole"] = [mm(x), mm(y), mm(hole)]
        return self.add(**d)

    def island(self, code, L, rect_or_rings, zone, zmin=250000, zclr=250000, isl=None):
        rings = rect_or_rings if isinstance(rect_or_rings[0][0], list) else [rect_or_rings]
        d = dict(kind="island", code=code, layers=[L], rings={str(L): rings}, uuid=zone, zmin=zmin, zclr=zclr, clr=zclr)
        if isl is not None:   # fix 2: the zone keeps isolated pieces of at least isl nm^2 (KiCad NEVER: 0, AREA: its minimum)
            d["isl"] = isl
        return self.add(**d)

    def track(self, code, L, a, b, w, uuid):
        return self.add(kind="track", code=code, layers=[L], a=[mm(a[0]), mm(a[1])], b=[mm(b[0]), mm(b[1])], w=mm(w),
                        uuid=uuid, ref="track", clr=200000)

    def keepout(self, rect, layers, tracks=True, vias=False):
        self.keepouts.append({"rings": [rect], "layers": list(layers), "tracks": tracks, "vias": vias})

    def cluster(self, code, *groups):
        self.cl[str(code)] = [list(g) for g in groups]

    def item(self, *ends):
        """one KiCad unconnected item: ends (uuid, (x, y) mm, kind 'pad' | 'zone' | 'track', net name, layer name)"""
        self.unc.append(ends)

    def write(self, d, lang="en", drop=()):
        os.makedirs(d, exist_ok=True)
        sp = os.path.join(d, "scene.json")
        with open(sp, "w", encoding="utf-8") as f:
            json.dump({"names": {str(k): v for k, v in NAMES.items()}, "outline": [R(0, 0, 30, 30)], "items": self.items,
                       "keepouts": self.keepouts, "clusters": self.cl}, f, indent=1)
        dp = os.path.join(d, "drc.json")
        with open(dp, "w", encoding="utf-8") as f:
            json.dump(drc_json(self.unc, lang, drop), f, indent=1, ensure_ascii=False)
        return sp, dp


def desc(kind, net, layer, lang):
    if lang == "en":
        return {"pad": "Pad 1 [%s] of U1 on %s" % (net, layer), "zone": "Zone [%s] on %s, priority 0" % (net, layer),
                "track": "Track [%s] on %s, length 0.5000 mm" % (net, layer)}[kind]
    return {"pad": "%s 上 U1 的焊盘 1 [%s]" % (layer, net), "zone": "填充区[%s]在 %s 上, 优先级 0" % (net, layer),
            "track": "走线 [%s] (%s), 长度: 0.5000 mm" % (net, layer)}[kind]


def drc_json(unc, lang="en", drop=(), violations=()):
    items = []
    for k, ends in enumerate(unc):
        if k in drop:
            continue
        items.append({"type": "unconnected_items", "severity": "error",
                      "description": "Missing connection between items" if lang == "en" else "项目之间缺少连接",
                      "items": [{"uuid": u, "pos": {"x": p[0], "y": p[1]}, "description": desc(kd, net, la, lang)}
                                for (u, p, kd, net, la) in ends]})
    return {"$schema": "https://schemas.kicad.org/drc.v1.json", "source": "out.kicad_pcb", "violations": list(violations),
            "unconnected_items": items, "schematic_parity": []}


def engine(name, sc, lang="en", routes=ROUTES0):
    """s6_local.run in this process on scene sc -> (result, case dir)"""
    d = os.path.join(TMP, "eng", name)
    sp, dp = sc.write(d, lang)
    rp = os.path.join(d, "base.routes")
    with open(rp, "w", encoding="ascii", newline="\n") as f:
        f.write(routes)
    os.environ[S.TEST_SCENE_ENV] = sp
    try:
        res, _ = S.run(os.path.join(d, "no_board.kicad_pcb"), dp, BOARD, rp)
    finally:
        os.environ.pop(S.TEST_SCENE_ENV, None)
    return res, d


# ---- geometry checks of the result (independent of the engine's code)
def in_rect(p, r, e):
    (x0, y0), (x1, y1) = r[0], r[2]
    return x0 + e <= p[0] <= x1 - e and y0 + e <= p[1] <= y1 - e


def octi(t):
    dx, dy = t["b"][0] - t["a"][0], t["b"][1] - t["a"][1]
    return dx == 0 or dy == 0 or abs(dx) == abs(dy)


def on_grid(p):
    return p[0] % 25000 == 0 and p[1] % 25000 == 0


def chain_ends(tracks):
    """the two free ends of a chain of segments (one layer)"""
    from collections import Counter
    c = Counter()
    for t in tracks:
        c[tuple(t["a"])] += 1
        c[tuple(t["b"])] += 1
    return [p for p, n in c.items() if n == 1]


def seg_pt(p, a, b):
    import math
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def stitched_ok(res, n):
    return res["stitched"] == n and all(octi(t) and on_grid(t["a"]) and on_grid(t["b"]) for t in res["tracks"]) \
        and all(on_grid((v["x"], v["y"])) for v in res["vias"])


# ---- scenes
def plane_scene(top_rect=(13, 13, 17, 17), pad_at=(15, 16.5), extra=None):
    """GND: island A on F.Cu (zone zA) holding SMD pad pA; a GND plane on In1 (zone zP) holding a PTH pad pP whose
    surroundings on F.Cu / B.Cu are a no-track rule area (only a via joins A to the plane)"""
    sc = Scene()
    a = sc.island(1, 0, R(*top_rect), "zA")
    pa = sc.pad(1, pad_at[0], pad_at[1], 0.15, [0], "pA")
    pl = sc.island(1, 1, R(2, 2, 28, 28), "zP")
    pp = sc.pad(1, 15, 6, 0.4, [0, 1, 2, 3], "pP", smd=False, hole=0.2)
    sc.keepout(R(12, 3, 18, 9), [0, 3])
    sc.cluster(1, [pa, a], [pp, pl])
    sc.item(("pA", pad_at, "pad", "GND", "F.Cu"), ("zP", (2.0, 2.0), "zone", "GND", "In1.Cu"))
    if extra:
        extra(sc)
    return sc


def t3_scene():
    sc = Scene()
    a = sc.island(1, 0, R(12, 13, 14.5, 17), "zA")
    b = sc.island(1, 0, R(15.5, 13, 18, 17), "zB")
    pa = sc.pad(1, 12.5, 15, 0.15, [0], "pA")
    pb = sc.pad(1, 17.5, 15, 0.15, [0], "pB")
    sc.track(2, 0, (15, 0.5), (15, 29.5), 0.2, "tV")
    sc.cluster(1, [pa, a], [pb, b])
    sc.item(("zA", (13.0, 15.0), "zone", "GND", "F.Cu"), ("zB", (17.0, 15.0), "zone", "GND", "F.Cu"))
    return sc


def contact_scene(point):
    """two GND zones' fills on F.Cu meeting along x = 15 mm (line) or at (15, 15) (point), a pad in each"""
    sc = Scene()
    if point:
        ra, rb = R(13, 13, 15, 15), R(15, 15, 17, 17)
    else:
        ra, rb = R(13, 14, 15, 16), R(15, 14, 17, 16)
    a = sc.island(1, 0, ra, "zA")
    b = sc.island(1, 0, rb, "zB")
    pa = sc.pad(1, 13.5, 14.5 if point else 15, 0.15, [0], "pA")
    pb = sc.pad(1, 16.5, 16.5 if point else 15, 0.15, [0], "pB")
    sc.cluster(1, [pa, a], [pb, b])
    sc.item(("zA", (14.0, 14.0), "zone", "GND", "F.Cu"), ("zB", (16.0, 16.0), "zone", "GND", "F.Cu"))
    return sc, ra, rb


# ================================================================ T1 off identity (test_tunelast's machinery)
PCBR_FAKE = os.path.join(TMP, "pcbr_fake")
ORIG = os.path.join(TMP, "orig.kicad_pcb")
with open(ORIG, "w") as f:
    f.write("(kicad_pcb)")


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    return "pcbr " + str(cmd[1])


FIXED_MT = 4.1e9


def _fix(path):
    os.utime(path, (FIXED_MT, FIXED_MT))


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    _fix(path)


CHECK = {"fn": None, "n": 0}


class Fake:
    """subprocess.run stand-in (test_tunelast's): S0 copies the sample board.pcbr; `pcbr detail` STAT + two OPENs;
    `pcbr opt` STAT + one OPEN; `pcbr check` the VIOL lines CHECK["fn"](routes) gives (none by default)"""

    def __init__(self, sample):
        self.sample, self.calls = sample, []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            _write(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
        elif s in ("one", "ref"):
            d = cmd[4]
            os.makedirs(d, exist_ok=True)
            shutil.copyfile(self.sample, os.path.join(d, "board.pcbr"))
            _fix(os.path.join(d, "board.pcbr"))
            if s == "one":
                _write(os.path.join(d, "bare.kicad_pcb"), "(kicad_pcb)")
                _write(os.path.join(d, "s0_stats.json"), json.dumps({"pads": 1}))
            else:
                _write(os.path.join(d, "human.routes"), "PCBR-ROUTES 1\n")
                _write(os.path.join(d, "human_stats.json"), json.dumps({"vias": 1}))
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            _write(cmd[3], "PCBR-ROUTES 1\nSTAT seconds_work %.3f\nSTAT open_connections 2\nOPEN 1 time\nOPEN 2 time\n" % (0.9 * tl))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            _write(cmd[4], "PCBR-ROUTES 1\nSOURCE 00000000000000ab\nSTAGE opt\nOPEN 1 open\nSTAT seconds_work %.3f\nEND\n" % (0.9 * tl))
        elif s == "pcbr check":
            CHECK["n"] += 1
            v = CHECK["fn"](cmd[3]) if CHECK["fn"] else []
            if v == "rc3":   # v2.2: a check that fails without an exception (rc 3, no report)
                return subprocess.CompletedProcess(cmd, 3, stdout="", stderr="test: check failed (injected)")
            _write(cmd[cmd.index("--report") + 1], "".join("VIOL %s %s %s %s\n" % x for x in v)
                   + "RESULT stage=check violations=%d\n" % len(v))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


SIGN = {"n": 0, "unc": 499, "seen": [], "judge": None}


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    """signoff.signoff's parameters (where=); with SIGN["judge"] the judge's numbers and files, else test_tunelast's"""
    k = SIGN["n"]
    SIGN["n"] += 1
    rp = routes_path or os.path.join(wd, "opt.routes")
    SIGN["seen"].append((os.path.basename(rp), where))
    if SIGN["judge"]:
        return SIGN["judge"](wd, rp, k, time_s, where)
    unc = max(0, SIGN["unc"] - 5 * k)
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": unc, "c1_complete": unc == 0,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": unc == 0,
            "drc_route_errors": 0, "wl_exact_mm": 100.0 + k, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp)}


SCENE = {"path": None}
REAL_KENV, REAL_KPY = kicad_env.kicad_env, kicad_env.KICAD_PY


def fake_kenv():
    """the engine's environment: this process's, plus the scene (KiCad's python = this venv python)"""
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    if SCENE["path"]:
        env[S.TEST_SCENE_ENV] = SCENE["path"]
    return env


kicad_env.kicad_env = fake_kenv
kicad_env.KICAD_PY = sys.executable


def run(mod, name, sample, env=None, wd=None, unc=499, judge=None, scene=None, check_fn=None, **rb_kw):
    root = os.path.join(TMP, name)
    wd = wd or os.path.join(root, "boards", "b")
    fake = Fake(sample)
    saved_env = dict(os.environ)
    real = (subprocess.run, mod.kicad_lock, SG.signoff)
    os.environ.pop(SW, None)
    os.environ.update(env or {})
    subprocess.run, mod.kicad_lock, SG.signoff = fake, _nolock, fake_signoff
    SIGN.update(n=0, unc=unc, seen=[], judge=judge)
    SCENE["path"] = scene
    CHECK.update(fn=check_fn, n=0)
    err, row = None, None
    try:
        row = mod.run_board(ORIG, wd, board_id="b", pcbr=PCBR_FAKE, threads=4, ingest=P.INGEST, **rb_kw)
    except Exception as e:  # noqa: BLE001
        import traceback
        err = repr(e) + traceback.format_exc()[-1500:]
    finally:
        subprocess.run, mod.kicad_lock, SG.signoff = real
        os.environ.clear()
        os.environ.update(saved_env)
        SCENE["path"] = None
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    ls = lambda d: sorted(os.listdir(d)) if os.path.isdir(d) else None  # noqa: E731
    jd = os.path.join(os.path.dirname(os.path.dirname(wd)), "judge", os.path.basename(wd))
    return {"row": row, "err": err, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "rowfile": rd("row.json"),
            "calls": fake.calls, "root": root, "wd": wd, "jd": jd, "ls_wd": ls(wd), "ls_jd": ls(jd), "signed": list(SIGN["seen"])}


CID_KEYS = ("call_id", "PCBR_KICAD_STEP_CHILD")
_HEX32 = re.compile(r"[0-9a-f]{32}")


def cid_tags(Rr):
    seen = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in CID_KEYS and isinstance(v, str) and _HEX32.fullmatch(v):
                    if v not in seen:
                        seen.append(v)
                else:
                    walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk([kw.get("env") or {} for _, kw in Rr["calls"]])
    for k in ("stages", "pipe", "rowfile", "row"):
        walk(Rr.get(k))
    return [(v, "CID%d" % (i + 1)) for i, v in enumerate(seen)]


def norm(x, tags):
    if isinstance(x, dict):
        return {k: (("|" + v.split("|", 1)[1]) if "|" in v else "") if (k == "sig" and isinstance(v, str)) else norm(v, tags)
                for k, v in x.items() if not (k in ("s", "t", "seconds") or k.endswith("_s"))}
    if isinstance(x, (list, tuple)):
        return [norm(v, tags) for v in x]
    if isinstance(x, str):
        for a, b in tags:
            x = x.replace(a, b)
    return x


def first_diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s/%s: only in %s" % (path, k, "b" if k not in a else "a")
            d = first_diff(a[k], b[k], "%s/%s" % (path, k))
            if d:
                return d
        return None
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, "%s[%d]" % (path, i))
            if d:
                return d
        return None if len(a) == len(b) else "%s: lengths %d / %d" % (path, len(a), len(b))
    return None if a == b else "%s: %r / %r" % (path, a, b)


RECORDS_FILE = "kicad_records.jsonl"


def records_view(path, root):
    lines = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    seen = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in CID_KEYS and isinstance(v, str) and _HEX32.fullmatch(v):
                    if v not in seen:
                        seen.append(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(lines)
    tags = [(root, "ROOT")] + [(v, "CID%d" % (i + 1)) for i, v in enumerate(seen)]
    return json.dumps(norm(lines, tags), sort_keys=True).encode("utf-8")


def file_bytes(wd):
    out = {}
    root = os.path.dirname(os.path.dirname(os.path.abspath(wd)))
    for dp, _, fs in os.walk(wd):
        for f in fs:
            if f in ("stages.json", "pipeline.json", "row.json", "row_base.json", "lock_wait.json"):
                continue   # compared as JSON (timings aside)
            fp = os.path.join(dp, f)
            out[os.path.relpath(fp, wd)] = records_view(fp, root) if f == RECORDS_FILE else open(fp, "rb").read()
    return out


def diffs(Ra, Rb, drop_env=()):
    tags = [(Ra["root"], "ROOT"), (Rb["root"], "ROOT")]
    tags += cid_tags(Ra) + cid_tags(Rb)
    out = []
    ca = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Ra["calls"]], tags)
    cb = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Rb["calls"]], tags)
    if ca != cb:
        out.append("calls %s" % first_diff(ca, cb))
    ea = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Ra["calls"]], tags)
    eb = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Rb["calls"]], tags)
    if ea != eb:
        out.append("env")
    for k in ("err", "stages", "pipe", "rowfile", "row", "ls_wd", "ls_jd"):
        a_, b_ = json.loads(json.dumps(norm(Ra[k], tags))), json.loads(json.dumps(norm(Rb[k], tags)))
        if json.dumps(a_, sort_keys=True) != json.dumps(b_, sort_keys=True):
            out.append("%s %s" % (k, first_diff(a_, b_)))
    for k in ("t_det_s", "t_repair_det_s"):
        if (Ra["rowfile"] or {}).get(k) != (Rb["rowfile"] or {}).get(k):
            out.append("row." + k)
    fa, fb = file_bytes(Ra["wd"]), file_bytes(Rb["wd"])
    if fa != fb:
        out.append("work-dir bytes %s" % sorted(k for k in set(fa) | set(fb) if fa.get(k) != fb.get(k))[:4])
    sa = {k: v.get("sig") for k, v in (Ra["stages"] or {}).items()}
    sb = {k: v.get("sig") for k, v in (Rb["stages"] or {}).items()}
    if sa != sb:
        out.append("sigs %s" % first_diff(sa, sb))
    return out


SETS = {
    "HT35": os.path.join(DATA, "ht35_s0_e8afcb3", "boards", "*", "board.pcbr"),
    "PWM36": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pwm36_9c73490_T2R_off", "boards", "*", "board.pcbr"),
    "PW679": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pw679_9c73490_T2R_off", "boards", "*", "board.pcbr"),
}
samples = [{"set": s, "id": os.path.basename(os.path.dirname(p)), "path": p} for s, pat in SETS.items() for p in sorted(glob.glob(pat))]

print("     T1. off identity against %s's pipeline.py (%s)" % (BASE, OLD), flush=True)
for v in ("", "0", "x", "true", "2", "yes", "on"):
    m = load_module(P.__file__, "pipeline_v_%s" % (v or "empty"), {SW: v})
    check("T1. %s=%r: the module constant S6_STITCH is off, the signature part empty" % (SW, v),
          m.S6_STITCH is False and m._stitch_sig() == "")
check("T1. %s=1 (and ' 1 '): on, signature part |stitch" % SW,
      P_ON.S6_STITCH is True and P_ON._stitch_sig() == "|stitch" and load_module(P.__file__, "pipeline_sp", {SW: " 1 "}).S6_STITCH is True)
check("T1. unset: off", P.S6_STITCH is False and P.STITCH_MAX_UNC == 200)
m = load_module(P.__file__, "pipeline_fb_off", {FBK: "1"})
check("V22. %s=1 with %s unset: off (S6_STITCH, S6_STITCH_FB False, signature part empty)" % (FBK, SW),
      m.S6_STITCH is False and m.S6_STITCH_FB is False and m._stitch_sig() == "" and P.S6_STITCH_FB is False)
fb_vals = {v: load_module(P.__file__, "pipeline_fbv_%s" % (v or "e"), {SW: "1", FBK: v}) for v in ("", "0", "x", "true", "2")}
check("V22. %s=1 with %s '', '0', 'x', 'true', '2': B (v2.1): S6_STITCH_FB False, signature part |stitch" % (SW, FBK),
      all(m_.S6_STITCH is True and m_.S6_STITCH_FB is False and m_._stitch_sig() == "|stitch" for m_ in fb_vals.values())
      and P_ON.S6_STITCH_FB is False)
check("V22. %s=1 with %s=1 (and ' 1 '): A: S6_STITCH_FB True, signature part |stitch|fb22e" % (SW, FBK),
      P_FB.S6_STITCH_FB is True and P_FB._stitch_sig() == "|stitch|fb22e"
      and load_module(P.__file__, "pipeline_fbsp", {SW: "1", FBK: " 1 "}).S6_STITCH_FB is True)
if old is not None and samples:
    sel = [r for r in samples if r["set"] == "HT35"] + [r for r in samples if r["set"] == "PWM36"][::3] + [r for r in samples if r["set"] == "PW679"][::60]
    if QUICK:
        sel = sel[:4]
    bad1, bad1b, n_rep = [], [], 0
    for i, r in enumerate(sel):
        for unc in (499, 20):   # 20: S6's repair loop runs (U <= REPAIR_MAX_UNC); 499: it does not
            Ro = run(old, "o%03d_%d" % (i, unc), r["path"], unc=unc)
            Rn = run(P, "n%03d_%d" % (i, unc), r["path"], unc=unc)
            d = diffs(Ro, Rn)
            if d or Ro["err"]:
                bad1.append((r["set"], r["id"], unc, d, (Ro["err"] or "")[:300]))
            n_rep += unc == 20 and any("rep1_in.routes" in " ".join(map(str, c)) for c, _ in Ro["calls"])
            if i % 4 == 0:
                for v in ("0", "", "true", "2", "x"):
                    mv = load_module(P.__file__, "pipeline_v", {SW: v})
                    Rv = run(mv, "v%03d_%d_%s" % (i, unc, v or "e"), r["path"], unc=unc, env={SW: v})
                    d = diffs(Ro, Rv, drop_env=(SW,))
                    if d:
                        bad1b.append((r["set"], r["id"], unc, v, d))
                mv = load_module(P.__file__, "pipeline_vfb", {FBK: "1"})   # v2.2's key alone: off
                Rv = run(mv, "v%03d_%d_fb" % (i, unc), r["path"], unc=unc, env={FBK: "1"})
                d = diffs(Ro, Rv, drop_env=(FBK,))
                if d:
                    bad1b.append((r["set"], r["id"], unc, FBK, d))
        if (i + 1) % 10 == 0:
            print("     ... %d boards, %.0f s" % (i + 1, time.time() - T0), flush=True)
    check("T1. off (unset): run_board of %s = this file on %d stored boards x U 499 / 20 (calls, env, stages + signatures, "
          "pipeline.json, row.json, every work-dir file's bytes)" % (BASE, len(sel)), not bad1, bad1[:3])
    check("T1. off ('0', '', 'true', '2', 'x'; and %s=1 with the switch unset): the same, env aside (%d boards x 2 x 6)"
          % (FBK, len(range(0, len(sel), 4))), not bad1b, bad1b[:3])
    check("T1. the U 20 runs reached the old repair loop (%d of %d boards)" % (n_rep, len(sel)), n_rep == len(sel))
    sp_ctl, _ = plane_scene().write(os.path.join(TMP, "ctl_scene"))
    Rc = run(P_ON, "ctl_on", sel[0]["path"], unc=20, env={SW: "1"}, scene=sp_ctl)
    Roc = run(old, "ctl_old", sel[0]["path"], unc=20)
    dc = diffs(Roc, Rc, drop_env=(SW,))
    check("T1. control: the same run with the switch on differs (the comparison sees it): %s" % (dc[:2],), bool(dc))
    check("T1. off: s6_local.py never started by the off runs (no call names it)",
          not any("s6_local" in " ".join(map(str, c)) for r_ in [Ro, Rn] for c, _ in r_["calls"]))
else:
    check("T1. off identity: the base pipeline.py (%s) and the stored boards are available" % BASE, False)
src_now = open(P.__file__, encoding="utf-8").read()
check("T1. pipeline.py imports s6_local nowhere (it starts it as a KiCad step only)", "import s6_local" not in src_now)


# ================================================================ engine cases
print("     engine cases", flush=True)
# ---- T2 one via
res, d2 = engine("t2", plane_scene())
v = res["vias"][0] if res["vias"] else None
check("T2. one via: stitched 1, 1 via, no track", stitched_ok(res, 1) and len(res["vias"]) == 1 and not res["tracks"], res)
check("T2. the via: VIARULE 500 / 200 on the through span, net GND (1)",
      v is not None and (v["dia"], v["drill"], v["sid"], v["net"]) == (500000, 200000, 0, 1), v)
check("T2. the via centre lies inside island A by half its minimum width (125 um) and its land does not touch the "
      "own SMD pad (no via-in-pad)", v is not None and in_rect((v["x"], v["y"]), R(13, 13, 17, 17), 125000)
      and not (abs(v["x"] - mm(15)) < 150000 + 250000 and abs(v["y"] - mm(16.5)) < 150000 + 250000), v)
check("T2. record: one zone edge (how mst), result stitched, refused none",
      [x["result"] for x in res["items"]] == ["stitched"] and res["items"][0]["how"] == "mst" and res["refused"] == {}, res["items"])

# ---- T3 two vias
res, d3 = engine("t3", t3_scene())
vs = res["vias"]
import math  # noqa: E402
bt = [t for t in res["tracks"] if t["layer"] == 3]
ft = [t for t in res["tracks"] if t["layer"] == 0]
check("T3. two vias: stitched 1, 2 vias, a track on B.Cu (index 3); nothing on the P layers", stitched_ok(res, 1) and len(vs) == 2
      and bt and all(t["layer"] in (0, 3) for t in res["tracks"]), res)
if len(vs) == 2:
    va, vb = sorted(vs, key=lambda x: x["x"])
    check("T3. the vias: one on each side of the VCC track, clear of it by clearance + land (|x - 15 mm| >= 550 um), "
          ">= hole-to-hole + drill apart", va["x"] < mm(15) < vb["x"] and all(abs(x["x"] - mm(15)) >= 550000 for x in vs)
          and math.hypot(va["x"] - vb["x"], va["y"] - vb["y"]) >= 450000, vs)
    ends = chain_ends(bt)
    check("T3. the B.Cu track runs from via to via", sorted(ends) == sorted([(va["x"], va["y"]), (vb["x"], vb["y"])]), (ends, vs))
    ok_legs = True
    for v_, rr in ((va, R(12, 13, 14.5, 17)), (vb, R(15.5, 13, 18, 17))):
        legs = [t for t in ft if (v_["x"], v_["y"]) in (tuple(t["a"]), tuple(t["b"]))]
        if legs:   # a short F.Cu leg from the island (its far end inside the island by half its width)
            far = [p for p in chain_ends(legs) if p != (v_["x"], v_["y"])]
            ok_legs = ok_legs and len(far) == 1 and in_rect(far[0], rr, 100000)
        else:      # or the via itself inside the island by half the zone's minimum width
            ok_legs = ok_legs and in_rect((v_["x"], v_["y"]), rr, 125000)
    check("T3. each via joins its island: inside it by 125 um, or by an F.Cu leg ending inside it by 100 um", ok_legs, (vs, ft))

# ---- T4 track: line contact, point contact (zero-area: two clusters), a ball beside own copper
for point in (False, True):
    sc, ra, rb = contact_scene(point)
    res, _ = engine("t4_%s" % ("point" if point else "line"), sc)
    tk = res["tracks"]
    ends = chain_ends(tk) if tk else []
    ok_ends = len(ends) == 2 and ((in_rect(ends[0], ra, 100000) and in_rect(ends[1], rb, 100000))
                                  or (in_rect(ends[1], ra, 100000) and in_rect(ends[0], rb, 100000)))
    what = "point" if point else "line"
    check("T4. %s contact of two zones' fills (zero area): a real track on F.Cu, no via" % what,
          stitched_ok(res, 1) and tk and not res["vias"] and all(t["layer"] == 0 and t["width"] == 200000 for t in tk), res)
    check("T4. %s contact: each end lies inside its own island by half the track width (100 um)" % what, ok_ends, (ends, tk))
    L = sum(math.hypot(t["b"][0] - t["a"][0], t["b"][1] - t["a"][1]) for t in tk)
    check("T4. %s contact: the track crosses the meeting %s (length %.0f um, about two half widths: <= 400 um)" % (what, what, L / 1000.0),
          0 < L <= 400000, tk)

sc = Scene()
ball = sc.pad(3, 15, 15, 0.15, [0], "ball")
nb = sc.pad(2, 15, 16, 0.15, [0], "nb")   # an other-net ball 1 mm away
t_own = sc.track(3, 0, (15.6, 14.2), (18, 14.2), 0.2, "tSIG")
far = sc.pad(3, 18.2, 14.2, 0.15, [0], "far")
sc.cluster(3, [ball], [t_own, far])
sc.item(("ball", (15.0, 15.0), "pad", "SIG", "F.Cu"), ("tSIG", (15.6, 14.2), "track", "SIG", "F.Cu"))
res, _ = engine("t4_ball", sc)
tk = res["tracks"]
ends = chain_ends(tk) if tk else []
check("T4. ball beside own-net copper: a track on F.Cu from the ball to its net's track, no via",
      stitched_ok(res, 1) and tk and not res["vias"] and all(t["layer"] == 0 for t in tk), res)
check("T4. ball: one end inside the ball pad by 100 um, the other within 50 um of the track's centre line",
      len(ends) == 2 and any(in_rect(p, R(14.85, 14.85, 15.15, 15.15), 100000) for p in ends)
      and any(seg_pt(p, (mm(15.6), mm(14.2)), (mm(18), mm(14.2))) <= 50000 for p in ends), (ends, tk))
check("T4. ball: the track keeps 200 um + half widths from the other-net ball",
      all(seg_pt((mm(15), mm(16)), t["a"], t["b"]) - 100000 - 150000 >= 200000 - 1 for t in tk), tk)


# ---- T4 the clustering rule on a fake pcbnew (KScene.clusters, the production code)
class V2:
    def __init__(self, x, y):
        self.x, self.y = x, y


class FakePS:
    """SHAPE_POLY_SET of axis-aligned rectangles: Boolean intersection drops zero-area results, as Clipper does"""

    def __init__(self, other=None):
        self.rects = list(other.rects) if isinstance(other, FakePS) else []

    def BooleanIntersection(self, o):
        out = []
        for a in self.rects:
            for b in o.rects:
                x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
                if x1 > x0 and y1 > y0:
                    out.append((x0, y0, x1, y1))
        self.rects = out

    def OutlineCount(self):
        return len(self.rects)

    def Area(self):
        return float(sum((r[2] - r[0]) * (r[3] - r[1]) for r in self.rects))

    def Contains(self, p, idx=-1, acc=0, cache=False):
        return any(r[0] <= p.x <= r[2] and r[1] <= p.y <= r[3] for r in self.rects)

    def Collide(self, p, R_):
        for r in self.rects:
            dx = max(r[0] - p.x, 0, p.x - r[2])
            dy = max(r[1] - p.y, 0, p.y - r[3])
            if (dx * dx + dy * dy) ** 0.5 <= R_:
                return True
        return False

    def BuildBBoxCaches(self):
        pass


class FakePN:
    SHAPE_POLY_SET = FakePS
    VECTOR2I = V2
    ERROR_OUTSIDE = 0


class FakeUuid:
    def __init__(self, s):
        self.s = s

    def AsString(self):
        return self.s


class FakePad:
    def __init__(self, uuid, rect):
        self.m_Uuid, self.rect = FakeUuid(uuid), rect

    def GetPosition(self):
        return V2((self.rect[0] + self.rect[2]) // 2, (self.rect[1] + self.rect[3]) // 2)

    def TransformShapeToPolygon(self, ps, layer, clr, err, mode):
        ps.rects.append(self.rect)


class FakeCon:
    def GetConnectedPads(self, o):
        return []

    def GetConnectedTracks(self, o):
        return []


def kclusters(ra, rb, orphan=None):
    """KScene.clusters on two GND zones' fills ra, rb (mm rects) on F.Cu, a pad in each (and an island with no copper)"""
    ks = S.KScene.__new__(S.KScene)
    ks.pn, ks.con, ks.ERR, ks.i2k = FakePN, FakeCon(), 1000, {0: 0}
    ks.items, ks.objs = [], []
    for u, r in (("pA", ra), ("pB", rb)):
        c = ((r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0)
        pr = (mm(c[0] - 0.1), mm(c[1] - 0.1), mm(c[0] + 0.1), mm(c[1] + 0.1))
        ks.items.append(S.It(kind="pad", code=1, layers=[0], bb=pr, clr=200000, uuid=u, ref=u, x=(pr[0] + pr[2]) // 2, y=(pr[1] + pr[3]) // 2))
        ks.objs.append(FakePad(u, pr))
    ks.NONZONE = len(ks.items)
    for z, r in (("zA", ra), ("zB", rb)) + ((("zA", orphan),) if orphan else ()):
        rr = (mm(r[0]), mm(r[1]), mm(r[2]), mm(r[3]))
        ps = FakePS()
        ps.rects = [rr]
        ks.items.append(S.It(kind="island", code=1, layers=[0], bb=rr, clr=250000, uuid=z, ref="zone island", zmin=250000,
                             zclr=250000, zl=0))
        ks.objs.append(ps)
    ks.finish()
    return ks.clusters(1)


for what, ra, rb, n in (("line contact", (13, 14, 15, 16), (15, 14, 17, 16), 2), ("point contact", (13, 13, 15, 15), (15, 15, 17, 17), 2),
                        ("an overlap of 0.1 mm", (13, 14, 15.05, 16), (14.95, 14, 17, 16), 1)):
    cl, orph = kclusters(ra, rb)
    check("T4. KScene's clusters (fake pcbnew): two zones' fills with %s -> %d cluster(s)" % (what, n), len(cl) == n and orph == 0, cl)
cl, orph = kclusters((13, 14, 15, 16), (15, 14, 17, 16), orphan=(20, 20, 21, 21))
check("T11. KScene's clusters (fake pcbnew): an island holding no copper of its net is dropped (orphan 1), as KiCad does",
      len(cl) == 2 and orph == 1, (cl, orph))

# ---- T5 via rule: VCC frames (copper with a hole) on F.Cu around island A and on B.Cu with a 875 um square hole
# at (15, 15): the only via site is the hole, where the board's 450 um via fits (425 um needed, 437.5 there) and
# the VIARULE 500 um via does not (450 needed)
def frames(sc_):
    c, h = 15.0, 0.4375
    sc_.add(kind="pad", code=2, layers=[0], rings={"0": [R(12, 12, 18, 18), R(13.6, 13.6, 16.4, 16.4)]}, uuid="fF", ref="fF",
            x=mm(15), y=mm(12.5), smd=True, clr=200000)
    sc_.add(kind="pad", code=2, layers=[3], rings={"3": [R(12, 12, 18, 18), R(c - h, c - h, c + h, c + h)]}, uuid="fB", ref="fB",
            x=mm(15), y=mm(12.5), smd=True, clr=200000)


res, _ = engine("t5", plane_scene(top_rect=(14, 14, 16, 16), pad_at=(14.3, 14.3), extra=frames))
check("T5. VIARULE via 500 does not fit, the minimum 450 does: no stitch, refused via-rule",
      res["stitched"] == 0 and not res["vias"] and not res["tracks"] and res["refused"] == {"via-rule": 1}, res["items"])


def frames_wide(sc_):
    c, h = 15.0, 0.475   # 475 um: the 500 um via fits
    sc_.add(kind="pad", code=2, layers=[0], rings={"0": [R(12, 12, 18, 18), R(13.6, 13.6, 16.4, 16.4)]}, uuid="fF", ref="fF",
            x=mm(15), y=mm(12.5), smd=True, clr=200000)
    sc_.add(kind="pad", code=2, layers=[3], rings={"3": [R(12, 12, 18, 18), R(c - h, c - h, c + h, c + h)]}, uuid="fB", ref="fB",
            x=mm(15), y=mm(12.5), smd=True, clr=200000)


res, _ = engine("t5_ctl", plane_scene(top_rect=(14, 14, 16, 16), pad_at=(14.3, 14.3), extra=frames_wide))
v = res["vias"][0] if res["vias"] else {}
check("T5. control, a 950 um hole: stitched with the VIARULE via at the hole's centre",
      stitched_ok(res, 1) and len(res["vias"]) == 1 and abs(v.get("x", 0) - mm(15)) <= 25000 and abs(v.get("y", 0) - mm(15)) <= 25000
      and v.get("dia") == 500000, res["items"])

# ---- T6 no-split: the via sites in island A all cut a VCC neck on B.Cu
def neck(with_neck):
    def f(sc_):
        if with_neck:
            isl = sc_.island(2, 3, [[[mm(10), mm(12)], [mm(14.6), mm(12)], [mm(14.6), mm(14.8)], [mm(15.4), mm(14.8)],
                                     [mm(15.4), mm(12)], [mm(20), mm(12)], [mm(20), mm(18)], [mm(15.4), mm(18)],
                                     [mm(15.4), mm(15.2)], [mm(14.6), mm(15.2)], [mm(14.6), mm(18)], [mm(10), mm(18)]]], "zV")
        else:
            isl = sc_.island(2, 3, R(10, 12, 20, 18), "zV")
        p1 = sc_.pad(2, 12, 15, 0.2, [3], "v1")
        p2 = sc_.pad(2, 18, 15, 0.2, [3], "v2")
        sc_.cluster(2, [isl, p1, p2])
    return f


res, _ = engine("t6", plane_scene(top_rect=(14.7, 14.4, 15.3, 15.6), pad_at=(15, 15.5), extra=neck(True)))
check("T6. every via site in A cuts the VCC neck: refused no-split, nothing written",
      res["stitched"] == 0 and not res["vias"] and res["refused"] == {"no-split": 1}, res["items"])
res, _ = engine("t6_ctl", plane_scene(top_rect=(14.7, 14.4, 15.3, 15.6), pad_at=(15, 15.5), extra=neck(False)))
check("T6. control, the same pour without the neck: stitched with 1 via", stitched_ok(res, 1) and len(res["vias"]) == 1, res["items"])

# ---- T8 zone text: English and zh_CN
ra_, _ = engine("t8_en", plane_scene(), "en")
rz_, _ = engine("t8_zh", plane_scene(), "zh")
check("T8. the KiCad list in English and in zh_CN: the same result (ends by uuid only)",
      json.dumps(ra_, sort_keys=True) == json.dumps(rz_, sort_keys=True) and ra_["stitched"] == 1, (ra_["items"], rz_["items"]))
sc_t3 = t3_scene()
ra_, _ = engine("t8_en3", sc_t3, "en")
rz_, _ = engine("t8_zh3", sc_t3, "zh")
check("T8. the same on T3's zone-to-zone item", json.dumps(ra_, sort_keys=True) == json.dumps(rz_, sort_keys=True) and ra_["stitched"] == 1)


# ---- T11 pour islands (H03 VDDQ on B.Cu / H31 GND): a same-net pour cut into islands by other copper
def h03_scene():
    """VDDQ pour on B.Cu cut by three SIG tracks into four islands, each with a VDDQ pad, plus an orphan island; no
    VDDQ plane: each join is 2 vias and a track on F.Cu"""
    sc = Scene()
    xs = [(8, 11.6), (12.4, 15.6), (16.4, 19.6), (20.4, 24)]
    groups = []
    for n, (x0, x1) in enumerate(xs):
        isl = sc.island(4, 3, R(x0, 10, x1, 20), "zQ")
        pd = sc.pad(4, (x0 + x1) / 2.0, 15, 0.2, [3], "q%d" % n)
        groups.append([pd, isl])
    sc.island(4, 3, R(25, 10, 26, 11), "zQ")   # an orphan island: no own copper
    for x in (12, 16, 20):
        sc.track(3, 3, (x, 1), (x, 29), 0.2, "cut%d" % x)
    sc.cluster(4, *groups)
    for n in range(3):
        sc.item(("zQ", (247.9 - 200, 47.175 - 40), "zone", "VDDQ", "B.Cu"), ("zQ", (247.9 - 200, 47.175 - 40), "zone", "VDDQ", "B.Cu"))
    return sc


def h31_scene():
    """GND pour on F.Cu cut into three islands by SIG tracks, over a GND plane on In1: one via per island; a joined
    cluster is not stitched twice"""
    sc = Scene()
    groups = []
    for n, (x0, x1) in enumerate([(8, 11.6), (12.4, 15.6), (16.4, 20)]):
        isl = sc.island(1, 0, R(x0, 12, x1, 18), "zG")
        pd = sc.pad(1, (x0 + x1) / 2.0, 13, 0.15, [0], "g%d" % n)
        groups.append([pd, isl])
    for x in (12, 16):
        sc.track(3, 0, (x, 1), (x, 29), 0.2, "cut%d" % x)
    pl = sc.island(1, 1, R(2, 2, 28, 28), "zP")
    pp = sc.pad(1, 15, 25, 0.4, [0, 1, 2, 3], "pP", smd=False, hole=0.2)
    sc.keepout(R(12.5, 22, 17.5, 28), [0, 3])
    sc.cluster(1, *(groups + [[pp, pl]]))
    for n in range(3):
        sc.item(("zG", (10.0, 15.0), "zone", "GND", "F.Cu"), ("zG", (10.0, 15.0), "zone", "GND", "F.Cu"))
    return sc


res, _ = engine("t11_h03", h03_scene())
check("T11. H03 class (VDDQ on B.Cu cut into 4 islands, no plane): 3 joins, each 2 vias and a track on F.Cu over the cut",
      stitched_ok(res, 3) and len(res["vias"]) == 6 and [t for t in res["tracks"] if t["layer"] == 0]
      and all(t["layer"] in (0, 3) for t in res["tracks"])
      and not any(t["layer"] == 3 and min(t["a"][0], t["b"][0]) < mm(x) < max(t["a"][0], t["b"][0]) for t in res["tracks"] for x in (12, 16, 20)),
      res["items"])
check("T11. H03 class: nothing lands on the orphan island (no own copper there: not a cluster)",
      not any(mm(24.6) <= v_["x"] <= mm(26.4) and mm(9.6) <= v_["y"] <= mm(11.4) for v_ in res["vias"])
      and res["net_check"].get("VDDQ", {}).get("clusters") == 4, res["net_check"])
res, _ = engine("t11_h31", h31_scene())
rs_ = [x["result"] for x in res["items"]]
check("T11. H31 class (GND on F.Cu cut into 3 islands over a GND plane): every island joined (3 tree edges: stitched or "
      "already joined by an earlier stitch's via into the plane, none refused); vias <= one per island + 1, no F.Cu track",
      rs_.count("stitched") + rs_.count("joined") == 3 and "refused" not in rs_ and len(res["vias"]) <= 4
      and not [t for t in res["tracks"] if t["layer"] == 0], res["items"])
check("T11. H31 class: a later join uses the plane an earlier via reached (one of the stitches is a single via, no track)",
      any(x.get("vias") == 1 and x.get("tracks") == 0 for x in res["items"] if x["result"] == "stitched"), res["items"])

# ---- T10 determinism: two separate processes, equal bytes, equal to the in-process run
d10 = os.path.join(TMP, "t10")
sc10 = h31_scene()
sp, dp = sc10.write(d10)
rp = os.path.join(d10, "base.routes")
with open(rp, "w", encoding="ascii", newline="\n") as f:
    f.write(ROUTES0)
outs = []
for k in (1, 2):
    o = os.path.join(d10, "s6l_%d.json" % k)
    env = dict(os.environ, **{S.TEST_SCENE_ENV: sp})
    p = subprocess.run([sys.executable, os.path.join(PY, "s6_local.py"), "--kicad-stitch", os.path.join(d10, "none.kicad_pcb"), dp,
                        BOARD, rp, o], capture_output=True, text=True, env=env)
    outs.append(open(o, "rb").read() if os.path.exists(o) else (p.stderr or "").encode())
os.environ[S.TEST_SCENE_ENV] = sp
r_in, _ = S.run(None, dp, BOARD, rp)
os.environ.pop(S.TEST_SCENE_ENV, None)
os.environ[S.TEST_SCENE_ENV] = sp
r_dl, _ = S.run(None, dp, BOARD, rp, deadline_s=0.0, t0=time.time() - 1.0)
os.environ.pop(S.TEST_SCENE_ENV, None)
check("T10. deadline (passed at the start, 乙-1: the deadline counts from the step's start): every KiCad item refused "
      "wall-bound before its net's clusters, the run marked wall-bound, nothing written",
      r_dl["wall_bound"] and r_dl["stitched"] == 0 and not r_dl["tracks"] and not r_dl["vias"] and r_dl["edges"] == 0
      and r_dl["refused"] == {"wall-bound": r_dl["drc_items"]} and S.DEADLINE[0] is None, (r_dl["refused"], r_dl["edges"]))
S.DEADLINE[0] = time.time() - 1.0
try:
    S.field(S.np.ones((40, 40), dtype=bool), S.np.where(S.np.eye(40, dtype=bool), 0, S.INF).astype(S.np.int64))
    dl_raised = False
except S.Deadline:
    dl_raised = True
S.DEADLINE[0] = None
check("T10. deadline inside a search: the distance field stops with Deadline (run() records the edge wall-bound)", dl_raised)
check("T10. two runs: equal s6l json bytes", outs[0] == outs[1] and outs[0].startswith(b"{"), outs[0][:300])
check("T10. equal to the in-process result (timings in <out>_t.json only)",
      json.loads(outs[0]) == json.loads(json.dumps(r_in)) and os.path.exists(os.path.join(d10, "s6l_1_t.json")))


# ---- F1 (review 乙-1): the deadline reaches the clusters, the tree, each search and the no-split tests
def two_items_eng():
    """T12's two items (a GND via item, a VDDQ line contact): two nets, one edge each"""
    sc = plane_scene()
    a = sc.island(4, 0, R(20, 20, 22, 22), "zC")
    b = sc.island(4, 0, R(22, 20, 24, 22), "zD")
    pa = sc.pad(4, 20.5, 21, 0.15, [0], "pC")
    pb = sc.pad(4, 23.5, 21, 0.15, [0], "pD")
    sc.cluster(4, [pa, a], [pb, b])
    sc.item(("zC", (21.0, 21.0), "zone", "VDDQ", "F.Cu"), ("zD", (23.0, 21.0), "zone", "VDDQ", "F.Cu"))
    return sc


S.DEADLINE[0] = time.time() - 1.0
try:
    kclusters((13, 14, 15, 16), (15, 14, 17, 16))
    f1a = False
except S.Deadline:
    f1a = True
S.DEADLINE[0] = None
check("F1. 乙-1: KScene's clusters (fake pcbnew) stop with Deadline once the deadline has passed", f1a)
real_cl = S.JScene.clusters
seen_cl = []


def cl_then_late(self, code):
    seen_cl.append(code)
    S.DEADLINE[0] = time.time() - 1.0   # the deadline passes while the first net's clusters are made
    return real_cl(self, code)


S.JScene.clusters = cl_then_late
try:
    res_f1, _ = engine("f1b", two_items_eng())
finally:
    S.JScene.clusters = real_cl
check("F1. 乙-1: the deadline passing in the first net's clusters: its tree stops (Deadline), its KiCad item and the "
      "next net's (whose clusters are never made) are recorded wall-bound; nothing written; the deadline is cleared",
      seen_cl == [1] and res_f1["wall_bound"] and res_f1["refused"] == {"wall-bound": 2} and res_f1["edges"] == 0
      and not res_f1["tracks"] and not res_f1["vias"]
      and sorted(x.get("net") for x in res_f1["items"] if x.get("why") == "wall-bound") == ["GND", "VDDQ"]
      and S.DEADLINE[0] is None, (seen_cl, res_f1["refused"], res_f1["items"]))
real_split = S.split_test
n_split = [0]


def split_then_late(ctx, isl, els):
    n_split[0] += 1
    S.DEADLINE[0] = time.time() - 1.0   # the deadline passes inside the first no-split test
    return real_split(ctx, isl, els)


S.split_test = split_then_late
try:
    res_f1c, _ = engine("f1c", plane_scene(top_rect=(14.7, 14.4, 15.3, 15.6), pad_at=(15, 15.5), extra=neck(True)))
finally:
    S.split_test = real_split
check("F1. 乙-1: the deadline passing inside a no-split test: the edge is refused wall-bound at the next check (no "
      "further search), nothing written", n_split[0] >= 1 and res_f1c["wall_bound"] and res_f1c["refused"] == {"wall-bound": 1}
      and not res_f1c["vias"] and S.DEADLINE[0] is None, (n_split[0], res_f1c["refused"]))

real_tf = S.Job.track_free


def tf_then_late(self, L, margin=0.0):
    S.DEADLINE[0] = time.time() - 1.0   # the deadline passes while a search builds its free masks
    return real_tf(self, L, margin)


S.Job.track_free = tf_then_late
try:
    res_f1d, _ = engine("f1d", t3_scene())
finally:
    S.Job.track_free = real_tf
check("F1. 乙-1: the deadline passing inside a search (its free masks): the edge refused wall-bound, nothing written",
      res_f1d["wall_bound"] and res_f1d["refused"] == {"wall-bound": 1} and not res_f1d["tracks"] and S.DEADLINE[0] is None,
      res_f1d["refused"])

# ---- F4 (review 乙-4): one edge's (or one net's) exception is that edge's record, the run goes on
real_solve = S.solve_edge
n_solve = [0]


def solve_first_raises(ctx, edge):
    n_solve[0] += 1
    if n_solve[0] == 1:
        raise RuntimeError("descend: stuck")
    return real_solve(ctx, edge)


S.solve_edge = solve_first_raises
try:
    res_f4, _ = engine("f4a", two_items_eng())
finally:
    S.solve_edge = real_solve
err_f4 = [x for x in res_f4["items"] if x.get("why") == "error"]
check("F4. 乙-4: the first edge's search raising (RuntimeError 'descend: stuck'): that edge refused 'error' with the "
      "text, the second edge stitched, the step does not fail", res_f4["stitched"] == 1 and res_f4["refused"] == {"error": 1}
      and len(err_f4) == 1 and err_f4[0].get("error") == "RuntimeError: descend: stuck" and (res_f4["tracks"] or res_f4["vias"]),
      res_f4["items"])


def cl_raises_vddq(self, code):
    if code == 4:
        raise ValueError("bad polygon")
    return real_cl(self, code)


S.JScene.clusters = cl_raises_vddq
try:
    res_f4b, _ = engine("f4b", two_items_eng())
finally:
    S.JScene.clusters = real_cl
check("F4. 乙-4: one net's clusters raising: its KiCad item refused 'error' (text kept), the other net's item stitched",
      res_f4b["stitched"] == 1 and res_f4b["refused"] == {"error": 1}
      and [x.get("error") for x in res_f4b["items"] if x.get("net") == "VDDQ"] == ["ValueError: bad polygon"], res_f4b["items"])


# ---- F6 (fix 2, isolated copper): a stitch whose knockout would leave a copperless piece of another net's pour
def finger(isl):
    """a VCC pour on B.Cu: a body (x 10-14.6) with a 0.4 mm finger through the only via sites of GND island A and a
    blob (x 15.4-16.2) at its end, which holds no VCC copper; a via there cuts the blob off the body"""
    def f(sc_):
        ring = [[mm(10), mm(12)], [mm(14.6), mm(12)], [mm(14.6), mm(14.8)], [mm(15.4), mm(14.8)], [mm(15.4), mm(14.4)],
                [mm(16.2), mm(14.4)], [mm(16.2), mm(15.6)], [mm(15.4), mm(15.6)], [mm(15.4), mm(15.2)], [mm(14.6), mm(15.2)],
                [mm(14.6), mm(18)], [mm(10), mm(18)]]
        iv = sc_.island(2, 3, [ring], "zV", isl=isl)
        p1 = sc_.pad(2, 11, 15, 0.2, [3], "v1")
        sc_.cluster(2, [iv, p1])
    return f


for nm_, isl_, want in (("never", 0, "refused"), ("always", None, "stitched"), ("area_big", mm(2) * mm(2), "stitched"),
                        ("area_small", 100000 * 100000, "refused")):
    res_f6, _ = engine("f6_" + nm_, plane_scene(top_rect=(14.7, 14.4, 15.3, 15.6), pad_at=(15, 15.5), extra=finger(isl_)))
    it6 = (res_f6["items"] or [{}])[0]
    if want == "refused":
        check("F6. fix 2: the zone keeps isolated pieces (%s): every via site cuts the copperless blob off the VCC pour: "
              "refused no-split (cut 'isolated'), nothing written" % nm_, res_f6["stitched"] == 0 and not res_f6["vias"]
              and it6.get("why") == "no-split" and it6.get("cut") == "isolated", res_f6["items"])
    else:
        check("F6. fix 2: control (%s: KiCad removes the blob): stitched with one via, as before" % nm_,
              res_f6["stitched"] == 1 and len(res_f6["vias"]) == 1, res_f6["items"])


class FakeZone:
    def __init__(self, mode, area=0, boom=False):
        self.mode, self.area, self.boom = mode, area, boom

    def GetIslandRemovalMode(self):
        if self.boom:
            raise AttributeError("no such API")
        return self.mode

    def GetMinIslandArea(self):
        return self.area


class FakePNI:
    ISLAND_REMOVAL_MODE_ALWAYS, ISLAND_REMOVAL_MODE_NEVER, ISLAND_REMOVAL_MODE_AREA = 0, 1, 2


check("F6. fix 2: KScene's island rule per zone (fake pcbnew): ALWAYS -> None (KiCad removes isolated pieces), NEVER -> 0, "
      "AREA -> its minimum area, an API failure -> 0 (kept)",
      S.isl_keep(FakePNI, FakeZone(0)) is None and S.isl_keep(FakePNI, FakeZone(1)) == 0
      and S.isl_keep(FakePNI, FakeZone(2, 1234567)) == 1234567 and S.isl_keep(FakePNI, FakeZone(0, boom=True)) == 0)


# ================================================================ pipeline cases (the switch on)
def lines_of(path):
    with open(path, encoding="ascii", errors="replace") as f:
        return [x.rstrip("\n") for x in f]


def stitch_lines(wd):
    """{item: its T / V lines} over every s6l_<k>.json of the work dir"""
    out = {}
    for p in sorted(glob.glob(os.path.join(wd, "s6l_[0-9].json"))):
        with open(p, encoding="utf-8") as f:
            r = json.load(f)
        k = os.path.basename(p)
        for t in r["tracks"]:
            out.setdefault((k, t["item"]), []).append("T %d %d %d %d - %d %d %d %d" % (t["net"], t["layer"], t["pid"], t["width"],
                                                                                     t["a"][0], t["a"][1], t["b"][0], t["b"][1]))
        for x in r["vias"]:
            out.setdefault((k, x["item"]), []).append("V %d %d %d %d %d %d -" % (x["net"], x["sid"], x["x"], x["y"], x["dia"], x["drill"]))
        for n, rec in enumerate(r["items"]):
            if (k, n) in out:
                out[(k, n)] = (out[(k, n)], rec.get("ks") or [])
    return out


def kicad_blocks(lines):
    """out.kicad_pcb text of the signed file's appended copper (flag '-'): one KiCad 9 segment / via block per T / V
    line, uuid st-<n> / sv-<n> in file order -> (text, {line: uuid})"""
    out, uid = [], {}
    nt = nv = 0
    for x in lines:
        t = x.split()
        if t and t[0] == "T" and t[5] == "-":
            u = "st-%d" % nt
            nt += 1
            out.append("\t(segment\n\t\t(start %s %s)\n\t\t(end %s %s)\n\t\t(width %s)\n\t\t(layer \"F.Cu\")\n\t\t(net 1)\n"
                       "\t\t(uuid \"%s\")\n\t)\n" % (int(t[6]) / 1e6, int(t[7]) / 1e6, int(t[8]) / 1e6, int(t[9]) / 1e6, int(t[4]) / 1e6, u))
            uid[x] = u
        elif t and t[0] == "V" and t[-1] == "-":
            u = "sv-%d" % nv
            nv += 1
            out.append("\t(via\n\t\t(at %s %s)\n\t\t(size %s)\n\t\t(drill %s)\n\t\t(layers \"F.Cu\" \"B.Cu\")\n\t\t(net 1)\n"
                       "\t\t(uuid \"%s\")\n\t)\n" % (int(t[3]) / 1e6, int(t[4]) / 1e6, int(t[5]) / 1e6, int(t[6]) / 1e6, u))
            uid[x] = u
    return "".join(out), uid


def scene_judge(sc, worse=None, viol=None, types=None, dangle=None):
    """a fake sign-off: U = KiCad's items less those whose stitch is in the signed file; it writes out.kicad_pcb (one
    segment of ours, uuid seg-1, and a KiCad block per appended stitch line), out_stats.json, apply.json and
    drc\\drc.json (the remaining items; `viol`: DRC errors); worse(k) -> (U, route errors) overrides sign-off k's
    numbers; drc_by_type: a fixed warning type, the routing errors' type, and types(k, signed lines) -> {key: added
    count} (None: nothing added); dangle(k, signed lines) -> the stitch lines KiCad names dangling (a track_dangling /
    via_dangling item each, warning; such a stitch does not join its item)"""
    def judge(wd, rp, k, time_s, where):
        have_l = lines_of(rp)
        have = set(have_l)
        dl = set((dangle(k, have_l) if dangle else None) or [])
        done = set()
        for key, val in stitch_lines(wd).items():
            ls_, ks = val if isinstance(val, tuple) else (val, [])
            if ls_ and all(x in have and x not in dl for x in ls_):
                done |= set(ks)
        left = [n for n in range(len(sc.unc)) if n not in done]
        unc, rerr = len(left), (1 if viol else 0)
        if worse and worse(k) is not None:
            unc, rerr = worse(k)
        os.makedirs(os.path.join(wd, "drc"), exist_ok=True)
        blocks, uid = kicad_blocks(have_l)
        with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="utf-8", newline="\n") as f:
            f.write("(kicad_pcb\n\t(segment\n\t\t(start 0 0)\n\t\t(end 1 1)\n\t\t(uuid \"seg-1\")\n\t)\n%s\t(signoff %d)\n)\n" % (blocks, k))
        with open(os.path.join(wd, "out_stats.json"), "w", encoding="utf-8") as f:
            json.dump({"signoff": k}, f)
        with open(os.path.join(wd, "apply.json"), "w", encoding="utf-8") as f:
            json.dump({"signoff": k}, f)
        dv = [{"type": "track_dangling" if x.startswith("T ") else "via_dangling", "severity": "warning", "description": "Dangling",
               "items": [{"uuid": uid[x], "pos": {"x": 0.0, "y": 0.0}, "description": "Track [VDDQ]"}]} for x in sorted(dl) if x in uid]
        with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="utf-8") as f:
            json.dump(drc_json(sc.unc, "en", set(range(len(sc.unc))) - set(left), list(viol or ()) + dv), f, indent=1)
        nv = sum(1 for x in have if x.startswith("V "))
        bt = {"warning:silk_overlap": 3}
        if rerr:
            bt["error:clearance"] = rerr
        for x in dv:
            bt["warning:" + x["type"]] = bt.get("warning:" + x["type"], 0) + 1
        for key, n in ((types(k, have) if types else None) or {}).items():
            bt[key] = bt.get(key, 0) + n
        return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": unc, "c1_complete": unc == 0,
                "c2_drc_clean_pipeline": rerr == 0, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": unc == 0 and rerr == 0,
                "drc_route_errors": rerr, "wl_exact_mm": 100.0 + k, "vias": nv, "time_s": round((time_s or 0.0) + 1.0, 2),
                "t_signoff_s": 1.0, "signed": os.path.basename(rp), "where": where, "drc_by_type": bt}
    return judge


# ---- v2.2: two STITCH-on runs compared (B against 379ef37's =1; A with no failure against B). As diffs, plus what a
# STITCH-on run with real KiCad steps (the engine) writes that two runs cannot share: wall-clock keys (the budget's
# clock_in / clock_out, a replay record's input stats, a numeric timeout), the engine's --deadline-s (wall room) and the
# room in a budget `why`, call ids and the run roots (also as repr'd in tracebacks) in every JSON / JSONL / text file
WALL_KEYS = ("clock_in", "clock_out", "inputs_before", "inputs_after")
_WALL_RE = ((re.compile(r'("--deadline-s", ")\d+(")'), r"\1N\2"), (re.compile(r"room -?\d+ s"), "room N s"),
            (re.compile(r"< -?\d+ s"), "< N s"), (re.compile(r"\bs=\d+(\.\d+)?"), "s=N"))   # s=: the engine's RESULT line


def _dropk(x, keys):
    if isinstance(x, dict):
        return {k: _dropk(v, keys) for k, v in x.items()
                if k not in keys and not (k == "timeout" and isinstance(v, (int, float)) and not isinstance(v, bool))}
    if isinstance(x, (list, tuple)):
        return [_dropk(v, keys) for v in x]
    return x


def _cids(x, seen):
    if isinstance(x, dict):
        for k, v in x.items():
            if k in CID_KEYS and isinstance(v, str) and _HEX32.fullmatch(v):
                if v not in seen:
                    seen.append(v)
            else:
                _cids(v, seen)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _cids(v, seen)
    return seen


def _vw(x, tags, keys, sig_map):
    s = json.dumps(norm(_dropk(x, keys), tags), sort_keys=True)
    for rx, rep in _WALL_RE:
        s = rx.sub(rep, s)
    for a, b in sig_map:
        s = s.replace(a, b)
    return s


def _files_on(Rr, tags, keys, sig_map, skip=()):
    wd = Rr["wd"]
    out = {}
    for dp, _, fs in os.walk(wd):
        if os.path.relpath(dp, wd).split(os.sep)[0] in skip:
            continue
        for f in fs:
            if f in ("stages.json", "pipeline.json", "row.json"):
                continue   # compared as the run's records
            fp = os.path.join(dp, f)
            raw = open(fp, "rb").read()
            v = None
            try:
                if f.endswith(".jsonl"):
                    x = [json.loads(y) for y in raw.decode("utf-8").splitlines() if y.strip()]
                elif f.endswith(".json"):
                    x = json.loads(raw.decode("utf-8"))
                else:
                    x = None
                if x is not None:
                    v = _vw(x, tags + [(c, "CID%d" % (i + 1)) for i, c in enumerate(_cids(x, []))], keys, sig_map)
            except ValueError:
                v = None
            if v is None:
                s = raw.decode("utf-8", "replace")
                for a, b in tags:
                    s = s.replace(a, b)
                for rx, rep in _WALL_RE:
                    s = rx.sub(rep, s)
                v = s
            out[os.path.relpath(fp, wd)] = v
    return out


def diffs_on(Ra, Rb, a_side=False, extra_keys=()):
    """the differences of two STITCH-on runs (see above); a_side: Rb is A, Ra is B: A's key out of the env, its S6
    signature part |stitch|fb22e read as |stitch; extra_keys: keys left out everywhere"""
    keys = WALL_KEYS + ((FBK,) if a_side else ()) + tuple(extra_keys)
    sig_map = [("|stitch|fb22e", "|stitch")] if a_side else []
    skip = ()
    roots = [(Ra["root"], "ROOT"), (Rb["root"], "ROOT")]
    tags = roots + [(a.replace("\\", "\\\\"), b) for a, b in roots]
    tags_c = tags + cid_tags(Ra) + cid_tags(Rb)
    out = []
    for what, f in (("calls", lambda R_: [[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in R_["calls"]]),
                    ("env", lambda R_: [{k: v for k, v in (kw.get("env") or {}).items() if k not in keys} for _, kw in R_["calls"]])):
        a_, b_ = _vw(f(Ra), tags_c, keys, sig_map), _vw(f(Rb), tags_c, keys, sig_map)
        if a_ != b_:
            out.append("%s %s" % (what, first_diff(json.loads(a_), json.loads(b_))))
    for k in ("err", "stages", "pipe", "rowfile", "row"):
        a_, b_ = _vw(Ra[k], tags_c, keys, sig_map), _vw(Rb[k], tags_c, keys, sig_map)
        if a_ != b_:
            out.append("%s %s" % (k, first_diff(json.loads(a_), json.loads(b_))))
    for k in ("t_det_s", "t_repair_det_s", "t_stitch_det_s"):
        if (Ra["rowfile"] or {}).get(k) != (Rb["rowfile"] or {}).get(k):
            out.append("row." + k)
    if [x for x in Ra["ls_wd"] or [] if x not in skip] != [x for x in Rb["ls_wd"] or [] if x not in skip] or Ra["ls_jd"] != Rb["ls_jd"]:
        out.append("listing %s" % sorted(set(Ra["ls_wd"] or []) ^ set(Rb["ls_wd"] or []))[:6])
    fa, fb_ = _files_on(Ra, tags, keys, sig_map, skip), _files_on(Rb, tags, keys, sig_map, skip)
    if fa != fb_:
        out.append("work-dir files %s" % sorted(k for k in set(fa) | set(fb_) if fa.get(k) != fb_.get(k))[:6])
    return out


IDENT = {"on": OLD_ON is not None, "n": 0, "b": [], "a": [], "fb": [], "names": [], "runs": {}}


def on_run(name, sc, worse=None, viol=None, check_fn=None, env=None, mod=None, scene_path=None, types=None, judge=None,
           dangle=None):
    d = os.path.join(TMP, "pl", name)
    sp, _ = sc.write(d)
    e = {SW: "1"} if mod is None else {}
    e.update(env or {})
    mk = lambda: judge or scene_judge(sc, worse, viol, types, dangle)  # noqa: E731
    both = mod is None and IDENT["on"]
    if both:   # v2.2: the same case with 379ef37's pipeline (=1) and with A, before the run the checks read (B, last)
        Ro = run(OLD_ON, "plo_" + name, BOARD, env=e, judge=mk(), scene=scene_path or sp, check_fn=check_fn)
        Ra = run(P_FB, "plf_" + name, BOARD, env=dict(e, **{FBK: "1"}), judge=mk(), scene=scene_path or sp, check_fn=check_fn)
    Rn = run(mod or P_ON, "pl_" + name, BOARD, env=e, judge=mk(), scene=scene_path or sp, check_fn=check_fn)
    if both:
        n_chk = CHECK["n"]
        IDENT["n"] += 1
        IDENT["names"].append(name)
        d_b = diffs_on(Ro, Rn)
        if d_b or Ro["err"] or Rn["err"]:
            IDENT["b"].append((name, d_b, (Ro["err"] or "")[:200], (Rn["err"] or "")[:200]))
        # no sign-off fails in these cases (t12_fail's engine does): A = B on every output but the signature part
        d_a = diffs_on(Rn, Ra, a_side=True)
        if d_a or Ra["err"]:
            IDENT["a"].append((name, d_a, (Ra["err"] or "")[:200]))
        if ((Ra["rowfile"] or {}).get("s6_stitch") or {}).get("fallback") is not None:
            IDENT["fb"].append(name)
        IDENT["runs"][name] = (Ra["rowfile"], Rn["rowfile"])
        CHECK["n"] = n_chk
    return Rn


def s6(Rr):
    return ((Rr["stages"] or {}).get("S6") or {})


print("     pipeline cases", flush=True)
# ---- T2 through the pipeline: U 1 -> 0
R2 = on_run("t2", plane_scene())
row = R2["rowfile"] or {}
st = row.get("s6_stitch") or {}
check("T2. pipeline: no error; the stitch kept: U 1 -> 0, one via added", not R2["err"] and row.get("unconnected") == 0
      and st.get("entered") and st.get("stitches_kept") == 1 and st.get("vias_added") == 1 and st.get("u_first") == 1, (R2["err"], st))
check("T2. pipeline: sign-offs 'S6' then 'S6 stitch 1' (one per round); the stitched file is opt.routes, S5's kept as "
      "opt_s6pre.routes", [w for _, w in R2["signed"]] == ["S6", "S6 stitch 1"]
      and open(os.path.join(R2["wd"], "opt.routes"), "rb").read() == open(os.path.join(R2["wd"], "s6l_1.routes"), "rb").read()
      and os.path.exists(os.path.join(R2["wd"], "opt_s6pre.routes")), R2["signed"])
txt = open(os.path.join(R2["wd"], "s6l_1.routes"), encoding="ascii").read().split("\n")
pre = open(os.path.join(R2["wd"], "opt_s6pre.routes"), encoding="ascii").read().split("\n") if os.path.exists(os.path.join(R2["wd"], "opt_s6pre.routes")) else []
newv = [x for x in txt if x.startswith("V ")]
check("T2. the routes file: the via after the copper records (flag -), STAT s6l_round / s6l_tracks / s6l_vias before END, "
      "the rest of S5's file unchanged", len(newv) == 1 and newv[0].endswith(" -") and txt[-2:] == ["END", ""]
      and "STAT s6l_vias 1" in txt and [x for x in txt if not x.startswith(("V ", "STAT s6l_"))] == pre, (txt, pre))
check("T2. records: row s6_stitch (rounds, first, stitches made / kept, vias added, wall-bound, t_stitch_s), s6_first; "
      "stage S6 carries them and its signature ends |stitch|..", set(("rounds", "first", "stitches_made", "stitches_kept", "vias_added",
                                                                       "wall_bound", "t_stitch_s")) <= set(st)
      and (row.get("s6_first") or {}).get("unconnected") == 1 and "stitch" in s6(R2) and "|stitch" in (s6(R2).get("sig") or ""), list(st))
check("T2. clock: one stitch sign-off at S6's nominal seconds on the deterministic clock (t_stitch_det_s = a S6_NOM value, "
      "inside t_det_s)", (row.get("t_stitch_det_s") or 0) in set(P_ON.S6_NOM.values())
      and (row.get("t_det_s") or 0) >= (row.get("t_stitch_det_s") or 0), (row.get("t_stitch_det_s"), row.get("t_det_s")))
check("T2. the engine ran as KiCad step s6_stitch (kicad_steps.jsonl / the row's kicad_steps)",
      any((r_ or {}).get("step") == "s6_stitch" for r_ in (row.get("kicad_steps") or [])), row.get("kicad_steps"))
check("T2. pcbr check ran twice (the base file and the stitched one)", CHECK["n"] == 2, CHECK["n"])

# ---- T7 keep rule
for nm, worse in (("u_same", lambda k: (1, 0) if k == 1 else None), ("errs_up", lambda k: (0, 1) if k == 1 else None)):
    R7 = on_run("t7_" + nm, plane_scene(), worse=worse)
    row = R7["rowfile"] or {}
    wd = R7["wd"]
    st = row.get("s6_stitch") or {}
    rd_ = lambda n: open(os.path.join(wd, n), encoding="utf-8").read()  # noqa: E731
    check("T7. keep rule (%s): the round's sign-off is not kept; the first sign-off's files are back (out.kicad_pcb, "
          "out_stats.json, apply.json, drc)" % ("U not lower" if nm == "u_same" else "U lower but routing errors higher"),
          not R7["err"] and "(signoff 0)" in rd_("out.kicad_pcb") and json.loads(rd_("out_stats.json")) == {"signoff": 0}
          and json.loads(rd_("apply.json")) == {"signoff": 0} and len(json.load(open(os.path.join(wd, "drc", "drc.json")))["unconnected_items"]) == 1,
          (R7["err"], st.get("rounds")))
    check("T7. (%s): opt.routes stays S5's, no opt_s6pre.routes; the row is the first sign-off's (U 1); round recorded "
          "kept False, why 'not better'" % nm, not os.path.exists(os.path.join(wd, "opt_s6pre.routes"))
          and "V " not in open(os.path.join(wd, "opt.routes"), encoding="ascii").read() and row.get("unconnected") == 1
          and st.get("stitches_kept") == 0 and (st.get("rounds") or [{}])[0].get("why") == "not better", st.get("rounds"))

# ---- T9 old loop
viol = [{"type": "clearance", "severity": "error", "description": "Clearance violation",
         "items": [{"uuid": "seg-1", "pos": {"x": 1.0, "y": 1.0}, "description": "Track [SIG]"},
                   {"uuid": "pX", "pos": {"x": 1.0, "y": 1.0}, "description": "Pad 1 of U1 [VCC]"}]}]
R9a = on_run("t9_err", plane_scene(), viol=viol)
R9b = on_run("t9_noerr", plane_scene())
opt_after = lambda Rr: [c for c, _ in Rr["calls"] if step(c) == "pcbr opt" and "rep1_in.routes" in " ".join(map(str, c))]  # noqa: E731
check("T9. on, a routing DRC error naming net SIG (not open): the old repair loop runs after the stitch (rep1_in.routes)",
      not R9a["err"] and opt_after(R9a) and (R9a["rowfile"] or {}).get("s6_stitch", {}).get("old_loop") is True, (R9a["err"], R9a["signed"]))
check("T9. on, the board clean after the stitch (U 0, no routing error): the old loop does not run, the parent's gate "
      "(no `pcbr opt` in S6; the record says old_loop False)",
      not R9b["err"] and not opt_after(R9b) and (R9b["rowfile"] or {}).get("s6_stitch", {}).get("old_loop") is False, R9b["signed"])
R9c = run(P, "t9_off", BOARD, judge=scene_judge(plane_scene()), scene=None)
check("T9. off, no routing error: the old loop runs as before (U 1 <= REPAIR_MAX_UNC); no stitch key in the row",
      not R9c["err"] and opt_after(R9c) and "s6_stitch" not in (R9c["rowfile"] or {}) and "s6_first" not in (R9c["rowfile"] or {}), R9c["err"])

# ---- T11 through the pipeline: U 3 -> 0
R11 = on_run("t11", h03_scene())
row = R11["rowfile"] or {}
st = row.get("s6_stitch") or {}
check("T11. pipeline (H03 class): U 3 -> 0 in one round, 6 vias added", not R11["err"] and row.get("unconnected") == 0
      and st.get("stitches_kept") == 3 and st.get("vias_added") == 6 and len(st.get("rounds") or []) == 1, (R11["err"], st))


# ---- T12 the check drop, and the engine failing
def two_items():
    """T2's GND item (a via) and a VDDQ line contact (a track)"""
    sc = plane_scene()
    a = sc.island(4, 0, R(20, 20, 22, 22), "zC")
    b = sc.island(4, 0, R(22, 20, 24, 22), "zD")
    pa = sc.pad(4, 20.5, 21, 0.15, [0], "pC")
    pb = sc.pad(4, 23.5, 21, 0.15, [0], "pD")
    sc.cluster(4, [pa, a], [pb, b])
    sc.item(("zC", (21.0, 21.0), "zone", "VDDQ", "F.Cu"), ("zD", (23.0, 21.0), "zone", "VDDQ", "F.Cu"))
    return sc


def check_new_fcu(rp):
    """a `pcbr check` that names the first VDDQ F.Cu track (index in file order) against PAD5"""
    ts = [x for x in lines_of(rp) if x.startswith("T ")]
    for n, x in enumerate(ts):
        t = x.split()
        if t[1] == "4" and t[2] == "0":
            return [("clearance", "T%d" % n, "PAD5", "0")]
    return []


R12 = on_run("t12", two_items(), check_fn=check_new_fcu)
row = R12["rowfile"] or {}
r0 = ((row.get("s6_stitch") or {}).get("rounds") or [{}])[0]
signed = open(os.path.join(R12["wd"], "s6l_1.routes"), encoding="ascii").read()
check("T12. check: the stitch the new item names (the F.Cu track) is dropped, the via stitch signed and kept (U 2 -> 1)",
      not R12["err"] and r0.get("check_dropped") == 1 and r0.get("stitches_signed") == 1 and "\nT 4 0 " not in signed
      and "\nV 1 " in signed and row.get("unconnected") == 1 and r0.get("kept"), (R12["err"], r0))
R12b = on_run("t12_fail", plane_scene(), scene_path=os.path.join(TMP, "no_such_scene.json"))
row = R12b["rowfile"] or {}
r0 = ((row.get("s6_stitch") or {}).get("rounds") or [{}])[0]
check("T12. the engine failing (3 attempts, KiCad step s6_stitch): the board keeps its first sign-off (U 1), no error, "
      "round why 'engine failed'", not R12b["err"] and row.get("unconnected") == 1 and r0.get("why") == "engine failed"
      and not row.get("error"), (R12b["err"], r0))
check("F2. 乙-2: the engine failing in round 1, no routing error: the old repair loop runs with the parent's gate "
      "(rep1_in.routes; old_loop True)", opt_after(R12b) and (row.get("s6_stitch") or {}).get("old_loop") is True,
      (R12b["signed"], (row.get("s6_stitch") or {}).get("old_loop")))

# ---- F3 (review 乙-3): a round whose sign-off lowers U but raises a DRC type (one that names no copper of ours)
R3f = on_run("f3_types", plane_scene(), types=lambda k, have: {"warning:isolated_copper": 1} if k >= 1 else None)
row = R3f["rowfile"] or {}
st = row.get("s6_stitch") or {}
r0 = (st.get("rounds") or [{}])[0]
wd = R3f["wd"]
check("F3. 乙-3: U 1 -> 0 with warning:isolated_copper 0 -> 1: the round is not kept (why 'drc type up: "
      "warning:isolated_copper 1>0'), the first sign-off's files are back, the row is the first sign-off's (U 1)",
      not R3f["err"] and r0.get("kept") is False and (r0.get("why") or "").startswith("drc type up: warning:isolated_copper 1>0")
      and row.get("unconnected") == 1 and "(signoff 0)" in open(os.path.join(wd, "out.kicad_pcb"), encoding="utf-8").read()
      and not os.path.exists(os.path.join(wd, "opt_s6pre.routes")), (R3f["err"], r0))

# ---- F5 (fix 2, stubs): KiCad names a stitch's copper dangling; it is taken out and the rest signed off again
def dangle_vddq(k, lines):
    """KiCad's DRC names every appended VDDQ (net 4) stitch track dangling"""
    return [x for x in lines if x.startswith("T 4 ") and x.split()[5] == "-"]


R5f = on_run("f5_stub", two_items(), dangle=dangle_vddq)
row = R5f["rowfile"] or {}
st = row.get("s6_stitch") or {}
r0 = (st.get("rounds") or [{}])[0]
wd = R5f["wd"]
opt5 = open(os.path.join(wd, "opt.routes"), encoding="ascii").read()
check("F5. fix 2: round 1's sign-off names the VDDQ stitch track dangling: that item is taken out, the GND via stitch "
      "signed off again ('S6 stitch 1 clean'), and that sign-off is kept (U 2 -> 1, no type higher)",
      not R5f["err"] and [w for _, w in R5f["signed"]][:3] == ["S6", "S6 stitch 1", "S6 stitch 1 clean"]
      and len(r0.get("stub_items") or []) == 1 and r0.get("clean_signoffs") == 1 and r0.get("kept") is True
      and r0.get("stitches_signed") == 1 and r0.get("u_after") == 1, (R5f["err"], R5f["signed"], r0))
check("F5. fix 2: the kept file is the cleaned one (s6l_1c1.routes = opt.routes): the GND via, no VDDQ stitch track; "
      "the later round's VDDQ stub alone is 'every stitch a stub' (not kept); the row U 1",
      opt5 == open(os.path.join(wd, "s6l_1c1.routes"), encoding="ascii").read() and "\nV 1 " in opt5
      and not [x for x in opt5.split("\n") if x.startswith("T 4 ") and x.split()[5] == "-"] and row.get("unconnected") == 1
      and any(r.get("why") == "every stitch a stub" for r in st.get("rounds") or []), st.get("rounds"))
check("F5. fix 2: _pcb_copper reads KiCad 9 segment / via blocks (multi-line and one-line) by uuid, in nm",
      P_ON._pcb_copper(os.path.join(wd, "out.kicad_pcb"), {"seg-1"}) == {}   # seg-1 has no width: not a stitch block
      and (lambda p_: (open(p_, "w").write('(kicad_pcb\n\t(via (at 1.5 -2.025) (size 0.5) (drill 0.2) (uuid "v9"))\n'
                                           '\t(segment\n\t\t(start 0.1 0.2)\n\t\t(end 0.3 0.2)\n\t\t(width 0.2)\n\t\t(uuid "s9")\n\t)\n)\n'),
                           P_ON._pcb_copper(p_, {"v9", "s9"}))[1])(os.path.join(wd, "pcb_parse_case.kicad_pcb"))
      == {"v9": ("via", (1500000, -2025000), 500000), "s9": ("seg", (100000, 200000), (300000, 200000), 200000)})

# ---- B (fix 3): the budget. The row's clock is the first sign-off's time_s + STITCH's wall (or the process's wall);
# every step starts only when its worst case ends before HT_TIMEOUT - 600 - 60
def offset_judge(sc, t0_s, sign_s_k=None, worse=None):
    """scene_judge with the first sign-off's time_s at t0_s, and sign-off k's t_signoff_s from sign_s_k(k)"""
    j0 = scene_judge(sc, worse)

    def judge(wd, rp, k, time_s, where):
        r_ = j0(wd, rp, k, time_s, where)
        if k == 0:
            r_["time_s"] = t0_s
        if sign_s_k and sign_s_k(k) is not None:
            r_["t_signoff_s"] = sign_s_k(k)
        return r_
    return judge


Rb1 = on_run("b1_late", plane_scene(), judge=offset_judge(plane_scene(), 2850.0))
row = Rb1["rowfile"] or {}
st = row.get("s6_stitch") or {}
r0 = (st.get("rounds") or [{}])[0]
check("B1. fix 3: the first sign-off at 2850 s on the row's clock (room 2940 - 2850 = 90 s): round 1's engine does not "
      "start (no s6_stitch step, no s6l_1.json); why 'budget: room ...', wall-bound; the board keeps its first sign-off",
      not Rb1["err"] and (r0.get("why") or "").startswith("budget: room") and r0.get("wall_bound") is True
      and not os.path.exists(os.path.join(Rb1["wd"], "s6l_1.json")) and row.get("unconnected") == 1
      and not any((r_ or {}).get("step") == "s6_stitch" for r_ in (row.get("kicad_steps") or []))
      and (st.get("budget") or {}).get("end_s") == P_ON.HT_TIMEOUT - 600.0 - 60.0 == 2940.0
      and (st.get("budget") or {}).get("stopped") == "round 1 engine", (Rb1["err"], st))
sc_b2 = two_items()
Rb2 = on_run("b2_runs_out", sc_b2, judge=offset_judge(sc_b2, 1000.0, sign_s_k=lambda k: 500.0 if k >= 1 else 1.0,
                                                      worse=lambda k: (1, 0) if k == 1 else None))
row = Rb2["rowfile"] or {}
st = row.get("s6_stitch") or {}
rs_b2 = st.get("rounds") or [{}, {}]
f_step = lambda R_, s_: min(300.0, (R_ - 3 * 35.0 - (3 * s_ + 40.0) - 20.0) / 3.0 - 60.0 - 60.0)  # noqa: E731
check("B2. fix 3: round 1 fits (room ~1939 s: deadline min(300, (room - 3 checks of 35 s - a sign-off of 3 x 1 s + 40 - "
      "20) / 3 - 60 - 60) = 300 s) and is kept (U 2 -> 1); its sign-off took 500 s, so round 2 must reserve 3 x 500 + 40: "
      "no engine starts; STITCH stops and the kept round stays (U 1)",
      not Rb2["err"] and len(rs_b2) == 2 and rs_b2[0].get("kept") is True and rs_b2[0].get("step_s") == 300.0
      and f_step(rs_b2[0].get("wall_room_s") or 0, 1.0) >= 300.0
      and (rs_b2[1].get("why") or "").startswith("budget: room") and row.get("unconnected") == 1
      and (st.get("budget") or {}).get("stopped") == "round 2 engine" and (st.get("budget") or {}).get("sign_s") == 500.0
      and [w for _, w in Rb2["signed"]][:2] == ["S6", "S6 stitch 1"] and "S6 stitch 2" not in [w for _, w in Rb2["signed"]]
      and f_step(rs_b2[1].get("wall_room_s") or 0, 500.0) < 30.0, (Rb2["err"], Rb2["signed"], st))
check("F3. 乙-3: _stitch_better: a missing drc_by_type on either side is never read as 0 (not kept); equal types kept",
      P_ON._stitch_better({"unconnected": 0, "vias": 1, "wl_exact_mm": 1.0}, {"unconnected": 1, "vias": 1, "wl_exact_mm": 1.0,
                                                                            "drc_by_type": {}}) == (False, "no drc_by_type")
      and P_ON._stitch_better({"unconnected": 0, "vias": 1, "wl_exact_mm": 1.0, "drc_by_type": {"warning:x": 2}},
                              {"unconnected": 1, "vias": 1, "wl_exact_mm": 1.0, "drc_by_type": {"warning:x": 2}}) == (True, None))

# ---- G (fix 4): a batch the check or the sign-off refuses for one item is tried again in smaller groups
def bad_lines(wd):
    """the T / V lines of round 1's first stitch item (the 'bad' one)"""
    sl = {key: (v[0] if isinstance(v, tuple) else v) for key, v in stitch_lines(wd).items() if key[0] == "s6l_1.json"}
    return set(sl[min(sl)]) if sl else set()


def check_h25(rp):
    """H25's key: `pcbr check` names a pad and a zone (no stitch index) whenever the bad item's copper is in the file"""
    b_ = bad_lines(os.path.dirname(rp))
    return [("starved_thermal", "PAD629", "ZONE20", "0")] if b_ and b_ <= set(lines_of(rp)) else []


Rg1 = on_run("g1_h25", h03_scene(), check_fn=check_h25)
row = Rg1["rowfile"] or {}
st = row.get("s6_stitch") or {}
rs_g1 = st.get("rounds") or [{}]
check("G1. fix 4 (H25): one new check key naming no stitch index: the batch of 3 is halved ([i0] has the key, [i1, i2] "
      "none: 3 checks after the base), the bad item left out and refused, the other two signed off once and kept (U 3 -> 1)",
      not Rg1["err"] and rs_g1[0].get("checks") == 3 and rs_g1[0].get("check_isolated") == 1 and rs_g1[0].get("kept") is True
      and rs_g1[0].get("stitches_kept") == 2 and rs_g1[0].get("vias_kept") == 4 and rs_g1[0].get("u_after") == 1
      and [w for _, w in Rg1["signed"]][:2] == ["S6", "S6 stitch 1"] and row.get("unconnected") == 1
      and st.get("stitches_kept") == 2 and st.get("vias_added") == 4
      and not (bad_lines(Rg1["wd"]) & set(lines_of(os.path.join(Rg1["wd"], "opt.routes")))), (Rg1["err"], Rg1["signed"], rs_g1))
check("G1. fix 4: round 2's engine writes the refused item's copper again: it is skipped (no check, no sign-off; why "
      "'nothing new stitched')", len(rs_g1) == 2 and rs_g1[1].get("skipped_refused") == 1
      and rs_g1[1].get("why") == "nothing new stitched" and "S6 stitch 2" not in [w for _, w in Rg1["signed"]], rs_g1[1:])


def types_bad(k, have):
    """the bad item's copper in the signed file raises warning:isolated_copper (H13's kind)"""
    b_ = bad_lines(SIGN.get("wd") or "")
    return {"warning:isolated_copper": 1} if b_ and b_ <= set(have) else None


def judge_wd(j):
    def judge(wd, rp, k, time_s, where):
        SIGN["wd"] = wd
        return j(wd, rp, k, time_s, where)
    return judge


sc_g2 = h03_scene()
Rg2 = on_run("g2_groups", sc_g2, judge=judge_wd(scene_judge(sc_g2, types=types_bad)))
row = Rg2["rowfile"] or {}
st = row.get("s6_stitch") or {}
rs_g2 = st.get("rounds") or [{}]
gr = rs_g2[0].get("groups") or []
check("G2. fix 4: the batch of 3 raises a DRC type (not kept); halves on the best so far: g1 [i0] not kept (refused), "
      "g2 [i1, i2] kept (U 3 -> 1); sign-offs S6, S6 stitch 1, S6 stitch 1 g1, S6 stitch 1 g2; opt.routes = s6l_1g2.routes",
      not Rg2["err"] and [w for _, w in Rg2["signed"]][:4] == ["S6", "S6 stitch 1", "S6 stitch 1 g1", "S6 stitch 1 g2"]
      and [(g.get("items"), g.get("kept")) for g in gr] == [(1, False), (2, True)]
      and (rs_g2[0].get("batch_why") or "").startswith("drc type up: warning:isolated_copper")
      and rs_g2[0].get("kept") is True and rs_g2[0].get("stitches_kept") == 2 and row.get("unconnected") == 1
      and st.get("group_signoffs") == 2 and st.get("stitches_kept") == 2 and st.get("vias_added") == 4
      and open(os.path.join(Rg2["wd"], "opt.routes"), "rb").read() == open(os.path.join(Rg2["wd"], "s6l_1g2.routes"), "rb").read(),
      (Rg2["err"], Rg2["signed"], rs_g2))
check("G2. fix 4: the work dir holds the kept group's sign-off (out_stats signoff 3 = 'S6 stitch 1 g2'); round 2 skips the "
      "refused item", json.load(open(os.path.join(Rg2["wd"], "out_stats.json"))) == {"signoff": 3}
      and len(rs_g2) == 2 and rs_g2[1].get("skipped_refused") == 1 and rs_g2[1].get("why") == "nothing new stitched", rs_g2[1:])
sc_b3 = h03_scene()
Rb3 = on_run("b3_groups_budget", sc_b3,
             judge=judge_wd(lambda wd, rp, k, time_s, where: dict(
                 scene_judge(sc_b3, types=types_bad)(wd, rp, k, time_s, where),
                 **({"time_s": 2000.0} if k == 0 else {}), **({"t_signoff_s": 600.0} if k >= 1 else {}))))
row = Rb3["rowfile"] or {}
st = row.get("s6_stitch") or {}
r0 = (st.get("rounds") or [{}])[0]
check("B3. fix 3 + 4: the group retry spends from the same budget: room ~940 s, the batch's sign-off took 600 s, so a "
      "group's 3 x 600 + 40 does not fit: no group sign-off starts (stopped 'round 1 sign-off 1 g1'), wall-bound, the "
      "board keeps its first sign-off (U 3)",
      not Rb3["err"] and [w for _, w in Rb3["signed"]] == ["S6", "S6 stitch 1"] and r0.get("wall_bound") is True
      and (st.get("budget") or {}).get("stopped") == "round 1 sign-off 1 g1" and row.get("unconnected") == 3
      and r0.get("kept") is False and (r0.get("why") or "").startswith("no group kept"), (Rb3["err"], Rb3["signed"], st))

# ---- G3 CULPRIT (PCBR_S6_CULPRIT=1, 12-06): G2's board, KiCad's DRC writes the isolated_copper item 0.3 mm beside the
# bad item's copper (a zone uuid: no stitch copper named): the nearest stitch item is taken out, the rest signed off once
P_CUL = load_module(P.__file__, "pipeline_cul", {SW: "1", "PCBR_S6_CULPRIT": "1"})


def iso_near_bad(j):
    def judge(wd, rp, k, time_s, where):
        SIGN["wd"] = wd
        r_ = j(wd, rp, k, time_s, where)
        b_ = bad_lines(wd)
        if b_ and b_ <= set(lines_of(rp)):
            t = sorted(b_)[0].split()
            x, y = (int(t[3]), int(t[4])) if t[0] == "V" else (int(t[6]), int(t[7]))
            pth = os.path.join(wd, "drc", "drc.json")
            with open(pth, encoding="utf-8") as f:
                d = json.load(f)
            d.setdefault("violations", []).append({"type": "isolated_copper", "severity": "warning",
                                                   "description": "Isolated copper fill",
                                                   "items": [{"uuid": "zone-9", "pos": {"x": (x + 300000) / 1e6, "y": y / 1e6},
                                                              "description": "Zone [GND]"}]})
            with open(pth, "w", encoding="utf-8") as f:
                json.dump(d, f)
        return r_
    return judge


sc_g3 = h03_scene()
Rg3 = on_run("g3_culprit", sc_g3, mod=P_CUL, env={SW: "1"}, judge=iso_near_bad(scene_judge(sc_g3, types=types_bad)))
row = Rg3["rowfile"] or {}
st = row.get("s6_stitch") or {}
rs_g3 = st.get("rounds") or [{}]
check("G3. CULPRIT: the batch of 3 raises isolated_copper; the item nearest the new DRC item is taken out and the other two "
      "signed off once ('S6 stitch 1 culprit') and kept (U 3 -> 1): no group sign-off; the bad copper not in opt.routes",
      not Rg3["err"] and [w for _, w in Rg3["signed"]][:3] == ["S6", "S6 stitch 1", "S6 stitch 1 culprit"]
      and rs_g3[0].get("kept") is True and rs_g3[0].get("culprits") == 1 and rs_g3[0].get("culprit_kept") == 1
      and not rs_g3[0].get("groups") and rs_g3[0].get("stitches_kept") == 2 and row.get("unconnected") == 1
      and st.get("group_signoffs") == 0 and (st.get("first") or {}).get("unconnected") == 3
      and not (bad_lines(Rg3["wd"]) & set(lines_of(os.path.join(Rg3["wd"], "opt.routes")))), (Rg3["err"], Rg3["signed"], rs_g3))
check("G3. CULPRIT: round 2 skips the refused culprit (why 'nothing new stitched'); signature part |stitch|cul",
      len(rs_g3) == 2 and rs_g3[1].get("skipped_refused") == 1 and rs_g3[1].get("why") == "nothing new stitched"
      and P_CUL._stitch_sig() == "|stitch|cul" and P_ON._stitch_sig() == "|stitch", (rs_g3[1:], P_CUL._stitch_sig()))
d_c = os.path.join(TMP, "culprit_unit")
for sub in ("wd/drc", "bk/drc"):
    os.makedirs(os.path.join(d_c, sub), exist_ok=True)
with open(os.path.join(d_c, "wd", "out.kicad_pcb"), "w", encoding="utf-8") as f:
    f.write('(kicad_pcb\n\t(segment\n\t\t(start 1 1)\n\t\t(end 2 1)\n\t\t(width 0.2)\n\t\t(uuid "s1")\n\t)\n'
            '\t(via (at 9 9) (size 0.5) (drill 0.2) (uuid "v1"))\n)\n')
old_v = [{"type": "clearance", "severity": "error", "description": "c", "items": [{"uuid": "x", "pos": {"x": 50, "y": 50}}]}]
new_v = old_v + [{"type": "clearance", "severity": "error", "description": "c", "items": [{"uuid": "s1", "pos": {"x": 1.5, "y": 1}}]},
                 {"type": "silk_overlap", "severity": "warning", "description": "s", "items": [{"uuid": "z", "pos": {"x": 9.4, "y": 9}}]},
                 {"type": "hole_clearance", "severity": "warning", "description": "h", "items": [{"uuid": "z", "pos": {"x": 30, "y": 30}}]}]
json.dump({"violations": old_v}, open(os.path.join(d_c, "bk", "drc", "drc.json"), "w"))
json.dump({"violations": new_v}, open(os.path.join(d_c, "wd", "drc", "drc.json"), "w"))
trk = [{"item": 4, "a": [1000000, 1000000], "b": [2000000, 1000000], "width": 200000},
       {"item": 5, "a": [20000000, 1000000], "b": [21000000, 1000000], "width": 200000}]
via = [{"item": 7, "x": 9000000, "y": 9000000, "dia": 500000}]
cu_r = P_CUL._stitch_culprits(os.path.join(d_c, "wd"), os.path.join(d_c, "bk"), trk, via,
                              {"drc_route_errors": 2, "drc_by_type": {"error:clearance": 2, "warning:silk_overlap": 1, "warning:hole_clearance": 1}},
                              {"drc_route_errors": 1, "drc_by_type": {"error:clearance": 1, "warning:hole_clearance": 1}})
check("G3. CULPRIT unit: a new routing error naming a stitch segment's uuid -> its item (4); a new silk_overlap of a type "
      "that went up, naming no stitch copper -> the nearest stitch item within 5 mm (the via, 7); a new item of a type that "
      "did not go up is not read; an old item is not new; item 5 untouched", cu_r == ([4, 7], 2), cu_r)

# ---- S1 SKIPREP (PCBR_S6_SKIPREP=1, 12-06): an edge refused in an earlier round is not searched again (--skip)
def skr_scene():
    """T5's GND item (refused via-rule) and two_items' VDDQ zone-to-zone item (stitched by a track)"""
    sc = plane_scene(top_rect=(14, 14, 16, 16), pad_at=(14.3, 14.3), extra=frames)
    a = sc.island(4, 0, R(20, 20, 22, 22), "zC")
    b = sc.island(4, 0, R(22, 20, 24, 22), "zD")
    pa = sc.pad(4, 20.5, 21, 0.15, [0], "pC")
    pb = sc.pad(4, 23.5, 21, 0.15, [0], "pD")
    sc.cluster(4, [pa, a], [pb, b])
    sc.item(("zC", (21.0, 21.0), "zone", "VDDQ", "F.Cu"), ("zD", (23.0, 21.0), "zone", "VDDQ", "F.Cu"))
    return sc


def engine_sk(name, sc, skip):
    d = os.path.join(TMP, "eng", name)
    sp, dp = sc.write(d, "en")
    rp = os.path.join(d, "base.routes")
    with open(rp, "w", encoding="ascii", newline="\n") as f:
        f.write(ROUTES0)
    os.environ[S.TEST_SCENE_ENV] = sp
    try:
        return S.run(os.path.join(d, "no_board.kicad_pcb"), dp, BOARD, rp, skip=skip)[0]
    finally:
        os.environ.pop(S.TEST_SCENE_ENV, None)


rk0, _ = engine("s1_off", skr_scene())
rk1 = engine_sk("s1_on", skr_scene(), set())
gnd_ek = [x.get("ek") for x in rk1["items"] if x.get("why") == "via-rule"]
rk2 = engine_sk("s1_skip", skr_scene(), set(gnd_ek))
check("S1. SKIPREP engine: without --skip no record has 'ek' (as before); with an empty set every record gets its edge key "
      "and the result is otherwise the same; with GND's key the GND edge is refused 'skip' (not searched), VDDQ still stitched",
      not any("ek" in x for x in rk0["items"]) and len(gnd_ek) == 1 and gnd_ek[0].startswith("GND|mst|")
      and json.dumps(rk0, sort_keys=True) == json.dumps(dict(rk1, items=[{kk: v for kk, v in x.items() if kk != "ek"}
                                                                          for x in rk1["items"]]), sort_keys=True)
      and rk2["refused"] == {"skip": 1} and rk2["stitched"] == 1 and rk1["refused"] == {"via-rule": 1},
      (rk0["refused"], rk1["refused"], rk2["refused"], gnd_ek))
P_SKR = load_module(P.__file__, "pipeline_skr", {SW: "1", "PCBR_S6_SKIPREP": "1"})
Rs1 = on_run("s1_skiprep", skr_scene(), mod=P_SKR, env={SW: "1"})
row = Rs1["rowfile"] or {}
st = row.get("s6_stitch") or {}
rs_s1 = st.get("rounds") or []
sk2 = json.load(open(os.path.join(Rs1["wd"], "s6l_skip_2.json"))) if os.path.exists(os.path.join(Rs1["wd"], "s6l_skip_2.json")) else None
check("S1. SKIPREP pipeline: round 1 stitches VDDQ (kept, U 2 -> 1) and refuses GND via-rule with an empty skip list; round 2's "
      "engine gets GND's key (s6l_skip_2.json) and refuses it 'skip'; nothing stitched ends STITCH; sig |stitch|skr",
      not Rs1["err"] and len(rs_s1) == 2 and rs_s1[0].get("kept") is True and rs_s1[0].get("skip_in") == 0
      and rs_s1[0].get("refused") == {"via-rule": 1} and rs_s1[1].get("skip_in") == 1 and sk2 == gnd_ek
      and rs_s1[1].get("refused") == {"skip": 1} and rs_s1[1].get("why") == "nothing stitched" and row.get("unconnected") == 1
      and P_SKR._stitch_sig() == "|stitch|skr", (Rs1["err"], rs_s1, sk2))

# ---- VP VIP1 (PCBR_S6_VIP1=1 / --vip1, 12-06): a via inside a marked surface pad of its own net (type (i))
def vip_scene(ring=True, mark=True):
    """GND SMD pad pV (half 0.8 mm) at (15, 15) on F.Cu, marked vip1; ring: four VCC F.Cu tracks (w 0.2) round it at
    +-1.15 mm (0.25 mm from the pad: no track leaves it, no via fits beside it); a GND plane zP on In1 with a PTH pad pP
    at (15, 6) in it. The item joins pV to the plane"""
    sc = Scene()
    pv = sc.pad(1, 15, 15, 0.8, [0], "pV")
    if mark:
        sc.items[pv]["vip1"] = True
    if ring:
        c = [(13.85, 13.85), (16.15, 13.85), (16.15, 16.15), (13.85, 16.15)]
        for n in range(4):
            sc.track(2, 0, c[n], c[(n + 1) % 4], 0.2, "tR%d" % n)
    pl = sc.island(1, 1, R(2, 2, 28, 28), "zP")
    pp = sc.pad(1, 15, 6, 0.4, [0, 1, 2, 3], "pP", smd=False, hole=0.2)
    sc.keepout(R(12, 3, 18, 9), [0, 3])   # as plane_scene: only a via joins pV to the plane (no F.Cu track to pP)
    sc.cluster(1, [pv], [pp, pl])
    sc.item(("pV", (15.0, 15.0), "pad", "GND", "F.Cu"), ("zP", (2.0, 2.0), "zone", "GND", "In1.Cu"))
    return sc


def engine_vip(name, sc, vip1):
    d = os.path.join(TMP, "eng", name)
    sp, dp = sc.write(d, "en")
    rp = os.path.join(d, "base.routes")
    with open(rp, "w", encoding="ascii", newline="\n") as f:
        f.write(ROUTES0)
    os.environ[S.TEST_SCENE_ENV] = sp
    try:
        return S.run(os.path.join(d, "no_board.kicad_pcb"), dp, BOARD, rp, vip1=vip1)[0]
    finally:
        os.environ.pop(S.TEST_SCENE_ENV, None)


def js(x):
    return json.dumps(x, sort_keys=True)


rv0 = engine_vip("vp_off", vip_scene(), False)
rv0n, _ = engine("vp_off_nomark", vip_scene(mark=False))
rv1 = engine_vip("vp_on", vip_scene(), True)
v1 = (rv1["vias"] or [{}])[0]
check("VP1. VIP1 engine: a GND pad walled in by VCC copper: off, refused (no track leaves it, no via fits beside it) and "
      "the same result as a scene with no mark (no vip1 key anywhere); on, stitched with one via inside the pad by half "
      "its land (0.25 mm), no track, the via and its record flagged, vip1_pads 1 / vip1_vias 1",
      rv0["stitched"] == 0 and rv0["refused"] == {"no-path": 1} and js(rv0) == js(rv0n) and "vip1" not in js(rv0)
      and stitched_ok(rv1, 1) and len(rv1["vias"]) == 1 and not rv1["tracks"] and v1.get("vip1") is True
      and abs(v1["x"] - mm(15)) <= mm(0.55) and abs(v1["y"] - mm(15)) <= mm(0.55)
      and [x.get("vip1") for x in rv1["items"]] == [1] and rv1["vip1_pads"] == 1 and rv1["vip1_vias"] == 1,
      (rv0["refused"], rv1["refused"], rv1["vias"], rv1.get("vip1_pads"), rv1.get("vip1_vias")))
rv2 = engine_vip("vp_open", vip_scene(ring=False), True)
rv2o, _ = engine("vp_open_off", vip_scene(ring=False))
v2 = (rv2["vias"] or [{}])[0]
check("VP2. VIP1 penalty: no wall, a via beside the pad (a short track, under VIP1_PEN_MM) beats one inside it: on gives "
      "the off result but for vip1_pads 1 / vip1_vias 0 (the via outside the pad, not flagged)",
      rv2["stitched"] == 1 and len(rv2["vias"]) == 1 and "vip1" not in v2 and rv2["vip1_pads"] == 1
      and rv2["vip1_vias"] == 0 and js({k: v for k, v in rv2.items() if k not in ("vip1_pads", "vip1_vias")}) == js(rv2o)
      and max(abs(v2.get("x", 0) - mm(15)), abs(v2.get("y", 0) - mm(15))) > mm(0.8), (rv2["vias"], rv2["tracks"], rv2o["vias"]))
rv3 = engine_vip("vp_skr", skr_scene(), True)
rv3o, _ = engine("vp_skr_off", skr_scene())
check("VP3. VIP1 on, no marked pad (T5's scene + VDDQ): the off result but for vip1_pads 0 / vip1_vias 0",
      rv3["vip1_pads"] == 0 and rv3["vip1_vias"] == 0
      and js({k: v for k, v in rv3.items() if k not in ("vip1_pads", "vip1_vias")}) == js(rv3o), (rv3["refused"], rv3o["refused"]))


def check_vip(kind):
    """a `pcbr check` that names the last via of the file (V<index> in file order) against PAD1, as `kind`"""
    def fn(rp):
        vs = [x for x in lines_of(rp) if x.startswith("V ")]
        return [(kind, "V%d" % (len(vs) - 1), "PAD1", "0")] if vs else []
    return fn


P_VIP = load_module(P.__file__, "pipeline_vip", {SW: "1", "PCBR_S6_VIP1": "1"})
Rv1 = on_run("vp_pipe", vip_scene(), mod=P_VIP, env={SW: "1"}, check_fn=check_vip("via_in_pad"))
row = Rv1["rowfile"] or {}
r_v1 = ((row.get("s6_stitch") or {}).get("rounds") or [{}])[0]
check("VP4. VIP1 pipeline: the engine gets --vip1 (its vip1_pads key); `pcbr check` names the in-pad via via_in_pad: that is its grant, not a "
      "new key: kept, U 1 -> 0; the round records vip1_pads 1 / vip1_vias 1; sig |stitch|vip1",
      not Rv1["err"] and r_v1.get("kept") is True and row.get("unconnected") == 0 and r_v1.get("vip1_pads") == 1
      and r_v1.get("vip1_vias") == 1 and P_VIP._stitch_sig() == "|stitch|vip1", (Rv1["err"], r_v1, row.get("unconnected")))
Rv2 = on_run("vp_pipe_clr", vip_scene(), mod=P_VIP, env={SW: "1"}, check_fn=check_vip("clearance"))
r_v2 = ((Rv2["rowfile"] or {}).get("s6_stitch") or {}).get("rounds") or [{}]
check("VP5. VIP1 pipeline: a clearance key naming the same in-pad via is a new key: not kept (U stays 1)",
      not Rv2["err"] and not any(x.get("kept") for x in r_v2) and (Rv2["rowfile"] or {}).get("unconnected") == 1,
      (Rv2["err"], r_v2))
Rv3 = on_run("vp_pipe_beside", vip_scene(ring=False), mod=P_VIP, env={SW: "1"}, check_fn=check_vip("via_in_pad"))
r_v3 = ((Rv3["rowfile"] or {}).get("s6_stitch") or {}).get("rounds") or [{}]
check("VP6. VIP1 pipeline: a via_in_pad key naming a via the engine did not flag (beside the pad) stays a new key: not kept",
      not Rv3["err"] and not any(x.get("kept") for x in r_v3) and (Rv3["rowfile"] or {}).get("unconnected") == 1,
      (Rv3["err"], r_v3))
Rv4 = on_run("vp_pipe_off", vip_scene(), env={SW: "1"}, check_fn=check_vip("via_in_pad"))
r_v4 = ((Rv4["rowfile"] or {}).get("s6_stitch") or {}).get("rounds") or [{}]
check("VP7. VIP1 off (the pipeline as before): the walled pad is refused, nothing stitched, no vip1 key in the round",
      not Rv4["err"] and r_v4[0].get("why") == "nothing stitched" and "vip1_pads" not in r_v4[0]
      and (Rv4["rowfile"] or {}).get("unconnected") == 1, (Rv4["err"], r_v4))

# ---- F7 (fix 5, H21's case): STITCH ends with U > 0 and no routing error: the parent's old loop runs inside fix 3's
# budget; its result is kept only when _stitch_better than STITCH's
def repair_judge(sc, mk):
    """scene_judge; the sign-off 'S6 repair 1' gets mk(its numbers)'s fields"""
    j0 = scene_judge(sc)

    def judge(wd, rp, k, time_s, where):
        r_ = j0(wd, rp, k, time_s, where)
        if where.endswith("repair 1"):
            r_.update(mk(r_))
        return r_
    return judge


def old_rec(Rr):
    st_ = (Rr["rowfile"] or {}).get("s6_stitch") or {}
    return {k: st_.get(k) for k in ("old_loop", "old_loop_ran", "old_loop_kept", "old_loop_why", "old_loop_wall")}


R7a = on_run("f7_old_runs", two_items(), check_fn=check_new_fcu)
row = R7a["rowfile"] or {}
o7 = old_rec(R7a)
check("F7. fix 5 (H21): STITCH ends at U 1, no routing error: the old loop runs with the parent's gate (rep1_in.routes, "
      "'S6 repair 1'); its sign-off is not better, nothing kept: the row is STITCH's (U 1), opt.routes = s6l_1.routes",
      not R7a["err"] and opt_after(R7a) and "S6 repair 1" in [w for _, w in R7a["signed"]] and o7["old_loop"] is True
      and o7["old_loop_ran"] == 1 and o7["old_loop_kept"] is False and o7["old_loop_why"] == "no loop kept"
      and row.get("unconnected") == 1 and (o7["old_loop_wall"] or {}).get("stopped") is None
      and open(os.path.join(R7a["wd"], "opt.routes"), "rb").read() == open(os.path.join(R7a["wd"], "s6l_1.routes"), "rb").read(),
      (R7a["err"], R7a["signed"], o7))
sc7 = two_items()
R7b = on_run("f7_old_up", sc7, check_fn=check_new_fcu, judge=repair_judge(sc7, lambda r_: {
    "unconnected": 0, "c1_complete": True, "all4_pipeline": True,
    "drc_by_type": dict(r_["drc_by_type"], **{"warning:track_dangling": 1})}))
row = R7b["rowfile"] or {}
o7 = old_rec(R7b)
wd = R7b["wd"]
check("F7. fix 5: the old loop's sign-off has U 0 (its own rule keeps it) but warning:track_dangling 0 -> 1: not "
      "_stitch_better than STITCH's, so STITCH's files come back (out_stats signoff 1, opt.routes = s6l_1.routes), the "
      "row is STITCH's (U 1) with the loop's seconds in time_s and its records",
      not R7b["err"] and o7["old_loop_kept"] is False and (o7["old_loop_why"] or "").startswith("drc type up: warning:track_dangling")
      and row.get("unconnected") == 1 and json.load(open(os.path.join(wd, "out_stats.json"))) == {"signoff": 1}
      and open(os.path.join(wd, "opt.routes"), "rb").read() == open(os.path.join(wd, "s6l_1.routes"), "rb").read()
      and (row.get("s6_repair") or [{}])[0].get("unconnected") == 0 and row.get("t_repair_s") is not None
      and row.get("time_s") >= (row.get("s6_first") or {}).get("t_signoff_s", 0), (R7b["err"], o7, row.get("s6_repair")))
sc7c = two_items()
R7c = on_run("f7_old_kept", sc7c, check_fn=check_new_fcu, judge=repair_judge(sc7c, lambda r_: {
    "unconnected": 0, "c1_complete": True, "all4_pipeline": True}))
row = R7c["rowfile"] or {}
o7 = old_rec(R7c)
check("F7. fix 5: the old loop's sign-off U 0, no type higher: kept (the row U 0, opt.routes = rep1.routes, "
      "old_loop_kept True)", not R7c["err"] and o7["old_loop_kept"] is True and row.get("unconnected") == 0
      and open(os.path.join(R7c["wd"], "opt.routes"), "rb").read() == open(os.path.join(R7c["wd"], "rep1.routes"), "rb").read(),
      (R7c["err"], o7))
o7 = old_rec(Rb1)
check("B4. fix 3 + 5: B1's board (room 90 s): the old loop's first loop does not fit (its opt at its kill + a sign-off): "
      "no `pcbr opt` in S6, s6_repair [loop 1 skipped 'wall budget: ...'], old_loop_ran 0, stopped 'repair 1'",
      not opt_after(Rb1) and o7["old_loop"] is True and o7["old_loop_ran"] == 0
      and ((Rb1["rowfile"] or {}).get("s6_repair") or [{}])[0].get("skipped", "").startswith("wall budget: room")
      and (o7["old_loop_wall"] or {}).get("stopped") == "repair 1" and (o7["old_loop_why"] or "").startswith("wall budget"), o7)

# ================================================================ V22: STITCH v2.2 (A: PCBR_S6_STITCH_FALLBACK=1; B: v2.1)
print("     v2.2 cases", flush=True)
if IDENT["on"]:
    check("V22-B. B (%s=1 alone) = 379ef37's run_board with %s=1 on every pipeline case above (%d cases: %s): calls, env, "
          "stages + signatures, pipeline.json, row.json, every work-dir file (wall-clock keys, the engine's deadline, call "
          "ids and run roots normalized)" % (SW, SW, IDENT["n"], " ".join(IDENT["names"])), not IDENT["b"] and IDENT["n"] >= 17,
          IDENT["b"][:2])
    check("V22-A. A (%s=1 + %s=1) = B on the same %d cases (no sign-off fails in them; t12_fail's engine fails: V22-7) but "
          "for its S6 signature part (|stitch|fb22e): every output, the work-dir listing and files included; no fallback "
          "entered" % (SW, FBK, IDENT["n"]), not IDENT["a"] and IDENT["fb"] == [] and IDENT["n"] >= 17, (IDENT["a"][:2], IDENT["fb"]))
else:
    check("V22. 379ef37's pipeline.py (--old) is available for the B identity", False)

import ingest as IG  # noqa: E402  (the leak guard's LeakError, as _guard raises it)

# the injected KiCad step's program (commit 5: each attempt's cause chosen): argv cause-list (comma-separated; attempt k
# takes the k-th, the last repeats), a counter folder (one file per attempt started), then the files it writes. signal:
# writes them 'partial', then crashes for real (kicad_step._STANDIN's way: an access violation on Windows, status
# 0xC0000005; SIGSEGV elsewhere); exit: writes them, exits 1; no_report: exits 0 without them; timeout: sleeps past the
# step's time limit (killed). The files are the step's reports, and a command-line input file when one is given
SEQ_PROG = (
    "import os, sys, time\n"
    "seq, cnt, outs = sys.argv[1].split(','), sys.argv[2], sys.argv[3:]\n"
    "os.makedirs(cnt, exist_ok=True)\n"
    "n = len(os.listdir(cnt))\n"
    "open(os.path.join(cnt, 'try%d' % (n + 1)), 'w').close()\n"
    "cause = seq[min(n, len(seq) - 1)]\n"
    "if cause == 'timeout':\n"
    "    time.sleep(120)\n"
    "if cause in ('signal', 'exit'):\n"
    "    for p_ in outs:\n"
    "        open(p_, 'w').write('partial')\n"
    "if cause == 'signal':\n"
    "    if os.name == 'nt':\n"
    "        import ctypes\n"
    "        ctypes.WinDLL('kernel32').SetErrorMode(0x8003)\n"
    "        ctypes.c_int.from_address(0).value\n"
    "    else:\n"
    "        import signal\n"
    "        os.kill(os.getpid(), signal.SIGSEGV)\n"
    "    sys.exit(70)\n"
    "sys.exit(1 if cause == 'exit' else 0)\n")
SIG_RC = 0xC0000005 if os.name == "nt" else -11   # a crash's status as kicad_step reads it (kicad_step.is_signal)
PRE_FILES = ("out.kicad_pcb", "out_stats.json", "apply.json", "drc/drc.json", "bare.kicad_pro", "out.kicad_pro")
CLOCK_KEYS = ("time_s", "c5_time", "c5_m1", "all4_pipeline")


def proj_text(n):
    """a sign-off's project file (signoff.copy_project: the same bytes on every sign-off of a board)"""
    return "(project %s)\n" % n


def pre_judge(base, store):
    """base; every sign-off that gives a result also writes the project files (as signoff._signoff :508 / :516), and
    its row, files (PRE_FILES) and the routes file it signed are kept in store['by'][its where]; the first sign-off's
    (k 0, signed off before STITCH; its routes file S5's opt.routes) also as store row / files / routes. Read back by
    the test only"""
    def judge(wd, rp, k, time_s, where):
        r_ = base(wd, rp, k, time_s, where)
        for n in ("bare.kicad_pro", "out.kicad_pro"):
            _write(os.path.join(wd, n), proj_text(n))
        cap = {"row": json.loads(json.dumps(r_)), "files": {n: open(os.path.join(wd, *n.split("/")), "rb").read() for n in PRE_FILES},
               "routes": open(rp, "rb").read()}
        store.setdefault("by", {})[where] = cap
        if k == 0:
            store.update(row=cap["row"], files=cap["files"], routes=cap["routes"])
        return r_
    return judge


def fail_judge(base, at, kind="kicad", cause="exit", no_rerun=(), touch=False, exc=None):
    """base, but the sign-off labelled `at` (a label, or a tuple of labels) fails. kind 'kicad': what signoff._signoff
    does up to its apply step (apply.json and bare.kicad_pro written, :502-508; the project file's bytes as on every
    sign-off), then the KiCad step 'apply' through kicad_step.run on SEQ_PROG, attempt k with the k-th cause of `cause`
    ('exit': partial reports and status 1 on every attempt; 'signal': a real crash each; 'signal,signal,exit' a mix;
    the counter folder <run root>\\_seq\\<label>_<step>): KicadStepError after its last attempt with its real records,
    raised as signoff.signoff raises it (.kicad_steps, .signoff_where); `no_rerun`: kicad_step.run's (a status that
    stops the step: stop_cause no_rerun); touch: the program also writes a command-line input file
    (<run root>\\_seq\\<label>_input.txt, there before the step): stop_cause input_changed after attempt 1; a
    'timeout' in `cause`: the step's time limit 2 s (else 60). 'drc': the apply passes (base's files: out.kicad_pcb,
    out_stats.json, apply.json, drc\\drc.json; the project files), then the DRC step as evaluate.run_drc runs it
    (kicad_step.run('drc', reports drc\\drc.json, watch drc\\ and the board's folder; harness evaluate.py:215-221) on
    SEQ_PROG with `cause`: its evidence drc\\kicad_fail\\drc_try<k>, drc_replay.json. 'raise': the apply's files as
    'kicad', then exc(where) raised (a KicadStepError built as kicad_step / evaluate.py:634 build it: ks_error,
    inner_reraise). 'runstop': KicadRunStop('env_refused'); 'pin': signoff.PinError; 'py': a ValueError of our own
    sign-off code (no KiCad step failed)"""
    ats = at if isinstance(at, tuple) else (at,)

    def seq_cmd(wd, where, step, outs):
        root = os.path.dirname(os.path.dirname(wd))
        lab = where.replace(" ", "_")
        cmd = [sys.executable, "-c", SEQ_PROG, cause, os.path.join(root, "_seq", "%s_%s" % (lab, step))] + list(outs)
        if touch:
            inp = os.path.join(root, "_seq", "%s_input.txt" % lab)
            os.makedirs(os.path.dirname(inp), exist_ok=True)
            _write(inp, "input")
            cmd.append(inp)
        return cmd

    tmo = 2 if "timeout" in cause.split(",") else 60

    def judge(wd, rp, k, time_s, where):
        if where not in ats:
            return base(wd, rp, k, time_s, where)
        if kind == "runstop":
            raise kicad_step.KicadRunStop("env_refused", "test: kicad_env refused (injected)", "apply", where)
        with kicad_step.context(where, log=os.path.join(wd, "kicad_steps.jsonl")) as steps:
            try:
                if kind == "pin":
                    raise SG.PinError("test: pinned file ref/ref_stats.json missing (injected)")
                if kind == "py":
                    raise ValueError("test: our own sign-off code failed (injected)")
                if kind == "drc":
                    base(wd, rp, k, time_s, where)
                    for n in ("bare.kicad_pro", "out.kicad_pro"):
                        _write(os.path.join(wd, n), proj_text(n))
                    dj = os.path.join(wd, "drc", "drc.json")
                    kicad_step.run("drc", seq_cmd(wd, where, "drc", [dj]), reports=(dj,), watch=(os.path.join(wd, "drc"), wd),
                                   timeout=tmo, no_rerun=no_rerun)
                    raise AssertionError("the injected drc step passed")
                _write(os.path.join(wd, "apply.json"), json.dumps({"signoff": k, "failing": where}))
                _write(os.path.join(wd, "bare.kicad_pro"), proj_text("bare.kicad_pro"))
                if kind == "raise":
                    raise exc(where)
                op, os_ = os.path.join(wd, "out.kicad_pcb"), os.path.join(wd, "out_stats.json")
                kicad_step.run("apply", seq_cmd(wd, where, "apply", [op, os_]), reports=(op, os_), watch=(wd,), timeout=tmo,
                               no_rerun=no_rerun)
            except Exception as e:
                e.kicad_steps, e.signoff_where = list(steps), where
                raise
        raise AssertionError("the injected apply step passed")
    return judge


def ks_attempt(k, cause, stop=None):
    """an attempt record as kicad_step.attempt_record writes it (status: SIG_RC for signal, 1 exit, 0 no_report, null
    on a timeout)"""
    a = {"try": k, "rc": {"signal": SIG_RC, "exit": 1, "no_report": 0, "timeout": None}[cause], "timeout": cause == "timeout",
         "s": 0.1, "report": False, "cause": cause, "err": ""}
    if stop:
        a["stop_cause"] = stop
    return a


def ks_record(step, where, causes, stop, tries=True, rcs=None):
    """a step record as kicad_step.run builds it (:1395): one attempt per cause, the last with stop_cause `stop`;
    tries=False: the key left out; rcs: the attempts' statuses instead of ks_attempt's (commit 6: a POSIX or Windows
    status on any OS)"""
    rec = {"step": step, "where": where, "call_id": "0" * 32, "ok": False, "failed_s": 0.3}
    if tries:
        rec["tries"] = [ks_attempt(i + 1, c, stop if i == len(causes) - 1 else None) for i, c in enumerate(causes)]
        for t, rc in zip(rec["tries"], rcs or ()):
            t["rc"] = rc
    return rec


def ks_error(causes, stop, step="apply", tries=True, rcs=None):
    """-> exc(where): a KicadStepError as kicad_step.run raises it (:1486-1491) on ks_record's record"""
    def exc(where):
        r_ = ks_record(step, where, causes, stop, tries, rcs)
        t_ = r_.get("tries") or []
        return kicad_step.KicadStepError("KiCad step %s (%s) failed after %d attempt(s): rcs %s, causes %s: (built) " % (
            step, where, len(t_), [t["rc"] for t in t_], [t["cause"] for t in t_]), r_, "kicad-python")
    return exc


def inner_reraise(causes, stop, earlier=None):
    """-> exc(where): an inner step's re-raise as harness evaluate.py:625-637 builds it: the outer step fab_floor (one
    attempt, status 76 = FAB_FLOOR_STEP_FAILED_RC, no_rerun) whose inner step fab_drc failed after its last attempt:
    .record = fab_drc's record (as read back from <out>.kicad_fail.json; causes / stop), .fail over fab_drc's records in
    .inner (:635), .inner = the outer's inner records (an earlier run of fab_drc first when `earlier` = (causes, stop)),
    raised from the outer's error"""
    def exc(where):
        o_ = ks_record("fab_floor", where, ["exit"], "no_rerun")
        o_["tries"][0]["rc"] = 76
        e = kicad_step.KicadStepError("KiCad step fab_floor (%s) failed after 1 attempt(s): rcs [76], causes ['exit']: (built) "
                                      % where, o_, "kicad-python")
        last = ks_record("fab_drc", where, causes, stop)
        e.inner = ([ks_record("fab_drc", where, earlier[0], earlier[1])] if earlier else []) + [json.loads(json.dumps(last))]
        rec = json.loads(json.dumps(last))
        ex = kicad_step.KicadStepError("%s (inner step: %s)" % (e, rec.get("step")), rec, "kicad-cli")
        ex.fail = kicad_step.fail_records([r for r in e.inner if r.get("step") == rec.get("step")] or [rec], "kicad-cli")
        ex.inner = e.inner
        ex.__cause__ = e
        return ex
    return exc


def v22_run(name, sc, mk_judge, check_fn=None):
    """one injected case three times: 379ef37's pipeline (=1), B (=1), A (=1 + FALLBACK=1) -> [Ro, Rb, Ra], each with
    its judge's store (see pre_judge); a KicadRunStop out of run_board is `stop`. Each run has its own scene file under
    its run root (a judge may spoil it: V22-8)"""
    out = []
    for tag, mod, env in (("o", OLD_ON, {SW: "1"}), ("b", P_ON, {SW: "1"}), ("a", P_FB, {SW: "1", FBK: "1"})):
        store = {}
        nm = "v22%s_%s" % (tag, name)
        sp, _ = sc.write(os.path.join(TMP, nm, "scene"))
        try:
            R_ = run(mod, nm, BOARD, env=env, judge=mk_judge(store), scene=sp, check_fn=check_fn)
        except kicad_step.KicadRunStop as e:
            R_ = {"stop": e, "wd": os.path.join(TMP, nm, "boards", "b"), "err": None}
        R_["store"] = store
        out.append(R_)
    return out


def fb_of(R_):
    return ((R_.get("rowfile") or {}).get("s6_stitch") or {}).get("fallback")


def a_restored(R_, best="S6"):
    """the work dir's sign-off files are sign-off `best`'s bytes as that sign-off wrote them (out.kicad_pcb,
    out_stats.json, apply.json, drc\\drc.json, bare / out .kicad_pro; now, and in s6_prerep, the copy run_board takes
    right after STITCH, before the old loop); opt.routes = the routes file `best` signed; opt_s6pre.routes = S5's
    (none when `best` is the first sign-off 'S6'); no snapshot s6_prestitch (d486232's)"""
    wd, st_ = R_["wd"], R_["store"]
    b_ = (st_.get("by") or {}).get(best)
    if not b_ or not st_.get("routes"):
        return False
    rb = lambda *a: open(os.path.join(*a), "rb").read() if os.path.exists(os.path.join(*a)) else None  # noqa: E731
    now = all(rb(wd, *n.split("/")) == b for n, b in b_["files"].items())
    rep = all(rb(wd, "s6_prerep", *n.split("/")) == b for n, b in b_["files"].items() if not n.endswith(".kicad_pro"))
    pre = rb(wd, "opt_s6pre.routes") is None if best == "S6" else rb(wd, "opt_s6pre.routes") == st_["routes"]
    return (now and rep and pre and rb(wd, "opt.routes") == b_["routes"] and rb(wd, "s6_prerep", "opt.routes") == b_["routes"]
            and not os.path.exists(os.path.join(wd, "s6_prestitch")))


def a_row_best(R_, best="S6"):
    """the row is sign-off `best`'s: every key of that sign-off's row equal, but the clock's (time_s and what C5 /
    all4 read)"""
    row_, b_ = R_["rowfile"] or {}, ((R_["store"].get("by") or {}).get(best) or {}).get("row") or {}
    return bool(b_) and all(row_.get(k) == v for k, v in b_.items() if k not in CLOCK_KEYS)


def a_clock(R_, n_sign):
    """time_s = the first sign-off's + STITCH's seconds + the old loop's (stitch_loop's end, as v2.1); S6's stage
    seconds hold STITCH's; t_stitch_det_s = n_sign started sign-offs at S6's nominal seconds, inside t_det_s"""
    row_, first_ = R_["rowfile"] or {}, R_["store"].get("row") or {}
    st_ = row_.get("s6_stitch") or {}
    t = (first_.get("time_s") or 0) + (st_.get("t_stitch_s") or 0) + (row_.get("t_repair_s") or 0)
    noms = set(P.S6_NOM.values())
    return (abs((row_.get("time_s") or 0) - t) <= 0.03 and (s6(R_).get("s") or 0) >= (st_.get("t_stitch_s") or 0) - 0.01
            and any(abs((row_.get("t_stitch_det_s") or -1) - n_sign * n) < 1e-6 for n in noms)
            and (row_.get("t_det_s") or 0) >= (row_.get("t_stitch_det_s") or 0))


def failed_steps(R_, where):
    return [r_ for r_ in ((R_.get("rowfile") or {}).get("kicad_steps") or []) if r_.get("step") == "apply" and r_.get("where") == where]


def b_fail_row(Ro, Rb):
    """B (v2.1): the failure row of a STITCH sign-off's exception (ruling 5), and B = 379ef37 on every output"""
    return (Rb["rowfile"] or {}).get("error", "").startswith("signoff failed: KicadStepError") and not diffs_on(Ro, Rb)


def rounds_of(R_):
    return ((R_["rowfile"] or {}).get("s6_stitch") or {}).get("rounds") or [{}]


FILES4 = ["out.kicad_pcb", "out_stats.json", "apply.json", "drc\\"]

# ---- V22-1 the round's sign-off (H03: apply@S6 stitch 1 crashing on all its attempts); nothing kept yet: the first
# sign-off (commit 5: the injected attempts crash, cause signal; they exited 1 before)
sc1 = plane_scene()
Ro1, Rb1v, Ra1 = v22_run("round", sc1, lambda s_: pre_judge(fail_judge(scene_judge(sc1), "S6 stitch 1", cause="signal"), s_))
f1, st1, row1 = fb_of(Ra1) or {}, (Ra1["rowfile"] or {}).get("s6_stitch") or {}, Ra1["rowfile"] or {}
fs1 = failed_steps(Ra1, "S6 stitch 1")
d1 = f1.get("dropped") or {}
check("V22-1. A: the round's sign-off fails (KiCad step apply, 3 attempts, each a crash): no exception, no failure row; nothing kept "
      "yet: the row is the first sign-off's (U 1)", not Ra1["err"] and not row1.get("error") and row1.get("unconnected") == 1
      and a_row_best(Ra1, "S6"), (Ra1["err"], row1.get("error"), f1))
check("V22-1. A: the work dir's sign-off files (out.kicad_pcb, out_stats.json, apply.json, drc\\drc.json, bare / out "
      ".kicad_pro) are the first sign-off's bytes, opt.routes S5's, no opt_s6pre.routes", a_restored(Ra1, "S6"))
check("V22-1. A: the record's fallback (row s6_stitch = stages.json S6.stitch), a read-out column's fields: name "
      "'apply@S6 stitch 1', round 1, step sign-off, kind round, where 'S6 stitch 1', rcs 3 x the crash status, cause "
      "signal, 3 tries, causes 3 x signal, stop_cause tries_used, "
      "process, KicadStepError and its text cut to 300, failed_step_s; restored: the first sign-off ('S6', its 4 files "
      "from s6_best, routes opt.routes); dropped: round 1's batch (1 stitch, 1 via); the round's why",
      f1.get("name") == "apply@S6 stitch 1" and f1.get("round") == 1 and f1.get("step") == "sign-off" and f1.get("kind") == "round"
      and f1.get("where") == "S6 stitch 1" and f1.get("rcs") == [SIG_RC] * 3 and f1.get("cause") == "signal" and f1.get("tries") == 3
      and f1.get("causes") == ["signal"] * 3 and f1.get("stop_cause") == "tries_used"
      and f1.get("process") == "kicad-python" and f1.get("error_type") == "KicadStepError"
      and (f1.get("error") or "").startswith("KicadStepError: KiCad step apply (S6 stitch 1) failed after 3")
      and len(f1.get("error") or "") <= 300 and isinstance(f1.get("failed_step_s"), (int, float)) and f1.get("restored_from") == "s6_best"
      and f1.get("restored") == {"signoff": "S6", "from": "first", "files": FILES4, "routes": "opt.routes"}
      and f1.get("to") == "the best sign-off so far: first (S6)" and "evidence" in f1 and f1.get("evidence") is None
      and d1.get("round") == 1 and d1.get("batch") == 1 and d1.get("stitches") == 1 and len(d1.get("items") or []) == 1
      and d1.get("tracks") == 0 and d1.get("vias") == 1
      and (s6(Ra1).get("stitch") or {}).get("fallback") == f1
      and (rounds_of(Ra1)[0].get("why") or "").startswith("fallback: apply@S6 stitch 1 failed (KicadStepError)")
      and rounds_of(Ra1)[0].get("fallback") is True and rounds_of(Ra1)[0].get("kept") is False
      and st1.get("stitches_kept") == 0 and st1.get("u_last") == 1, f1)
check("V22-1. A: the failed step stays visible: its record in the row's kicad_steps (apply, where 'S6 stitch 1', not ok, "
      "3 attempts, each cause signal) and t_kicad_failed_s > 0; S6's signature part |stitch|fb22e",
      len(fs1) == 1 and fs1[0].get("ok") is False and [t.get("cause") for t in fs1[0].get("tries") or []] == ["signal"] * 3
      and (row1.get("t_kicad_failed_s") or 0) > 0
      and "|stitch|fb22e" in (s6(Ra1).get("sig") or ""), (fs1, s6(Ra1).get("sig")))
check("V22-1. A: the clock: time_s = the first sign-off's + t_stitch_s + the old loop's, S6's stage seconds hold "
      "t_stitch_s, the failed sign-off on the deterministic clock (t_stitch_det_s = one S6_NOM)",
      a_clock(Ra1, 1), (row1.get("time_s"), st1.get("t_stitch_s"), row1.get("t_repair_s"), row1.get("t_stitch_det_s"), s6(Ra1).get("s")))
check("V22-1. A: then as when a round is not kept and the loop stops: fix 5's old loop with the parent's gate ('S6 repair "
      "1', old_loop True, its own budget record)", "S6 repair 1" in [w for _, w in Ra1["signed"]] and st1.get("old_loop") is True
      and st1.get("old_loop_ran") == 1 and isinstance(st1.get("old_loop_wall"), dict), (Ra1["signed"], st1.get("old_loop_why")))
check("V22-1. B (v2.1): the same failure is the failure row (ruling 5): 'signoff failed: KicadStepError', fail = apply "
      "at 'S6 stitch 1'; B = 379ef37 on it (every output, as V22-B)",
      b_fail_row(Ro1, Rb1v) and ((Rb1v["rowfile"] or {}).get("fail") or {}).get("step") == "apply"
      and ((Rb1v["rowfile"] or {}).get("fail") or {}).get("where") == "S6 stitch 1", (diffs_on(Ro1, Rb1v), (Rb1v["rowfile"] or {}).get("error")))

# ---- V22-2 a group sign-off, no group kept before (G2's board: the batch raises a DRC type; its first half's sign-off fails)
sc2 = h03_scene()
Ro2, Rb2v, Ra2 = v22_run("group", sc2, lambda s_: pre_judge(judge_wd(fail_judge(scene_judge(sc2, types=types_bad), "S6 stitch 1 g1",
                                                                                  cause="signal")), s_))
f2, r2 = fb_of(Ra2) or {}, rounds_of(Ra2)[0]
check("V22-2. A: the first group's sign-off fails ('S6 stitch 1 g1'), nothing kept before: no failure row, the row and "
      "files the first sign-off's (U 3), opt.routes S5's; fallback round 1, kind group, 'apply@S6 stitch 1 g1', restored "
      "first, dropped round 1's batch (3 stitches); the group's record names it; 2 started sign-offs on the clock; B: the "
      "failure row, = 379ef37",
      not Ra2["err"] and not (Ra2["rowfile"] or {}).get("error") and (Ra2["rowfile"] or {}).get("unconnected") == 3
      and a_row_best(Ra2, "S6") and a_restored(Ra2, "S6") and f2.get("round") == 1 and f2.get("where") == "S6 stitch 1 g1"
      and f2.get("kind") == "group" and f2.get("name") == "apply@S6 stitch 1 g1" and f2.get("rcs") == [SIG_RC] * 3
      and (f2.get("restored") or {}).get("from") == "first" and (f2.get("dropped") or {}).get("batch") == 3
      and (f2.get("dropped") or {}).get("stitches") == 3 and r2.get("kept") is False
      and [(g.get("tag"), g.get("kept"), (g.get("why") or "")[:9]) for g in r2.get("groups") or []] == [("1 g1", False, "fallback:")]
      and [w for _, w in Ra2["signed"]][:3] == ["S6", "S6 stitch 1", "S6 stitch 1 g1"] and a_clock(Ra2, 2) and b_fail_row(Ro2, Rb2v),
      (Ra2["err"], f2, Ra2["signed"], r2, diffs_on(Ro2, Rb2v)))


# ---- V22-2b a group kept, then the next group's sign-off fails: the kept group stays (h03's board, the batch of 3 raises
# a DRC type only all together: g1 [i0] kept, U 3 -> 2; g2 [i1, i2]'s sign-off fails)
def types_full(k, have):
    """every round-1 stitch item's copper in the signed file raises warning:isolated_copper"""
    sl = [v[0] if isinstance(v, tuple) else v for v in stitch_lines(SIGN.get("wd") or "").values()]
    return {"warning:isolated_copper": 1} if len(sl) >= 2 and all(set(x) <= set(have) for x in sl) else None


sc2b = h03_scene()
Ro2b, Rb2b, Ra2b = v22_run("group2", sc2b, lambda s_: pre_judge(judge_wd(fail_judge(scene_judge(sc2b, types=types_full), "S6 stitch 1 g2",
                                                                                     cause="signal")), s_))
f2b, r2b, st2b = fb_of(Ra2b) or {}, rounds_of(Ra2b)[0], (Ra2b["rowfile"] or {}).get("s6_stitch") or {}
check("V22-2b. A: g1 kept (U 3 -> 2), then g2's sign-off fails: the best so far is g1's: the row 'S6 stitch 1 g1''s "
      "(U 2), its files byte for byte, opt.routes = s6l_1g1.routes (the routes it signed), S5's in opt_s6pre.routes",
      not Ra2b["err"] and not (Ra2b["rowfile"] or {}).get("error") and (Ra2b["rowfile"] or {}).get("unconnected") == 2
      and a_row_best(Ra2b, "S6 stitch 1 g1") and a_restored(Ra2b, "S6 stitch 1 g1")
      and [w for _, w in Ra2b["signed"]][:4] == ["S6", "S6 stitch 1", "S6 stitch 1 g1", "S6 stitch 1 g2"],
      (Ra2b["err"], Ra2b["signed"], f2b))
check("V22-2b. A: the record: fallback 'apply@S6 stitch 1 g2' (round 1, kind group), restored g1 ('S6 stitch 1 g1', "
      "round 1, s6l_1g1.routes), dropped the batch's 2 items not kept; round 1 kept 1 stitch, groups g1 kept / g2 the "
      "fallback; totals 1 kept, u_last 2; 3 started sign-offs on the clock; B: the failure row, = 379ef37",
      f2b.get("name") == "apply@S6 stitch 1 g2" and f2b.get("round") == 1 and f2b.get("kind") == "group"
      and f2b.get("restored") == {"signoff": "S6 stitch 1 g1", "from": "round 1", "files": FILES4, "routes": "s6l_1g1.routes"}
      and (f2b.get("dropped") or {}).get("batch") == 3 and (f2b.get("dropped") or {}).get("stitches") == 2
      and r2b.get("kept") is True and r2b.get("stitches_kept") == 1 and r2b.get("fallback") is True
      and [(g.get("tag"), g.get("kept")) for g in r2b.get("groups") or []] == [("1 g1", True), ("1 g2", False)]
      and st2b.get("stitches_kept") == 1 and st2b.get("u_last") == 2 and a_clock(Ra2b, 3) and b_fail_row(Ro2b, Rb2b),
      (f2b, r2b, diffs_on(Ro2b, Rb2b)))

# ---- V22-3 a clean sign-off (F5's board: the VDDQ stub taken out, the clean-up's sign-off fails); nothing kept yet
sc3 = two_items()
Ro3, Rb3v, Ra3 = v22_run("clean", sc3, lambda s_: pre_judge(fail_judge(scene_judge(sc3, dangle=dangle_vddq), "S6 stitch 1 clean",
                                                                        cause="signal"), s_))
f3 = fb_of(Ra3) or {}
check("V22-3. A: a clean sign-off fails ('S6 stitch 1 clean'): no failure row, the row and files the first sign-off's "
      "(U 2; the round's first sign-off, not kept yet, is not the best), opt.routes S5's; fallback kind clean, restored "
      "first, dropped the batch (2 stitches); 2 started sign-offs on the clock; B: the failure row, = 379ef37",
      not Ra3["err"] and not (Ra3["rowfile"] or {}).get("error") and (Ra3["rowfile"] or {}).get("unconnected") == 2
      and a_row_best(Ra3, "S6") and a_restored(Ra3, "S6") and f3.get("round") == 1 and f3.get("where") == "S6 stitch 1 clean"
      and f3.get("kind") == "clean" and f3.get("name") == "apply@S6 stitch 1 clean" and (f3.get("restored") or {}).get("from") == "first"
      and (f3.get("dropped") or {}).get("batch") == 2 and (f3.get("dropped") or {}).get("stitches") == 2
      and a_clock(Ra3, 2) and b_fail_row(Ro3, Rb3v), (Ra3["err"], f3, Ra3["signed"], diffs_on(Ro3, Rb3v)))

# ---- V22-4 the director's case: round 2's sign-off fails after round 1 was kept (F5's board: round 1 keeps the GND via,
# U 2 -> 1); the board keeps round 1's result
sc4 = two_items()
Ro4, Rb4v, Ra4 = v22_run("round2", sc4, lambda s_: pre_judge(fail_judge(scene_judge(sc4, dangle=dangle_vddq), "S6 stitch 2",
                                                                         cause="signal"), s_))
f4, st4, rs4 = fb_of(Ra4) or {}, (Ra4["rowfile"] or {}).get("s6_stitch") or {}, rounds_of(Ra4)
check("V22-4. A: round 2's sign-off fails after round 1 was kept (U 2 -> 1): the board keeps round 1's result: the row "
      "round 1's kept sign-off's ('S6 stitch 1 clean', U 1), its files byte for byte, opt.routes = s6l_1c1.routes (the "
      "routes it signed, the GND via in), S5's in opt_s6pre.routes",
      not Ra4["err"] and not (Ra4["rowfile"] or {}).get("error") and (Ra4["rowfile"] or {}).get("unconnected") == 1
      and a_row_best(Ra4, "S6 stitch 1 clean") and a_restored(Ra4, "S6 stitch 1 clean")
      and [w for _, w in Ra4["signed"]][:4] == ["S6", "S6 stitch 1", "S6 stitch 1 clean", "S6 stitch 2"], (Ra4["err"], Ra4["signed"], f4))
check("V22-4. A: the record: fallback 'apply@S6 stitch 2' (round 2, kind round), restored round 1 ('S6 stitch 1 clean', "
      "s6l_1c1.routes), dropped round 2's batch only; round 1 kept (1 stitch, 1 via), round 2 the fallback; totals 1 "
      "kept, 1 via, u_last 1; 3 started sign-offs on the clock",
      f4.get("round") == 2 and f4.get("where") == "S6 stitch 2" and f4.get("name") == "apply@S6 stitch 2" and f4.get("kind") == "round"
      and f4.get("restored") == {"signoff": "S6 stitch 1 clean", "from": "round 1", "files": FILES4, "routes": "s6l_1c1.routes"}
      and (f4.get("dropped") or {}).get("round") == 2 and (f4.get("dropped") or {}).get("batch", 0) >= 1
      and (f4.get("dropped") or {}).get("stitches") == (f4.get("dropped") or {}).get("batch")
      and len(rs4) == 2 and rs4[0].get("kept") is True and rs4[0].get("stitches_kept") == 1 and "dropped" not in rs4[0]
      and rs4[1].get("fallback") is True and rs4[1].get("kept") is False
      and st4.get("stitches_kept") == 1 and st4.get("vias_added") == 1 and st4.get("u_last") == 1 and a_clock(Ra4, 3), (f4, rs4))
check("V22-4. B: the failure row (ruling 5), = 379ef37", b_fail_row(Ro4, Rb4v), diffs_on(Ro4, Rb4v))


# ---- V22-5 `pcbr check` failing: A = B (v2.1) = 379ef37
def check_raises(exc):
    def fn(rp):
        if os.path.basename(rp).startswith("s6l_"):
            raise exc
        return []
    return fn


def a_eq_b(Rb, Ra):
    return not diffs_on(Rb, Ra, a_side=True) and fb_of(Ra) is None


sc5 = plane_scene()
Ro5, Rb5v, Ra5 = v22_run("check", sc5, lambda s_: pre_judge(scene_judge(sc5), s_), check_fn=check_raises(OSError("test: pcbr not started (injected)")))
check("V22-5. a `pcbr check` raising (OSError) in round 1: v2.1's handling in A: the failure row 'stitch loop failed: "
      "OSError' (v2.1 lets a check's exception end the board), no fallback; A = B but for the signature part; B = 379ef37",
      (Ra5["rowfile"] or {}).get("error", "").startswith("stitch loop failed: OSError") and a_eq_b(Rb5v, Ra5) and not diffs_on(Ro5, Rb5v),
      ((Ra5["rowfile"] or {}).get("error"), diffs_on(Rb5v, Ra5, a_side=True), diffs_on(Ro5, Rb5v)))
sc5b = plane_scene()
Ro5b, Rb5b, Ra5b = v22_run("check_rc", sc5b, lambda s_: pre_judge(scene_judge(sc5b), s_),
                           check_fn=lambda rp: "rc3" if os.path.basename(rp).startswith("s6l_") else [])
check("V22-5. a `pcbr check` failing without an exception (rc 3, no report): v2.1's handling in A: no failure row, the "
      "round's why 'check failed', STITCH stops with the best so far (the first sign-off, U 1), no fallback; A = B but for "
      "the signature part; B = 379ef37",
      not (Ra5b["rowfile"] or {}).get("error") and rounds_of(Ra5b)[0].get("why") == "check failed"
      and (Ra5b["rowfile"] or {}).get("unconnected") == 1 and a_eq_b(Rb5b, Ra5b) and not diffs_on(Ro5b, Rb5b),
      (rounds_of(Ra5b)[0].get("why"), diffs_on(Rb5b, Ra5b, a_side=True), diffs_on(Ro5b, Rb5b)))

# ---- V22-6 the guards still end the board: KicadRunStop (a stop: no row), LeakError of a check, PinError of a sign-off
sc6 = plane_scene()
Ro6, Rb6v, Ra6 = v22_run("runstop", sc6, lambda s_: pre_judge(fail_judge(scene_judge(sc6), "S6 stitch 1", "runstop"), s_))
check("V22-6. KicadRunStop from a stitch sign-off propagates out of run_board in A as in B and 379ef37 (no row.json)",
      all(isinstance(R_.get("stop"), kicad_step.KicadRunStop) and R_["stop"].cause == "env_refused"
          and not os.path.exists(os.path.join(R_["wd"], "row.json")) for R_ in (Ro6, Rb6v, Ra6)),
      [(type(R_.get("stop")).__name__, R_.get("err")) for R_ in (Ro6, Rb6v, Ra6)])
sc7 = plane_scene()
Ro7, Rb7v, Ra7 = v22_run("leak", sc7, lambda s_: pre_judge(scene_judge(sc7), s_), check_fn=check_raises(IG.LeakError("test: argv names a judge file (injected)")))
sc8 = plane_scene()
Ro8, Rb8v, Ra8 = v22_run("pin", sc8, lambda s_: pre_judge(fail_judge(scene_judge(sc8), "S6 stitch 1", "pin"), s_))
check("V22-6. LeakError of a `pcbr check` and PinError of a stitch sign-off: no fallback in A, the failure row as in B "
      "('stitch loop failed: LeakError', 'signoff failed: PinError'); A = B but for the signature part; B = 379ef37",
      (Ra7["rowfile"] or {}).get("error", "").startswith("stitch loop failed: LeakError") and a_eq_b(Rb7v, Ra7)
      and (Ra8["rowfile"] or {}).get("error", "").startswith("signoff failed: PinError") and a_eq_b(Rb8v, Ra8)
      and not diffs_on(Ro7, Rb7v) and not diffs_on(Ro8, Rb8v),
      ((Ra7["rowfile"] or {}).get("error"), (Ra8["rowfile"] or {}).get("error"), diffs_on(Rb7v, Ra7, a_side=True), diffs_on(Rb8v, Ra8, a_side=True)))

# ---- V22-7 the engine failing in round 1 (T12's case through on_run): A = B
row7a, row7b = IDENT["runs"].get("t12_fail") or ({}, {})
r7 = (((row7a or {}).get("s6_stitch") or {}).get("rounds") or [{}])[0]
check("V22-7. the engine failing in round 1 (T12's case, 3 attempts): v2.1's handling in A: STITCH stops, the board keeps "
      "the first sign-off (U 1, no failure row, the round's why 'engine failed' and its error kept), no fallback; A = B "
      "on every output (case t12_fail of V22-A)", "t12_fail" in IDENT["names"] and "t12_fail" not in [x[0] for x in IDENT["a"]]
      and ((row7a or {}).get("s6_stitch") or {}).get("fallback", "none") == "none" and r7.get("why") == "engine failed"
      and (r7.get("engine_error") or "").startswith("KicadStepError") and (row7a or {}).get("unconnected") == 1
      and not (row7a or {}).get("error") and (row7b or {}).get("unconnected") == 1, (r7, (row7a or {}).get("error")))


# ---- V22-8 the engine failing in round 2 after round 1 was kept (F5's board; the scene spoiled after round 1): A = B
def spoil_after(base, at):
    """base; after the sign-off labelled `at`, the engine's scene file is no longer JSON (its next run fails)"""
    def judge(wd, rp, k, time_s, where):
        r_ = base(wd, rp, k, time_s, where)
        if where == at and SCENE["path"]:
            with open(SCENE["path"], "w", encoding="utf-8") as f:
                f.write("not a scene\n")
        return r_
    return judge


sc8e = two_items()
Ro8e, Rb8e, Ra8e = v22_run("engine2", sc8e, lambda s_: pre_judge(spoil_after(scene_judge(sc8e, dangle=dangle_vddq), "S6 stitch 1 clean"), s_))
r8a = rounds_of(Ra8e) + [{}]
check("V22-8. the engine failing in round 2 after round 1 was kept: v2.1's handling in A: round 1 kept (U 1, the row and "
      "files round 1's kept sign-off's, opt.routes s6l_1c1.routes), round 2's why 'engine failed', no failure row, no "
      "fallback; A = B but for the signature part; B = 379ef37",
      not (Ra8e["rowfile"] or {}).get("error") and (Ra8e["rowfile"] or {}).get("unconnected") == 1
      and a_row_best(Ra8e, "S6 stitch 1 clean") and a_restored(Ra8e, "S6 stitch 1 clean")
      and r8a[0].get("kept") is True and r8a[1].get("why") == "engine failed" and a_eq_b(Rb8e, Ra8e) and not diffs_on(Ro8e, Rb8e),
      ([r.get("why") for r in r8a], diffs_on(Rb8e, Ra8e, a_side=True), diffs_on(Ro8e, Rb8e)))

# ---- V22-9 (review 乙-1, test a) the round's sign-off fails at its DRC step (the apply passed): the fallback holds, drc\
# is the first sign-off's again, and the DRC step's own evidence survives (moved to kicad_fail\fallback_1_drc)
sc9 = plane_scene()
Ro9, Rb9, Ra9 = v22_run("drc", sc9, lambda s_: pre_judge(fail_judge(scene_judge(sc9), "S6 stitch 1", "drc", cause="signal"), s_))
f9 = fb_of(Ra9) or {}
ev9 = os.path.join(Ra9["wd"], "kicad_fail", "fallback_1_drc")
fs9 = [r_ for r_ in ((Ra9["rowfile"] or {}).get("kicad_steps") or []) if r_.get("step") == "drc" and r_.get("where") == "S6 stitch 1"]
check("V22-9. A: the round's sign-off fails at its DRC step (3 attempts, each a crash; the apply passed): no failure "
      "row, the row the first sign-off's (U 1), its files byte for byte, drc\\drc.json included (the DRC step wrote a "
      "partial one); fallback 'drc@S6 stitch 1', rcs 3 x the crash status, 3 tries, causes 3 x signal, stop_cause "
      "tries_used, KicadStepError; the drc record in kicad_steps, not ok",
      not Ra9["err"] and not (Ra9["rowfile"] or {}).get("error") and (Ra9["rowfile"] or {}).get("unconnected") == 1
      and a_row_best(Ra9, "S6") and a_restored(Ra9, "S6") and f9.get("name") == "drc@S6 stitch 1" and f9.get("rcs") == [SIG_RC] * 3
      and f9.get("causes") == ["signal"] * 3 and f9.get("stop_cause") == "tries_used"
      and f9.get("tries") == 3 and f9.get("error_type") == "KicadStepError" and f9.get("kind") == "round"
      and len(fs9) == 1 and fs9[0].get("ok") is False, (Ra9["err"], f9, fs9))
check("V22-9. A: the DRC step's evidence is kept: drc\\kicad_fail moved (not copied) to kicad_fail\\fallback_1_drc "
      "(drc_replay.json and drc_try1..3 in it), named in the record; no drc\\kicad_fail left (drc\\ = the first "
      "sign-off's); B: the failure row with the evidence in drc\\kicad_fail as v2.1 leaves it, = 379ef37",
      f9.get("evidence") == os.path.join("kicad_fail", "fallback_1_drc") and os.path.isfile(os.path.join(ev9, "drc_replay.json"))
      and all(os.path.isdir(os.path.join(ev9, "drc_try%d" % n)) for n in (1, 2, 3))
      and not os.path.exists(os.path.join(Ra9["wd"], "drc", "kicad_fail"))
      and ((Rb9["rowfile"] or {}).get("fail") or {}).get("step") == "drc"
      and os.path.isfile(os.path.join(Rb9["wd"], "drc", "kicad_fail", "drc_replay.json")) and b_fail_row(Ro9, Rb9),
      (f9.get("evidence"), sorted(os.listdir(ev9)) if os.path.isdir(ev9) else None, diffs_on(Ro9, Rb9)))

# ---- V22-10 (test b) the FIRST sign-off ('S6', before STITCH) fails in A: still the failure row (no earlier result)
sc10 = plane_scene()
Ro10, Rb10, Ra10 = v22_run("first", sc10, lambda s_: pre_judge(fail_judge(scene_judge(sc10), "S6"), s_))
check("V22-10. A: the first sign-off ('S6') fails (KiCad step apply, 3 attempts): the failure row 'signoff failed: "
      "KicadStepError' as in B, no STITCH, no fallback; A = B but for the signature part; B = 379ef37",
      (Ra10["rowfile"] or {}).get("error", "").startswith("signoff failed: KicadStepError")
      and ((Ra10["rowfile"] or {}).get("fail") or {}).get("where") == "S6" and "S6 stitch 1" not in [w for _, w in Ra10["signed"]]
      and a_eq_b(Rb10, Ra10) and b_fail_row(Ro10, Rb10),
      ((Ra10["rowfile"] or {}).get("error"), diffs_on(Rb10, Ra10, a_side=True), diffs_on(Ro10, Rb10)))

# ---- V22-11 (test c) after a fallback, the old loop's own sign-off fails: ruling 5 (repair_loop unchanged), the
# failure row; the STITCH record keeps its fallback
sc11 = plane_scene()
Ro11, Rb11, Ra11 = v22_run("oldloop", sc11, lambda s_: pre_judge(fail_judge(scene_judge(sc11), ("S6 stitch 1", "S6 repair 1"),
                                                                             cause="signal"), s_))
st11 = s6(Ra11).get("stitch") or {}
check("V22-11. A: 'S6 stitch 1' falls back (its attempts crash), then the old loop's sign-off 'S6 repair 1' fails (its "
      "attempts crash too): the failure row 'signoff "
      "failed: KicadStepError' with fail at 'S6 repair 1' (ruling 5, repair_loop as 379ef37); stages.json S6.stitch keeps "
      "the fallback ('apply@S6 stitch 1') and old_loop True; B: the failure row at 'S6 stitch 1', = 379ef37",
      (Ra11["rowfile"] or {}).get("error", "").startswith("signoff failed: KicadStepError")
      and ((Ra11["rowfile"] or {}).get("fail") or {}).get("where") == "S6 repair 1"
      and [w for _, w in Ra11["signed"]][:3] == ["S6", "S6 stitch 1", "S6 repair 1"]
      and (st11.get("fallback") or {}).get("name") == "apply@S6 stitch 1" and st11.get("old_loop") is True
      and ((Rb11["rowfile"] or {}).get("fail") or {}).get("where") == "S6 stitch 1" and b_fail_row(Ro11, Rb11),
      ((Ra11["rowfile"] or {}).get("error"), (Ra11["rowfile"] or {}).get("fail"), Ra11["signed"], st11.get("fallback"), diffs_on(Ro11, Rb11)))

# ---- V22-12 (test d; the director 11-23: KiCad's crashes only) a non-KiCad exception from a stitch sign-off (a
# ValueError of our own code): no fallback, v2.1's failure row
sc12 = plane_scene()
Ro12, Rb12, Ra12 = v22_run("pyerr", sc12, lambda s_: pre_judge(fail_judge(scene_judge(sc12), "S6 stitch 1", "py"), s_))
check("V22-12. A: a ValueError of our own sign-off code in 'S6 stitch 1' (no KiCad step failed): no fallback, the failure "
      "row 'signoff failed: ValueError' as v2.1; A = B but for the signature part; B = 379ef37",
      (Ra12["rowfile"] or {}).get("error", "").startswith("signoff failed: ValueError") and a_eq_b(Rb12, Ra12)
      and (Rb12["rowfile"] or {}).get("error", "").startswith("signoff failed: ValueError") and not diffs_on(Ro12, Rb12),
      ((Ra12["rowfile"] or {}).get("error"), diffs_on(Rb12, Ra12, a_side=True), diffs_on(Ro12, Rb12)))
check("V22-12. the classes that fall back: only kicad_step.KicadStepError (_stitch_fb_class; one whose 3 attempts "
      "crashed, built as kicad_step.run raises it); a ValueError, OSError, signoff.PinError, a RuntimeError (kicad_env's "
      "refusal) and a LeakError do not",
      P_FB._stitch_fb_class(ks_error(["signal"] * 3, "tries_used")("S6 stitch 1"))
      and not any(P_FB._stitch_fb_class(x) for x in (ValueError("x"), OSError("x"), SG.PinError("x"),
                                                      RuntimeError("kicad_env refused: x"), IG.LeakError("x"))))

# ================================================================ V22 commit 5: crashes only (the coordinator 11-23
# ~10:3xZ): a KicadStepError falls back only when every attempt that ran has cause signal and the step stopped for
# tries_used or no_rerun; anything else is v2.1's failure row
print("     v2.2 commit 5 cases (signal only)", flush=True)
FBC = P_FB._stitch_fb_class
U_CASES = [
    ("3 x signal, stop tries_used", ks_error(["signal"] * 3, "tries_used"), True),
    ("1 x signal, stop no_rerun", ks_error(["signal"], "no_rerun"), True),
    ("3 x exit, stop tries_used", ks_error(["exit"] * 3, "tries_used"), False),
    ("3 x no_report, stop tries_used", ks_error(["no_report"] * 3, "tries_used"), False),
    ("3 x timeout, stop tries_used", ks_error(["timeout"] * 3, "tries_used"), False),
    ("a mix (signal, signal, exit), stop tries_used", ks_error(["signal", "signal", "exit"], "tries_used"), False),
    ("a mix (exit, signal, signal), stop tries_used", ks_error(["exit", "signal", "signal"], "tries_used"), False),
    ("1 x signal, stop input_changed", ks_error(["signal"], "input_changed"), False),
    ("2 x signal, stop row_starts_used", ks_error(["signal"] * 2, "row_starts_used"), False),
    ("1 x signal, stop user_config_changed", ks_error(["signal"], "user_config_changed"), False),
    ("1 x signal, stop process_ended", ks_error(["signal"], "process_ended"), False),
    ("1 x signal, stop put_back_failed", ks_error(["signal"], "put_back_failed"), False),
    ("3 x signal, no stop_cause on the last attempt", ks_error(["signal"] * 3, None), False),
    ("an inner step's re-raise (evaluate.py:634), fab_drc 3 x signal, stop tries_used", inner_reraise(["signal"] * 3, "tries_used"), True),
    ("an inner step's re-raise, fab_drc 3 x exit", inner_reraise(["exit"] * 3, "tries_used"), False),
    ("an inner step's re-raise, fab_drc 3 x signal after an earlier fab_drc run an outer crash cut off (signal, "
     "process_ended) in .inner", inner_reraise(["signal"] * 3, "tries_used", earlier=(["signal"], "process_ended")), False),
]
for nm_, mk_, want_ in U_CASES:
    check("V22-U. _stitch_fb_class on a KicadStepError with %s: %s" % (nm_, "falls back" if want_ else "no fallback (v2.1's failure row)"),
          FBC(mk_("S6 stitch 1")) is want_, P_FB._stitch_fb_attempts(mk_("S6 stitch 1")))
e_rc = ks_error(["signal"] * 3, "tries_used")("S6 stitch 1")
e_rc.record["tries"][1]["rc"] = 1
e_nd = ks_error(["signal"] * 3, "tries_used")("S6 stitch 1")
e_nd.record["tries"][1] = "signal"
e_none = ks_error(["signal"] * 3, "tries_used")("S6 stitch 1")
e_none.record = None
check("V22-U. _stitch_fb_class on a KicadStepError whose attempt says cause signal with a status that is no crash (rc 1): "
      "no fallback", FBC(e_rc) is False)
check("V22-U. _stitch_fb_class on a KicadStepError without a readable attempt list (fail closed): no .record (built "
      "without __init__), .record None, a record without 'tries', tries [] (kicad_step's refusal before any attempt), "
      "an attempt that is no dict: no fallback, _stitch_fb_attempts None",
      not any(FBC(x) for x in (kicad_step.KicadStepError.__new__(kicad_step.KicadStepError), e_none,
                               ks_error(["signal"], "tries_used", tries=False)("S6 stitch 1"),
                               ks_error([], None)("S6 stitch 1"), e_nd))
      and all(P_FB._stitch_fb_attempts(x) is None for x in (kicad_step.KicadStepError.__new__(kicad_step.KicadStepError), e_none,
                                                          ks_error([], None)("S6 stitch 1"), e_nd)))
a_in = P_FB._stitch_fb_attempts(inner_reraise(["signal"] * 3, "tries_used", earlier=(["signal"], "process_ended"))("S6 stitch 1"))
check("V22-U. _stitch_fb_attempts reads the step record's tries (.record: kicad_step.run's; .fail has no attempt cause): "
      "3 x signal tries_used -> causes, rcs, stop_cause tries_used; an inner re-raise: .record (fab_drc's) after the "
      "other fab_drc records of .inner (an earlier cut run: 4 attempts, stops [process_ended, tries_used])",
      P_FB._stitch_fb_attempts(ks_error(["signal"] * 3, "tries_used")("S6 stitch 1"))
      == {"causes": ["signal"] * 3, "rcs": [SIG_RC] * 3, "stop_cause": "tries_used", "stops": ["tries_used"]}
      and a_in == {"causes": ["signal"] * 4, "rcs": [SIG_RC] * 4, "stop_cause": "tries_used", "stops": ["process_ended", "tries_used"]}, a_in)

# ---- V22-U commit 6 (丙-F1 / 丙-F3, the director 11-23 ~15:2xZ): a crash is a status in the explicit crash set; every
# case built with its statuses written out, so each holds on any OS (the POSIX ones are never seen live on the PC).
# kicad_step's cause for each is 'signal' (kicad_step.is_signal: < 0 or >= 0xC0000000)
check("V22-U. the crash set (pipeline.STITCH_CRASH_RCS): POSIX -4 SIGILL, -6 SIGABRT, -7 SIGBUS, -8 SIGFPE, -11 SIGSEGV; "
      "Windows 0xC0000005, 0xC000001D, 0xC0000096, 0xC0000094, 0xC000008E, 0xC00000FD, 0xC0000409, 0xC0000602, "
      "0xC0000374; nothing else",
      P_FB.STITCH_CRASH_POSIX == (-4, -6, -7, -8, -11)
      and P_FB.STITCH_CRASH_WIN == (0xC0000005, 0xC000001D, 0xC0000096, 0xC0000094, 0xC000008E, 0xC00000FD, 0xC0000409,
                                    0xC0000602, 0xC0000374)
      and P_FB.STITCH_CRASH_RCS == frozenset(P_FB.STITCH_CRASH_POSIX + P_FB.STITCH_CRASH_WIN)
      and all(kicad_step.is_signal(r) for r in P_FB.STITCH_CRASH_RCS), sorted(P_FB.STITCH_CRASH_RCS))
for nm_, rcs_, want_ in (
        ("rc -11 (SIGSEGV) x 3", [-11] * 3, True),
        ("rc -6 (SIGABRT) x 3", [-6] * 3, True),
        ("rc 0xC0000005 (STATUS_ACCESS_VIOLATION) x 3", [0xC0000005] * 3, True),
        ("rc -9 (SIGKILL: a memory guard, the OOM killer, a manual kill) x 3", [-9] * 3, False),
        ("rc -15 (SIGTERM) x 3", [-15] * 3, False),
        ("rc 0xC000013A (STATUS_CONTROL_C_EXIT) x 3", [0xC000013A] * 3, False),
        ("rc -11, -11, then -9 (two crashes, then a kill)", [-11, -11, -9], False),
        # 丙-G1 (delta re-check 4): the kill in the middle and first, so a rule that read one attempt only fails
        ("rc -11, -9, then -11 (a kill between two crashes)", [-11, -9, -11], False),
        ("rc -9, then -11, -11 (a kill, then two crashes)", [-9, -11, -11], False)):
    check("V22-U. _stitch_fb_class on a KicadStepError with %s, each cause signal, stop tries_used: %s"
          % (nm_, "falls back" if want_ else "no fallback (v2.1's failure row)"),
          FBC(ks_error(["signal"] * 3, "tries_used", rcs=rcs_)("S6 stitch 1")) is want_,
          P_FB._stitch_fb_attempts(ks_error(["signal"] * 3, "tries_used", rcs=rcs_)("S6 stitch 1")))
check("V22-U. every status of the crash set, 3 attempts each (cause signal, stop tries_used): falls back; 1 x each with "
      "stop no_rerun too",
      all(FBC(ks_error(["signal"] * 3, "tries_used", rcs=[r] * 3)("S6 stitch 1")) for r in P_FB.STITCH_CRASH_RCS)
      and all(FBC(ks_error(["signal"], "no_rerun", rcs=[r])("S6 stitch 1")) for r in P_FB.STITCH_CRASH_RCS))
NOT_CRASH = [-1, -2, -3, -5, -9, -13, -14, -15, -24, -25, -31, -64, 0xC000013A, 0xFFFFFFFF, -1073741819, 0xE06D7363,
             0xC0000006, 0xC0000017, 0xC0000142, 0x80000003, 3, 70, 1]
check("V22-U. statuses outside the crash set, 3 attempts each (cause signal, stop tries_used): no fallback: SIGHUP -1, "
      "SIGINT -2, SIGQUIT -3, SIGTRAP -5, SIGKILL -9, SIGPIPE -13, SIGALRM -14, SIGTERM -15, SIGXCPU -24, SIGXFSZ -25, "
      "-31, -64, 0xC000013A CTRL_C_EXIT, 0xFFFFFFFF exit(-1), -1073741819 (0xC0000005 written signed), 0xE06D7363 (an "
      "unhandled C++ exception), 0xC0000006 IN_PAGE_ERROR, 0xC0000017 NO_MEMORY, 0xC0000142 DLL_INIT_FAILED, "
      "0x80000003 BREAKPOINT, 3, 70, 1",
      not any(FBC(ks_error(["signal"] * 3, "tries_used", rcs=[r] * 3)("S6 stitch 1")) for r in NOT_CRASH)
      and not any(r in P_FB.STITCH_CRASH_RCS for r in NOT_CRASH),
      [r for r in NOT_CRASH if FBC(ks_error(["signal"] * 3, "tries_used", rcs=[r] * 3)("S6 stitch 1"))])
check("V22-U. a status that is not an int (-11.0, '-11', None, True) with cause signal: no fallback",
      not any(FBC(ks_error(["signal"] * 3, "tries_used", rcs=[r] * 3)("S6 stitch 1")) for r in (-11.0, "-11", None, True)))
e_rcs = ks_error(["signal"] * 3, "tries_used", rcs=[-11] * 3)("S6 stitch 1")
check("V22-U. the record's rcs are the step record's statuses, attempt by attempt with causes (_stitch_fallback, the "
      "read-out column): rcs [-11, -11, -11], causes 3 x signal, stop_cause tries_used",
      (lambda f_: f_.get("rcs") == [-11] * 3 and f_.get("causes") == ["signal"] * 3 and f_.get("stop_cause") == "tries_used")(
          P_FB._stitch_fallback(e_rcs, 1, "S6", "1", time.time(), P_FB.LOCK_WAIT["s"],
                                {"signoff": "S6", "from": "first"}, TMP, os.path.join(TMP, "opt.routes"))))


def steps_of(R_, step, where="S6 stitch 1"):
    """the row's kicad_steps records of `step` at `where`"""
    return [r_ for r_ in ((R_.get("rowfile") or {}).get("kicad_steps") or []) if r_.get("step") == step and r_.get("where") == where]


def causes_of(R_, step, where="S6 stitch 1"):
    """(every attempt's cause, the last attempt's stop_cause) of the one record of `step` at `where`"""
    s_ = steps_of(R_, step, where)
    t_ = (s_[0].get("tries") or []) if len(s_) == 1 else []
    return [t.get("cause") for t in t_], (t_[-1].get("stop_cause") if t_ else None)


def a_fail_row(Ro, Rb, Ra, step="apply", where="S6 stitch 1"):
    """A on a KicadStepError that does not fall back: v2.1's failure row 'signoff failed: KicadStepError', fail =
    step@where, no fallback, A = B but for the signature part; B: the same failure row, = 379ef37"""
    fa = (Ra["rowfile"] or {}).get("fail") or {}
    return ((Ra["rowfile"] or {}).get("error", "").startswith("signoff failed: KicadStepError")
            and fa.get("step") == step and fa.get("where") == where and a_eq_b(Rb, Ra) and b_fail_row(Ro, Rb))


def fail_detail(Ro, Rb, Ra):
    return ((Ra["rowfile"] or {}).get("error"), (Ra["rowfile"] or {}).get("fail"), fb_of(Ra), diffs_on(Rb, Ra, a_side=True),
            diffs_on(Ro, Rb))


# ---- V22-13 the apply step's one attempt crashes with a status in no_rerun (stop no_rerun): A falls back
sc13 = plane_scene()
Ro13, Rb13, Ra13 = v22_run("norerun", sc13, lambda s_: pre_judge(fail_judge(scene_judge(sc13), "S6 stitch 1", cause="signal",
                                                                            no_rerun=(SIG_RC,)), s_))
f13 = fb_of(Ra13) or {}
check("V22-13. A: 'S6 stitch 1''s apply crashes once, its status in no_rerun (stop no_rerun): the fallback, the row and "
      "files the first sign-off's (U 1); the record: 'apply@S6 stitch 1', 1 try, rcs [the crash status], causes [signal], "
      "stop_cause no_rerun; B: the failure row, = 379ef37",
      not Ra13["err"] and not (Ra13["rowfile"] or {}).get("error") and (Ra13["rowfile"] or {}).get("unconnected") == 1
      and a_row_best(Ra13, "S6") and a_restored(Ra13, "S6") and f13.get("name") == "apply@S6 stitch 1" and f13.get("tries") == 1
      and f13.get("rcs") == [SIG_RC] and f13.get("causes") == ["signal"] and f13.get("stop_cause") == "no_rerun"
      and causes_of(Ra13, "apply") == (["signal"], "no_rerun") and b_fail_row(Ro13, Rb13),
      (Ra13["err"], f13, causes_of(Ra13, "apply"), diffs_on(Ro13, Rb13)))

# ---- V22-14..18 the apply step's attempts are not all crashes, or it stopped for another cause: v2.1's failure row
for tag_, nm_, kw_, want_ in (
        ("14", "3 x exit (status 1)", {"cause": "exit"}, (["exit"] * 3, "tries_used")),
        ("15", "3 x no_report (status 0, no report)", {"cause": "no_report"}, (["no_report"] * 3, "tries_used")),
        ("16", "3 x timeout (the step's 2 s limit)", {"cause": "timeout"}, (["timeout"] * 3, "tries_used")),
        ("17", "a mix: signal, signal, exit", {"cause": "signal,signal,exit"}, (["signal", "signal", "exit"], "tries_used")),
        ("18", "a crash that changed a command-line input (stop input_changed)", {"cause": "signal", "touch": True},
         (["signal"], "input_changed"))):
    sc_ = plane_scene()
    Ro_, Rb_, Ra_ = v22_run("c5_%s" % tag_, sc_, lambda s_, sc_=sc_, kw_=kw_: pre_judge(fail_judge(scene_judge(sc_), "S6 stitch 1", **kw_), s_))
    check("V22-%s. A: 'S6 stitch 1''s apply fails with %s (its record: causes %s, stop %s): no fallback, v2.1's failure "
          "row 'signoff failed: KicadStepError' at apply@S6 stitch 1; A = B but for the signature part; B = 379ef37"
          % (tag_, nm_, want_[0], want_[1]),
          a_fail_row(Ro_, Rb_, Ra_) and causes_of(Ra_, "apply") == want_ and causes_of(Rb_, "apply") == want_,
          (causes_of(Ra_, "apply"),) + fail_detail(Ro_, Rb_, Ra_))

# ---- V22-19 / 20 built as kicad_step raises them: row_starts_used (an inner process's 3 starts of the step used), and
# no attempt list (kicad_step's refusal before any attempt: tries []): v2.1's failure row
for tag_, nm_, mk_, want_ in (
        ("19", "2 x signal, stop row_starts_used", ks_error(["signal"] * 2, "row_starts_used"), ([SIG_RC] * 2, 2)),
        ("20", "no attempt (tries [], the refusal before any attempt)", ks_error([], None), ([], 0))):
    sc_ = plane_scene()
    Ro_, Rb_, Ra_ = v22_run("c5_%s" % tag_, sc_, lambda s_, sc_=sc_, mk_=mk_: pre_judge(fail_judge(scene_judge(sc_), "S6 stitch 1", "raise",
                                                                                                    exc=mk_), s_))
    fa_ = (Ra_["rowfile"] or {}).get("fail") or {}
    check("V22-%s. A: 'S6 stitch 1' raises a KicadStepError with %s: no fallback, v2.1's failure row at apply@S6 stitch 1 "
          "(fail rcs %s, %d tries); A = B but for the signature part; B = 379ef37" % (tag_, nm_, want_[0], want_[1]),
          a_fail_row(Ro_, Rb_, Ra_) and fa_.get("rcs") == want_[0] and fa_.get("tries") == want_[1], fail_detail(Ro_, Rb_, Ra_))

# ---- V22-21 the DRC step's 3 attempts exit 1 (the apply passed): v2.1's failure row, its evidence where v2.1 leaves it
sc21 = plane_scene()
Ro21, Rb21, Ra21 = v22_run("drc_exit", sc21, lambda s_: pre_judge(fail_judge(scene_judge(sc21), "S6 stitch 1", "drc", cause="exit"), s_))
check("V22-21. A: 'S6 stitch 1''s DRC step fails 3 x exit (the apply passed): no fallback, v2.1's failure row at "
      "drc@S6 stitch 1, the DRC step's evidence left in drc\\kicad_fail (no kicad_fail\\fallback_*); A = B but for the "
      "signature part; B = 379ef37",
      a_fail_row(Ro21, Rb21, Ra21, step="drc") and causes_of(Ra21, "drc") == (["exit"] * 3, "tries_used")
      and os.path.isfile(os.path.join(Ra21["wd"], "drc", "kicad_fail", "drc_replay.json"))
      and not glob.glob(os.path.join(Ra21["wd"], "kicad_fail", "fallback_*")),
      (causes_of(Ra21, "drc"),) + fail_detail(Ro21, Rb21, Ra21))

# ---- V22-22 / 23 an inner step's re-raise (harness evaluate.py:625-637; no inner step in a sign-off today: built as
# :634-636 builds it): fab_drc 3 x signal -> the fallback; fab_drc 3 x exit -> v2.1's failure row
sc22 = plane_scene()
Ro22, Rb22, Ra22 = v22_run("inner_sig", sc22, lambda s_: pre_judge(fail_judge(scene_judge(sc22), "S6 stitch 1", "raise",
                                                                              exc=inner_reraise(["signal"] * 3, "tries_used")), s_))
f22 = fb_of(Ra22) or {}
check("V22-22. A: 'S6 stitch 1' raises an inner step's re-raise whose fab_drc crashed 3 x (stop tries_used): the "
      "fallback, the row and files the first sign-off's (U 1); the record: 'fab_drc@S6 stitch 1', process kicad-cli, "
      "3 tries, causes 3 x signal, stop_cause tries_used (from .record, the inner step's); B: the failure row, = 379ef37",
      not Ra22["err"] and not (Ra22["rowfile"] or {}).get("error") and (Ra22["rowfile"] or {}).get("unconnected") == 1
      and a_row_best(Ra22, "S6") and a_restored(Ra22, "S6") and f22.get("name") == "fab_drc@S6 stitch 1"
      and f22.get("process") == "kicad-cli" and f22.get("tries") == 3 and f22.get("causes") == ["signal"] * 3
      and f22.get("stop_cause") == "tries_used" and f22.get("rcs") == [SIG_RC] * 3 and b_fail_row(Ro22, Rb22),
      (Ra22["err"], f22, diffs_on(Ro22, Rb22)))
sc23 = plane_scene()
Ro23, Rb23, Ra23 = v22_run("inner_exit", sc23, lambda s_: pre_judge(fail_judge(scene_judge(sc23), "S6 stitch 1", "raise",
                                                                               exc=inner_reraise(["exit"] * 3, "tries_used")), s_))
check("V22-23. A: 'S6 stitch 1' raises an inner step's re-raise whose fab_drc exited 3 x: no fallback, v2.1's failure "
      "row at fab_drc@S6 stitch 1; A = B but for the signature part; B = 379ef37",
      a_fail_row(Ro23, Rb23, Ra23, step="fab_drc"), fail_detail(Ro23, Rb23, Ra23))

# ---- V22-24 the FIRST sign-off ('S6') crashing on all its attempts: still the failure row (no earlier result; V22-10
# with crashes)
sc24 = plane_scene()
Ro24, Rb24, Ra24 = v22_run("first_sig", sc24, lambda s_: pre_judge(fail_judge(scene_judge(sc24), "S6", cause="signal"), s_))
check("V22-24. A: the first sign-off ('S6') crashes on all 3 attempts: the failure row 'signoff failed: KicadStepError' "
      "at apply@S6 as in B, no STITCH, no fallback; A = B but for the signature part; B = 379ef37",
      a_fail_row(Ro24, Rb24, Ra24, where="S6") and causes_of(Ra24, "apply", "S6") == (["signal"] * 3, "tries_used")
      and "S6 stitch 1" not in [w for _, w in Ra24["signed"]], (causes_of(Ra24, "apply", "S6"),) + fail_detail(Ro24, Rb24, Ra24))

print("RESULT %d of %d passed (%.0f s)" % (NCHK[0] - len(FAIL), NCHK[0], time.time() - T0))
if FAIL:
    print("FAILED (%d): %s" % (len(FAIL), FAIL))
sys.exit(1 if FAIL else 0)
