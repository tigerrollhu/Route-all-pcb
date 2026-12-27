"""Seal v1.7.4: write the fingerprints that init_cases.py checks, and pack the two archives.

  python seal.py source                 the scorer's source and the synthetic example (run after every change of the scorer)
  python seal.py tasks BUILD OUT_DIR    pack BUILD/<case>/{exam,fixed} into the two ZIPs and register them

Nothing here needs the organiser key. `python init_cases.py --install TASKS_ZIP SCORING_ZIP` then installs the archives.
"""
import hashlib
import json
import re
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "for_score/benchmark_v1.7.4"
sys.path.insert(0, str(S))
from common17 import VERSION, digest, engine_sha, read, sha, task_files  # noqa: E402

PROJECT = ("input.kicad_pcb", "input.kicad_pro", "input.kicad_dru")
TASKS, SCORING = "Route-all-pcb-v1.7.4-timed-private.zip", "benchmark-v1.7.4-scoring-data.zip"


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
            info = ZipInfo(name, (2026, 12, 26, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            with z.open(info, "w", force_zip64=True) as out:
                if isinstance(data, bytes):
                    out.write(data)
                else:
                    with open(data, "rb") as src:
                        while chunk := src.read(1 << 20):
                            out.write(chunk)


def tasks(build, out):
    cases = sorted(p.name for p in build.iterdir() if (p / "exam/challenge.json").is_file())
    assert len(cases) == 127, len(cases)
    index = {}
    for c in cases:
        for side, extra in (("exam", "challenge.json"), ("fixed", "waivers.json")):
            assert {p.name for p in (build / c / side).iterdir()} == {*PROJECT, extra}, (c, side)
        assert sha(build / c / "exam/input.kicad_pcb") == sha(build / c / "fixed/input.kicad_pcb"), ("exam and graded board differ", c)
        index[c] = dict(human_sha=None, task_sha=record_sha(build / c))
    out.mkdir(parents=True, exist_ok=True)
    pack(out / TASKS, ((f"Route-all-pcb-v1.7.4/catalog/{c}/exam/{n}", build / c / "exam" / n) for c in cases for n in (*PROJECT, "challenge.json")))
    pack(out / SCORING, [("tasks.json", json.dumps(index, sort_keys=True).encode()),
                         *((f"catalog/{c}/fixed/{n}", build / c / "fixed" / n) for c in cases for n in (*PROJECT, "waivers.json"))])
    set_constant("EXAMS", sha(out / TASKS))
    set_constant("FIXED", sha(out / SCORING))
    print("total", hashlib.sha256(json.dumps(index, sort_keys=True).encode()).hexdigest())


if __name__ == "__main__":
    if sys.argv[1] == "source":
        source()
    else:
        tasks(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
