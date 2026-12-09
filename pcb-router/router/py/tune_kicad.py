"""M6 harness: put a tuned routes file onto the human's board for the KiCad judge. Owner: M6 (agent), 2026-11-14.

  venv python tune_kicad.py apply <board.pcbr> <human.routes> <tuned.routes> <ref.kicad_pcb> <out.kicad_pcb>

The tuned routes hold the human copper (the input of `untune`) minus what untune / tune removed plus the tracks they
added (flags U / M, H prefix for human-format copper: pid -1, any angle or off-profile width). Instead of writing all
copper back (arcs would come back as chords and change the human's lengths), the human board is edited:
  - a KiCad segment / arc of a net is removed when the human routes have it (same layer and end points; an arc = its
    chord group's first and last point) and the tuned routes no longer do;
  - every tuned track with U or M in its flags is added as a PCB_TRACK.
Zones are not refilled here (judge_hard refills). The KiCad step runs under pipeline.kicad_lock.

Internal mode, KiCad python:  python tune_kicad.py --kicad-apply <ref.kicad_pcb> <edit.json> <out.kicad_pcb> <stats.json>
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, "..", "..", "harness"))
sys.path.insert(0, HERE)
sys.path.insert(0, HARNESS)


def _key(layer, a, b):
    a, b = tuple(int(v) for v in a), tuple(int(v) for v in b)
    return (layer, min(a, b), max(a, b))


def item_keys(routes, board, nets, human_only=False):
    """Keys of the KiCad items behind a routes file's tracks of `nets`: segments (layer, a, b) and arcs
    (layer, first point, last point) of each chord group (ARC records). human_only: without the tracks untune / tune
    added (U / M), so a human segment that a new track happens to repeat is still removed (H22 RAM_A1: +0.81 mm)."""
    lay = [l["name"] for l in board["layers"]]
    tr = routes["tracks"]
    if human_only:
        tr = [t if not ("U" in t["flags"] or "M" in t["flags"]) else dict(t, net=-1) for t in tr]
    in_arc = set()
    arcs = set()
    for g in routes.get("arcs", []):
        t0, n = g["t0"], g["n"]
        if n <= 0 or t0 + n > len(tr):
            continue
        f, l = tr[t0], tr[t0 + n - 1]
        if f["net"] not in nets:
            continue
        in_arc.update(range(t0, t0 + n))
        arcs.add(_key(lay[f["layer"]], f["a"], l["b"]))
    segs = set()
    for i, t in enumerate(tr):
        if i in in_arc or t["net"] not in nets:
            continue
        segs.add(_key(lay[t["layer"]], t["a"], t["b"]))
    return segs, arcs


def edit_json(board, human, tuned):
    """What the KiCad side removes and adds."""
    names = [n["name"] for n in board["nets"]]
    lay = [l["name"] for l in board["layers"]]
    changed = set(t["net"] for t in tuned["tracks"] if ("U" in t["flags"] or "M" in t["flags"]))
    hs, ha = item_keys(human, board, changed)
    ts, ta = item_keys(tuned, board, changed, human_only=True)
    rm_s = sorted(hs - ts)
    rm_a = sorted(ha - ta)
    add = [{"net": names[t["net"]], "layer": lay[t["layer"]], "width": int(t["width"]),
            "a": [int(t["a"][0]), int(t["a"][1])], "b": [int(t["b"][0]), int(t["b"][1])]}
           for t in tuned["tracks"] if ("U" in t["flags"] or "M" in t["flags"])]
    return {"nets": sorted(names[n] for n in changed),
            "remove_segs": [[k[0], list(k[1]), list(k[2])] for k in rm_s],
            "remove_arcs": [[k[0], list(k[1]), list(k[2])] for k in rm_a],
            "add": add}


# ------------------------------------------------------------------------------------------------ KiCad side

def kicad_apply(ref, edit_path, out_pcb, stats_out):
    import kquiet  # noqa: F401  (must precede pcbnew)
    import pcbnew
    t0 = time.time()
    b = pcbnew.LoadBoard(ref)
    with open(edit_path, encoding="utf-8") as f:
        ed = json.load(f)
    name2id = {b.GetLayerName(l): l for l in b.GetEnabledLayers().CuStack()}
    id2name = {v: k for k, v in name2id.items()}
    nets = set(ed["nets"])
    rs = set((k[0], tuple(k[1]), tuple(k[2])) for k in ed["remove_segs"])
    ra = set((k[0], tuple(k[1]), tuple(k[2])) for k in ed["remove_arcs"])
    gone = []
    for t in list(b.GetTracks()):
        cls = t.GetClass()
        if cls not in ("PCB_TRACK", "PCB_ARC") or t.GetNetname() not in nets:
            continue
        s, e = t.GetStart(), t.GetEnd()
        k = (id2name.get(t.GetLayer(), "?"), min((s.x, s.y), (e.x, e.y)), max((s.x, s.y), (e.x, e.y)))
        if (cls == "PCB_TRACK" and k in rs) or (cls == "PCB_ARC" and k in ra):
            gone.append((cls, k))
            b.Remove(t)
    netcache = {}
    added = 0
    for t in ed["add"]:
        s = pcbnew.PCB_TRACK(b)
        s.SetStart(pcbnew.VECTOR2I(t["a"][0], t["a"][1]))
        s.SetEnd(pcbnew.VECTOR2I(t["b"][0], t["b"][1]))
        s.SetWidth(t["width"])
        s.SetLayer(name2id[t["layer"]])
        if t["net"] not in netcache:
            netcache[t["net"]] = b.FindNet(t["net"])
        n = netcache[t["net"]]
        if n is not None:
            s.SetNet(n)
        b.Add(s)
        added += 1
    pcbnew.SaveBoard(out_pcb, b)
    st = {"removed_segs": sum(1 for c, _ in gone if c == "PCB_TRACK"), "removed_arcs": sum(1 for c, _ in gone if c == "PCB_ARC"),
          "asked_segs": len(rs), "asked_arcs": len(ra), "added": added, "s": round(time.time() - t0, 2)}
    with open(stats_out, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def kicad_len_rules(pcb, out_txt):
    """FORMAT item 16 lines (via heights in KiCad 9's matched-length DRC) of a board, by calib_hard.length_rules."""
    import kquiet  # noqa: F401
    import pcbnew
    import calib_hard
    b = pcbnew.LoadBoard(pcb)
    cu = list(b.GetEnabledLayers().CuStack())
    lines = calib_hard.length_rules(b, cu)
    with open(out_txt, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


# ------------------------------------------------------------------------------------------------ venv side

def default_stackup_rules(ref_pcb, n_cu):
    """len_d / len_tail for a board file without `(stackup ...)`: KiCad 9 then uses BOARD_STACKUP::
    BuildDefaultStackupList: copper 35 um on every layer, solder mask 10 um per enabled mask layer, the rest of the
    board thickness split evenly over the n-1 dielectrics (integer nm). GetLayerDistance = half of each end copper plus
    everything between. Check: H22 (4 layers, 1.6 mm) gives 1.545 mm per through via = KiCad's DRC (RAM_UDM 15.4492 mm
    of track + 2 vias = 18.5392 mm)."""
    import re
    with open(ref_pcb, encoding="utf-8", errors="replace") as f:
        txt = f.read()
    m = re.search(r"\(general\s*\(thickness\s+([\d.]+)\)", txt)
    th = int(round(float(m.group(1)) * 1e6)) if m else 1600000
    cu = 35000
    masks = sum(1 for nm in ("F.Mask", "B.Mask") if re.search(r"\(\d+\s+\"%s\"" % re.escape(nm), txt))
    diel = (th - cu * n_cu - 10000 * masks) // max(1, n_cu - 1)
    out = []
    for i in range(n_cu):
        for j in range(i + 1, n_cu):
            out.append("RULE len_d_%d_%d %d" % (i, j, (j - i) * (diel + cu)))
    for i in range(n_cu):
        out.append("RULE len_tail_%d %d" % (i, cu // 2 + (n_cu - 1 - i) * (diel + cu)))
    return out


def board_with_len_rules(board_pcbr, ref_pcb, out_pcbr, lock=None):
    """A copy of board.pcbr with the item-16 RULE len_* lines of the KiCad board (the HT ingests of 11-14 lack them,
    while KiCad 9 counts via heights: H22 RAM_UDM is 15.45 mm of track and 18.54 mm in KiCad's skew check).
    Lines already present are kept as they are. Returns the number of lines added."""
    from kicad_env import KICAD_PY, kicad_env
    with open(board_pcbr, encoding="ascii") as f:
        lines = f.read().split("\n")
    if any(x.startswith("RULE len_") for x in lines):
        with open(out_pcbr, "w", encoding="ascii", newline="\n") as f:
            f.write("\n".join(lines))
        return 0
    tmp = out_pcbr + ".len.txt"

    def run():
        p = subprocess.run([KICAD_PY, os.path.abspath(__file__), "--len-rules", ref_pcb, tmp], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=kicad_env(), timeout=900)
        if p.returncode != 0:
            raise RuntimeError("len rules failed: %s %s" % (p.stdout[-800:], p.stderr[-800:]))
    if lock is None:
        run()
    else:
        with lock():
            run()
    with open(tmp, encoding="ascii") as f:
        new = [x for x in f.read().split("\n") if x.startswith("RULE len_")]
    if not any(x.startswith("RULE len_d_") for x in new):
        new += default_stackup_rules(ref_pcb, sum(1 for x in lines if x.startswith("LAYER ")))
    last = max(i for i, x in enumerate(lines) if x.startswith("RULE "))
    lines[last + 1:last + 1] = new
    with open(out_pcbr, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines))
    return len(new)


def apply(board_pcbr, human_routes, tuned_routes, ref_pcb, out_pcb, lock=None):
    import pcbr_io
    from kicad_env import KICAD_PY, kicad_env
    board = pcbr_io.read_board(board_pcbr)
    ed = edit_json(board, pcbr_io.read_routes(human_routes), pcbr_io.read_routes(tuned_routes))
    od = os.path.dirname(os.path.abspath(out_pcb))
    ep = os.path.join(od, "tune_edit.json")
    sp = os.path.join(od, "tune_apply_stats.json")
    with open(ep, "w", encoding="utf-8") as f:
        json.dump(ed, f)

    def run():
        p = subprocess.run([KICAD_PY, os.path.abspath(__file__), "--kicad-apply", ref_pcb, ep, out_pcb, sp],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=kicad_env(), timeout=1800)
        if p.returncode != 0:
            raise RuntimeError("tune_kicad apply failed: %s %s" % (p.stdout[-1500:], p.stderr[-1500:]))
    if lock is None:
        run()
    else:
        with lock():
            run()
    with open(sp, encoding="utf-8") as f:
        st = json.load(f)
    st["nets"] = len(ed["nets"])
    return st


def main(argv):
    if len(argv) >= 6 and argv[1] == "--kicad-apply":
        kicad_apply(argv[2], argv[3], argv[4], argv[5])
        return 0
    if len(argv) == 4 and argv[1] == "--len-rules":
        kicad_len_rules(argv[2], argv[3])
        return 0
    if len(argv) == 7 and argv[1] == "apply":
        from pipeline import kicad_lock
        print(json.dumps(apply(argv[2], argv[3], argv[4], argv[5], argv[6], lock=kicad_lock)))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
