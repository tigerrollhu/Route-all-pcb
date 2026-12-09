"""KiCad python side of judge_hard.py: one board load per call.

  KiCad9 python judge_hard_k.py <in.kicad_pcb> <out.json> [--refill <saved.kicad_pcb>] [--fromto <terms.json>]

Loads the board once and writes <out.json>:
  stats   harness\\kboard.py stats() (the numbers evaluate.board_stats reports; net_wl_mm dropped)
  snap    tools\\fp_compare.py snap() (placement, pads, zones, min widths) of the same loaded board
  tracks  every track as [net name, KiCad layer id, width, ax, ay, bx, by] (nm); arcs as chords within
          100 nm (router\\py\\ingest.py arc_chords, SAG_HARD: the chords ingest uses for the human copper)
  vias    [net name, x, y]
With --refill the zones are refilled first (harness\\kboard.py refill(), its watchdog included) and the
board is saved to <saved.kicad_pcb>; stats/snap/tracks are then taken on the refilled board.
With --fromto (a JSON list of [F, T] wildcard pairs) it adds `fromto`: tools\\fromto_paths_k.py analyse() on
the same (refilled) board, i.e. whether KiCad's from-to cache can store a path for each pair.
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "harness"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import kquiet  # noqa: E402,F401  (must precede pcbnew)
import pcbnew  # noqa: E402
import kboard  # noqa: E402
import fp_compare  # noqa: E402
from ingest import SAG_HARD, arc_chords  # noqa: E402


def dump_copper(b):
    tracks, vias = [], []
    for t in b.GetTracks():
        tt = t.Type()
        if tt == pcbnew.PCB_VIA_T:
            p = t.GetPosition()
            vias.append([t.GetNetname(), int(p.x), int(p.y)])
            continue
        net, layer, w = t.GetNetname(), int(t.GetLayer()), int(t.GetWidth())
        if tt == pcbnew.PCB_ARC_T:
            s, m, e = t.GetStart(), t.GetMid(), t.GetEnd()
            pts, _ = arc_chords((int(s.x), int(s.y)), (int(m.x), int(m.y)), (int(e.x), int(e.y)), sag=SAG_HARD)
            for a2, b2 in zip(pts[:-1], pts[1:]):
                if a2 != b2:
                    tracks.append([net, layer, w, a2[0], a2[1], b2[0], b2[1]])
        else:
            a, e = t.GetStart(), t.GetEnd()
            if a.x == e.x and a.y == e.y:
                continue
            tracks.append([net, layer, w, int(a.x), int(a.y), int(e.x), int(e.y)])
    return tracks, vias


def main():
    src, out = sys.argv[1], sys.argv[2]
    saved = sys.argv[sys.argv.index("--refill") + 1] if "--refill" in sys.argv else None
    res = {"src": src, "times": {}}
    t0 = time.time()
    b = pcbnew.LoadBoard(src)
    res["times"]["load_s"] = round(time.time() - t0, 2)
    if saved:
        t1 = time.time()
        ok, changed = kboard.refill(b)
        res["refill_ok"] = bool(ok)
        res["refill_uuid_dedupe"] = len(changed)
        pcbnew.SaveBoard(saved, b)
        res["saved"] = saved
        res["times"]["refill_save_s"] = round(time.time() - t1, 2)
    t2 = time.time()
    st = kboard.stats(b)
    st.pop("net_wl_mm", None)
    res["stats"] = st
    load = pcbnew.LoadBoard
    pcbnew.LoadBoard = lambda *a, **k: b  # fp_compare.snap() loads by path: hand it this board
    try:
        res["snap"] = fp_compare.snap(src)
    finally:
        pcbnew.LoadBoard = load
    res["tracks"], res["vias"] = dump_copper(b)
    res["times"]["stats_snap_s"] = round(time.time() - t2, 2)
    if "--fromto" in sys.argv:  # judge_hard --fromto-false: which A.fromTo() terms can match on this board
        import fromto_paths_k
        with open(sys.argv[sys.argv.index("--fromto") + 1], encoding="utf-8") as f:
            terms = json.load(f)
        res["fromto"] = fromto_paths_k.analyse(b, terms)
        res["times"]["fromto_s"] = res["fromto"]["s"]
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f)
    print("ok", out, "tracks", len(res["tracks"]), "vias", len(res["vias"]), json.dumps(res["times"]))


if __name__ == "__main__":
    main()
