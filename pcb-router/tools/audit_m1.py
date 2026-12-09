"""Independent audit of an M1 bench run: re-judge every board's routed output with our own
harness (not the pipeline's scorer).

  python audit_m1.py <rows.jsonl> <queue.json> <auditdir> [--layers 2]

Per board (latest row): snapshot out.kicad_pcb (+ project) into auditdir/<id>/, run KiCad DRC on
it and on the human original, board stats for both, and fp_compare (placement, pads, widths).
Writes auditdir/audit.jsonl and prints totals.
1115g (coordinator 11-15): the bench row's own all4 field is the raw signoff field, written before the fab floor and
the router contract, so it is stale; its column is labelled "raw signoff field (stale)" (key
raw_signoff_field_stale, formerly row_all4). This audit is not bench.evaluate_row either: reported numbers come from
bench.evaluate_row only.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "harness"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import evaluate  # noqa: E402
from kicad_env import KICAD_PY, kicad_env  # noqa: E402

RAW = "raw_signoff_field_stale"  # the label "raw signoff field (stale)": the bench row's own all4 field


def copy_board(src, dst_dir, stem):
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, stem + ".kicad_pcb")
    shutil.copy(src, dst)
    s = os.path.splitext(src)[0]
    for ext in (".kicad_pro", ".kicad_dru"):
        if os.path.exists(s + ext):
            shutil.copy(s + ext, os.path.join(dst_dir, stem + ext))
    return dst


def excess(ours, human):
    ex = {}
    for k, v in ours.items():
        if not k.startswith("error:"):
            continue
        d = v - human.get(k, 0)
        if d > 0:
            ex[k] = d
    return ex


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rows")
    ap.add_argument("queue")
    ap.add_argument("auditdir")
    ap.add_argument("--layers", type=int, default=2, help="0 = every board in the queue")
    ap.add_argument("--lock", action="store_true", help="take D's KiCad lock around each DRC")
    a = ap.parse_args()
    if a.lock:
        sys.path.insert(0, os.path.join(ROOT, "router", "py"))
        from pipeline import kicad_lock
    else:
        import contextlib
        kicad_lock = contextlib.nullcontext
    latest = {}
    for l in open(a.rows, encoding="utf-8"):
        if l.strip():
            r = json.loads(l)
            latest[r["id"]] = r
    q = [b for b in json.load(open(a.queue, encoding="utf-8")) if a.layers == 0 or b.get("layers") == a.layers]
    os.makedirs(a.auditdir, exist_ok=True)
    outp = os.path.join(a.auditdir, "audit.jsonl")
    done = set()
    if os.path.exists(outp):
        done = {json.loads(l)["id"] for l in open(outp, encoding="utf-8") if l.strip()}
    for b in q:
        bid = b["id"]
        if bid in done:
            continue
        r = latest.get(bid)
        res = {"id": bid}
        try:
            if r is None or not r.get("board") or not os.path.exists(r["board"]):
                raise RuntimeError("no routed output")
            wd = os.path.join(a.auditdir, bid.replace(" ", "_"))
            ours = copy_board(r["board"], wd, "ours")
            if not os.path.exists(os.path.join(wd, "ours.kicad_pro")):
                s = os.path.splitext(b["pcb"])[0] + ".kicad_pro"
                if os.path.exists(s):
                    shutil.copy(s, os.path.join(wd, "ours.kicad_pro"))
            human = copy_board(b["pcb"], wd, "human")
            dd_o = os.path.join(wd, "drc_ours")
            dd_h = os.path.join(wd, "drc_human")
            os.makedirs(dd_o, exist_ok=True)
            os.makedirs(dd_h, exist_ok=True)
            with kicad_lock():
                do = evaluate.run_drc(ours, workdir=dd_o)
            with kicad_lock():
                dh = evaluate.run_drc(human, workdir=dd_h)
            so = evaluate.board_stats(ours, workdir=dd_o)
            sh = evaluate.board_stats(human, workdir=dd_h)
            fpj = os.path.join(wd, "fp.json")
            p = subprocess.run([KICAD_PY, os.path.join(ROOT, "tools", "fp_compare.py"), human, ours, fpj],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               env=kicad_env(), timeout=600)
            fp = json.load(open(fpj, encoding="utf-8")) if os.path.exists(fpj) else {"err": p.stderr[-500:]}
            ex = excess(do["by_type"], dh["by_type"])
            res.update({
                "unconnected": do["unconnected"], "human_unconnected": dh["unconnected"],
                "excess": ex, "drc_errors": do["drc_errors"], "human_drc_errors": dh["drc_errors"],
                "vias": so["vias"], "human_vias": sh["vias"],
                "wl_mm": so["wirelength_mm"], "human_wl_mm": sh["wirelength_mm"],
                "human_wl_trim_mm": r.get("wl_ref_trim_mm", r.get("h_wl_trim_mm")),
                "time_s": r.get("time_s"), "bench_wall_s": r.get("bench_wall_s"),
                RAW: r.get("all4"), "fp": fp,
            })
            c1 = do["unconnected"] == 0
            c2 = not ex
            c3raw = so["vias"] <= sh["vias"] and so["wirelength_mm"] <= sh["wirelength_mm"] + 1e-6
            trim = r.get("wl_ref_trim_mm", r.get("h_wl_trim_mm"))  # D7 field since A's 9fdca24
            c3trim = so["vias"] <= sh["vias"] and trim is not None and so["wirelength_mm"] <= trim + 1e-6
            c5 = (r.get("time_s") or 1e9) <= 3600
            place = fp.get("placement_same") and fp.get("pads_same")
            width_ok = (fp.get("ours_min_track_nm") or 0) >= min(fp.get("human_min_track_nm") or 0,
                                                                 fp.get("board_min_track_nm") or 0) \
                if fp.get("ours_min_track_nm") else True
            res.update({"c1": c1, "c2": c2, "c3_raw": c3raw, "c3_trim": c3trim, "c5": c5,
                        "placement_same": place, "width_ok": width_ok,
                        "all4_raw": c1 and c2 and c3raw and c5 and place,
                        "all4_trim": c1 and c2 and c3trim and c5 and place})
        except Exception as e:  # record and continue
            res["error"] = repr(e)[:300]
        with open(outp, "a", encoding="utf-8") as f:
            f.write(json.dumps(res) + "\n")
        print(bid, {k: res.get(k) for k in ("c1", "c2", "c3_raw", "c3_trim", "placement_same", "width_ok", "error")},
              flush=True)
    rows = [json.loads(l) for l in open(outp, encoding="utf-8") if l.strip()]
    for x in rows:  # an audit.jsonl written before 1115g has the old key
        if "row_all4" in x and RAW not in x:
            x[RAW] = x.pop("row_all4")
    tot = {k: sum(1 for x in rows if x.get(k)) for k in
           ("c1", "c2", "c3_raw", "c3_trim", "c5", "placement_same", "width_ok", "all4_raw", "all4_trim", RAW)}
    tot["n"] = len(rows)
    tot["errors"] = sum(1 for x in rows if x.get("error"))
    tot["mismatch_" + RAW + "_vs_audit"] = [x["id"] for x in rows if not x.get("error") and bool(x.get(RAW)) != bool(x.get("all4_raw"))]
    print(json.dumps(tot))
    with open(os.path.join(a.auditdir, "totals.json"), "w", encoding="utf-8") as f:
        json.dump(tot, f, indent=1)


if __name__ == "__main__":
    main()
