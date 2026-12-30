"""Seal v1.7.6: write the fingerprints that init_cases.py checks, and pack the two archives.

  python seal.py source                 the scorer's source and the synthetic example (run after every change of the scorer)
  python seal.py from175 CATALOG OUT_DIR    reissue tasks from an installed v1.7.5, apply corrections.json, register both archives

Nothing here needs the organiser key. `python init_cases.py --install TASKS_ZIP SCORING_ZIP` then installs the archives.
"""
import hashlib
import shutil
import tempfile
import json
import re
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
S = ROOT / "for_score/benchmark_v1.7.6"
sys.path.insert(0, str(S))
from common17 import VERSION, digest, engine_sha, read, sha, task_files  # noqa: E402

PROJECT = ("input.kicad_pcb", "input.kicad_pro", "input.kicad_dru")
TASKS, SCORING = "Route-all-pcb-v1.7.6-timed-private.zip", "benchmark-v1.7.6-scoring-data.zip"


def set_constant(name, value):
    f = S / "init_cases.py"
    text = f.read_text(encoding="utf-8")
    new, n = re.subn(rf'(?m)^{name} = "[0-9a-f]{{64}}"$', f'{name} = "{value}"', text)
    assert n == 1, name
    with open(f, "w", encoding="utf-8", newline="\n") as out:
        out.write(new)
    print(name, value)


def record_sha(folder, human_sha=None):
    spec = read(folder / "exam/challenge.json")
    return digest(dict(board_id=spec["board_id"], version=VERSION, files=task_files(folder), human_sha=human_sha, quarantine=False))


def of_this_version(spec):
    """A task carries the scoring configuration of its version. Only the version text may change here, no limit and no weight."""
    config, before = read(S / "config.json"), spec["scales"]["config"]
    assert {k: v for k, v in config.items() if k != "version"} == {k: v for k, v in before.items() if k != "version"}, "configuration changed"
    return dict(spec, version=VERSION, scales=dict(spec["scales"], config=config))


