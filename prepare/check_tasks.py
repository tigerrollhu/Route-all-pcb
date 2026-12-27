"""Acceptance of the cleaned tasks against v1.7.3, file by file. Reads only.

  python check_tasks.py --source CATALOG_OF_v1.7.3 [--tasks build/tasks] [--log reports/clean.jsonl] [--cases ...]

Every line of the summary must end in 0 or in the expected number. Exit code 1 if something is wrong.
"""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRO_MAY_CHANGE = {"meta.filename", "pcbnew.last_paths", "pcbnew.page_layout_descr_file", "text_variables", "net_settings.classes", "schematic", "sheets", "libraries"}
SIZE_KEYS = {"track_width", "diff_pair_width", "via_diameter", "via_drill", "microvia_diameter", "microvia_drill"}
SPEC_MAY_CHANGE = {"version", "board_id", "family_id", "scales.config.version"}


def sha(p):
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def flat(o, stop=(), path=""):
    if isinstance(o, dict) and path not in stop:
        for key, v in o.items():
            yield from flat(v, stop, f"{path}.{key}" if path else key)
    else:
        yield path, o


def differences(a, b, stop=()):
    x, y = dict(flat(a, stop)), dict(flat(b, stop))
    return {key for key in x.keys() | y.keys() if x.get(key) != y.get(key)}


def board_facts(p, words):
    """Line by line: kinds of objects directly under the board, zone ids, stored fills, lines that still spell the project's name."""
    kinds, ids, fills, named, zone, tear = Counter(), Counter(), 0, Counter(), False, 0
    with open(p, encoding="utf-8") as f:
        for line in f:
            s = line.rstrip("\r\n")
            m = re.match(r"\t\((\w+)", s)
            if m:
                kinds[m[1]] += 1
                zone = m[1] == "zone"
            elif zone and s.startswith("\t\t(uuid "):
                ids[s] += 1
            elif zone and "(teardrop" in s:
                tear += 1
            fills += "(filled_polygon" in s
            if words:
                low = s.lower()
                if any(w in low for w in words):
                    named[re.match(r"\s*\(?(\w*)", s)[1] or "text"] += 1
    return kinds, ids, fills, named, tear


