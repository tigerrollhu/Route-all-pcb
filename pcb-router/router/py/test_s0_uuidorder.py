"""S0 determinism 11-22 (H17): unique_uuids' legacy rule (run_strip on a board file older than LEGACY_FORMAT: a UUID
KiCad made up at load is replaced like a null one). Stand-in KiCad objects only: no KiCad, no pcbr.

  venv python -B -I router/py/test_s0_uuidorder.py [--tmp <dir>]   (part B writes two small header files there)

The defect: a KiCad 5 board file has no UUIDs for pads and footprint graphics, so every load gives them random ones,
and KiCad 9's save orders pads equal in number, position, copper size and shape and layer set (and the texts of one
footprint layer, and some board drawings such as dimensions) by UUID alone, so they come out of `strip` in a random
order. H17's HSIC_E1 and WP_Enable1 hold two pads "1" at one place on one net, one with a local clearance of 0.0508 mm
and one without; two box runs of S0 wrote their CU P records with the clearances swapped. KiCad's save is modelled by
save_order below (the keys KiCad compares before the UUID, then the UUID).

A. strip's UUID step on the H17 shape (plus two mask texts in one footprint and two dimensions) with eight sets of
   load-random UUIDs: one record list for all eight (pads as board.pcbr's PAD / CU P lines hold them, the mask texts in
   GMASK order, the dimensions), also under PYTHONHASHSEED 0, 1 and 4242 (child processes); the KiCad 5 tstamps
   (footprints, a gr_line) are kept; the count.
B. board_file_version on a KiCad 5 and a KiCad 9 header, and on a missing file; LEGACY_FORMAT's side of 20171130 and
   20211014.
C. without legacy (`one`, `ref`, and strip on a current-format file) unique_uuids is as before: unique UUIDs stay, a null
   pad UUID becomes uuid5(UUID_NS, sha1(content key) + "|0") as in 9e5c0a1. run_strip passes legacy from the file's
   version.
On a tree without the rule (9e5c0a1) the step under test is that tree's unique_uuids(pcbnew, b), as its run_strip
calls it, and part A fails there: that is the defect.
"""
import hashlib
import inspect
import json
import os
import random
import subprocess
import sys
import tempfile
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest  # noqa: E402

FAIL = []
NCHK = [0]


def check(name, cond, info=None):
    NCHK[0] += 1
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if info is not None:
            print("     " + str(info)[:1500])
    return cond


# -- stand-in KiCad objects --------------------------------------------------------------------------------------------
F_MASK, B_CU, DWGS = 39, 2, 45


class KIID:
    def __init__(self, s):
        self.s = str(s)

    def AsString(self):
        return self.s

    def Clone(self, other):
        self.s = other.s


class FakePcbnew:
    KIID = KIID

    @staticmethod
    def IsCopperLayer(l):
        return l in (0, B_CU)


class Vec:
    def __init__(self, x, y):
        self.x, self.y = x, y


class LSet:
    def __init__(self, ls):
        self.ls = list(ls)

    def Seq(self):
        return list(self.ls)


class Item:
    def __init__(self, u=""):
        self.m_Uuid = KIID(u)


class Pad(Item):
    def __init__(self, num, net, x, y, clr=None):
        super().__init__()
        self.num, self.net, self.x, self.y, self.clr = num, net, x, y, clr
        self.w, self.h, self.layers = 1168400, 1600200, (B_CU, F_MASK)

    def GetNumber(self):
        return self.num

    def GetNetname(self):
        return self.net

    def GetPosition(self):
        return Vec(self.x, self.y)

    def GetLayerSet(self):
        return LSet(self.layers)

    def GetSize(self, *a):
        return Vec(self.w, self.h)

    def GetShape(self, *a):
        return 1

    def GetAttribute(self):
        return 1

    def GetOrientationDegrees(self):
        return 180.0

    def GetLocalClearance(self):
        return self.clr


class Text(Item):
    def __init__(self, cls, layer, text, x, y):
        super().__init__()
        self.cls, self.layer, self.text, self.x, self.y = cls, layer, text, x, y

    def GetClass(self):
        return self.cls

    def GetLayer(self):
        return self.layer

    def GetText(self):
        return self.text

    def GetTextPos(self):
        return Vec(self.x, self.y)

    def GetPosition(self):
        return Vec(self.x, self.y)


class Footprint(Item):
    def __init__(self, ref, u, pads, texts, x=0, y=0):
        super().__init__(u)
        self.ref, self.pads, self.texts, self.x, self.y = ref, pads, texts, x, y

    def GetReference(self):
        return self.ref

    def GetValue(self):
        return "SJ"

    def GetFPIDAsString(self):
        return "lib:SJ"

    def GetLayer(self):
        return B_CU

    def GetPosition(self):
        return Vec(self.x, self.y)

    def GetOrientationDegrees(self):
        return 180.0

    def Pads(self):
        return list(self.pads)

    def GraphicalItems(self):
        return list(self.texts)

    def Zones(self):
        return []


