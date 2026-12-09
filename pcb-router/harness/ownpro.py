"""The own project file of a board with no .kicad_pro, link 1 form (RULES_GAPS.md 11-16 16:5x, reading (iii); the
director's ruling of 11-16 on it, reading (a): link 1 copies the pinned file byte for byte with no function; link 2's
MERGED.md Q1 routes it through harness/kpro.py).

The seven hard-tier boards with no .kicad_pro (KiCad 5 files whose net classes sit inside the .kicad_pcb): H14, H15,
H16, H17, H18, H22, H24 (SEVEN: each by the sha256 of its original .kicad_pcb). Their own project file is the one KiCad
9.0.8 writes on its first load of the original .kicad_pcb (strip's first load, MERGED.md Q1 line 2's one exception),
made by AUDIT_MERGED 5.4's recipe (`python ownpro.py own`, KiCad's Python: the original as ref.kicad_pcb in a fresh
folder, LoadBoard, SaveBoard to the same path, its ref.kicad_pro; the pin tool runs it twice and pins it as own.kicad_pro),
seeded into the judge dir with the pin, and read from there by every judge path (the human reference, the base and
candidate rows' apply, fill and C2 DRC, S0j, fab_floor's clearance DRC).

  own_project(orig, judge_dir)  <orig stem>.kicad_pro when the board has one; else, for one of the seven only,
                                <judge_dir>\\own.kicad_pro once its board.design_settings.drc_exclusions is checked to be
                                an empty list. Otherwise a named error, raised before any KiCad process starts (fail
                                closed): NotSevenBoard, NoOwnProject, OwnProjectExclusions (all OwnProjectRefused).
  copy_own(src_pro, dst_pro)    src_pro's bytes at dst_pro (no function), written fresh.

Standard library only: KiCad's Python imports it too (router\\py\\ingest.py, signoff.py, through <root>\\harness on
sys.path). `kicad_write_own` alone imports pcbnew, inside the function.
"""
import hashlib
import json
import os
import shutil
import sys

OWN_PRO = "own.kicad_pro"   # a pinned file (box/pinseed.py PIN_FILES) of a board with no .kicad_pro
OWN_READING = ("RULES_GAPS.md 11-16 16:5x reading (iii): a board with no .kicad_pro loads the project file KiCad 9.0.8 "
               "writes on its first load of the original .kicad_pcb, made once per board and pinned as own.kicad_pro")
TREATMENT = ("link 2 (AUDIT_MERGED M69; MERGED.md Q1 1.2): the project-file function is kpro.project_text's bytes "
             "(harness/kpro.py project_bytes); on the seven boards with none, own.kicad_pro is that function's output of the "
             "file KiCad 9.0.8 writes, with link 1's checks (RULES_GAPS 11-16 16:5x (iii), the director's ruling (a))")
# check 2ed9f9f F17 (pin_tool.pack_function; coordinator 11-18 Line 43): the project-file function this pack states,
# "<module>.<function>" of its harness, bytes to bytes
PROJECT_FUNCTION = "kpro.project_bytes"
# the director's ruling (a), addition 1: this code accepts only these seven boards (sha256 of each original .kicad_pcb,
# boards\hardtier\<n>_<slug>\<name>.kicad_pcb = hardtier_k9\<n>_<slug>\orig.kicad_pcb; measured 11-16 18:15 PT)
SEVEN = {
    "H14": "47de818404869c9907b4abd017d671519739c747d1cd0543d7c4bc5f8279d892",
    "H15": "6bba54905cfd7ff004a2d9cfb05b0c1b9c0586745186f5ff6ce86ddf3a210bb3",
    "H16": "260a8c8429a14645014ab20f9ba4e3f04dadf3433453895dd43919bb65b0f79e",
    "H17": "3acf7af7d39d54ba87343845d78851b0245a6290841cb463c42c7e41696404f4",
    "H18": "725a0f9ba0fd7ee6e6a93aefc9e3d765ce8a7748824d07a63f2c6772d6ec63c5",
    "H22": "4597f3ac08e21c09253b27ca1b9e26aaf3c3d3e2147b6c0d79c0dc6aa555e201",
    "H24": "a656f5d0816d94eea083a59781ff1c8bb870b84cfe0ba2c7c4214152e9a2df39",
}
EXCL_PATH = ("board", "design_settings", "drc_exclusions")


class OwnProjectRefused(RuntimeError):
    """A board with no .kicad_pro that this code does not load (fail closed, before any KiCad start)."""


class NotSevenBoard(OwnProjectRefused):
    """A board with no .kicad_pro that is not one of the seven (the director's ruling (a), addition 1)."""


class NoOwnProject(OwnProjectRefused):
    """One of the seven whose judge dir holds no own.kicad_pro (RULES_GAPS 11-16 16:5x, reading (iii))."""


class OwnProjectExclusions(OwnProjectRefused):
    """own.kicad_pro whose board.design_settings.drc_exclusions is not an empty list (the ruling's addition 1)."""


