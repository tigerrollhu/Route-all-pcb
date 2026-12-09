"""Dev runner for agent H's via / WL experiments: S3 -> S5 -> `pcbr check` on boards whose S0 is already done,
with the pipeline's limits and environment, without KiCad (S0 and S6 are not run). Owner: H.

  venv python h_dev.py <src_root> <ids.txt|id,...> <out_root> --pcbr EXE [--tag T] [--s3-env K=V,...]
                       [--s5-env K=V,...] [--s3-mult X] [--s5-mult X] [--bus --bus-mode bus|bound|both [--bus-only]]
                       [--retry]

src_root\\boards\\<id>\\ must hold board.pcbr, human.routes, human_trim.routes, human_stats.json (a pipeline work dir).
Per board, out_root\\boards\\<id>\\ gets h_retry.run_variant's files and dev_row.json; out_root\\rows.jsonl one row
per board (vias, vias_h, wl_mm, wl_h_trim_mm, c3_vias, c3_wl, c3, open, viol, ok, seconds; see h_retry.measure).
--retry: the base variant first, then h_retry.retry on its result (the pipeline hook as D would call it).
The batch runs from a frozen copy of router\\py (codecopy), never the live tree.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import codecopy  # noqa: E402


def kv(s):
    out = {}
    for x in (s or "").split(","):
        if "=" in x:
            k, v = x.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def one(a, bid, pcbr):
    import h_retry
    src = os.path.join(a.src_root, "boards", bid)
    wd = os.path.join(a.out_root, "boards", bid)
    v = {"name": a.tag or "dev", "s3_env": kv(a.s3_env), "s5_env": kv(a.s5_env), "s3_mult": a.s3_mult, "s5_mult": a.s5_mult}
    if a.bus:
        v.update({"bus_mode": a.bus_mode, "min_bus": a.min_bus, "a_share": a.a_share})
    if a.vcap0:
        v["vcap0"] = a.vcap0
    if a.pitch_rule:
        import h_pitch
        pt, info = h_pitch.recommend(os.path.join(src, "board.pcbr"))
        if pt is None:
            return {"id": bid, "skipped": "no tight row", "pitch_info": info}
        v["s3_env"] = dict(v["s3_env"], PCBR_PITCH=str(pt))
    row = h_retry.run_variant(src, wd, pcbr, a.threads, v)
    row["id"] = bid
    if a.bus and row.get("skipped") and not a.bus_only:
        # no bus nets: the plain variant
        v2 = dict(v)
        v2.pop("bus_mode")
        row = dict(h_retry.run_variant(src, wd, pcbr, a.threads, v2), id=bid, bus_fallback=row.get("skipped"))
    if a.retry and "vias" in row:
        bf = os.path.join(wd, row.get("board_file") or "board.pcbr")
        rr = h_retry.retry(wd, bf, pcbr, a.threads)
        row["retry"] = None if rr is None else {"variant": rr["variant"], "seconds": rr.get("seconds"),
                                                "rows": [{k: x.get(k) for k in ("variant", "vias", "wl_mm", "open", "viol", "ok", "skipped", "error", "seconds")} for x in rr["rows"]]}
        if rr is not None and rr["variant"]:
            row.update({("final_" + k): v for k, v in h_retry.measure(wd, rr["board_file"], pcbr).items()})
    with open(os.path.join(wd, "dev_row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    return row


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("src_root")
    ap.add_argument("ids")
    ap.add_argument("out_root")
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--tag", default="")
    ap.add_argument("--s3-env", default="")
    ap.add_argument("--s5-env", default="")
    ap.add_argument("--s3-mult", type=float, default=1.0)
    ap.add_argument("--s5-mult", type=float, default=1.0)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--bus", action="store_true", help="S3 = planar_bus.s3_bus (selected nets first, no vias)")
    ap.add_argument("--bus-only", action="store_true", help="with --bus: skip boards without selected nets")
    ap.add_argument("--bus-mode", default="bus", choices=("bus", "bound", "both"))
    ap.add_argument("--min-bus", type=int, default=4)
    ap.add_argument("--a-share", type=float, default=0.25)
    ap.add_argument("--retry", action="store_true")
    ap.add_argument("--vcap0", choices=("all", "bound"), help="vias forbidden first on these nets, opened only where S3 leaves them open")
    ap.add_argument("--pitch-rule", action="store_true", help="S3 env PCBR_PITCH = h_pitch.recommend (private build with the override)")
    a = ap.parse_args(argv)
    if not codecopy.is_frozen(HERE):
        return codecopy.relaunch("h_dev.py", argv, a.pcbr)
    if os.path.exists(a.ids):
        with open(a.ids, encoding="utf-8") as f:
            ids = [x.strip() for x in f if x.strip()]
    else:
        ids = [x for x in a.ids.split(",") if x]
    os.makedirs(a.out_root, exist_ok=True)
    rows_path = os.path.join(a.out_root, "rows.jsonl")
    done = set()
    if os.path.exists(rows_path):
        with open(rows_path, encoding="utf-8") as f:
            for line in f:
                try:
                    done.add(json.loads(line)["id"])
                except Exception:  # noqa: BLE001
                    pass
    with open(os.path.join(a.out_root, "dev_set.json"), "w", encoding="utf-8") as f:
        json.dump({"argv": argv, "code": codecopy.info(HERE)}, f, indent=1)
    import shutil
    for bid in ids:
        if bid in done:
            continue
        # coordinator 11-14: C: ran full once; never write with less than 1.5 GB free
        free = shutil.disk_usage(a.out_root).free
        if free < 1.5e9:
            print(json.dumps({"stopped": "disk free %.2f GB < 1.5 GB" % (free / 1e9), "next": bid}), flush=True)
            return 4
        try:
            row = one(a, bid, os.path.abspath(a.pcbr))
        except Exception as e:  # noqa: BLE001
            row = {"id": bid, "error": repr(e)}
        with open(rows_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        # row written: drop the per-board copies of S0 files and board variants (they live in src_root);
        # the routes stay for the census
        wd = os.path.join(a.out_root, "boards", bid)
        for dp, dn, fn in os.walk(wd):
            for n in fn:
                if n.endswith(".pcbr") or n in ("human.routes", "human_trim.routes", "human_stats.json"):
                    try:
                        os.remove(os.path.join(dp, n))
                    except OSError:
                        pass
        print(json.dumps({k: row.get(k) for k in ("id", "s3_vias", "vias", "vias_h", "wl_mm", "wl_h_trim_mm", "open", "viol", "ok", "skipped",
                                                   "final_vias", "final_ok", "seconds", "error")}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
