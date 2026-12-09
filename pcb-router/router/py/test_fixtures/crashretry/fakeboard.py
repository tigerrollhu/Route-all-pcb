"""A fake board process for the unit tests of the bench's crash and timeout rows (independent check finding 乙-1,
results/CRASHRETRY_A_CHECK/CHECK.md): it writes <dir>\\kicad_records.jsonl as run_board's process leaves it (the
lines of the plan), then ends as planned, without a row.json. No KiCad, no pipeline.

  python fakeboard.py <plan.json> <dir>

plan: {"lines": [JSON values, one line each] or null (the file is not written), "sleep": seconds before the end,
       "fault": true (end with the Windows fault 0xC0000005), "exit": the exit status (default 0),
       "files": {name: JSON value} written into <dir> before the end (e.g. the board process's stop record)}
"""
import json
import os
import sys
import time

with open(sys.argv[1], encoding="utf-8") as f:
    plan = json.load(f)
d = sys.argv[2]
os.makedirs(d, exist_ok=True)
if plan.get("lines") is not None:
    with open(os.path.join(d, "kicad_records.jsonl"), "w", encoding="utf-8") as f:
        for x in plan["lines"]:
            f.write(json.dumps(x) + "\n")
for name, value in (plan.get("files") or {}).items():
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        json.dump(value, f)
print("FAKE board", flush=True)
if plan.get("sleep"):
    time.sleep(plan["sleep"])
if plan.get("fault"):
    os._exit(-1073741819)   # 0xC0000005 as the parent sees it on Windows
sys.exit(plan.get("exit", 0))