def sha256_file(path):
    """sha256 of a file, or None when it does not exist."""
    if not path or not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def seven_id(orig):
    """The id of the seven boards whose original .kicad_pcb has orig's bytes, else None."""
    h = sha256_file(orig)
    return next((b for b, s in sorted(SEVEN.items()) if h is not None and s == h), None)


def check_exclusions(pro):
    """own.kicad_pro's board.design_settings.drc_exclusions must be present and an empty list; else
    OwnProjectExclusions (a file that cannot be read as JSON too)."""
    try:
        with open(pro, "rb") as f:
            obj = json.loads(f.read().decode("utf-8-sig"))
    except (OSError, ValueError, UnicodeDecodeError) as e:
        raise OwnProjectExclusions("%s: not readable as a project file (%r); refused before any KiCad start" % (pro, e))
    cur = obj
    for k in EXCL_PATH:
        if not isinstance(cur, dict) or k not in cur:
            raise OwnProjectExclusions("%s has no %s list; only an empty list is accepted (the director's ruling (a), "
                                       "addition 1); refused before any KiCad start" % (pro, ".".join(EXCL_PATH)))
        cur = cur[k]
    if cur != []:
        raise OwnProjectExclusions("%s: %s is %r, not an empty list (the director's ruling (a), addition 1); refused "
                                   "before any KiCad start" % (pro, ".".join(EXCL_PATH), cur if not isinstance(cur, list)
                                                               else "%d entries" % len(cur)))


def own_project(orig, judge_dir):
    """The board's own .kicad_pro: <orig stem>.kicad_pro when the board has one; else, only for one of the seven,
    <judge_dir>\\own.kicad_pro (the one KiCad 9.0.8 wrote on its first load of the original, pinned) after
    check_exclusions. Otherwise NotSevenBoard / NoOwnProject / OwnProjectExclusions."""
    p = os.path.splitext(orig)[0] + ".kicad_pro"
    if os.path.exists(p):
        return p
    bid = seven_id(orig)
    if bid is None:
        raise NotSevenBoard("%s has no .kicad_pro and is not one of the seven boards %s (sha256 %s; the director's "
                            "ruling (a), addition 1); refused before any KiCad start"
                            % (orig, ", ".join(sorted(SEVEN)), sha256_file(orig)))
    q = os.path.join(judge_dir, OWN_PRO) if judge_dir else None
    if not q or not os.path.exists(q):
        raise NoOwnProject("%s (%s) has no .kicad_pro and %s holds no %s (%s; the pin job makes it, `python ownpro.py "
                           "own`); refused before any KiCad start" % (orig, bid, judge_dir, OWN_PRO, OWN_READING))
    check_exclusions(q)
    return q


def copy_own(src_pro, dst_pro):
    """src_pro's bytes at dst_pro, no function (link 1), written fresh (replacing what is there). -> dst_pro."""
    with open(src_pro, "rb") as f:
        data = f.read()
    tmp = dst_pro + ".own_tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dst_pro)
    return dst_pro


RECIPE_PCB, RECIPE_PRO = "ref.kicad_pcb", "ref.kicad_pro"   # AUDIT_MERGED 5.4's recipe names


def kicad_write_own(pcb, outdir):
    """KiCad's Python: AUDIT_MERGED 5.4's recipe (coordinator 11-16 22:52): in a fresh folder `outdir` (made here when it
    does not exist; refused when it holds anything, before any load), the original .kicad_pcb is copied in as
    ref.kicad_pcb, loaded with pcbnew.LoadBoard and saved with pcbnew.SaveBoard to the same path; the file is the
    ref.kicad_pro that this save writes (link 1: its bytes as they are; the pin tool pins them as own.kicad_pro, and
    every destination gets them unchanged, whatever its stem). Nothing else is written by this code.
    -> {kicad_version, ref_kicad_pro}."""
    if os.path.isdir(outdir) and os.listdir(outdir):
        raise RuntimeError("%s is not a fresh folder (it holds %s); AUDIT_MERGED 5.4 makes the file in a fresh folder"
                           % (outdir, sorted(os.listdir(outdir))[:5]))
    import kquiet  # noqa: F401  (must precede pcbnew: no modal wx dialogs)
    import pcbnew
    os.makedirs(outdir, exist_ok=True)
    ref = os.path.join(outdir, RECIPE_PCB)
    shutil.copyfile(pcb, ref)
    b = pcbnew.LoadBoard(ref)
    pcbnew.SaveBoard(ref, b)
    pro = os.path.join(outdir, RECIPE_PRO)
    if not os.path.exists(pro):
        raise RuntimeError("KiCad wrote no %s" % pro)
    return {"kicad_version": str(pcbnew.GetBuildVersion()), "ref_kicad_pro": pro}


if __name__ == "__main__":
    # KiCad's Python: python ownpro.py own <original .kicad_pcb> <outdir>  (one JSON line on stdout)
    if len(sys.argv) == 4 and sys.argv[1] == "own":
        print(json.dumps(kicad_write_own(os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]))))
        sys.stdout.flush()
        sys.exit(0)
    sys.stderr.write("usage: python ownpro.py own <original .kicad_pcb> <outdir>\n")
    sys.exit(2)
