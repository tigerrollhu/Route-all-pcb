"""T-M6-1 (TUNE_ROOM_DECISION.md §2 tests; owner M6): the members-first stage on one DDR board, then its judge.
Label: "module test: members only, own copper"; "pairs absent" (DIFFPAIR nets left out of the groups file).

  venv python m6_t_m6_1.py <board_dir> <escape.routes> <out_dir> --pcbr <pcbr.exe> [--label L] [--s3-time S]
                           [--threads N] [--stages run,check,apply,judge]

run    router\\py\\groups_first.py <board_dir> <out_dir> --pre <escape.routes> --drop-pairs (S3 members level by level,
       `pcbr tune room`, S4, freeze, eval; GROUPSTAGE lines)
check / apply / judge   router\\py\\tune_m6.py --own <board_dir> <out_dir> (pcbr check on member copper; KiCad on
       bare.kicad_pcb under hard.kicad_dru; eval against KiCad per rule)
Read-out (t_m6_1.json): groups clean (eval and KiCad), member opens, T per group (our longest member) against B's
prediction where one exists (H20 lane 1 <= 25 mm, H21 lane 1 <= 21 mm, H21 CA <= 24 mm), the M6-2 trigger reading
(nets short with no_room; cap2 against the room wanted; owners; hits on fixed copper), the guards (vias equal with and
without S4, 0 pcbr check violations on member copper, eval = KiCad per rule, stage time <= 10 min), the SOURCE check
(escape routes against board.pcbr). The escape file's SOURCE must equal board.pcbr's hash, or nothing runs.
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, "router", "py")
sys.path.insert(0, PY)
import pcbr_io  # noqa: E402

# B's T prediction (§2): board prefix, group id suffix -> mm
PRED = {("H20", "mem01_lane"): 25.0, ("H21", "mem01_lane"): 21.0, ("H21", "_ca"): 24.0}


def pred_for(board, gid):
    for (b, g), v in PRED.items():
        if board.startswith(b) and gid.endswith(g):
            return v
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("board_dir")
    ap.add_argument("escapes")
    ap.add_argument("out_dir")
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--label", default="module test: members only, own copper; pairs absent")
    ap.add_argument("--s3-time", default="120")
    ap.add_argument("--threads", default="4")
    ap.add_argument("--stages", default="run,check,apply,judge")
    a = ap.parse_args()
    st = a.stages.split(",")
    bd, od = os.path.abspath(a.board_dir), os.path.abspath(a.out_dir)
    os.makedirs(od, exist_ok=True)
    h = pcbr_io.fnv1a64_file(os.path.join(bd, "board.pcbr"))
    src = [l.split()[1].lower() for l in open(a.escapes, encoding="ascii", errors="replace") if l.startswith("SOURCE ")][:1]
    if not src or src[0] != h:
        raise SystemExit("escape SOURCE %s != board.pcbr %s" % (src, h))
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    for k in ("PCBR_HUMAN_REF", "PCBR_ONLY", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM"):
        env.pop(k, None)
    if "run" in st:
        p = subprocess.run([sys.executable, os.path.join(PY, "groups_first.py"), bd, od, "--pre", a.escapes, "--pcbr", a.pcbr,
                            "--drop-pairs", "--s3-time", a.s3_time, "--threads", a.threads, "--label", a.label],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        with open(os.path.join(od, "groups_first.log"), "w", encoding="utf-8") as f:
            f.write(p.stdout + "\n--- stderr\n" + p.stderr)
        if p.returncode != 0:
            raise SystemExit("groups_first rc=%s %s" % (p.returncode, (p.stdout + p.stderr)[-1200:]))
        print(p.stdout)
    js = [s for s in st if s in ("check", "apply", "judge")]
    if js:
        p = subprocess.run([sys.executable, os.path.join(PY, "tune_m6.py"), "--own", bd, od, "--stages", ",".join(js)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        with open(os.path.join(od, "own_judge.log"), "w", encoding="utf-8") as f:
            f.write(p.stdout + "\n--- stderr\n" + p.stderr)
        if p.returncode != 0:
            raise SystemExit("tune_m6 --own rc=%s %s" % (p.returncode, (p.stdout + p.stderr)[-1200:]))
        print(p.stdout)
    gf = json.load(open(os.path.join(od, "groups_first.json"), encoding="utf-8"))
    own = json.load(open(os.path.join(od, "own_row.json"), encoding="utf-8")) if os.path.exists(os.path.join(od, "own_row.json")) else {}
    board = os.path.basename(bd)
    gk = {g["group"]: g for g in own.get("groups_kicad", [])}
    groups = []
    for g in gf["groups"]:
        pv = pred_for(board, g["group"])
        groups.append({"group": g["group"], "members": g["members"], "open": g["open"], "clean_eval": g["clean"],
                       "clean_kicad": gk.get(g["group"], {}).get("clean_kicad"), "T_routed_mm": g["T_routed_mm"],
                       "T_tuned_mm": g["T_tuned_mm"], "B_pred_T_max_mm": pv,
                       "B_pred_holds": (g["T_routed_mm"] <= pv) if pv is not None else None,
                       "short_mm": g["short_mm"], "short_no_room": g["short_no_room"], "added_mm": g["added_mm"]})
    trig = gf.get("trigger_nets", [])
    res = {"board": board, "label": gf.get("label"), "pcbr": gf.get("pcbr"), "board_hash": h, "escape_source_ok": True,
           "members": gf.get("members"), "members_open": gf.get("members_open"), "groups": groups,
           "groups_clean_eval": sum(1 for g in groups if g["clean_eval"]),
           "groups_clean_kicad": own.get("groups_clean_kicad"), "groups_total": len(groups),
           "trigger_nets": trig, "trigger_fires": gf.get("trigger_fires"),
           "guards": {"vias_equal_with_without_s4": gf.get("member_vias_before_s4") == gf.get("member_vias_after_s4"),
                      "member_vias": [gf.get("member_vias_before_s4"), gf.get("member_vias_after_s4")],
                      "pcbr_check_member_violations": (own.get("pcbr_check") or {}).get("member_total"),
                      "pcbr_check_member_by_rel": (own.get("pcbr_check") or {}).get("member_by_rel"),
                      "eval_equals_kicad": own.get("eval_equals_kicad"),
                      "stage_s": gf["times_s"].get("total"), "stage_le_600s": gf["times_s"].get("total", 1e9) <= 600},
           "levels": gf.get("levels"), "slots_as_pins": gf.get("slots_as_pins"), "member_pads": gf.get("member_pads"),
           "member_pads_noesc": gf.get("member_pads_noesc"), "c4_rules_outside_groups": own.get("c4_rules_outside_groups"),
           "times_s": {"stage": gf["times_s"], "judge": own.get("times_s")}}
    with open(os.path.join(od, "t_m6_1.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: res[k] for k in ("board", "members_open", "groups_clean_eval", "groups_clean_kicad", "groups_total",
                                          "trigger_fires", "guards")}, indent=None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
