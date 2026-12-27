"""Make one v1.7.4 task from one v1.7.3 task. Runs under KiCad's own Python, one process per board; clean_tasks.py drives it.

  <kicad python> clean_worker.py SOURCE_CASE_DIR OUT_CASE_DIR WORK_DIR

The graded board is the master. From it, one file is written and used on both sides, so the exam and the graded board cannot differ.
Removed: teardrop areas and tuning patterns of the finished routing, title block, values of text variables, project names and paths.
Repaired: shared ids, net class sizes that break the board's own rules.
Excused: starved_thermal and isolated_copper errors the empty board already has.
Tracks, pads, parts, outline and every other copper area stay as they are; this is checked at the end.
"""
import json
import os
import re
import shutil
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "for_score/benchmark_v1.7.4"
SRC, OUT, WORK = (Path(a).resolve() for a in sys.argv[1:4])
WORK.mkdir(parents=True, exist_ok=True)
os.environ.update(KICAD_CONFIG_HOME=str(WORK), TEMP=str(WORK), TMP=str(WORK), OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
sys.path[:0] = [str(S), str(S / "vendor"), str(S / "deps"), str(ROOT / "prepare")]
import tempfile  # noqa: E402

tempfile.tempdir = str(WORK)
from common17 import VERSION, jdump, read  # noqa: E402
import board as _quiet  # noqa: E402,F401  (KiCad's messages go to stderr, not to a dialog)
import pcbnew as k  # noqa: E402
import exam_native  # noqa: E402
from exam_native import native_report  # noqa: E402
from exam_waivers import classify, waiver_identity  # noqa: E402
from legacy_ids import normalize  # noqa: E402

OWN = ("starved_thermal", "isolated_copper")
SIZES = {"track_width", "annular_width", "drill_out_of_range", "via_diameter", "padstack"}
T0 = time.monotonic()
note = {"id": SRC.name}


_run = exam_native.subprocess.run


def patient_run(command, **kw):
    """kicad-cli now and then stops working for good when the PC is short of memory. Same command again, up to three times."""
    for limit in (300, 600, 1500):
        try:
            return _run(command, **dict(kw, timeout=limit))
        except exam_native.subprocess.TimeoutExpired:
            note["cli_restarts"] = note.get("cli_restarts", 0) + 1
    raise RuntimeError("KiCad's check did not finish in three tries")


exam_native.subprocess.run = patient_run


def write_text(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def mask(value):
    """Same length, so texts drawn from the variable keep their size; the words are gone."""
    return re.sub(r"\w", "X", value) if isinstance(value, str) else value


# ---------------------------------------------------------------- project file
def clean_project(pro, floor_mm):
    """Names and paths out; class sizes up to the least the board's own rules accept. No rule is touched."""
    pro.setdefault("meta", {})["filename"] = "input.kicad_pro"
    if pro.get("text_variables"):
        note["text_variables"] = len(pro["text_variables"])
        pro["text_variables"] = {key: mask(v) for key, v in pro["text_variables"].items()}
    pcb = pro.get("pcbnew") or {}
    if pcb.get("last_paths"):
        pcb["last_paths"] = {key: "" for key in pcb["last_paths"]}
    if pcb.get("page_layout_descr_file"):
        pcb["page_layout_descr_file"] = ""
    rules = ((pro.get("board") or {}).get("design_settings") or {}).get("rules") or {}
    least = {key: float(rules.get(key) or 0) for key in (
        "min_track_width", "min_via_diameter", "min_through_hole_diameter", "min_via_annular_width", "min_microvia_diameter", "min_microvia_drill")}
    track = max(least["min_track_width"], floor_mm)
    changed = []

    def up(c, key, value):
        old = c.get(key)
        if isinstance(old, (int, float)) and 0 < old < value - 1e-9:
            changed.append([c["name"], key, old, round(value, 6)])
            c[key] = round(value, 6)
    for c in classes(pro):
        up(c, "track_width", track)
        up(c, "diff_pair_width", track)
        up(c, "via_drill", least["min_through_hole_diameter"])
        up(c, "via_diameter", max(least["min_via_diameter"], (c.get("via_drill") or 0) + 2 * least["min_via_annular_width"]))
        up(c, "microvia_drill", least["min_microvia_drill"])
        up(c, "microvia_diameter", least["min_microvia_diameter"])
    note["class_sizes"] = changed
    return pro


def classes(pro):
    return (pro.get("net_settings") or {}).get("classes") or []


# ---------------------------------------------------------------- board file
def strip_text(src, dst):
    """On a file KiCad 10 has just written (one tab per level): drop whole objects that show the finished routing or name the project."""
    count, block, kind = Counter(), None, ""
    with open(src, encoding="utf-8") as f, open(dst, "w", encoding="utf-8", newline="\n") as to:
        for line in f:
            s = line.rstrip("\r\n")
            if block is None:
                m = re.match(r"\t\((zone|title_block|generated|property)\b", s)
                if not m:
                    to.write(s + "\n")
                    continue
                kind = m[1]
                if kind == "property":
                    # Board-level copy of the project's text variables.
                    m = re.fullmatch(r'(\t\(property "(?:[^"\\]|\\.)*" )"((?:[^"\\]|\\.)*)"\)', s)
                    if m is None:
                        raise ValueError("unexpected board property " + s[:60])
                    to.write(m[1] + '"' + mask(m[2]) + '")\n')
                    count["property"] += 1
                    continue
                block = [s]
                if s.count("(") == s.count(")"):
                    raise ValueError("unexpected one-line object " + s[:60])
                continue
            block.append(s)
            if s == "\t)":
                if kind == "zone" and not any(x.startswith("\t\t(attr") and "teardrop" in "".join(block[i:i + 4]) for i, x in enumerate(block)):
                    to.write("\n".join(block) + "\n")
                else:
                    count[kind] += 1
                block = None
    if block is not None:
        raise ValueError("unfinished object at the end of the board")
    return count


def load(p):
    b = k.LoadBoard(str(p))
    if b is None:
        raise ValueError(f"cannot load {p}")
    return b


def save(b, p):
    if not k.SaveBoard(str(p), b, True):
        raise RuntimeError(f"cannot write {p}")


def picture(b):
    """What must not change: parts, pads, outline, graphics on copper, copper areas and rule areas (without teardrops)."""
    names = [b.GetLayerName(x) for x in b.GetEnabledLayers().CuStack()]
    parts = sorted((f.GetReference(), f.GetPosition().x, f.GetPosition().y, round(f.GetOrientationDegrees() % 360, 6), f.IsFlipped(),
                    tuple(sorted((p.GetNumber(), p.GetNetname(), p.GetPosition().x, p.GetPosition().y, p.GetSize().x, p.GetSize().y, p.GetDrillSize().x,
                                  int(p.GetShape()), int(p.GetAttribute())) for p in f.Pads()))) for f in b.GetFootprints())
    areas = sorted((z.GetNetname(), tuple(z.GetLayerSet().Seq()), z.Outline().Format(), z.GetAssignedPriority(), z.GetLocalClearance() or 0, z.GetMinThickness(),
                    int(z.GetPadConnection()), z.GetThermalReliefGap(), z.GetThermalReliefSpokeWidth(), z.GetIsRuleArea())
                   for z in b.Zones() if not z.IsTeardropArea())
    shapes = Counter((d.GetClass(), d.GetLayer(), d.GetPosition().x, d.GetPosition().y) for d in b.GetDrawings() if d.IsOnCopperLayer() or d.GetLayer() == k.Edge_Cuts)
    return dict(layers=names, parts=parts, areas=areas, shapes=sorted(shapes.items()), tracks=len(b.GetTracks()))


def shapes_moved(a, b):
    """Largest shift in nm between two lists of shapes, None if they are not the same shapes. Old files store an arc in another way,
    which moves its computed centre by some nm; the scorer itself accepts 100 nm."""
    x, y = Counter(dict(a)), Counter(dict(b))
    lost, new, most = list((x - y).elements()), list((y - x).elements()), 0
    if len(lost) != len(new):
        return None
    for c, layer, u, v in lost:
        near = [q for q in new if q[:2] == (c, layer) and abs(q[2] - u) <= 100 and abs(q[3] - v) <= 100]
        if not near:
            return None
        best = min(near, key=lambda q: abs(q[2] - u) + abs(q[3] - v))
        most = max(most, abs(best[2] - u), abs(best[3] - v))
        new.remove(best)
    return most


# ---------------------------------------------------------------- net class probe
def probe(board_file, out):
    """Far outside the board: one track per net class and copper layer, with the class's single and pair width, and one via per class.
    Returns the size errors KiCad's check finds on them."""
    # A new folder each time: KiCad keeps the settings of a project it has seen in this process.
    out.mkdir(parents=True, exist_ok=True)
    for ext in ("kicad_pcb", "kicad_pro", "kicad_dru"):
        shutil.copyfile(board_file.with_suffix("." + ext), out / f"base.{ext}")
    b = load(out / "base.kicad_pcb")
    layers = [x for x in b.GetEnabledLayers().CuStack()]
    seen = {}
    for name in read(OUT / "exam/challenge.json")["editable"]:
        net = b.FindNet(name)
        if net is None:
            continue
        c = net.GetNetClassSlow()
        seen.setdefault((c.GetName(), c.GetTrackWidth(), c.GetDiffPairWidth() if c.HasDiffPairWidth() else 0, c.GetViaDiameter(), c.GetViaDrill()), net)
    box, mm = b.GetBoardEdgesBoundingBox(), 1000000
    x0, y0, i, mine = box.GetRight() + 20 * mm, box.GetTop(), 0, {}
    for (name, w, pair, dia, drill), net in seen.items():
        for layer in layers:
            for width, what in ((w, "track_width"), (pair, "diff_pair_width")):
                if width <= 0 or (what == "diff_pair_width" and width == w):
                    continue
                t = k.PCB_TRACK(b)
                x, y = x0 + (i % 12) * 12 * mm, y0 + (i // 12) * 4 * mm
                t.SetStart(k.VECTOR2I(x, y))
                t.SetEnd(k.VECTOR2I(x + 3 * mm, y))
                t.SetWidth(width)
                t.SetLayer(layer)
                t.SetNet(net)
                b.Add(t)
                mine[t.m_Uuid.AsString()] = (name, what, width / 1e6, b.GetLayerName(layer))
                i += 1
        v = k.PCB_VIA(b)
        v.SetPosition(k.VECTOR2I(x0 + (i % 12) * 12 * mm, y0 + (i // 12) * 4 * mm))
        v.SetDrill(max(drill, 1))
        v.SetWidth(max(dia, 1))
        v.SetNet(net)
        b.Add(v)
        mine[v.m_Uuid.AsString()] = (name, "via", [dia / 1e6, drill / 1e6], "all")
        i += 1
    save(b, out / "probe.kicad_pcb")
    native_report(out / "probe.kicad_pcb", board_file, out / "n")
    bad = []
    for v in read(out / "n/drc.json")["violations"]:
        for it in v["items"]:
            if it.get("uuid") in mine and v["severity"] == "error" and v["type"] in SIZES:
                bad.append((*mine[it["uuid"]], v["type"], v["description"]))
    return bad, len(seen), len(layers)


def follow_rules(pro, bad, bounds, start):
    """A custom rule of the board asks for another width than the class gives: take the nearest width that every layer accepts.
    Some boards ask for different widths outside and inside, and a class holds one: then the outer layers decide, and on inner
    layers the board's own layer rule, which is part of the task, says what to draw. `bounds` keeps what earlier rounds told,
    `start` the class's own width, so nothing moves further than it must."""
    changed = []
    for name, what, size, layer, kind, text in bad:
        if what == "via":
            continue
        m = re.search(r"(最小|最大|\bmin|\bmax)[^\d]*?([\d.]+)\s*mm", text)
        part = next((x for x in name.split(",") for c in classes(pro) if c["name"] == x and isinstance(c.get(what), (int, float))), None)
        if m and part:
            side = 0 if m[1] in ("最小", "min") else 1
            old = bounds.setdefault((part, what), {}).setdefault(layer, [0.0, 1e9])
            old[side] = max(old[0], float(m[2])) if side == 0 else min(old[1], float(m[2]))
    for (part, what), rows in bounds.items():
        c = next(c for c in classes(pro) if c["name"] == part)
        for use in (list(rows), [x for x in rows if x in ("F.Cu", "B.Cu")]):
            low, high = max([rows[x][0] for x in use] or [0]), min([rows[x][1] for x in use] or [1e9])
            if low <= high:
                new = min(max(start.setdefault((part, what), c[what]), low), high)
                if abs(new - c[what]) > 1e-9:
                    changed.append([part, what, c[what], new])
                    c[what] = new
                break
    return changed


# ---------------------------------------------------------------- one task
def main():
    spec = read(SRC / "exam/challenge.json")
    before = {s: read(SRC / s / "input.kicad_pro") for s in ("exam", "fixed")}
    assert before["exam"] == before["fixed"], "project files differ"
    assert (SRC / "exam/input.kicad_dru").read_bytes() == (SRC / "fixed/input.kicad_dru").read_bytes(), "rule files differ"

    # challenge: neutral names (same family, same code), this version, same limits and weights
    import hashlib
    config, old = read(S / "config.json"), spec["scales"]["config"]
    assert {a: v for a, v in config.items() if a != "version"} == {a: v for a, v in old.items() if a != "version"}, "configuration changed"
    new = dict(spec, version=VERSION, board_id=spec["id"], family_id="f" + hashlib.sha256(("family:" + spec["family_id"]).encode()).hexdigest()[:10],
               scales=dict(spec["scales"], config=config))
    write_text(OUT / "exam/challenge.json", jdump(new) + "\n")

    a = WORK / "a"
    a.mkdir(exist_ok=True)
    for ext in ("kicad_pcb", "kicad_pro", "kicad_dru"):
        shutil.copyfile(SRC / "fixed" / f"input.{ext}", a / f"input.{ext}")
    b = load(a / "input.kicad_pcb")
    was = picture(b)
    note["teardrops"] = sum(z.IsTeardropArea() for z in b.Zones())
    note["new_ids"] = normalize(b, k)
    assert was["tracks"] == 0, "graded board has tracks"
    save(b, WORK / "saved.kicad_pcb")
    del b
    removed = strip_text(WORK / "saved.kicad_pcb", WORK / "stripped.kicad_pcb")
    note["removed"] = dict(removed)
    assert removed["zone"] == note["teardrops"], ("teardrops", removed["zone"], note["teardrops"])

    # second pass through KiCad: members of removed objects leave their groups, empty groups go
    floor = spec["scales"]["manufacturing"]["floor_nm"] / 1e6
    pro = clean_project(before["fixed"], floor)
    write_text(WORK / "stripped.kicad_pro", json.dumps(pro, ensure_ascii=False, indent=2) + "\n")
    b = load(WORK / "stripped.kicad_pcb")
    empty = [g for g in b.Groups() if not len(g.GetItems())]
    for g in empty:
        b.Remove(g)
    note["empty_groups"] = len(empty)
    note["generators_left"] = len(list(b.Generators()))
    now = picture(b)
    for key in was:
        assert key == "shapes" or was[key] == now[key], "changed by cleaning: " + key
    note["shapes_moved_nm"] = shapes_moved(was["shapes"], now["shapes"])
    assert note["shapes_moved_nm"] is not None, "changed by cleaning: shapes"
    note.update(parts=len(now["parts"]), areas=len(now["areas"]), layers=len(now["layers"]))
    del was, now
    fixed = OUT / "fixed"
    fixed.mkdir(parents=True, exist_ok=True)
    save(b, fixed / "input.kicad_pcb")
    del b
    shutil.copyfile(SRC / "fixed/input.kicad_dru", fixed / "input.kicad_dru")
    write_text(fixed / "input.kicad_pro", json.dumps(pro, ensure_ascii=False, indent=2) + "\n")

    # net classes: what the project rules cannot say, KiCad's own check says
    rounds, bounds, start = [], {}, {}
    for n in range(5):
        bad, note["class_groups"], _ = probe(fixed / "input.kicad_pcb", WORK / f"probe{n}")
        rounds.append(len(bad))
        step = follow_rules(pro, bad, bounds, start) if bad else []
        if not step:
            break
        note["class_sizes"] += step
        write_text(fixed / "input.kicad_pro", json.dumps(pro, ensure_ascii=False, indent=2) + "\n")
    note["probe_errors"], note["probe_left"] = rounds, [list(x) for x in bad][:12]
    note["probe_left_outer"] = sum(x[3] in ("F.Cu", "B.Cu", "all") for x in bad)

    # empty board: excuse the two kinds it has already, list anything else that would count
    native_report(fixed / "input.kicad_pcb", fixed / "input.kicad_pcb", WORK / "native", include_warnings=True)
    report, roles = read(WORK / "native/drc.json"), read(WORK / "native/roles.json")
    policy = read(SRC / "fixed/waivers.json")
    first, _ = classify(report, roles, policy)
    note["blank_before"] = {t: n for t, n in first["types"].items() if t != "unconnected_items"}
    have = {e["signature"] for e in policy["entries"]}
    count, proof = Counter(), {}
    for v in report["violations"]:
        if v["type"] in OWN and v["severity"] in ("warning", "error"):
            key = waiver_identity(v, roles, policy.get("paired_fixed", False))
            if key and key not in have:
                count[key] += 1
                proof[key] = {x: v[x] for x in ("type", "severity", "items", "description")}
    policy["entries"] = sorted([*policy["entries"], *(dict(signature=s, count=n, evidence=proof[s]) for s, n in count.items())], key=lambda e: e["signature"])
    write_text(fixed / "waivers.json", jdump(policy) + "\n")
    last, _ = classify(report, roles, policy)
    note["excused"] = {t: sum(n for s, n in count.items() if proof[s]["severity"] == "error" and proof[s]["type"] == t) for t in OWN}
    note["blank_after"] = {t: n for t, n in last["types"].items() if t != "unconnected_items"}
    note["open_listed"] = last["types"].get("unconnected_items", 0)
    note["waived"] = last["waived"]

    for ext in ("kicad_pcb", "kicad_pro", "kicad_dru"):
        shutil.copyfile(fixed / f"input.{ext}", OUT / "exam" / f"input.{ext}")
    note["seconds"] = round(time.monotonic() - T0, 1)
    write_text(WORK / "note.json", json.dumps(note, ensure_ascii=False) + "\n")
    print("DONE", json.dumps(note, ensure_ascii=False)[:600])


main()