class Board:
    def __init__(self, fps, drawings):
        self.fps, self.drawings = fps, drawings

    def GetFootprints(self):
        return list(self.fps)

    def GetDrawings(self):
        return list(self.drawings)

    def Zones(self):
        return []

    def GetTracks(self):
        return []

    def Groups(self):
        return []


def strip_step(pcbnew, b):
    """run_strip's UUID step on a KiCad 5 file: unique_uuids(pcbnew, b, legacy=True); on a tree before the rule
    (9e5c0a1) unique_uuids(pcbnew, b), as that tree's run_strip calls it."""
    if "legacy" in inspect.signature(ingest.unique_uuids).parameters:
        return ingest.unique_uuids(pcbnew, b, legacy=True)
    return ingest.unique_uuids(pcbnew, b)


def save_order(items, key):
    """KiCad 9's save order: the keys it compares before the UUID, then the UUID (16 bytes; lower-case text sorts so)."""
    return sorted(items, key=lambda it: (key(it), it.m_Uuid.s))


# The H17 shape (HSIC_E1, WP_Enable1, A64-OlinuXino Rev H; positions in nm; footprint UUIDs KiCad 5 tstamps)
SRC = [("HSIC_E1", "00000000-0000-0000-0000-00005649c135", "1.2V_HSIC", "Net-(HSIC1-Pad1)", 128397000, 44069000),
       ("WP_Enable1", "00000000-0000-0000-0000-00005649c149", "GND", "Net-(R55-Pad1)", 158115000, 53086000)]
GR_LINE_TSTAMP = "00000000-0000-0000-0000-00005a3b1c2d"


def h17_board(rng):
    """Two solder-jumper footprints as the source file lists them (HSIC_E1 also with two texts on F.Mask), two
    dimensions and one gr_line with a tstamp; every UUID a KiCad 5 file lacks drawn from rng (one load)."""
    fps = []
    for ref, fu, n1, n2, x, y in SRC:
        pads = [Pad("1", n1, x, y, clr=None), Pad("1", n1, x, y, clr=50800), Pad("2", n2, x + 1524000, y, clr=50800)]
        texts = [Text("PCB_TEXT", F_MASK, "A", x, y), Text("PCB_TEXT", F_MASK, "B", x + 10, y)] if ref == "HSIC_E1" else []
        for it in pads + texts:
            it.m_Uuid = KIID(uuid.UUID(int=rng.getrandbits(128), version=4))
        fps.append(Footprint(ref, fu, pads, texts, x, y))
    dims = [Text("PCB_DIM_ALIGNED", DWGS, "10 mm", 0, 0), Text("PCB_DIM_ALIGNED", DWGS, "20 mm", 0, 5)]
    for it in dims:
        it.m_Uuid = KIID(uuid.UUID(int=rng.getrandbits(128), version=4))
    gr = Text("PCB_SHAPE", 44, "", 1, 1)
    gr.m_Uuid = KIID(GR_LINE_TSTAMP)
    return Board(fps, dims + [gr])


def records(b):
    """What reaches S0 after strip's save and `one`'s read: the pads per footprint in save order as (ref, number, net,
    clearance), the F.Mask texts in save order (GMASK order), the board drawings in save order."""
    fps = save_order(b.fps, lambda f: 0)
    pads = [(f.ref, p.num, p.net, 106680 if p.clr is None else p.clr) for f in fps
            for p in save_order(f.pads, lambda p: (p.num, (p.x, p.y), (p.w, p.h), tuple(p.layers)))]
    texts = [(f.ref, t.text) for f in fps for t in save_order(f.texts, lambda t: (t.cls, t.layer))]
    draw = [d.text for d in save_order(b.drawings, lambda d: (d.cls, d.layer))]
    return [pads, texts, draw]


def run_a(seeds):
    out = []
    for s in seeds:
        b = h17_board(random.Random(s))
        strip_step(FakePcbnew, b)
        out.append(records(b))
    return out


if "--child" in sys.argv:  # part A under the parent's PYTHONHASHSEED
    print(json.dumps({"rec": run_a(range(3)), "seed": os.environ.get("PYTHONHASHSEED")}))
    sys.exit(0)

# -- A ---------------------------------------------------------------------------------------------------------------
recs = run_a(range(8))
check("A1. eight loads of a KiCad 5 file: one pad order (CU P clearances never swap)",
      all(r[0] == recs[0][0] for r in recs), [r[0][:2] for r in recs])
check("A2. ... one order of a footprint's two F.Mask texts (GMASK) and of the two dimensions",
      all(r[1:] == recs[0][1:] for r in recs), [r[1:] for r in recs])
