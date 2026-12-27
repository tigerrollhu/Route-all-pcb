"""Put every installed task through the real scorer with its own empty exam board handed in.

  python blank_all.py [--cases ...]        needs KPY; one board at a time; one line per task in reports/blank.jsonl

Expected for every task: the submission is accepted, Rout 0, no copper error besides the open connections, nothing cut off by KiCad's limits.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

from clean_tasks import ROOT, wait_for_memory

S, OUT = ROOT / "for_score/benchmark_v1.7.4", ROOT / "reports/blank.jsonl"


def one(case, k):
    job = S / "runs/blank" / f"{case}_{k}"
    if job.exists():
        shutil.rmtree(job)            # this script's own earlier try
    r = subprocess.run([sys.executable, "-B", "bench.py", "score", "--case", case, "--pcb", str(S / "catalog" / case / "exam/input.kicad_pcb"), "--out", str(job)],
                       cwd=S, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        log = (r.stderr + r.stdout).strip().splitlines()
        return dict(error=(log or ["?"])[-1][:300])
    x = json.loads((job / "result.json").read_text(encoding="utf-8"))
    l1, native = x["L1"], x["L1"]["native"]
    row = dict(view=l1["view"], links=l1["required_links"], open=l1["unmet_links"], Rout=l1["Rout"], other={t: n for t, n in native["types"].items() if t != "unconnected_items"},
               waived=native["waived"], caps=[t for t in native["error_caps"] if t != "unconnected_items"], narrow=len(l1["manufacturing"]["violations"]))
    for f in ("supplied.kicad_pcb", "measured.kicad_pcb"):
        (job / f).unlink()            # two copies of the empty board, up to 60 MB each
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", nargs="*")
    a = p.parse_args()
    every = sorted(d.name for d in (S / "catalog").iterdir() if d.is_dir())
    core = (ROOT / "core30/boards_core30.txt").read_text(encoding="utf-8").replace(",", " ").split()
    done = {json.loads(x)["id"] for x in OUT.read_text(encoding="utf-8").splitlines() if '"error"' not in x} if OUT.is_file() else set()
    for case in a.cases or core + [c for c in every if c not in core]:
        if case in done:
            continue
        t0 = time.monotonic()
        need = 1500 + 25 * (S / "catalog" / case / "exam/input.kicad_pcb").stat().st_size / 2**20
        for k in range(3):
            wait_for_memory(need, 1200)
            row = one(case, k)
            if "error" not in row:
                break
        row = dict(id=case, tries=k + 1, seconds=round(time.monotonic() - t0), **row)
        with open(OUT, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(case, row.get("error") or f"links {row['links']} open {row['open']} other {row['other']} caps {row['caps']} narrow {row['narrow']} view {row['view']}", row["seconds"], "s", flush=True)


if __name__ == "__main__":
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    main()