def words_of(board_id, case):
    """The project's own name in the old board_id, e.g. 12_Some-Board_4L_BGA-DDR2_KiCad -> some-board."""
    parts = board_id.split("_")
    name = parts[1] if len(parts) > 1 and parts[0] == case else parts[0]
    return [name.lower()] if len(name) >= 6 and name.lower() != case.lower() else []


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--tasks", type=Path, default=ROOT / "build/tasks")
    p.add_argument("--log", type=Path, default=ROOT / "reports/clean.jsonl")
    p.add_argument("--cases", nargs="*")
    p.add_argument("--out", type=Path, default=ROOT / "reports/check.json")
    a = p.parse_args()
    cases = a.cases or sorted(d.name for d in a.source.iterdir() if (d / "exam/challenge.json").is_file())
    log = {}
    for line in a.log.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        log[r["id"]] = r
    wrong, family, rows = defaultdict(list), defaultdict(set), []
    for c in cases:
        old, new = a.source / c, a.tasks / c
        if not (new / "exam/challenge.json").is_file() or "error" in log.get(c, {"error": 1}):
            wrong["task missing"].append(c)
            continue
        for ext in ("kicad_pcb", "kicad_pro", "kicad_dru"):
            if sha(new / f"exam/input.{ext}") != sha(new / f"fixed/input.{ext}"):
                wrong["exam and graded file differ"].append((c, ext))
        if (old / "fixed/input.kicad_dru").read_bytes() != (new / "fixed/input.kicad_dru").read_bytes():
            wrong["the board's own rules changed"].append(c)
        s0, s1 = (json.loads((d / "exam/challenge.json").read_text(encoding="utf-8-sig")) for d in (old, new))
        if s1["board_id"] != c or s1["id"] != c:
            wrong["project name in board_id"].append(c)
        family[s0["family_id"]].add(s1["family_id"])
        extra = differences(s0, s1) - SPEC_MAY_CHANGE
        if extra:
            wrong["task text changed elsewhere"].append((c, sorted(extra)[:4]))
        q0, q1 = (json.loads((d / "fixed/input.kicad_pro").read_text(encoding="utf-8-sig")) for d in (old, new))
        extra = differences(q0, q1, PRO_MAY_CHANGE) - PRO_MAY_CHANGE
        extra = {k for k in extra if k.split(".")[0] not in PRO_MAY_CHANGE}
        if extra:
            wrong["project file changed elsewhere"].append((c, sorted(extra)[:4]))
        sizes = []
        for x, y in zip(q0["net_settings"].get("classes") or [], q1["net_settings"].get("classes") or [], strict=True):
            sizes += [[x["name"], k, x[k], y[k]] for k in x if k in SIZE_KEYS and x[k] != y[k]]
            if {k for k in x if x[k] != y.get(k)} - SIZE_KEYS or x.keys() != y.keys():
                wrong["net class changed elsewhere"].append((c, x["name"]))
        words = words_of(s0["board_id"], c)
        kinds, ids, fills, named, tear = board_facts(new / "fixed/input.kicad_pcb", words)
        for key, n in (("teardrop areas", tear), ("title block", kinds["title_block"]), ("tuning patterns", kinds["generated"]), ("stored fills", fills),
                       ("tracks or vias on the empty board", kinds["segment"] + kinds["via"] + kinds["arc"]), ("areas that share an id", sum(n for n in ids.values() if n > 1))):
            if n:
                wrong[key].append((c, n))
        r = log[c]
        if r["blank_after"]:
            wrong["errors of the empty board that would count"].append((c, r["blank_after"]))
        if r.get("probe_left_outer"):
            wrong["class size against the board's rules"].append((c, r["probe_left_outer"]))
        for f in ("fixed/input.kicad_pro", "fixed/input.kicad_dru", "exam/challenge.json"):
            text = (new / f).read_text(encoding="utf-8-sig").lower()
            named[f] += sum(text.count(x) for x in words)
        named = +named
        rows.append(dict(id=c, named=dict(named), words=words, sizes=sizes, micro_only=all(k.startswith("microvia") for _, k, _, _ in sizes), inner=len(r["probe_left"]), excused=r["excused"], removed=r["removed"],
                         restarts=r.get("cli_restarts", 0)))
    if any(len(v) != 1 for v in family.values()) or len({x for v in family.values() for x in v}) != len(family):
        wrong["hardware families changed"].append(len(family))
    a.out.write_text(json.dumps(dict(wrong=wrong, rows=rows), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"tasks {len(rows)} of {len(cases)}, families {len(family)}")
    for key in ("task missing", "exam and graded file differ", "the board's own rules changed", "task text changed elsewhere", "project file changed elsewhere", "net class changed elsewhere",
                "project name in board_id", "hardware families changed", "teardrop areas", "title block", "tuning patterns", "stored fills", "tracks or vias on the empty board",
                "areas that share an id", "errors of the empty board that would count", "class size against the board's rules"):
        print(f"  {key}: {len(wrong[key])}", wrong[key][:6] if wrong[key] else "")
    print("class sizes repaired on", sum(bool(r["sizes"]) for r in rows), "boards, on", sum(bool(r["sizes"]) and r["micro_only"] for r in rows), "of them only microvias; inner layers ask for another width than outer ones on", [r["id"] for r in rows if r["inner"]])
    print("excused on the empty board:", {t: (sum(r["excused"][t] > 0 for r in rows), sum(r["excused"][t] for r in rows)) for t in ("starved_thermal", "isolated_copper")}, "(boards, errors)")
    print("removed:", dict(sum((Counter(r["removed"]) for r in rows), Counter())), "| tuning patterns on", sum("generated" in r["removed"] for r in rows), "boards, teardrops on", sum("zone" in r["removed"] for r in rows))
    print("old project name still spelled inside the board file of", sum(bool(r["named"]) for r in rows), "tasks, by kind of line:", sum((Counter(r["named"]) for r in rows), Counter()).most_common(12))
    print("KiCad restarts:", sum(r["restarts"] for r in rows))
    sys.exit(1 if any(wrong.values()) else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
