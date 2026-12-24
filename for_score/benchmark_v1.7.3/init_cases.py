"""Build an independent local evaluator from the two verified task archives."""
import argparse
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

from common17 import (BASE, CAT, DB, VERSION, digest, dump, engine_sha,
                      freeze_task, opened, parse, private_key, read, require,
                      safe_id, seal, sha, task_files, verify_task)

ENGINE = "eec8d061821c82fc28c6f70a9e6ae5b09454ead92c7759e077340d543cf6fa0a"
DEMO = "4ae24ad61597c2840253d45ccca95ae087bfbb80ce74c98d636eacc762d8dba4"
EXAMS = "d682275362588f012b2687b1a772c3d0a08a5db5bbec1347094ef63962585017"
FIXED = "bdcef509c4a93859664c73f2b703af6a777fdf436b22bd7e3bf0e7efba64ced2"
EXAMPLE = BASE / "examples/compiled"
PROJECT = ("input.kicad_pcb", "input.kicad_pro", "input.kicad_dru")


def register(folder, human_sha, task_sha):
    spec = read(folder / "exam/challenge.json")
    record = dict(board_id=spec["board_id"], version=VERSION, files=task_files(folder),
                  human_sha=human_sha, quarantine=False)
    require(not spec["quarantine"] and digest(record) == task_sha, f"Unexpected files in {folder}")
    if not (folder / "identity.json").exists():
        freeze_task(folder, spec["board_id"], human_sha)
    require(verify_task(folder)[2] == task_sha, f"Local identity mismatch in {folder}")


def install(exams, fixed):
    require(not CAT.exists(), "Catalog already exists. Use --verify or a fresh checkout.")
    require(sha(exams) == EXAMS and sha(fixed) == FIXED, "Wrong archive or SHA-256 mismatch")
    with ZipFile(exams) as inputs, ZipFile(fixed) as rules, tempfile.TemporaryDirectory(dir=BASE) as tmp:
        tasks = parse(rules.read("tasks.json").decode("utf-8"))
        require(len(tasks) == 127 and "59" not in tasks, "Unexpected task set")
        root = Path(tmp) / "catalog"
        for case, info in tasks.items():
            folder = root / safe_id(case)
            for archive, prefix, kind, extra in (
                (inputs, "Route-all-pcb-v1.7.3/", "exam", "challenge.json"),
                (rules, "", "fixed", "waivers.json"),
            ):
                (folder / kind).mkdir(parents=True)
                for name in (*PROJECT, extra):
                    member = f"{prefix}catalog/{case}/{kind}/{name}"
                    with archive.open(member) as source, (folder / kind / name).open("xb") as out:
                        shutil.copyfileobj(source, out)
            register(folder, info["human_sha"], info["task_sha"])
        dump(root / "manifest.json", seal("catalog", tasks))
        root.rename(CAT)


def check():
    tasks = opened("catalog", read(CAT / "manifest.json"))
    require(len(tasks) == 127 and "59" not in tasks, "Unexpected catalog")
    for case, info in tasks.items():
        spec, _, task_sha = verify_task(CAT / safe_id(case))
        require(spec["id"] == case and not spec["quarantine"] and task_sha == info["task_sha"], case)
    print("Verified 127 timed cases and the synthetic example.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--install", nargs=2, type=Path, metavar=("TASKS_ZIP", "SCORING_ZIP"))
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    require(engine_sha() == ENGINE, "Scoring source changed. Check line endings and version.")
    if args.verify:
        require(verify_task(EXAMPLE)[2] == DEMO, "Example mismatch")
    else:
        if not (DB / "organizer.key").exists():
            require(not CAT.exists() and not (EXAMPLE / "identity.json").exists(),
                    "Existing local registry has lost its key. Use a fresh checkout.")
            private_key(init=True)
        register(EXAMPLE, None, DEMO)
        if args.demo:
            print("Verified synthetic example.")
        else:
            install(*args.install)
    if not args.demo:
        check()
