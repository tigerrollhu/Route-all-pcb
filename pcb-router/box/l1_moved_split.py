"""l1_moved_split.py <l1_05a3269 dir> [ids out dir]: L1's moved board-arms (route_gate GATE_<arm>.json) split by whether
the S0 board.pcbr changed gate2 -> L1 (the gate's raw board_pcbr comparison; l1_cmp's 2 nm FILL rule found no FILL-only
rows, so raw = rule). Moved + S0 changed: attributed to the S0 landing by input. Moved + S0 unchanged: rerun alone
(rerun_alone.sh at 05a3269). With an out dir, writes <arm>_unchanged.ids per arm that has any (G, 11-15)."""
import json
import os
import sys

D = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else None
tot = {"moved": 0, "s0_changed": 0, "s0_unchanged": 0}
for arm in ("pw679_new", "pw679_newn", "pwm36_new", "pwm36_newn"):
    g = json.load(open(os.path.join(D, "GATE_%s.json" % arm), encoding="utf-8"))
    ch, un = [], []
    for b in g["moved"]:
        pb = g["per_board"][b]
        (un if pb.get("board_pcbr_raw_identical") else ch).append(b)
    tot["moved"] += len(g["moved"]); tot["s0_changed"] += len(ch); tot["s0_unchanged"] += len(un)
    print("%s: moved %d; S0 changed %d: %s; S0 unchanged %d: %s; verdict changed: %s" % (
        arm, len(g["moved"]), len(ch), " ".join(x[:4] for x in ch) or "-", len(un), " ".join(x[:4] for x in un) or "-",
        " ".join(x[:4] for x in g["verdict_changed"]) or "-"))
    for b in un:
        pb = g["per_board"][b]
        print("   unchanged-S0 %s: files %s, verdict %s" % (b, pb.get("differing_files"), json.dumps(pb.get("verdict_changes"))))
    if OUT and un:
        os.makedirs(OUT, exist_ok=True)
        with open(os.path.join(OUT, "%s_unchanged.ids" % arm), "w", encoding="ascii", newline="\n") as f:
            f.write("\n".join(un) + "\n")
print("total", json.dumps(tot))