def source():
    example = S / "examples/compiled/exam/challenge.json"
    spec = read(example)
    if spec["version"] != VERSION or spec["scales"]["config"] != read(S / "config.json"):
        with open(example, "w", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps(of_this_version(spec), ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    set_constant("DEMO", record_sha(S / "examples/compiled"))
    set_constant("ENGINE", engine_sha())


def pack(path, members):
    """Same input, same archive: fixed dates and order."""
    with ZipFile(path, "w", ZIP_DEFLATED, compresslevel=6) as z:
        for name, data in members:
            info = ZipInfo(name, (2026, 12, 30, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            with z.open(info, "w", force_zip64=True) as out:
                if isinstance(data, bytes):
                    out.write(data)
                else:
                    with open(data, "rb") as src:
                        while chunk := src.read(1 << 20):
                            out.write(chunk)


def papers(build, cases):
    """What the task archive holds besides the tasks: the guides, the index and the checksums, the last two made from the tasks."""
    here = Path(__file__).resolve().parent / "package"
    index, sums = ["id,split,family_id,difficulty,dq_method,budget_s,memory_limit_mib,exam"], []
    for c in cases:
        s = read(build / c / "exam/challenge.json")
        row = [c, s["split"], s["family_id"], s["difficulty"], s["dq_mar"]["method"], str(s["budget_s"]), "8192", f"catalog/{c}/exam/"]
        assert s["id"] == c and not any("," in x or '"' in x for x in row), c
        index.append(",".join(row))
        sums += [f"{sha(build / c / 'exam' / n)}  catalog/{c}/exam/{n}" for n in sorted((*PROJECT, "challenge.json"))]
    lines = lambda x: ("\n".join(x) + "\n").encode()  # noqa: E731
    return [(".gitattributes", b"catalog/** -text -diff -merge\n*.md text eol=lf\n*.csv text eol=lf\nSHA256SUMS text eol=lf\n"),
            ("README.md", (here / "README.md").read_bytes()), ("USAGE.md", (here / "USAGE.md").read_bytes()),
            ("cases.csv", lines(index)), ("SHA256SUMS", lines(sums))]


def tasks(build, out):
    cases =sorted(p.name for p in build.iterdir() if (p / "exam/challenge.json").is_file())
    assert len(cases) == 127, len(cases)
    index = {}
    for c in cases:
        for side, extra in (("exam", "challenge.json"), ("fixed", "waivers.json")):
            assert {p.name for p in (build / c / side).iterdir()} == {*PROJECT, extra}, (c, side)
        assert sha(build / c / "exam/input.kicad_pcb") == sha(build / c / "fixed/input.kicad_pcb"), ("exam and graded board differ", c)
        index[c] = dict(human_sha=None, task_sha=record_sha(build / c))
    out.mkdir(parents=True, exist_ok=True)
    top = "Route-all-pcb-v1.7.6/"
    pack(out / TASKS, [*((top + n, data) for n, data in papers(build, cases)),
                       *((f"{top}catalog/{c}/exam/{n}", build / c / "exam" / n) for c in cases for n in (*PROJECT, "challenge.json"))])
    pack(out / SCORING, [("tasks.json", json.dumps(index, sort_keys=True).encode()),
                         *((f"catalog/{c}/fixed/{n}", build / c / "fixed" / n) for c in cases for n in (*PROJECT, "waivers.json"))])
    set_constant("EXAMS", sha(out / TASKS))
    set_constant("FIXED", sha(out / SCORING))
    print("total", hashlib.sha256(json.dumps(index, sort_keys=True).encode()).hexdigest())


def reach(data, path):
    """Container and key for a path such as /net_settings/classes[0]/track_width."""
    keys = [int(k) if k.isdigit() else k for k in re.findall(r"[^/\[\]]+", path)]
    for k in keys[:-1]:
        data = data[k]
    return data, keys[-1]


def change(data, edits, where):
    for path, before, after in edits:
        box, key = reach(data, path)
        assert box[key] == before, (where, path, box[key], before)
        box[key] = after


def write_json(path, data, **style):
    path.write_text(json.dumps(data, ensure_ascii=False, **style) + "\n", encoding="utf-8", newline="\n")


# Only copper that a participant can add takes part, so the empty board gains no error and zones fill as before.
SMALLEST = """
# Below this gap a board fails. Larger gaps asked for above remain warnings.
(rule "smallest gap"
  (severity error)
  (condition "(A.Type == 'Track' || A.Type == 'Via') && (B.Type == 'Track' || B.Type == 'Via' || B.Type == 'Pad')")
{limits})
"""


def correct(case, folder, fix, spec):
    """Apply one entry of corrections.json to both sides of a task. Boards and waivers are never touched."""
    gap = fix["smallest_gap"]
    assert gap and set(gap) <= {"clearance", "hole_clearance"}, case
    limits = "\n".join(f"  (constraint {kind} (min {value}mm))" for kind, value in gap.items())
    # KiCad lets the last matching rule decide, so exceptions for single parts follow after the general rule.
    rules = SMALLEST.format(limits=limits)
    rules += "".join("\n" + line for line in fix.get("dru", [])) + ("\n" if "dru" in fix else "")
    for side in ("exam", "fixed"):
        pro = folder / side / "input.kicad_pro"
        if "pro" in fix:
            data = read(pro)
            change(data, fix["pro"], (case, side))
            write_json(pro, data, indent=2)
        limit = read(pro)["board"]["design_settings"]["rules"]
        # A board minimum above the rule would win and bring back the mere warning.
        for kind, value in gap.items():
            assert limit.get("min_" + kind, 0) <= value + 1e-9, (case, kind)
        dru = folder / side / "input.kicad_dru"
        text = dru.read_bytes().decode("utf-8-sig").replace("\r\n", "\n").rstrip("\n")
        assert text.lstrip().startswith("(version ") and "(severity" not in re.sub(r"#.*", "", text), case
        dru.write_text(text + "\n" + rules, encoding="utf-8", newline="\n")
    change(spec, fix.get("task", []), (case, "challenge"))
    if "scale_k" in fix:
        g0, g1 = fix["scale_k"]
        for rule in spec["B"]:
            if rule["m"] == "RVR":
                continue
            # k is a multiple of the gap g, see PROTOCOL.md. B follows from the pitch and stays.
            assert "mm_k" not in rule and rule["unit"] == "mm", case
            rule["k"] = round(rule["k"] / g0 * g1, 9)


def from175(catalog, out):
    """Reissue every task under the new version, with the corrections of corrections.json. All other tasks stay as they are."""
    manifest = read(catalog / "manifest.json")["record"]
    fixes = read(Path(__file__).with_name("corrections.json"))
    assert len(manifest) == 127 and "59" not in manifest and set(fixes) <= set(manifest)
    with tempfile.TemporaryDirectory(dir=out.parent) as td:
        build = Path(td)
        for cid, entry in manifest.items():
            assert re.fullmatch(r"[A-Za-z0-9_-]+", cid)
            src, dst = catalog / cid, build / cid
            spec = read(src / "exam/challenge.json")
            assert spec["version"] == "candidate_v1.7.5" and spec["id"] == cid
            assert entry["human_sha"] is None and not spec["quarantine"]
            previous = dict(board_id=spec["board_id"], version=spec["version"], files=task_files(src),
                            human_sha=None, quarantine=False)
            assert digest(previous) == entry["task_sha"]
            for sub in ("exam", "fixed"):
                shutil.copytree(src / sub, dst / sub)
            spec = of_this_version(spec)
            if cid in fixes:
                correct(cid, dst, fixes[cid], spec)
            write_json(dst / "exam/challenge.json", spec, sort_keys=True, separators=(",", ":"))
        tasks(build, out)
        for n in [TASKS, SCORING]:
            (out / (n + ".sha256")).write_text(sha(out / n) + "  " + n + "\n", encoding="utf-8", newline="\n")
    print("corrected", len(fixes), " ".join(fixes))


if __name__ == "__main__":
    if sys.argv[1] == "source":
        source()
    elif sys.argv[1] == "from175":
        from175(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
    else:
        raise ValueError("expected source or from175")
