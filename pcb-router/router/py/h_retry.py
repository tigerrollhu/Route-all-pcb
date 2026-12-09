"""Criterion-3 retry for S3 + S5 (agent H). Owner: H.

MEASUREMENT ONLY, off by default (PCBR_H_RETRY=1 in the pipeline hook). The trigger and the ranking below read
the human's vias (human_stats.json) and the human's trimmed WL. That leaks the human solution into routing
(coordinator, 2026-11-14). If a retry comes back, its trigger may use only our own objective and convergence.

When a board's S5 result misses criterion 3 (vias > human or WL > human like-for-like), S3 + S5 run again in
other ways and the best result is kept. A board that passes criterion 3 after S5 is never touched, so the change
cannot lower the all-four count of a board that passes today.

run_variant(src_wd, wd, pcbr, threads, variant) -> row
    S3 (+ the zero-via board re-run of pipeline.py) and S5 with the pipeline's limits and env, then `pcbr check`,
    in work dir `wd` (S0 files copied from `src_wd`). `variant` keys: s3_mult (S3 limit factor), s3_env (dict),
    bus_mode ('bus' | 'bound' | 'both': planar_bus.s3_bus pre-pass), min_bus, a_share, s5_mult, vcap0 ('all' |
    'bound': vias forbidden first on these nets), pitch_rule (S3 PCBR_PITCH = h_pitch.recommend; skipped without a
    tight row).
score(row): the order used to pick results (see its doc): ok; C3 met with <= OPEN_FOR_REPAIR OPEN nets; complete,
    check-clean, C3 vias, C3 WL, the relative excess.
retry(wd, board_file, pcbr, threads, variants=VARIANTS, budget_s=None) -> dict | None
    pipeline hook (after S5, before S6): scores <wd>\\opt.routes; only if it is complete and check-clean and misses
    C3 (then S6 cannot make the board all four), runs the variants in <wd>\\alt_<name>\\ and, when one scores
    higher, copies its detail / opt routes (and board_v.pcbr) into <wd>, keeping the originals as *_hbase.routes.
    Returns {"variant", "board_file", "rows", "ref_s" (charged to the board clock only when a variant is kept),
    "ref_s_spent", "seconds"} or None.
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# structural guard (MERGED.md P1): this module reads the human's numbers, so it refuses to start unless the
# measurement switch is set
if os.environ.get("PCBR_HUMAN_REF", "").strip() != "1":
    raise RuntimeError("h_retry reads the human's vias / WL (human_stats.json, human_trim.routes): it runs only with "
                       "PCBR_HUMAN_REF=1, for measurement")

COPY = ("board.pcbr", "human.routes", "human_trim.routes", "human_stats.json")

# from results\VIA_CENSUS.md, in this order:
# - E2, S3 via cost x 3 (C's PCBR_LAM0): ok on 7 of the first 30 dev boards that fail at S5;
# - E5, S3 lattice pitch commensurate with a tight fine-pitch row (C's PCBR_PITCH, 468c972): vias down on 7 of 9
#   eligible boards.
# The other experiments are added once measured.
VARIANTS = [
    {"name": "lam3", "s3_env": {"PCBR_LAM0": "3"}},
    {"name": "pitch", "pitch_rule": True},
]


def stats(path):
    st, op = {}, []
    if os.path.exists(path):
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if len(t) >= 3 and t[0] == "STAT":
                    st[t[1]] = t[2]
                elif len(t) >= 2 and t[0] == "OPEN":
                    op.append(int(t[1]))
    return st, op


def count_vias(path):
    n = 0
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            if line.startswith("V "):
                n += 1
    return n


def _run(cmd, env, timeout):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
        rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        rc, out, err = -9, "", "timeout"
    return rc, out, err, time.time() - t0


def measure(wd, board_file, pcbr, routes="opt.routes"):
    """C1 / C2 / C3 as far as the routes tell (no KiCad): OPEN records, `pcbr check` violations, vias and WL against
    human_stats.json vias and human_trim.routes STAT wl_nm (the numbers signoff.py compares)."""
    import pipeline
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    st, op = stats(p(routes))
    rc, out, err, dt = _run([pcbr, "check", board_file, p(routes), "--report", p("check_" + routes + ".txt")], pipeline._env_rust(), 900)
    viol = None
    for ln in out.splitlines():
        if ln.startswith("RESULT"):
            for tok in ln.split():
                if tok.startswith("violations="):
                    viol = int(tok.split("=")[1])
    with open(p("human_stats.json"), encoding="utf-8") as f:
        hs = json.load(f)
    ht = stats(p("human_trim.routes"))[0]
    r = {"vias": count_vias(p(routes)), "vias_h": int(hs["vias"]),
         "wl_mm": round(int(st.get("wl_nm", 0) or 0) * 1e-6, 3),
         "wl_h_trim_mm": round(int(ht["wl_nm"]) * 1e-6, 3) if "wl_nm" in ht else round(float(hs.get("wl_trim_mm", 0)), 3),
         "open": len(op), "viol": viol if viol is not None else 10 ** 6}
    r["c3_vias"] = r["vias"] <= r["vias_h"]
    r["c3_wl"] = r["wl_mm"] <= r["wl_h_trim_mm"] + 1e-6
    r["c3"] = r["c3_vias"] and r["c3_wl"]
    r["ok"] = r["c3"] and r["open"] == 0 and r["viol"] == 0
    return r


# a variant that meets C3 with at most this many OPEN nets (and no violations) is kept for S6's repair loop
OPEN_FOR_REPAIR = 3


def score(r):
    """Ranking of S5 results that miss C3 (retry only runs on complete, check-clean ones): ok first; then C3 met
    and check-clean with a few OPEN nets (S6's repair loop may finish them, while a complete result that misses C3
    cannot become all four), fewer OPEN first; then complete, check-clean, C3 vias, C3 WL, the relative excess."""
    if r is None or "vias" not in r:
        return (False, False, 0, False, False, False, False, -10 ** 9, -10 ** 9)
    vo = max(0, r["vias"] - r["vias_h"]) / max(1, r["vias_h"])
    wo = max(0.0, r["wl_mm"] - r["wl_h_trim_mm"]) / max(1e-9, r["wl_h_trim_mm"])
    rep = bool(r["c3"] and r["viol"] == 0 and 0 < r["open"] <= OPEN_FOR_REPAIR)
    return (bool(r["ok"]), rep, -r["open"] if rep else 0, r["open"] == 0, r["viol"] == 0, r["c3_vias"], r["c3_wl"],
            -round(vo + wo, 6), -r["vias"])


def run_variant(src_wd, wd, pcbr, threads, variant):
    import pipeline
    os.makedirs(wd, exist_ok=True)
    for n in COPY:
        if not os.path.exists(os.path.join(wd, n)):
            shutil.copyfile(os.path.join(src_wd, n), os.path.join(wd, n))
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    base = pipeline._env_rust()
    env3 = dict(base, **(variant.get("s3_env") or {}))
    s3_mult = float(variant.get("s3_mult", 1.0))
    n_pads, n_layers = pipeline._count_pads(p("board.pcbr"))
    tier = "medium" if (n_layers > 2 or n_pads > pipeline.LARGE_2L_PADS) else "small"
    lim = dict(pipeline.LIMITS_M if tier == "medium" else pipeline.LIMITS)
    t_all = time.time()
    row = {"variant": variant.get("name"), "tier": tier, "pads": n_pads, "layers": n_layers}
    tl3 = lim["S3"] * 0.75 * s3_mult
    board_file = p("board.pcbr")
    if variant.get("pitch_rule"):
        # S3 lattice pitch commensurate with the board's tight fine-pitch row (h_pitch; needs C's PCBR_PITCH knob)
        import h_pitch
        pt, pinfo = h_pitch.recommend(board_file)
        row["pitch"] = {"nm": pt, "info": pinfo}
        if pt is None:
            row["skipped"] = "no tight row"
            return row
        env3["PCBR_PITCH"] = str(pt)
    if variant.get("vcap0"):
        # vias forbidden first on the chosen nets ('all' signal nets, or the 'bound' one-layer SMD nets); the
        # zero-via re-run below then opens vias only on the nets S3 leaves open (pipeline.py's rule of
        # zero-via boards, applied to these nets)
        import planar_bus
        nets, pads, fps, nl = planar_bus.read_board(board_file)
        if variant["vcap0"] == "bound":
            sel = planar_bus.find_bound(nets, pads)
        else:
            sel = [n for n, x in nets.items() if n and x["kind"] == "S" and len(x["pads"]) >= 2]
        row["vcap0_nets"] = len(sel)
        if not sel:
            row["skipped"] = "no vcap0 nets"
            return row
        planar_bus.rewrite_nets(board_file, p("board_z.pcbr"), vcap0=sel)
        board_file = p("board_z.pcbr")
    bus_bf = None
    if variant.get("bus_mode"):
        import planar_bus
        t0b = time.time()
        bus_bf, binfo = planar_bus.s3_bus(wd, board_file, pcbr, threads, tl3, env3, min_bus=variant.get("min_bus", planar_bus.MIN_BUS),
                                          a_share=variant.get("a_share", planar_bus.A_SHARE), mode=variant["bus_mode"])
        row["bus"] = binfo
        row["s3_s"] = round(time.time() - t0b, 2)
        if bus_bf is None:
            row["skipped"] = "no bus nets complete" if binfo.get("bus_nets") else "no bus"
            return row
    if bus_bf is not None:
        rc, open3 = 0, []
        board_file = bus_bf
    else:
        rc, out, err, dt = _run([pcbr, "detail", board_file, p("detail.routes"), "--threads", str(threads), "--time-limit", str(tl3)],
                                env3, lim["S3"] * s3_mult + 120)
        row["s3_rc"], row["s3_s"] = rc, round(dt, 2)
        open3 = stats(p("detail.routes"))[1] if os.path.exists(p("detail.routes")) else []
    vcap = 0
    if rc in (0, 1) and open3:
        bv = p("board_v.pcbr")
        vcap = pipeline._rewrite_vcap(board_file, bv, open3)
        if vcap:
            os.replace(p("detail.routes"), p("detail_strict.routes"))
            rc, out, err, dt2 = _run([pcbr, "detail", bv, p("detail.routes"), "--threads", str(threads), "--time-limit", str(tl3)],
                                     env3, lim["S3"] * s3_mult + 120)
            row["s3_s"] += round(dt2, 2)
            if rc in (0, 1) and os.path.exists(p("detail.routes")):
                board_file = bv
            else:
                os.replace(p("detail_strict.routes"), p("detail.routes"))
    if not os.path.exists(p("detail.routes")):
        row["error"] = "no detail.routes"
        return row
    row["vcap_opened"] = vcap
    d3, o3 = stats(p("detail.routes"))
    row["s3_vias"] = count_vias(p("detail.routes"))
    row["s3_open"] = len(o3)
    row["s3_attempts"] = d3.get("attempts")
    # the deterministic board clock of pipeline.py (D 2327794): work seconds / WORK_PER_REF_S in reference seconds;
    # older pipeline copies (no WORK_PER_REF_S) count work seconds 1:1
    kk = getattr(pipeline, "WORK_PER_REF_S", {}).get(tier, {})
    k3, k5 = float(kk.get("S3", 1.0)), float(kk.get("S5", 1.0))
    ref = (lambda path, k: pipeline._ref_s(path, 0.0, k)) if hasattr(pipeline, "_ref_s") else (lambda path, k: pipeline._work_s(path, 0.0) / k)
    t3 = ref(p("detail.routes"), k3)
    if vcap:
        t3 += ref(p("detail_strict.routes"), k3)
    if bus_bf is not None:
        t3 += float(row["bus"].get("a_work", 0.0)) / k3
        if row["bus"].get("b_vcap_opened"):
            t3 += ref(p("bus_b_strict.routes"), k3)
    t_det = pipeline.S0_NOM[tier] + t3
    if tier == "small":
        cap = 45.0 if pipeline._vias_over(wd) else 30.0
        lim["S5"] = min(cap, max(15.0, 52.0 - t_det))
    elif o3:
        lim["S5"] = min(400.0, max(pipeline.LIMITS_M["S5"], pipeline.BOARD_BUDGET[tier] - t_det - pipeline.S6_RESERVE))
    meta = {}
    env5 = pipeline._opt_env(wd, p("detail.routes"), meta)
    env5.update(variant.get("s5_env") or {})
    b5 = lim["S5"] * 0.8 * float(variant.get("s5_mult", 1.0))
    tl5 = pipeline.opt_time_limit(b5, tier) if hasattr(pipeline, "opt_time_limit") else b5
    rc, out, err, dt = _run([pcbr, "opt", board_file, p("detail.routes"), p("opt.routes"), "--time-limit", "%.1f" % tl5],
                            env5, tl5 * pipeline.S5_BACKSTOP + 60)
    row["s5_rc"], row["s5_s"] = rc, round(dt, 2)
    if not os.path.exists(p("opt.routes")):
        shutil.copyfile(p("detail.routes"), p("opt.routes"))
    row.update(measure(wd, board_file, pcbr))
    # work seconds (S3 incl. the bus step A and the strict run, S5) and the same in reference seconds (pipeline t_det)
    w3 = pipeline._work_s(p("detail.routes"), 0.0) + (pipeline._work_s(p("detail_strict.routes"), 0.0) if vcap else 0.0)
    if bus_bf is not None:
        w3 += float(row["bus"].get("a_work", 0.0))
        if row["bus"].get("b_vcap_opened"):
            w3 += pipeline._work_s(p("bus_b_strict.routes"), 0.0)
    row["work_s"] = round(w3 + pipeline._work_s(p("opt.routes"), 0.0), 3)
    row["ref_s"] = round(t3 + ref(p("opt.routes"), k5), 3)
    row["k3"], row["k5"] = k3, k5
    row["lambda_nm"] = meta.get("lambda_nm")
    row["board_file"] = os.path.basename(board_file)
    row["seconds"] = round(time.time() - t_all, 1)
    return row


def retry(wd, board_file, pcbr, threads, variants=None, budget_s=None, log=None):
    """Pipeline hook: see the module doc. `budget_s` caps the wall time spent here (None = no cap)."""
    import pipeline
    variants = VARIANTS if variants is None else variants
    t0 = time.time()
    if os.environ.get("PCBR_H_RETRY", "1") == "0":
        return None
    # multilayer / large boards (pipeline tier 'medium': S3 330 s, S5 up to 400 s) only with PCBR_H_RETRY_MEDIUM=1:
    # a variant there costs about the board's own time again (batch timeouts)
    n_pads, n_layers = pipeline._count_pads(os.path.join(wd, "board.pcbr"))
    if (n_layers > 2 or n_pads > pipeline.LARGE_2L_PADS) and os.environ.get("PCBR_H_RETRY_MEDIUM") != "1":
        return None
    base = measure(wd, board_file, pcbr)
    out = {"base": base, "rows": [], "variant": None, "board_file": board_file}
    if base["c3"]:
        return None
    # only a complete, check-clean S5 result: S6 then signs it off as it is, so missing C3 here means missing all four
    # (G, bc69bca: with OPEN nets S6's repair loop and its opt can still cut vias, 0490 S5 10 vias / 2 OPEN -> 2
    # after repair; a complete variant there skipped the repair and ended at 8)
    if base["open"] > 0 or base["viol"] > 0:
        return None
    best, best_row = score(base), None
    for v in variants:
        if budget_s is not None and time.time() - t0 > budget_s:
            out["rows"].append({"variant": v["name"], "skipped": "budget"})
            break
        alt = os.path.join(wd, "alt_" + v["name"])
        if os.path.isdir(alt):
            shutil.rmtree(alt, ignore_errors=True)
        try:
            r = run_variant(wd, alt, pcbr, threads, v)
        except Exception as e:  # noqa: BLE001  (a failed variant never costs the board its base result)
            r = {"variant": v["name"], "error": repr(e)[:300]}
        out["rows"].append(r)
        # kept: complete and check-clean and better, or C3 met with a few OPEN nets for S6's repair (score)
        if "vias" in r and score(r) > best and r["viol"] == 0 and (r["open"] == 0 or score(r)[1]):
            best, best_row = score(r), r
            if r["ok"]:
                break
    out["seconds"] = round(time.time() - t0, 1)
    out["work_s"] = round(sum(float(r.get("work_s") or 0.0) for r in out["rows"]), 3)
    out["ref_s_spent"] = round(sum(float(r.get("ref_s") or 0.0) for r in out["rows"]), 3)
    # the pipeline hook adds ref_s to the board clock t_det, which sets S6's repair budget: charged only when a
    # variant is kept, so a board whose copper does not change keeps the repair budget it had (G, bc69bca: 0557
    # kept nothing, and its repair loop then finished fewer nets, 24 -> 30 unconnected). Wall time counts either way.
    out["ref_s"] = out["ref_s_spent"] if best_row is not None else 0.0
    if best_row is None:
        if log is not None:
            log.append({"h_retry": out})
        return out
    alt = os.path.join(wd, "alt_" + best_row["variant"])
    for n in ("detail.routes", "opt.routes"):
        if os.path.exists(os.path.join(wd, n)):
            # *_hbase: D's adaptive S3 keeps its own detail_base.routes
            shutil.copyfile(os.path.join(wd, n), os.path.join(wd, n.replace(".routes", "_hbase.routes")))
        shutil.copyfile(os.path.join(alt, n), os.path.join(wd, n))
    bf = os.path.join(wd, "board.pcbr")
    if best_row.get("board_file") and best_row["board_file"] != "board.pcbr":
        bf = os.path.join(wd, "board_h.pcbr")
        shutil.copyfile(os.path.join(alt, best_row["board_file"]), bf)
    out["variant"] = best_row["variant"]
    out["board_file"] = bf
    if log is not None:
        log.append({"h_retry": out})
    return out