kids = []
for hs in ("0", "1", "4242"):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env["PYTHONHASHSEED"] = hs
    p = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "--child"], capture_output=True, text=True,
                       env=env, cwd=HERE)
    try:
        kids.append(json.loads(p.stdout.strip().splitlines()[-1]))
    except Exception:  # noqa: BLE001
        kids.append({"err": (p.stderr or p.stdout)[-600:]})
want = json.loads(json.dumps(recs[:3]))
check("A3. PYTHONHASHSEED 0 / 1 / 4242 (child processes): the same records as A1",
      all(k.get("rec") == want for k in kids) and [k.get("seed") for k in kids] == ["0", "1", "4242"], kids)
b = h17_board(random.Random(1))
fixed = strip_step(FakePcbnew, b)
check("A4. the KiCad 5 tstamps stay (footprints, the gr_line); 6 pads, 2 texts, 2 dimensions get new UUIDs; each "
      "pair of tied pads has one content key (the clearance is not in it), so the file's order gives them k 0 and 1",
      [f.m_Uuid.s for f in b.fps] == [s[1] for s in SRC] and b.drawings[2].m_Uuid.s == GR_LINE_TSTAMP
      and fixed == {"legacy_load_uuids": 10, "pad": 6, "identical_pad": 2, "fp_item": 2, "drawing": 2}, fixed)
us = [it.m_Uuid.s for f in b.fps for it in f.pads + f.texts] + [d.m_Uuid.s for d in b.drawings]
check("A5. every UUID unique after the step", len(set(us)) == len(us))

# -- B ---------------------------------------------------------------------------------------------------------------
bfv = getattr(ingest, "board_file_version", None)
lf = getattr(ingest, "LEGACY_FORMAT", None)
if check("B0. ingest.board_file_version and LEGACY_FORMAT exist", bfv is not None and lf is not None):
    tmpbase = sys.argv[sys.argv.index("--tmp") + 1] if "--tmp" in sys.argv else None
    if tmpbase:
        os.makedirs(tmpbase, exist_ok=True)
    d = tempfile.mkdtemp(prefix="s0uuidorder_", dir=tmpbase)
    k5, k9 = os.path.join(d, "k5.kicad_pcb"), os.path.join(d, "k9.kicad_pcb")
    with open(k5, "w", encoding="utf-8") as f:
        f.write("(kicad_pcb (version 20171130) (host pcbnew 5.1.4-e60b266~84~ubuntu18.04.1)\n\n  (general\n")
    with open(k9, "w", encoding="utf-8") as f:
        f.write("(kicad_pcb\n\t(version 20241229)\n\t(generator \"pcbnew\")\n")
    check("B1. KiCad 5 / KiCad 9 headers, a missing file",
          (bfv(k5), bfv(k9), bfv(os.path.join(d, "none.kicad_pcb"))) == (20171130, 20241229, None))
    check("B2. 20171130 (KiCad 5) is a legacy format, 20211014 (KiCad 6) is not", 20171130 < lf <= 20211014)

# -- C ---------------------------------------------------------------------------------------------------------------
b = h17_board(random.Random(3))
before = [it.m_Uuid.s for f in b.fps for it in f.pads + f.texts] + [d.m_Uuid.s for d in b.drawings]
fixed = ingest.unique_uuids(FakePcbnew, b)
check("C1. without legacy (`one`, `ref`, current-format strip): unique UUIDs stay", fixed == {} and before ==
      [it.m_Uuid.s for f in b.fps for it in f.pads + f.texts] + [d.m_Uuid.s for d in b.drawings], fixed)
b = h17_board(random.Random(4))
pad = b.fps[0].pads[2]
pad.m_Uuid = KIID(ingest.NULL_UUID)
h = hashlib.sha1(ingest._item_content_key(FakePcbnew, "pad", pad, "HSIC_E1").encode("utf-8")).hexdigest()
fixed = ingest.unique_uuids(FakePcbnew, b)
check("C2. a null pad UUID becomes uuid5(UUID_NS, sha1(content key) + '|0'), as in 9e5c0a1",
      fixed == {"pad": 1} and pad.m_Uuid.s == str(uuid.uuid5(uuid.UUID(ingest.UUID_NS), "%s|0" % h)), fixed)
src = inspect.getsource(ingest.run_strip)
check("C3. run_strip passes legacy from the file's version",
      "ver = board_file_version(pcb)" in src and "unique_uuids(pcbnew, b, legacy=ver is not None and ver < LEGACY_FORMAT)"
      in src)

print("TEST_S0_UUIDORDER %s: %d checks, %d failed" % ("PASS" if not FAIL else "FAIL", NCHK[0], len(FAIL)))
sys.exit(1 if FAIL else 0)
