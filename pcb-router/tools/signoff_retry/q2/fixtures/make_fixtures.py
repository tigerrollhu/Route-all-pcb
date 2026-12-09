"""make_fixtures.py (judge repo tools/signoff_retry/q2/fixtures): writes the comparator's fixture cases, deterministically.

  python -I make_fixtures.py <out dir>            (the out dir must not exist)
  python -I make_fixtures.py <out dir> --manifest <MANIFEST.json>   (also writes the sha256 of every file written)

Each case: <out>/<case>/plan.json and <out>/<case>/runs/<segment>/<board>/runs/<arm>_<k>/... in the run-folder form of
SPEC.md section 2 (the condition 7 cases also <out>/<case>/FOREIGN.log, as the driver writes it next to runs/). The expected readings are in EXPECTED.json next to this file, written by hand from MERGED.md Q2 and
SPEC.md, before the comparator existed. This script is not the comparator and computes no reading.
Standard library only.
"""
import copy
import gzip
import hashlib
import json
import os
import sys

MERGED_SHA = "6ba2510550e34ef5dd58ca2e441f2830aad6dec40b1c9ddbf49a9734e23ca3a3"     # the final text (11-16 23:50)
MERGED_SHA_SUPERSEDED = "a413ba699938167b0d21b1890ae3ae967e53a339d35256f1b3511d2473a4acab"


def h(*a):
    return hashlib.sha256("|".join(map(str, a)).encode("utf-8")).hexdigest()


def uid(*a):
    x = h(*a)
    return "%s-%s-%s-%s-%s" % (x[:8], x[8:12], x[12:16], x[16:20], x[20:32])


def clk(*a):
    """a clock reading: differs in every run"""
    return round(1 + int(h("clk", *a)[:6], 16) % 100000 / 1000.0, 3)


def hms(*a):
    n = int(h("hms", *a)[:8], 16)
    return "%02d:%02d:%02d" % (n % 24, n // 24 % 60, n // 1440 % 60)


# ------------------------------------------------------------------------------------------------------------------
# the base run: every parameter a variant can change

BASE = dict(
    vias=120, wl=1234.5678, note="ok", t_det=3.25, hash="49a870d66fb26934", row_order="base", row_extra={},
    row_drop=[], row_failure=None,
    pro_version=3,
    drc=True, drc_version="9.0.8", v1_type="clearance", v2_excluded=None, v1_track=True, v1_x=10.8, v1_pad=1,
    capped=0, capped_edit=None,
    pcb_order="base", seg1_swap=False, fp_uuid="11111111-2222-3333-4444-555555555555", arc_swap=False, fp_at="10 10",
    routes_t1_last="10000000", routes_t2_last="20000000", stat_perm=False, stat_vias="1",
    routes_source="49a870d66fb26934",
    pcbr_l4="82000", pcbr_pad="10000000", model_layers=2,
    applylog_file="signoff.py",
    calls=None, extra_call=False, drc_argv_extra=[],
    outcome=None, frozen_after=None, env={},
    s0_drc=False,
    run_w="w", routes_extra_t=False, steps_jsonl=False, steps_rc=0, prl=None,
    kicad_steps=None, log_step=False, planted_log=None, marker=None,
    pro_excl=[], pro_indent=1, v2_severity="error", planted_log_n=1,
    v2_pad=2, pcb_absent=False, rec_plan_sha=None, rec_platform=None,
    rec_driver_killed=None, rec_timed_out=None, no_run_path=False, seg1_ws=False, seg1_bare=False, steps_fmt="std",
    calls_raw=None, call_job=True,
    row_rename={}, staged_after=None,
    quiet=None, quiet_log=None,
    # 1.11 round 3 (RULES_GAPS 11-18 20:0x / 20:1x): the reference cache under jd/ref ("stats": ref_stats.json only, the
    # staged copy; "all": the recompute's files too), its values, the row's step records and by-type orders, the row's
    # rule-severity project sha256
    jd_ref=None, rs_errors=8, rs_by_type=(("error:clearance", 6), ("warning:silk_over_copper", 2)), rs_pads=100,
    rs_added=False, ref_drc=(("clearance", 2),), ref_dru=False, ref_stats_pads=100,
    row_steps=None, steps_extra=(), row_by_type=None, row_ref_by_type=None, row_rule_sha=None,
    # q2bd fix round (the coordinator 21:5x / 22:0x): the row's ref_drc_errors (signoff.py:551) and the board a reference
    # DRC report names (its "source")
    row_ref_errors=None, ref_drc_source="ref.kicad_pcb", row_ref_first=False,
    # NOISE (b) (the director 11-19 00:3x): an entry's place in the recompute's DRC report, {"<type> <n>": x offset in mm}
    # (equal counts, differing entries)
    ref_drc_x=None,
    # json+regex on a number leaf (the coordinator 11-19 00:4x (1) B): keys added to the sign-off's jd/human_stats.json
    hs_extra=None,
    # R141 U2: the comment KiCad writes on an excluded entry (None: no comment key); v1 excluded / commented as well
    v2_comment=None, v1_excluded=None, v1_comment=None,
    # R142 U1: the footprint's pad uuid (None: no uuid token) and size; files given whole ({run-relative path: bytes})
    fp_pad_uuid="aaaaaaaa-0000-0000-0000-000000000001", fp_pad_size="0.8 0.9", files_extra=None,
    # R143 (the director RULES_GAPS 11-19 01:3x (b)): a "t" field on wd/kicad_steps.jsonl's lines (None: no such key);
    # the recompute's rule file's text (None: the standard one)
    steps_t=None, ref_dru_text=None,
    # R148 (the director RULES_GAPS 11-19 02:2x (1)): the via's uuid (None: a fresh one per run) and the exclusions of
    # wd/out.kicad_pro, the project beside the board the sign-off DRC report names (None: no such file)
    via_uuid=None, out_pro=None,
)
# R148: v2 (the via and pad 2) excluded by its own key, the via's uuid the same in every run (a real board's exclusions
# name stable uuids); wd/out.kicad_pro holds it as a bare key (comment "")
VIA_FX = "dddddddd-0000-0000-0000-000000000002"
EXCL_V2 = "clearance|20000000|20000000|cccccccc-0000-0000-0000-000000000002|%s" % VIA_FX
V2_OWN = {"via_uuid": VIA_FX, "out_pro": [EXCL_V2]}
# R148: the H14 excerpt's gr_line whose uuid every old run holds, the same text in all four (real/SOURCES_R147.json)
H14_KEPT_LINE = "00000000-0000-0000-0000-0000598e0868"
Q_EQUIV_SHA = "c46d0d0c3e989fdc652128e94b167dccf4845918c4749bb643812f7aee2e65f1"     # box/q_equiv.json, git blob (LF)
Q_EQUIV_IDS = ["0003_kitspace_grove_adaptor", "0018_Hardware_Playground_hy_adapter", "0022_OpenVNAVI_motor unit",
               "0024_memsarray_mems_modules", "0046_mearm-base-pcb_ServoPCB", "0091_rufs_dra818v_breakout_board",
               "0344_mavbridge_mavbridge", "0448_uedaino_uedaino", "0571_Brushless_ESC_Brushless_ESC",
               "0599_RGBMatrixPanelCPLD-PhotonBackpack_RGBMatrixPanel_CPLD", "0511_boatcontrol_CommonCathode60A",
               "0532_rxadc_14_rxadc_14", "0673_kitspace_40-channel-hv-switching-board",
               "H32_allwinner-h616-devboard-ddr3-kononenko-k"]


def run_files(case, seg, bid, arm, k, P):
    """{relative path in the run dir: bytes} for one run"""
    R = (case, seg, bid, arm, k)
    run = "/fix/run/%s/%s/%s/%s" % (case, seg, bid, P["run_w"])
    code = "/fix/code/%s" % ("old" if arm == "old" else "new")
    wdp = run + "/boards/" + bid
    files = {}
    wd = "boards/%s/" % bid
    jd = "judge/%s/" % bid
    seg1, seg2, arc1, via1 = (uid(R, x) for x in ("seg1", "seg2", "arc1", "via1"))
    if P["via_uuid"] is not None:
        via1 = P["via_uuid"]

    def put(rel, obj):
        if isinstance(obj, (dict, list)):
            files[rel] = (json.dumps(obj, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
        else:
            files[rel] = obj.encode("utf-8")

    # --- board file (2.2.3)
    def seg_rec(s, e, u, swap=False, ws=False, bare=False):
        a, b = (e, s) if swap else (s, e)
        # ws: one more space inside the record (its layout); bare: a bare token after the first child (check C2)
        return ("\t(segment\n\t\t(start %s)\n%s\t\t(end %s)\n\t\t(width  0.2)\n\t\t(layer \"F.Cu\")\n\t\t(net 1)\n"
                "\t\t(uuid \"%s\")\n\t)\n" % (a, "\t\tlocked\n" if bare else "", b, u)).replace(
                    "(width  0.2)", "(width  0.2)" if ws else "(width 0.2)")
    fp = ("\t(footprint \"R_0603\"\n\t\t(layer \"F.Cu\")\n\t\t(uuid \"%s\")\n\t\t(at %s)\n\t\t(pad \"1\" smd rect\n"
          "\t\t\t(at -0.8 0)\n\t\t\t(size %s)\n\t\t\t(layers \"F.Cu\")\n\t\t\t(net 1 \"GND\")\n"
          "%s\t\t)\n\t)\n" % (P["fp_uuid"], P["fp_at"], P["fp_pad_size"],
                             "\t\t\t(uuid \"%s\")\n" % P["fp_pad_uuid"] if P["fp_pad_uuid"] is not None else ""))
    zone = ("\t(zone\n\t\t(net 2)\n\t\t(net_name \"VCC\")\n\t\t(layer \"B.Cu\")\n"
            "\t\t(uuid \"bbbbbbbb-0000-0000-0000-000000000001\")\n\t\t(polygon\n\t\t\t(pts\n"
            "\t\t\t\t(xy 0 0) (xy 30 0) (xy 30 30) (xy 0 30)\n\t\t\t)\n\t\t)\n\t)\n")
    s1 = seg_rec("10.8 10", "20 10", seg1, P["seg1_swap"], P["seg1_ws"], P["seg1_bare"])
    s2 = seg_rec("20 10", "20 20", seg2)
    st, en = ("22 20", "20 20") if P["arc_swap"] else ("20 20", "22 20")
    arc = ("\t(arc\n\t\t(start %s)\n\t\t(mid 21 21)\n\t\t(end %s)\n\t\t(width 0.2)\n\t\t(layer \"F.Cu\")\n\t\t(net 1)\n"
           "\t\t(uuid \"%s\")\n\t)\n" % (st, en, arc1))
    via = ("\t(via\n\t\t(at 20 20)\n\t\t(size 0.6)\n\t\t(drill 0.3)\n\t\t(layers \"F.Cu\" \"B.Cu\")\n\t\t(net 1)\n"
           "\t\t(uuid \"%s\")\n\t)\n" % via1)
    head = ("(kicad_pcb\n\t(version 20241229)\n\t(generator \"pcbnew\")\n\t(generator_version \"9.0\")\n"
            "\t(general\n\t\t(thickness 1.6)\n\t\t(legacy_teardrops no)\n\t)\n\t(paper \"A4\")\n"
            "\t(net 0 \"\")\n\t(net 1 \"GND\")\n\t(net 2 \"VCC\")\n")
    copper = [s1, s2, arc, via]
    body = [fp] + copper + [zone]
    if P["pcb_order"] == "shuffled":
        body = [via, zone, s2, fp, arc, s1]
    pcb = head + "".join(body) + "\t(embedded_fonts no)\n)\n"
    bare = head + fp + zone + "\t(embedded_fonts no)\n)\n"

    # --- DRC report (2.2.2)
    def item(d, x, y, u):
        return {"description": d, "pos": {"x": x, "y": y}, "uuid": u}
    v1 = {"description": "Clearance violation (netclass 'Default' clearance 0.2000 mm; actual 0.1500 mm)",
          "items": [item("Track [GND] on F.Cu, length 9.2000 mm", P["v1_x"], 10.0,
                         seg1 if P["v1_track"] else "cccccccc-0000-0000-0000-000000000009"),
                    item("Pad %d [VCC] of U1 on F.Cu" % P["v1_pad"], 15.0, 10.3, "cccccccc-0000-0000-0000-00000000000%d" % P["v1_pad"])],
          "severity": "error", "type": P["v1_type"]}
    v2 = {"description": "Clearance violation (netclass 'Default' clearance 0.2000 mm; actual 0.1200 mm)",
          "items": [item("Via [GND] on F.Cu - B.Cu", 20.0, 20.0, via1),
                    item("Pad %d [GND] of U1 on F.Cu" % P["v2_pad"], 20.3, 20.0, "cccccccc-0000-0000-0000-00000000000%d" % P["v2_pad"])],
          "severity": P["v2_severity"], "type": "clearance"}
    if P["v2_excluded"] is not None:
        v2["excluded"] = P["v2_excluded"]
    if P["v2_comment"] is not None:
        v2["comment"] = P["v2_comment"]
    if P["v1_excluded"] is not None:
        v1["excluded"] = P["v1_excluded"]
    if P["v1_comment"] is not None:
        v1["comment"] = P["v1_comment"]
    viol = [v1, v2]
    for i in range(P["capped"]):
        d = "Silkscreen clipped by solder mask %03d" % i + (" edited" if P["capped_edit"] == i else "")
        viol.append({"description": d, "items": [item("Segment of U%d on F.Silkscreen" % i, round(i * 0.1, 3), 1.0,
                                                       uid(R, "silk", i))],
                     "severity": "warning", "type": "silk_over_copper"})
    unc = [{"description": "Missing connection between items",
            "items": [item("Pad 1 [GND] of R1 on F.Cu", 9.2, 10.0, "cccccccc-0000-0000-0000-000000000011"),
                      item("Pad 1 [GND] of R2 on F.Cu", 30.0, 10.0, "cccccccc-0000-0000-0000-000000000012")],
            "severity": "error", "type": "unconnected_items"}]
    n = int(h("date", R)[:6], 16)
    drc = {"$schema": "https://schemas.kicad.org/drc.v1.json", "coordinate_units": "mm",
           "date": "2026-11-16T%02d:%02d:%02d-0800" % (n % 24, n // 24 % 60, n // 1440 % 60),
           "included_severities": ["error", "warning", "exclusion"], "kicad_version": P["drc_version"],
           "schematic_parity": [], "source": "out.kicad_pcb", "unconnected_items": unc, "violations": viol}

    # --- line records (2.2.2)
    stats = [("wl_nm", "19200000"), ("vias", P["stat_vias"]), ("seconds", str(clk(R, "s"))), ("clock", "work"),
             ("seconds_work", "3.25"), ("seconds_ph_par_wall", str(clk(R, "ph"))),
             ("log0", "open_first=0,of,2,t=%s" % clk(R, "log0"))]
    if P["stat_perm"]:
        stats = stats[::-1]
    routes = ("PCBR-ROUTES 1\nSOURCE %s\nSTAGE opt\nT 1 0 0 200000 - 10800000 10000000 20000000 %s\n"
              % (P["routes_source"], P["routes_t1_last"])
              + ("T 1 0 0 200000 - 1 2 3 4\n" if P["routes_extra_t"] else "")
              + "T 1 0 0 200000 - 20000000 10000000 20000000 %s\nV 1 0 1 600000 300000 20000000 20000000\n"
              % P["routes_t2_last"]
              + "".join("STAT %s %s\n" % kv for kv in stats) + "END\n")
    pcbr = ("PCBR 1\nBOARD %s\nSOURCE input.kicad_pcb\nRULE min_clearance %s\nRULE min_track_width 82000\n"
            "NET 1 GND\nNET 2 VCC\nPAD 1 1 %s 10000000\nEND\n" % (bid, P["pcbr_l4"], P["pcbr_pad"]))
    pcbr_j = ("PCBR 1\nBOARD %s\nSOURCE %s/in/orig.kicad_pcb\nRULE min_clearance 82000\nNET 1 GND\nEND\n" % (bid, run))

    # --- JSON
    if P["row_failure"] is not None:
        row = dict(P["row_failure"])
        row["time_s"] = clk(R, "time_s")
        row["error"] = row["error"].replace("<HMS>", hms(R, "err"))
    else:
        row = {"board": wdp + "/out.kicad_pcb", "id": bid, "vias": P["vias"], "wl_exact_mm": P["wl"],
               "drc_errors": 2, "drc_by_type": {"error:clearance": 2}, "c2_drc_clean": False,
               "board_pcbr_hash": P["hash"], "note": P["note"], "t_det_s": P["t_det"],
               "t_signoff_s": clk(R, "tso"), "t_apply_s": clk(R, "tap"), "t_drc_s": clk(R, "tdr"), "t_all4_s": False,
               "error": None}
    for kk in P["row_drop"]:
        row.pop(kk, None)
    if P["row_rename"]:          # V13 (2.2.6 item 7): a key renamed in place (same position, same value)
        row = {P["row_rename"].get(kk, kk): vv for kk, vv in row.items()}
    for kk, vv in P["row_extra"].items():
        if isinstance(vv, str) and "<HMS>" in vv:      # C1: each <HMS> a clock reading of this run
            parts = vv.split("<HMS>")
            vv = parts[0] + "".join(hms(R, "rx", kk, j) + p for j, p in enumerate(parts[1:]))
        row[kk] = vv
    if P["row_failure"] is None:
        if P["row_by_type"] is not None:
            row["drc_by_type"] = {k_: v_ for k_, v_ in P["row_by_type"]}
        if P["row_ref_by_type"] is not None:
            row["ref_drc_by_type"] = {k_: v_ for k_, v_ in P["row_ref_by_type"]}
        if P["row_ref_errors"] is not None:
            row["ref_drc_errors"] = P["row_ref_errors"]
        if P["row_rule_sha"] is not None:
            row["drc_rule_severity"] = {"pro_sha256": P["row_rule_sha"]}
        if P["row_steps"] is not None:
            row["kicad_steps"] = [{"step": s_, "where": "S6", "ok": True, "failed_s": 0, "tries": [{"try": 1, "rc": 0}]}
                                  for s_ in P["row_steps"]]
    if P["row_ref_first"]:           # check 乙9: the row's ref_* keys moved to the front, their values the same
        lead = [k_ for k_ in ("ref_drc_errors", "ref_drc_by_type") if k_ in row]
        row = dict([(k_, row[k_]) for k_ in lead] + [(k_, v_) for k_, v_ in row.items() if k_ not in lead])
    if P["row_order"] == "rev":
        row = dict(reversed(list(row.items())))
    stages = {"S6": {"sig": h("sig", R)[:16] + "|L0", "ok": True, "s": clk(R, "stage"), "rc": 0}}
    pipe = {"id": bid, "code": {"py_dir": code + "/router/py", "live": True, "sha": h("code", arm)[:12]},
            "log": [{"cmd": ["python3", code + "/router/py/ingest.py", "fill", wdp], "rc": 0, "s": clk(R, "log"),
                     "result": "RESULT stage=opt board=%s seconds=%s" % (bid, clk(R, "res")),
                     "stderr": "%s: Font 'Lato' not found; substituting 'DejaVu Sans Bold'.\n" % hms(R, "log")}]}
    if P["log_step"]:
        for e in pipe["log"]:
            e["step"] = "fill"
    if P["planted_log"] is not None:
        pl = dict(P["planted_log"])
        pl["cmd"] = [x.replace("<WD>", wdp) for x in pl["cmd"]]
        for _ in range(P["planted_log_n"]):
            pipe["log"].insert(0, dict(pl))
    if P["kicad_steps"] is not None:
        pipe["kicad_steps"] = P["kicad_steps"]
    if P["marker"] is not None:
        files["kfail/%s.try%d" % (P["marker"]["step"], P["marker"]["try"])] = json.dumps(P["marker"]).encode("utf-8")
    pro = {"board": {"design_settings": {"drc_exclusions": list(P["pro_excl"]), "rules": {"min_clearance": 0.2}}},
           "meta": {"filename": "bare.kicad_pro", "version": P["pro_version"]}}
    if P["pro_indent"] != 1:
        pro = json.dumps(pro, indent=P["pro_indent"], ensure_ascii=False) + "\n"   # same values, another layout
    model = {"nets": 2, "pads": 1, "layers": P["model_layers"]}
    applylog = ("apply: loaded %s/router/py/%s\napply: 4 records\n%s: Font 'Lato' not found\n"
                % (code, P["applylog_file"], hms(R, "apply")))

    def ref_cache(how):
        """the reference cache under jd/ref (signoff.ref_stats): ref_stats.json; with how 'all' the files its recompute
        writes too (ref.kicad_pcb, ref.kicad_pro, ref.kicad_dru on a board with a rule file, stats.json, refdrc/drc.json)"""
        rs = {"copper_layers": 2, "pads": P["rs_pads"], "wirelength_mm": 100.5, "drc_errors": P["rs_errors"],
              "drc_by_type": {k_: v_ for k_, v_ in P["rs_by_type"]}}
        if P["rs_added"]:
            rs.update(ref_project_sha256="e" * 64, ref_project_treatment="fixture: the treatment",
                      drc_exclusions_emptied=2)
        put(jd + "ref/ref_stats.json", rs)
        if how != "all":
            return
        put(jd + "ref/ref.kicad_pcb", bare)
        put(jd + "ref/ref.kicad_pro", pro)
        if P["ref_dru"]:
            put(jd + "ref/ref.kicad_dru", P["ref_dru_text"] or "(version 1)\n(rule fx (constraint clearance (min 0.2mm)))\n")
        put(jd + "ref/stats.json", {"pads": P["ref_stats_pads"], "vias": 1, "copper_layers": 2})
        rv = []
        for typ, n_ in P["ref_drc"]:
            for i_ in range(n_):       # an entry is named by its type and its number within the type
                x_ = float(i_) + (P["ref_drc_x"] or {}).get("%s %d" % (typ, i_), 0.0)
                rv.append({"description": "fixture %s %d" % (typ, i_),
                           "items": [item("Pad %d of U9 on F.Cu" % i_, x_, 2.0, uid("refdrc", typ, i_))],
                           "severity": "error", "type": typ})
        m_ = int(h("rdate", R)[:6], 16)
        put(jd + "ref/refdrc/drc.json", {
            "$schema": "https://schemas.kicad.org/drc.v1.json", "coordinate_units": "mm",
            "date": "2026-11-18T%02d:%02d:%02d-0800" % (m_ % 24, m_ // 24 % 60, m_ // 1440 % 60),
            "included_severities": ["error", "warning", "exclusion"], "kicad_version": "9.0.8", "schematic_parity": [],
            "source": P["ref_drc_source"], "unconnected_items": [], "violations": rv})

    if seg in ("prime", "reference"):
        ref_cache("all")
    elif seg == "signoff":
        if P["jd_ref"]:
            ref_cache(P["jd_ref"])
        put(wd + "row.json", row)
        if P["drc"]:
            put(wd + "drc/drc.json", drc)
            if not P["pcb_absent"]:
                put(wd + "out.kicad_pcb", pcb)
            if P["out_pro"] is not None:
                put(wd + "out.kicad_pro", {"board": {"design_settings": {"drc_exclusions": list(P["out_pro"])}},
                                           "meta": {"filename": "out.kicad_pro", "version": 3}})
        put(wd + "opt.routes", routes)
        put(wd + "board.pcbr", pcbr)
        put(wd + "stages.json", stages)
        put(wd + "pipeline.json", pipe)
        put(wd + "bare.kicad_pro", pro)
        put(wd + "apply.log", applylog)
        put(jd + "human_stats.json", dict({"wl_trim_mm": 1000.5, "wl_center_mm": 1001.25}, **(P["hs_extra"] or {})))
        put(jd + "board.pcbr", pcbr_j)
        if P["steps_jsonl"]:
            sep = (",", ":") if P["steps_fmt"] == "compact" else None     # the same values in other number/space text (C3)
            tt = {} if P["steps_t"] is None else {"t": P["steps_t"]}
            files[wd + "kicad_steps.jsonl"] = "".join(json.dumps(x, separators=sep) + "\n" for x in (
                [dict({"step": "apply", "where": "S6", "try": 1, "rc": P["steps_rc"], "s": clk(R, "st1")}, **tt)]
                + [{"step": s_, "where": "S6", "try": 1, "rc": 0, "s": clk(R, "stx", s_)} for s_ in P["steps_extra"]]
                + [{"step": "drc", "where": "S6", "try": 1, "rc": 0, "s": clk(R, "st2")}])).encode("utf-8")
        if P["prl"] is not None:
            put(wd + "bare.kicad_prl", {"board": {"visible_layers": P["prl"]}, "meta": {"filename": "bare.kicad_prl"}})
    else:   # S0
        put(wd + "board.pcbr", pcbr)
        put(wd + "model.json", model)
        put(wd + "bare.kicad_pcb", bare)
        put(wd + "stages.json", stages)
        put(wd + "pipeline.json", pipe)
        put(jd + "board.pcbr", pcbr_j)
        put(jd + "human_stats.json", {"wl_trim_mm": 1000.5, "wl_center_mm": 1001.25})
        if P["s0_drc"]:
            put(wd + "drc/drc.json", drc)
            put(wd + "out.kicad_pcb", pcb)

    # --- the recorder's list (2.2.4)
    argv = {
        "apply": ["%s/router/py/signoff.py" % code, "--kicad-apply", wdp + "/bare.kicad_pcb", wdp + "/apply.json",
                  wdp + "/out.kicad_pcb", wdp + "/out_stats.json"],
        "drc": ["pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--all-track-errors"]
               + list(P["drc_argv_extra"]) + ["-o", wdp + "/drc/drc.json", wdp + "/out.kicad_pcb"],
        "strict": ["pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--all-track-errors",
                   "-o", wdp + "/strict/drc.json", wdp + "/strict/out.kicad_pcb"],
        # P2 check P17: a DRC that names no report file (KiCad then writes one at its default path)
        "drc_noout": ["pcb", "drc", "--format", "json", "--severity-all", wdp + "/out.kicad_pcb"],
        "one": ["%s/router/py/ingest.py" % code, "one", wdp + "/input/input.kicad_pcb", wdp, "--id", bid],
        "ref": ["%s/router/py/ingest.py" % code, "ref", run + "/in/orig.kicad_pcb", run + "/judge/" + bid, "--id", bid],
        "fill": ["%s/router/py/ingest.py" % code, "fill", wdp],
        # the reference cache's two calls (signoff.py:396, :399 at link 2; argv as harness/evaluate.py builds it, the
        # recorder's list holding the arguments after the program, q2rec.py:179)
        "refstats": ["%s/harness/kboard.py" % code, "stats", run + "/judge/%s/ref/ref.kicad_pcb" % bid,
                     run + "/judge/%s/ref/stats.json" % bid],
        "refdrc": ["pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--all-track-errors", "-o",
                   run + "/judge/%s/ref/refdrc/drc.json" % bid, run + "/judge/%s/ref/ref.kicad_pcb" % bid],
    }
    prog = {"apply": "python", "drc": "kicad-cli", "strict": "kicad-cli", "one": "python", "ref": "python", "fill": "python",
            "drc_noout": "kicad-cli", "refstats": "python", "refdrc": "kicad-cli"}
    calls = P["calls"]
    if calls is None:
        calls = ([{"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}] if seg == "signoff"
                 else [{"step": "refstats", "rc": 0}, {"step": "refdrc", "rc": 0}] if seg in ("prime", "reference")
                 else [{"step": "one", "rc": 0}, {"step": "ref", "rc": 0}])
        if P["extra_call"]:
            calls = calls + [{"step": "strict", "rc": 0}]
    lines = []
    pid0 = int(h("pid", R)[:5], 16)
    for i, c in enumerate(calls):
        cid = "%d.%d" % (pid0 + i, i)
        lines.append({"ev": "start", "id": cid, "prog": prog[c["step"]], "argv": argv[c["step"]], "pid": pid0 + i,
                      "job": P["call_job"]})
        if c.get("rc", 0) is None:
            continue   # no end record: the recorder was killed from outside
        rep = None
        if prog[c["step"]] == "kicad-cli":
            a = argv[c["step"]]
            # P2 check P17: with no -o the recorder writes report {path: null, state: no_output_arg}
            rep = ({"path": a[a.index("-o") + 1], "state": c.get("report", "readable")} if "-o" in a
                   else {"path": None, "state": "no_output_arg"})
        end = {"ev": "end", "id": cid, "rc": c["rc"], "s": clk(R, "call", i), "report": rep, "pid": pid0 + i}
        if c.get("outside"):
            end["outside"] = c["outside"]      # q2rec.py: a signal sent to the recorder from outside, passed on
        lines.append(end)
    # P2 check P9: lines the recorder did not write as it writes them (raw text; <ID0> / <PID0>: the first call's)
    raw = [x.replace("<ID0>", "%d.0" % pid0).replace("<PID0>", str(pid0)) + "\n" for x in P["calls_raw"] or []]
    files["kicad_calls.jsonl"] = ("".join(json.dumps(x) + "\n" for x in lines) + "".join(raw)).encode("utf-8")

    src = h("frozen", case, bid)
    outcome = P["outcome"] or {"ended": "normally", "step": None, "rc": 0, "kind": None, "error": None}
    outcome = dict(outcome)
    if isinstance(outcome.get("error"), str):
        outcome["error"] = outcome["error"].replace("<HMS>", hms(R, "err"))
    runj = {"board": bid, "segment": seg, "arm": arm, "k": k, "run_path": run,
            "tokens": {"<RUN>": [run], "<CODE>": [code]}, "dirs": {"wd": "boards/" + bid, "jd": "judge/" + bid},
            "outcome": outcome,
            "frozen": [{"path": "in/board.pcbr", "source": src, "before": src,
                        "after": src if P["frozen_after"] is None else h("changed", R),
                        # V12 (2.0.2): the run's staged copy, checked after the run too
                        "staged": "boards/%s/board.pcbr" % bid,
                        "staged_after": src if P["staged_after"] is None else h("staged", R)}],
            "env": P["env"], "wall_s": clk(R, "wall")}
    if P["no_run_path"]:
        runj.pop("run_path")                       # check N8
    if P["rec_driver_killed"] is not None:
        runj["driver_killed"] = P["rec_driver_killed"]     # check Y7: the driver's own wall limit ended the run
    if P["rec_timed_out"] is not None:
        runj["timed_out"] = P["rec_timed_out"]             # the field the first Part 2 driver draft wrote for that kill
    if P["quiet"] is not None:
        # condition 7: the run's quiet checks as q2drive.quiet_gate records them (the box: the samples; the PC: {t, rc,
        # out}); "cut": the last check's text kept as the driver keeps it, its last 2000 characters
        q = copy.deepcopy(P["quiet"])
        if P["quiet_log"] == "cut":
            q[-1]["out"] = q[-1]["out"].strip()[-2000:]
        runj["quiet"] = q
    files["RUN.json"] = (json.dumps(runj, indent=1) + "\n").encode("utf-8")
    for rel, b_ in sorted((P["files_extra"] or {}).items()):
        files[rel] = b_
    return files


# ------------------------------------------------------------------------------------------------------------------
# plans

REAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "real")


def real(name):
    """R141 / R142: a real file's bytes from fixtures/real (extract_real.py; R5's DIAG pull)"""
    with open(os.path.join(REAL, name), "rb") as f:
        return gzip.decompress(f.read())


# R142 U1: the uuid value of .kicad_pcb records named a fresh random id (2.2.6 item 4 via 2.2.7)
UUID_IGN = {"class": "random_id", "files": ["**/*.kicad_pcb"], "pcb_uuid": "uuid",
            "source": "router/py/ingest.py:2627,4353,tools/leak_test.py:63-66",
            "why": "fixture: KiCad gives an item with no stored id a fresh random uuid on every load"}
IGNORE = [
    {"class": "clock", "files": ["wd/row.json"], "json": "/t_signoff_s", "source": "router/py/signoff.py:554", "why": "fixture"},
    {"class": "clock", "files": ["wd/row.json"], "json": "/t_apply_s", "source": "router/py/signoff.py:555", "why": "fixture"},
    {"class": "clock", "files": ["wd/row.json"], "json": "/t_drc_s", "source": "router/py/signoff.py:556", "why": "fixture"},
    {"class": "clock", "files": ["wd/row.json"], "json": "/time_s", "source": "router/py/pipeline.py:1841", "why": "fixture: failure rows"},
    {"class": "clock", "files": ["**/stages.json"], "json": "/*/s", "source": "router/py/pipeline.py:1838-1839", "why": "fixture"},
    {"class": "clock", "files": ["**/pipeline.json"], "json": "/log[*]/s", "source": "router/py/pipeline.py:382", "why": "fixture"},
    {"class": "clock", "files": ["**/pipeline.json"], "json": "/log[*]/result", "regex": "seconds=([0-9.]+)",
     "source": "router/rs/src/main.rs:120", "why": "fixture"},
    {"class": "clock", "files": ["**/*.routes"], "stat": "seconds", "source": "router/rs/src/detail.rs:49", "why": "fixture"},
    {"class": "clock", "files": ["**/*.routes"], "stat": "seconds_ph_*", "source": "router/rs/src/detail.rs:5174-5181", "why": "fixture"},
    {"class": "clock", "files": ["**/*.routes"], "stat": "log*", "regex": "t=([0-9.]+)", "source": "router/rs/src/opt.rs:300", "why": "fixture"},
]

# check Y7 (11-16): which recorded process our own time limit ended is read per call from the code's own records; the
# failure row's step and kind (RUN.json's outcome, which the driver fills from the code's files) cover one call each
TIMEOUT_RUN = {"file": "@run", "form": "failure", "step": "/outcome/step", "kind": "/outcome/kind", "timeout_kind": "timeout"}
SEGMENTS = {
    "signoff": {"name": "signoff", "kicad": True, "whole_files": False, "row": "wd/row.json", "hands_on": [],
                "inputs": [{"path": "in/board.pcbr", "sha256": "0" * 64}],
                "steps": [{"step": "apply", "prog": "python", "argv_regex": "signoff\\.py --kicad-apply( |$)"},
                          {"step": "strict", "prog": "kicad-cli", "argv_regex": "^pcb drc .* <RUN>/boards/[^/]+/strict/"},
                          {"step": "drc", "prog": "kicad-cli", "argv_regex": "^pcb drc "}],
                "timeout_records": [TIMEOUT_RUN],
                "skip": None},
    "S0": {"name": "S0", "kicad": True, "whole_files": True, "row": None, "hands_on": [],
           "inputs": [{"path": "in/board.pcbr", "sha256": "0" * 64}],
           "steps": [{"step": "one", "prog": "python", "argv_regex": "ingest\\.py one( |$)"},
                     {"step": "ref", "prog": "python", "argv_regex": "ingest\\.py ref( |$)"}],
           "timeout_records": [TIMEOUT_RUN],
           "skip": None},
}
# 1.11 round 3: the prime and reference segments (the reference cache into jd/ref: board_stats and run_drc)
REF_STEPS = [{"step": "ref_stats", "prog": "python", "argv_regex": "kboard\\.py stats "},
             {"step": "ref_drc", "prog": "kicad-cli", "argv_regex": "^pcb drc .* <RUN>/judge/[^/]+/ref/refdrc/"}]
for _n in ("prime", "reference"):
    SEGMENTS[_n] = {"name": _n, "kicad": True, "whole_files": False, "row": None, "hands_on": [],
                    "inputs": [{"path": "in/board.pcbr", "sha256": "0" * 64}], "steps": copy.deepcopy(REF_STEPS),
                    "timeout_records": [TIMEOUT_RUN], "skip": None}

# q2bd (1.11 round 3; the director RULES_GAPS 11-18 20:0x / 20:1x; the coordinator 20:0x and 20:4x): the entries of the
# 1.11 plan's by-design list, in the fixtures' run form. The recorder's list holds the arguments after the program
# (q2rec.py:179), so the two recompute calls' pattern starts at the script (python) or at "pcb drc" (kicad-cli)
RX111_STATS = r"\S*[\\/]kboard\.py stats \S*[\\/]ref[\\/]ref\.kicad_pcb \S*[\\/]ref[\\/]stats\.json"
RX111_DRC = (r"pcb drc --format json --severity-all --units mm --all-track-errors -o \S*[\\/]ref[\\/]refdrc[\\/]drc\.json"
             r" \S*[\\/]ref[\\/]ref\.kicad_pcb")
RX111 = "^(" + RX111_STATS + "|" + RX111_DRC + ")$"
# q2bd fix round (check 乙1, the coordinator 21:5x): the calls counted per step, exactly 1 ref_stats and 1 ref_drc call
PER_STEP_111 = {"ref_stats": {"regex": "^" + RX111_STATS + "$", "n": 1}, "ref_drc": {"regex": "^" + RX111_DRC + "$", "n": 1}}
# G1 (a) (the director RULES_GAPS 11-18 21:5x): the row's ref_* leaves link 2 copies from the recomputed reference
# (signoff.py:540-553, ref_fields :435-437) join ref_stats' value set jointly: the row pointer -> the ref_stats pointer
ROW_REF_111 = {"file": "wd/row.json", "map": {"/ref_drc_errors": "/drc_errors", "/ref_drc_by_type": "/drc_by_type",
                                              "/ref_drc_route_by_type": "/drc_route_by_type",
                                              "/ref_drc_capped_types": "/drc_capped_types",
                                              "/ref_unconnected": "/drc_unconnected"}}
SIG_STEPS_111 = [SEGMENTS["signoff"]["steps"][0]] + copy.deepcopy(REF_STEPS) + copy.deepcopy(SEGMENTS["signoff"]["steps"][1:])
STEPS_IGN = {"class": "clock", "files": ["wd/kicad_steps.jsonl"], "line_regex": "\"s\": ([0-9.]+)",
             "source": "router/py/kicad_step.py:1424", "why": "fixture: a step record's seconds"}
SCOPE_111 = {"segments": ["signoff"], "boards": ["B1"]}
BD_CALLS = dict({"mode": "added", "arms": ["new"], "files": ["@calls"], "regex": RX111, "calls_per_board_run": 2,
                 "steps": ["ref_stats", "ref_drc"], "per_step": copy.deepcopy(PER_STEP_111),
                 "records": [{"file": "wd/row.json", "json": "/kicad_steps"}, {"file": "wd/kicad_steps.jsonl"}],
                 "source": "router/py/signoff.py:396,399",
                 "why": "fixture: the reference cache recompute's two KiCad calls and their step records"}, **SCOPE_111)
BD_KEYS = [{"mode": "added", "arms": ["new"], "files": ["jd/ref/ref_stats.json"], "json": "/ref_project_sha256",
            "source": "router/py/signoff.py:405", "not_2_2_9": "fixture: a sha256", "why": "fixture"},
           {"mode": "added", "arms": ["new"], "files": ["jd/ref/ref_stats.json"], "json": "/ref_project_treatment",
            "source": "router/py/signoff.py:406", "not_2_2_9": "fixture: a fixed text", "why": "fixture"},
           {"mode": "added", "arms": ["new"], "files": ["jd/ref/ref_stats.json"], "json": "/drc_exclusions_emptied",
            "source": "router/py/signoff.py:407", "not_2_2_9": "fixture: a count the plan's check fixes", "why": "fixture"}]
BD_FILES = [dict({"mode": "added", "arms": ["new"], "files": [f], "source": "router/py/signoff.py:%s" % ln,
                  "why": "fixture: a file of the recompute; only its presence is excused"}, **SCOPE_111)
            for f, ln in (("jd/ref/ref.kicad_pcb", "394"), ("jd/ref/ref.kicad_pro", "395"), ("jd/ref/ref.kicad_dru", "395"),
                          ("jd/ref/stats.json", "396"), ("jd/ref/refdrc/drc.json", "399"))]
VS_REF = dict({"mode": "value_set", "arms": ["new"], "files": ["jd/ref/ref_stats.json"],
               "from": {"segment": "prime", "arm": "old"},
               "joint": ["json|jd/ref/ref_stats.json|", "json-order|jd/ref/ref_stats.json"],
               "row_ref": copy.deepcopy(ROW_REF_111),
               "source": "router/py/signoff.py:388-411", "why": "fixture: the recomputed reference against prime's old runs"},
              **SCOPE_111)
VS_FILES = dict({"mode": "value_set", "arms": ["new"], "files": ["jd/ref/ref.kicad_pcb", "jd/ref/stats.json",
                                                                 "jd/ref/refdrc/drc.json"],
                 "from": {"segment": "reference", "arm": "new"}, "joint": ["drc-count|jd/ref/refdrc/drc.json|"],
                 "source": "router/py/signoff.py:394-399",
                 "why": "fixture: the recompute's files against the reference segment's new runs"}, **SCOPE_111)
ORDER_111 = dict({"mode": "order", "arms": ["new"], "files": ["jd/ref/ref_stats.json", "wd/row.json"],
                  "pointers": ["/drc_by_type", "/ref_drc_by_type"], "source": "harness/evaluate.py:226-235",
                  "why": "fixture: the key order of the by-type counts"}, **SCOPE_111)
CHANGED_111 = dict({"mode": "changed", "arms": ["new"], "files": ["wd/row.json"], "json": "/drc_rule_severity/pro_sha256",
                    "values": {"B1": {"old": "a" * 64, "new": "b" * 64}}, "source": "harness/evaluate.py:116",
                    "why": "fixture: the project file's sha256 the rule-severity read names"}, **SCOPE_111)


def plan_for(case, boards, extra):
    segs = []
    for b in boards:
        if b["seg"] not in [s["name"] for s in segs]:
            segs.append(copy.deepcopy(SEGMENTS[b["seg"]]))
    p = {
        "format": "q2-plan/1",
        "statement": "Fixture plan for case %s. These are identity runs and not a look (v2 F1)." % case,
        "frozen_text": {"path": "D:\\fuether\\pcb-family\\judge_freeze\\MERGED.md", "sha256": MERGED_SHA},
        "platform": "pc",
        "commits": {"repo": "router", "old": "0" * 40, "new": "1" * 40, "old_is_parent": True},
        "changed_files": [{"path": "router/py/signoff.py", "old_sha256": "a" * 64, "new_sha256": "b" * 64}],
        "changed_functions": [{"name": "router/py/signoff.py:signoff", "crash_path": False}],
        "coverage": [{"function": "router/py/signoff.py:signoff", "board": boards[0]["id"], "arm": "new",
                      "segment": boards[0]["seg"], "evidence": {"file": "@calls", "json": "/n", "op": "present"}}],
        # one entry per board (1.11 round 3: a board may have runs in several segments)
        "boards": [{"id": b["id"], "lines": list(b.get("lines") or ["d"]), "target": bool(b.get("target"))}
                   for i_, b in enumerate(boards) if b["id"] not in [x["id"] for x in boards[:i_]]],
        "board_rule": {"a": [], "a_why": "fixture: the code under test runs on no hard-tier board",
                       "b": {"file": "box/q_equiv.json", "sha256": "0" * 64, "ids": []}, "c": [],
                       "d": [{"id": b["id"], "why": "fixture"} for i_, b in enumerate(boards) if "d" in (b.get("lines") or ["d"])
              and b["id"] not in [x["id"] for x in boards[:i_]]]},
        "struck": [],
        "segments": segs,
        "arms": [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                 {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}],
        "ignore": copy.deepcopy(IGNORE),
        "by_design": [],
        "checks": [],
        "kicad_cli_violations_rc": {"value": 5, "source": "KiCad 9.0.8 docs, kicad-cli pcb drc --exit-code-violations (CLI::EXIT_CODES::ERR_RC_VIOLATIONS)"},
        "line_record_globs": [],
        "planted": [],
        # V6 / V9 (2.3.5, 2.4.4): earlier tests on overlapping changed functions; none in most cases
        "earlier_tests": [],
        # V14 (2.1.4): the changed hunks with their traced runs; a fixture plan may name none (no traced run is made
        # for a comparator fixture), a plan that is not a fixture names one per changed code file
        "changed_hunks": [],
        # check Y11 (11-16): a fixture plan is no test; it may leave out the 14 boards 2.1.3 (b) puts in every test,
        # and every reading of it says so
        "fixture": "comparator fixture case %s: not a test" % case,
    }
    extra = dict(extra)
    strict_bd = extra.pop("_strict_bd", False)
    if extra.pop("_no_fixture", False):
        p.pop("fixture")
        # q2bd (the coordinator 20:0x item 4): a plan that is not a fixture names each hunk's changed new-side lines
        p["changed_hunks"] = [{"file": "router/py/signoff.py", "lines": [1, 1], "new_lines": [1], "lang": "python",
                               "board": boards[0]["id"], "segment": boards[0]["seg"], "arm": "new",
                               "if_not_run": "fixture: a plan check only"}]
        # Part 10 (MERGED 2.0.2 :208, :210; RULES_GAPS 11-17 21:46): a plan that is not a fixture has the three 2.0.2
        # segments, each run or skipped with source lines; the ones the case does not run are skipped (prime and
        # reference are no 2.0.2 cut)
        for s in p["segments"]:
            if s["name"] in ("S0", "signoff"):
                s["cut"] = {"S0": "S0", "signoff": "sign-off"}[s["name"]]
        for cut, base in (("S0", "S0"), ("routing", "S0"), ("sign-off", "signoff")):
            if not any(s.get("cut") == cut for s in p["segments"]):
                s = copy.deepcopy(SEGMENTS[base])
                s.update(name="skipped_" + cut.replace("-", ""), cut=cut, skip={
                    "why": "fixture: a plan check only", "source_lines": ["router/py/pipeline.py:1966-2090"]})
                p["segments"].append(s)
    if "_board_rule_b" in extra:
        p["board_rule"]["b"] = {"file": "box/q_equiv.json", "sha256": Q_EQUIV_SHA, "ids": list(extra.pop("_board_rule_b"))}
    if "_board_rule_set" in extra:
        p["board_rule"].update(extra.pop("_board_rule_set"))
    if "_seg_extra" in extra:
        for s in p["segments"]:
            s.update(copy.deepcopy(extra["_seg_extra"]))
        extra.pop("_seg_extra")
    if "_seg_patch" in extra:            # 1.11 round 3: per segment name, keys set on that segment only
        for s in p["segments"]:
            s.update(copy.deepcopy(extra["_seg_patch"].get(s["name"], {})))
        extra.pop("_seg_patch")
    if "_statement" in extra:
        p["statement"] = extra.pop("_statement")
    if "_board_rule_a" in extra:
        p["board_rule"]["a"] = list(extra.pop("_board_rule_a"))
        p["board_rule"].pop("a_why")
    if "_board_rule_d_extra" in extra:
        p["board_rule"]["d"].append({"id": extra.pop("_board_rule_d_extra"), "why": "fixture: not a board of the plan"})
    for k, v in extra.items():
        p[k] = v
    for s in p["segments"]:
        # V15 (2.0.1): each segment says whether the reference is read from a pin or computed in the run (segments a
        # case gives in its extra included; plan_segment_no_reference sets it to None through _seg_extra)
        s.setdefault("reference", {"how": "none", "why": "fixture: no segment reads a human reference"})
    if not strict_bd:
        # the final item 7 (Part 4 V13): an unpaired added or removed key says why it is none of 2.2.9's classes, or
        # names a check; the earlier cases' keys are the fixtures' own (plan_bd_unpaired is read as written)
        for e in p["by_design"]:
            if e.get("mode") in ("added", "removed") and any(k in e for k in ("json", "stat", "line_regex", "drc_entry_key")) \
                    and "check" not in e and "not_2_2_9" not in e:
                e["not_2_2_9"] = "fixture: a key of the fixture's own, none of 2.2.9's classes"
    return p


# ------------------------------------------------------------------------------------------------------------------
# run lists. 2.1.1's order for a KiCad segment: three old, one new, three old, one new, three old, one new, one old.

def std(n_old=10, n_new=3, old=None, new=None, arm="new"):
    old = old or (lambda k: {})
    new = new or (lambda k: {})
    order = ["old"] * 3 + [arm] + ["old"] * 3 + [arm] + ["old"] * 3 + [arm] + ["old"]
    ko, kn, out = 0, 0, []
    for a in order:
        if a == "old" and ko < n_old:
            ko += 1
            out.append(("old", ko, old(ko)))
        elif a != "old" and kn < n_new:
            kn += 1
            out.append((a, kn, new(kn)))
    while ko < n_old:
        ko += 1
        out.append(("old", ko, old(ko)))
    while kn < n_new:
        kn += 1
        out.append((arm, kn, new(kn)))
    return out


def every(v):
    return lambda k: dict(v)


def only(ks, v):
    return lambda k: dict(v) if k in ks else {}


def with_own(f=None):
    """R148: a run's parameters with V2_OWN added (v2's own exclusion in wd/out.kicad_pro, the via's uuid fixed)"""
    f = f or (lambda k: {})
    return lambda k: dict(V2_OWN, **f(k))


def form_end(t, i):
    """the end of the (...) form starting at t[i] (strings skipped)"""
    depth, ins = 0, False
    while i < len(t):
        c = t[i]
        if ins:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                ins = False
        elif c == '"':
            ins = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unbalanced form at %d" % i)


CRASH = {"calls": [{"step": "apply", "rc": -11}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}], "vias": 999}
CRASH6 = {"calls": [{"step": "apply", "rc": -6}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}], "vias": 999}


def old_short():
    """30 old starts, 21 crash-touched (3 x the need of 10 used up), 9 clean"""
    return std(n_old=30, old=lambda k: dict(CRASH) if k <= 21 else {})


FAIL_ROW = {"id": "B?", "error": "signoff failed: RuntimeError(\"KiCad python signoff.py failed:  <HMS>: Font 'Lato' not "
                                 "found\\nTraceback (most recent call last): KeyError('nets')\")", "kind": "exit"}


def fail_row(bid, err="KeyError('nets')", kind="exit"):
    r = dict(FAIL_ROW)
    r["id"] = bid
    r["error"] = r["error"].replace("KeyError('nets')", err)
    r["kind"] = kind
    return r


def fail_outcome(err="KeyError('nets')", kind="exit", rc=1):
    return {"ended": "failed", "step": "apply", "rc": rc, "kind": kind,
            "error": ("KiCad python signoff.py failed:  <HMS>: Font 'Lato' not found\nTraceback (most recent call last): %s"
                      % err) if kind != "timeout" else "timeout"}


def failure(bid, **kw):
    v = {"row_failure": fail_row(bid, kw.get("err", "KeyError('nets')"), kw.get("kind", "exit")), "drc": False,
         "outcome": fail_outcome(kw.get("err", "KeyError('nets')"), kw.get("kind", "exit"), kw.get("rc", 1)),
         "calls": [{"step": "apply", "rc": kw.get("call_rc", 1)}]}
    return v


def B(bid, runs, seg="signoff", target=False, state=None, lines=None):
    return {"id": bid, "seg": seg, "runs": runs, "target": target, "state": state, "lines": lines}


def cases():
    C = {}
    C["base_pass"] = ([B("B1", std())], {})
    C["json_units"] = ([
        B("B1", std(new=every({"vias": 121}))),
        B("B2", std(new=every({"row_order": "rev"}))),
        B("B3", std(new=only([2], {"pro_version": 4}))),
        B("B4", std(new=every({"note": "changed"}))),
    ], {})
    C["drc_units"] = ([
        B("B1", std(new=every({"drc_version": "9.0.9"}))),
        B("B2", std(new=every({"v1_type": "hole_clearance"}))),
        B("B3", std(new=every({"v2_excluded": True}))),
        B("B4", std(new=every({"v1_track": False}))),
    ], {})
    C["no_fixed_reductions"] = ([
        B("B1", std(new=every({"v1_x": 10.801}))),
        B("B2", std(old=every({"capped": 199}), new=every({"capped": 199, "capped_edit": 57}))),
    ], {})
    C["line_units"] = ([
        B("B1", std(new=every({"routes_t1_last": "10000001"}))),
        B("B2", std(new=every({"stat_perm": True}))),
        B("B3", std(new=every({"stat_vias": "2"}))),
        B("B4", std(new=every({"applylog_file": "signoff2.py"}))),
    ], {})
    C["pcb_canon"] = ([
        B("B1", std(new=every({"pcb_order": "shuffled", "seg1_swap": True}))),
        B("B2", std(new=every({"fp_uuid": "11111111-2222-3333-4444-999999999999"}))),
        B("B3", std(new=every({"arc_swap": True}))),
    ], {})
    C["ignore_list"] = ([B("B1", std(new=every({"t_det": 3.5})))], {})
    C["missing_clock_key"] = ([B("B1", std())], {"ignore": [x for x in IGNORE if x.get("json") != "/t_signoff_s"]})
    C["hash_leaves"] = ([B("B1", std(new=every({"hash": "1111111111111111", "routes_source": "1111111111111111"})))], {})
    C["same_noise_difference"] = ([
        B("B1", std()),
        B("B2", std(old=only([2, 5, 8], {"vias": 121}), new=only([2], {"vias": 121}))),
        B("B3", std(old=only([2, 5, 8], {"vias": 121}), new=only([2], {"vias": 122}))),
    ], {})
    mixA, mixB = {"pcbr_l4": "82000", "pcbr_pad": "10000000"}, {"pcbr_l4": "82001", "pcbr_pad": "10000001"}
    C["whole_files"] = ([
        B("B1", std(old=lambda k: dict(mixA if k <= 5 else mixB), new=every({"pcbr_l4": "82000", "pcbr_pad": "10000001"})),
          seg="S0"),
        B("B2", std(old=lambda k: {"s0_drc": True, "v1_pad": 1 if k % 2 else 2},
                    new=lambda k: {"s0_drc": True, "v1_pad": 2 if k == 2 else 1}), seg="S0"),
    ], {})
    C["whole_row"] = ([B("B1", std(old=lambda k: {} if k <= 5 else {"vias": 121, "wl": 1235.5678},
                                   new=every({"wl": 1235.5678})))], {})
    noise = lambda k: {"v1_pad": 1 if k % 2 else 2}   # noqa: E731
    C["allowance"] = ([
        B("B1", std(old=noise, new=lambda k: {"v1_pad": {1: 3, 2: 1, 3: 4}[k]})),
        B("B2", std(new=only([1], {"v1_pad": 3}))),
        B("B3", std(old=noise, new=only([1], {"v1_pad": 3, "drc_version": "9.0.9"}))),
        B("B4", std(old=noise, new=only([1], {"v1_pad": 3, "fp_at": "10.001 10"}))),
        B("B5", std(old=noise, new=only([1], {"v1_pad": 3, "drc_argv_extra": ["--refill-zones"]}))),
    ], {})
    C["shift_and_report"] = ([
        B("B1", std(old=only([4], {"wl": 1234.6678}), new=every({"wl": 1234.6678}))),
        B("B2", std(n_old=30, old=only([7, 19], {"wl": 1234.6678}), new=every({"wl": 1234.6678})),
          state={"need": {"old": 30, "new": 3}, "pooled": 0, "rounds": [{"need_old": 10}, {"need_old": 20}, {"need_old": 30}]}),
    ], {})
    C["unsettled"] = ([
        B("B1", std(old=lambda k: {"note": {2: "B", 5: "C", 8: "D"}.get(k, "A")}, new=lambda k: {"note": "E" if k <= 2 else "A"})),
        B("B2", std(old=lambda k: {"note": {2: "B", 5: "C"}.get(k, "A")}, new=lambda k: {"note": "E" if k <= 2 else "A"})),
        B("B3", std(old=lambda k: {"routes_t2_last": {2: "20000002", 5: "20000005", 8: "20000008"}.get(k, "20000000")},
                    new=lambda k: {"routes_t2_last": {1: "20000101", 2: "20000102"}.get(k, "20000000")})),
    ], {})
    C["handoff_set"] = ([
        B("B1", std(old=lambda k: {"pcbr_l4": "82000", "model_layers": 2} if k <= 5 else {"pcbr_l4": "82001", "model_layers": 4},
                    new=every({"pcbr_l4": "82000", "model_layers": 4})), seg="S0"),
    ], {"segments": [dict(copy.deepcopy(SEGMENTS["S0"]), hands_on=["wd/board.pcbr", "wd/model.json"])]})
    C["test_pass_set_aside"] = ([B("B1", std()), B("B2", old_short())], {})
    # Part 6 F-19 (MERGED:424 "only a board on which the old arm, or both arms, could not reach their clean runs"): a
    # board VOID on one new run's value (not the old arm's shortfall), no target, no FAIL line, is never set aside
    C["void_single_not_aside"] = ([B("B1", std()), B("B2", std(old=noise, new=only([1], {"v2_pad": 3})))], {})
    C["test_void_target"] = ([B("B1", std()), B("B2", old_short(), target=True)], {})
    C["test_void_three_short"] = ([B("B1", std()), B("B2", old_short()), B("B3", old_short()), B("B4", old_short())], {})
    C["test_fail_any"] = ([B("B1", std(new=every({"vias": 121}))), B("B2", std(new=only([2], {"vias": 121})))], {})
    C["check_false"] = ([B("B1", std(new=only([2], {"env": {"PCBR_TEST_APPLY_SEGV": "/fix/segv.marker"}})))],
                        {"checks": [{"name": "new: hook unset", "arm": "new", "segment": "signoff", "boards": "all",
                                     "file": "@run", "json": "/env/PCBR_TEST_APPLY_SEGV", "op": "absent"}]})
    cls = {
        1: [{"step": "apply", "rc": 0}, {"step": "drc", "rc": 5}],
        2: [{"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}],
        3: [{"step": "apply", "rc": -11}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}],
        4: [{"step": "apply", "rc": 75}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}],
        5: [{"step": "apply", "rc": 0}, {"step": "drc", "rc": 0, "report": "missing"}],
        6: [{"step": "apply", "rc": 0}, {"step": "drc", "rc": 2}],
        7: [{"step": "apply", "rc": 1}],
        8: [{"step": "apply", "rc": 0}],
        9: [{"step": "apply", "rc": None}],
        10: [{"step": "apply", "rc": 3221225477}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}],
        11: [{"step": "apply", "rc": 0}, {"step": "drc", "rc": 5, "report": "unreadable"}],
        12: [{"step": "apply", "rc": 0}, {"step": "drc", "rc": -6}],
    }
    C["crash_classes"] = ([B("B1", std(n_old=17, old=lambda k: {"calls": cls[k]} if k in cls else {}))], {})
    C["crash_touched_cap"] = ([
        B("B1", std(n_old=12, n_new=9, old=only([3, 7], CRASH), new=only([1, 2, 4, 5, 7, 8], CRASH))),
        B("B2", std(n_new=9, old=lambda k: {}, new=only([1, 2, 3, 4, 5, 6, 7], CRASH))),
        B("B3", old_short()),
        B("B4", std(n_old=30, n_new=9, old=lambda k: dict(CRASH) if k <= 21 else {}, new=only([1, 2, 3, 4, 5, 6, 7], CRASH))),
    ], {})
    C["crash_units"] = ([
        B("B1", std(n_old=11, n_new=4, old=only([4], CRASH), new=only([2], CRASH6))),
        B("B2", std(n_old=11, n_new=5, old=only([4], CRASH), new=only([1, 3], CRASH6))),
        B("B3", std(n_old=11, n_new=4, old=only([4], CRASH), new=only([2], CRASH))),
    ], {})
    newk = {"row_extra": {"apply_tries": 1, "apply_rcs": [0]}}
    fk = {"row_extra": {"apply_tries": 2, "apply_rcs": [-11, 0], "apply_attempts": [{"try": 1, "rc": -11}, {"try": 2, "rc": 0}]},
          "calls": [{"step": "apply", "rc": -11}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}]}

    def forced(k, moved=False):
        v = copy.deepcopy(fk)
        if k == 2:
            v["calls"] = [{"step": "apply", "rc": -11}, {"step": "apply", "rc": -11}, {"step": "apply", "rc": 0},
                          {"step": "drc", "rc": 0}]
        if k == 3:
            v = copy.deepcopy(newk)
        if k == 5:
            v["calls"] = [{"step": "apply", "rc": -11}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": -11}]
        if moved and k in (1, 4, 6):
            v["seg1_swap"] = False
            v["fp_at"] = "10.5 10"
        return v
    farm = {"name": "forced", "code": "new", "switches": ["PCBR_TEST_APPLY_SEGV"],
            "env": {"PCBR_TEST_APPLY_SEGV": "<RUN>/segv.marker"},
            "forced": {"calls": {"apply": [-11, "pass"]},
                       "code": [{"file": "wd/row.json", "json": "/apply_rcs", "op": "eq", "value": [-11, 0]}]}}
    bd = [{"mode": "added", "arms": ["new", "forced"], "files": ["wd/row.json"], "json": j,
           "source": "router/py/signoff.py:%d" % ln, "why": "fixture: the crash retry's new row fields"}
          for j, ln in (("/apply_tries", 503), ("/apply_rcs", 504), ("/apply_attempts", 506))]
    crash_drc = {"calls": [{"step": "apply", "rc": 0}, {"step": "drc", "rc": -11}, {"step": "drc", "rc": 0}], "vias": 999}
    oldf = lambda k: dict(CRASH) if k == 3 else dict(crash_drc) if k == 7 else {}   # noqa: E731  old shows both kinds
    C["forced_arm"] = ([
        B("B1", std(n_old=12, old=oldf, new=every(newk)) + [("forced", k, forced(k)) for k in range(1, 7)]),
        B("B2", std(n_old=12, old=oldf, new=every(newk)) + [("forced", k, forced(k, moved=True)) for k in range(1, 7)]),
    ], {"arms": [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                 {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, farm],
        "by_design": bd,
        "changed_functions": [{"name": "router/py/signoff.py:signoff", "crash_path": False},
                              {"name": "router/py/signoff.py:_kpy_apply", "crash_path": True}],
        "coverage": [{"function": "router/py/signoff.py:signoff", "board": "B1", "arm": "new", "segment": "signoff",
                      "evidence": {"file": "@calls", "json": "/n", "op": "present"}},
                     {"function": "router/py/signoff.py:_kpy_apply", "board": "B1", "arm": "forced", "segment": "signoff",
                      "evidence": {"file": "@calls", "json": "/by_step/apply", "op": "eq", "value": [-11, 0]}}],
        "checks": [{"name": "new: apply_tries 1", "arm": "new", "segment": "signoff", "boards": "all",
                    "file": "wd/row.json", "json": "/apply_tries", "op": "eq", "value": 1}]})
    C["failure_row"] = ([
        B("B1", std(old=lambda k: failure("B1"), new=lambda k: failure("B1"))),
        B("B2", std(old=lambda k: failure("B2"), new=lambda k: failure("B2", err="KeyError('net')"))),
        B("B3", std(old=lambda k: failure("B3"),
                    new=lambda k: failure("B3", kind="timeout", rc=-9, call_rc=None))),
    ], {})
    C["calls_added"] = ([B("B1", std(new=every({"extra_call": True})))], {})
    C["frozen_changed"] = ([B("B1", std(new=only([2], {"frozen_after": "changed"})))], {})
    nk = dict(copy.deepcopy(SEGMENTS["signoff"]), kicad=False)
    nocall = lambda ks, v: (lambda k: dict(v, calls=[]) if k in ks else {"calls": []})   # noqa: E731  (C9: no KiCad call)
    C["nokicad_counts"] = ([
        B("B1", std(n_old=2, old=every({"calls": []}), new=every({"calls": []}))),
        B("B2", std(n_old=2, old=nocall([2], {"note": "B"}), new=nocall([2], {"note": "B"}))),   # new A, B, A: no shift
    ], {"segments": [nk]})
    C["nokicad_with_calls"] = ([B("B1", std(n_old=2))], {"segments": [nk]})
    bd2 = [{"mode": "added", "arms": ["new"], "files": ["wd/row.json"], "json": "/new_key", "source": "router/py/signoff.py:560", "why": "fixture"},
           {"mode": "removed", "arms": ["new"], "files": ["wd/row.json"], "json": "/old_key", "source": "router/py/signoff.py:561", "why": "fixture"},
           {"mode": "added", "arms": ["new"], "files": ["wd/row.json"], "json": "/both", "source": "router/py/signoff.py:562", "why": "fixture"}]
    C["by_design"] = ([
        B("B1", std(old=every({"row_extra": {"old_key": 5}}), new=every({"row_extra": {"new_key": 7}}))),
        B("B2", std(old=lambda k: {"row_extra": {"old_key": 5, "new_key": 7} if k == 3 else {"old_key": 5}},
                    new=every({"row_extra": {"new_key": 7}}))),
        B("B3", std(old=every({"row_extra": {"old_key": 5}}),
                    new=lambda k: {"row_extra": {"new_key": 7, "old_key": 5} if k == 2 else {"new_key": 7}})),
        B("B4", std(old=every({"row_extra": {"both": 1}}), new=every({"row_extra": {"both": 2}}))),
    ], {"by_design": bd2})
    def att(k, cause=None, rc=0):
        return {"try": k, "rc": rc, "timeout": False, "s": 1.0, "report": cause is None, "cause": cause}

    def srec(step, where, tries):
        return {"step": step, "where": where, "ok": True, "tries": tries, "failed_s": 0.0}
    ks_ok = [srec("pass1", "S0", [att(1)]), srec("ref", "S0j", [att(1)])]
    ks_pl = [srec("pass1", "S0", [att(1, "signal", -11), att(2)]), srec("ref", "S0j", [att(1)])]
    # pipeline.json's log entry as pipeline.py _run writes it: no try or cause key (Part 6 F-02: the match's try is
    # then the entry's place among its step's entries, its cause the stand-in's argument; R89). B2's forced runs carry
    # them as keys, the form of kicad_step.py's own log lines (:717), so both readings are run.
    plog = {"cmd": ["python", "-c", "<stand-in>", "signal", "<WD>/s0_stats.json"], "rc": -11, "s": 0.5, "result": "",
            "stderr": "", "step": "pass1"}
    mk = {"step": "pass1", "try": 1, "cause": "signal", "where": "S0", "pid": 4242, "t": 1.0}
    fill_crash = [{"step": "one", "rc": 0}, {"step": "fill", "rc": -11}, {"step": "fill", "rc": 0}, {"step": "ref", "rc": 0}]

    def fs0(k, moved=False):
        v = {"kicad_steps": copy.deepcopy(ks_pl), "log_step": True, "planted_log": dict(plog), "marker": dict(mk)}
        if k == 2:
            v["kicad_steps"].insert(1, srec("fill", "S0", [att(1, "signal", -11), att(2)]))
            v["calls"] = fill_crash
        if k == 3:
            v = {"kicad_steps": copy.deepcopy(ks_ok), "log_step": True}
        if k == 5:
            v["kicad_steps"][0]["tries"][0] = att(1, "exit", 1)
            v["planted_log"]["rc"] = 1
            v["marker"]["cause"] = "exit"
        if moved and k in (1, 4, 6):
            v["model_layers"] = 4
        if moved and v.get("planted_log"):
            v["planted_log"].update({"try": 1, "cause": v["marker"]["cause"]})
        return v
    s0f = dict(copy.deepcopy(SEGMENTS["S0"]))
    s0f["steps"] = s0f["steps"] + [{"step": "fill", "prog": "python", "argv_regex": "ingest\\.py fill( |$)"}]
    farm0 = {"name": "forced", "code": "new", "switches": ["PCBR_TEST_KICAD_PLAN", "PCBR_TEST_KICAD_FAIL"],
             "env": {"PCBR_TEST_KICAD_PLAN": "pass1:signal:1", "PCBR_TEST_KICAD_FAIL": "<RUN>/kfail"},
             "forced": {"calls": {"one": ["pass"]}, "code": [],
                        "kicad_steps": [{"file": "wd/pipeline.json", "json": "/kicad_steps", "step": "pass1", "cause": "signal"}],
                        "marker": {"dir": "kfail", "step": "pass1", "try": 1, "cause": "signal"},
                        # Part 6 F-02 (MERGED:486: the match names the planted step, try and cause; R89)
                        "planted_records": [{"file": "wd/pipeline.json", "json": "/log",
                                             "match": {"step": "pass1", "try": 1, "cause": "signal", "rc": -11}}]}}
    olds0 = lambda k: {"calls": fill_crash} if k == 3 else {}   # noqa: E731  old shows the natural fill crash
    news0 = every({"kicad_steps": ks_ok, "log_step": True})
    C["forced_s0"] = ([
        B("B1", std(n_old=11, old=olds0, new=news0) + [("forced", k, fs0(k)) for k in range(1, 7)], seg="S0"),
        B("B2", std(n_old=11, old=olds0, new=news0) + [("forced", k, fs0(k, moved=True)) for k in range(1, 7)], seg="S0"),
    ], {"segments": [s0f],
        "arms": [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                 {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, farm0],
        "by_design": [{"mode": "added", "arms": ["new", "forced"], "files": ["wd/pipeline.json"], "json": "/kicad_steps",
                       "source": "router/py/pipeline.py:1850", "why": "fixture: the crash retry's step records"},
                      {"mode": "added", "arms": ["new", "forced"], "files": ["wd/pipeline.json"], "json": "/log[*]/step",
                       "source": "router/py/pipeline.py:387", "why": "fixture: the log entry's step"}]})
    e11 = [{"step": "apply", "rc": 11}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}]
    farm11 = {"name": "forced", "code": "new", "switches": ["PCBR_TEST_APPLY_SEGV"],
              "env": {"PCBR_TEST_APPLY_SEGV": "<RUN>/segv.marker"},
              "forced": {"calls": {"apply": [11, "pass"]},
                         "code": [{"file": "wd/row.json", "json": "/apply_rcs", "op": "eq", "value": [11, 0]}]}}
    f11 = {"row_extra": {"apply_tries": 2, "apply_rcs": [11, 0]}, "calls": e11}
    n11 = {"row_extra": {"apply_tries": 1, "apply_rcs": [0]}}
    C["forced_pc_exit11"] = ([
        B("B1", std(new=every(n11)) + [("forced", k, dict(f11)) for k in range(1, 4)]),
        B("B2", std(new=lambda k: dict(n11, calls=e11) if k == 2 else dict(n11)) + [("forced", k, dict(f11)) for k in range(1, 4)]),
    ], {"arms": [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                 {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, farm11],
        "by_design": [{"mode": "added", "arms": ["new", "forced"], "files": ["wd/row.json"], "json": j,
                       "source": "router/py/signoff.py:%d" % ln, "why": "fixture"} for j, ln in (("/apply_tries", 503), ("/apply_rcs", 504))]})
    C["check_old_arm"] = ([
        B("B1", std(old=only([4], {"row_extra": {"apply_tries": 1}}))),
        B("B2", std()),
    ], {"checks": [{"name": "old: no apply_tries in the row", "arm": "old", "segment": "signoff", "boards": "all",
                    "file": "wd/row.json", "json": "/apply_tries", "op": "absent"}]})
    C["more_units"] = ([
        B("B1", std(new=every({"run_w": "w2"}))),
        B("B2", std(new=every({"routes_extra_t": True}))),
        B("B3", std(old=every({"steps_jsonl": True}), new=every({"steps_jsonl": True, "steps_rc": 1}))),
        B("B4", std(old=every({"prl": "ffff"}), new=every({"prl": "fffe"}))),
    ], {"ignore": copy.deepcopy(IGNORE) + [{"class": "clock", "files": ["wd/kicad_steps.jsonl"], "line_regex": "\"s\": ([0-9.]+)",
                                            "source": "router/py/kicad_step.py:120",
                                            "why": "fixture: a .jsonl is read as raw bytes (check C3, 11-16), its clock by line"}]})
    bad = copy.deepcopy(IGNORE) + [{"class": "misc", "files": ["wd/row.json"], "json": "/note", "source": "router/py/signoff.py:1", "why": "fixture"}]
    C["plan_bad_class"] = ([B("B1", std(n_old=2, n_new=3))], {"ignore": bad})
    bad2 = copy.deepcopy(IGNORE) + [{"class": "clock", "files": ["wd/row.json"], "json": "/note", "why": "fixture"}]
    C["plan_no_source"] = ([B("B1", std(n_old=2, n_new=3))], {"ignore": bad2})
    # --- director's rulings of 2026-11-16 (1.11 option (b); R28 confirmed)
    fsha = hashlib.sha256(KPRO_FX.encode("utf-8")).hexdigest()
    excl = ["clearance|10800000|10000000|cccccccc-0000-0000-0000-000000000009|cccccccc-0000-0000-0000-000000000001",
            "clearance|20000000|20000000|cccccccc-0000-0000-0000-000000000002|dddddddd-0000-0000-0000-000000000002"]

    def bd_fn(sha256):
        return [{"mode": "function", "arms": ["new"], "files": ["wd/bare.kicad_pro"],
                 "function": {"tree": "new", "file": "harness/kpro_fx.py", "name": "project_text", "sha256": sha256},
                 "source": "harness/kpro_fx.py:6-11", "why": "fixture: MERGED 1.11 by-design project key, director's ruling 11-16 option (b)"},
                {"mode": "removed", "arms": ["new"], "files": ["wd/drc/drc.json"], "drc_entry_key": "excluded",
                 "drc_entry_keys": ["excluded", "comment"],
                 "source": "harness/kpro_fx.py:6-11", "why": "fixture: KiCad writes excluded only on excluded entries",
                 "not_2_2_9": "a flag KiCad writes on excluded entries only; the counts per flag stay compared, summed (1.11)"}]

    # V15 (final 1.11): the comparator does not call the function; it parses the old and the new project copies and
    # compares every leaf and the key order but board.design_settings.drc_exclusions (mode project_copy). The new copy's
    # expected bytes (the function applied to the board's own file, made before the test) are a yes/no check of the plan
    def bd_pc():
        return [{"mode": "project_copy", "arms": ["new"], "files": ["wd/bare.kicad_pro"],
                 "source": "harness/kpro_fx.py:6-11", "why": "fixture: MERGED 1.11, the project copies"},
                dict(bd_fn(fsha)[1])]

    def fn_sha(lst, indent):
        pro = {"board": {"design_settings": {"drc_exclusions": list(lst), "rules": {"min_clearance": 0.2}}},
               "meta": {"filename": "bare.kicad_pro", "version": 3}}
        txt = (json.dumps(pro, indent=indent, ensure_ascii=False) + "\n").encode("utf-8")
        import re as _re
        return hashlib.sha256(_re.sub(rb'"drc_exclusions": \[[^\]]*\]', b'"drc_exclusions": []', txt, count=1)).hexdigest()

    def bytes_check(bid, indent):
        return {"name": "new copy bytes %s" % bid, "arm": "new", "segment": "signoff", "boards": [bid],
                "file": "wd/bare.kicad_pro", "op": "sha256", "value": fn_sha(excl, indent)}
    # R141 U2: KiCad writes comment "" with every excluded entry (the old arm's reports carry both keys)
    # R148: the entry's own exclusion stands in the project beside the board the report names (wd/out.kicad_pro, every
    # run; with_own), as the strict comment check reads it there
    assert excl[1] == EXCL_V2
    old_ex = with_own(every({"pro_excl": excl, "v2_excluded": True, "v2_comment": ""}))
    code_fx = {"code/new/harness/kpro_fx.py": KPRO_FX}
    C["excl_fn_pass"] = ([B("B1", std(old=old_ex, new=with_own())),
                          # J1's note: the old copy in another layout (as strip's re-dump): the new arm must write the
                          # function's output of that copy byte for byte, layout included
                          B("B2", std(old=with_own(every({"pro_excl": excl, "v2_excluded": True, "v2_comment": "",
                                                          "pro_indent": 2})),
                                      new=with_own(every({"pro_indent": 2}))))],
                         {"by_design": bd_pc(), "checks": [bytes_check("B1", 1), bytes_check("B2", 2)]})
    # Part 6 F-03 (MERGED:145 "Each old-arm copy must equal that as JSON, except for the list"): a yes/no check of the
    # plan on the old arm, op json_except: the run's copy parsed equals the expected JSON (the function applied to the
    # board's own .kicad_pro) with the named pointers left out of both. B1: every old copy so: PASS. B2: old_3's copy
    # has meta/version 4 (a leaf outside the list): the check is false (it reads old runs), FAIL
    fpro = {"board": {"design_settings": {"drc_exclusions": [], "rules": {"min_clearance": 0.2}}},
            "meta": {"filename": "bare.kicad_pro", "version": 3}}

    def old_copy_check(bid):
        return {"name": "old copies as f(.kicad_pro) %s" % bid, "arm": "old", "segment": "signoff", "boards": [bid],
                "file": "wd/bare.kicad_pro", "op": "json_except", "value": fpro,
                "except": ["/board/design_settings/drc_exclusions"]}
    C["old_copy_json"] = ([B("B1", std(old=old_ex, new=with_own())),
                           B("B2", std(old=with_own(lambda k: {"pro_excl": excl, "v2_excluded": True, "v2_comment": "",
                                                               "pro_version": 4 if k == 3 else 3}), new=with_own()))],
                          {"by_design": bd_pc(), "checks": [old_copy_check("B1"), old_copy_check("B2")]})
    # Part 7 (the Part 6 check N15): the same check false while the old arm is short (5 clean old runs): it compares
    # the old copies with the expected document, not with old values, so its FAIL line is marked "evidence" (MERGED:404)
    C["old_copy_json_short"] = ([B("B1", std(n_old=5, old=with_own(lambda k: {"pro_excl": excl, "v2_excluded": True,
                                                                              "v2_comment": "",
                                                                              "pro_version": 4 if k == 3 else 3}),
                                             new=with_own()))],
                                {"by_design": bd_pc(), "checks": [old_copy_check("B1")]})
    # Part 7 (N16; MERGED:145 "except for the list"): except names the list's pointer only; a wider except is refused
    C["old_copy_json_except_wide"] = ([B("B1", std(old=old_ex, new=with_own()))],
                                      {"by_design": bd_pc(),
                                       "checks": [dict(old_copy_check("B1"),
                                                       **{"except": ["/board/design_settings/drc_exclusions", "/meta"]})]})
    C["excl_fn_severity"] = ([B("B1", std(old=old_ex, new=with_own(every({"v2_severity": "warning"}))))],
                             {"by_design": bd_pc(), "checks": [bytes_check("B1", 1)]})
    C["excl_fn_bytes"] = ([B("B1", std(old=old_ex, new=with_own(every({"pro_indent": 2}))))],
                          {"by_design": bd_pc(), "checks": [bytes_check("B1", 1)]})
    # the function mode (ruling (b) of 11-16, the comparator calling Q1's function) is gone with the final 1.11
    C["excl_fn_bad_sha"] = ([B("B1", std(n_old=2, n_new=3, old=old_ex, new=with_own()))],
                            {"by_design": bd_fn("0" * 64), "_code": code_fx})
    # the yes/no check of 1.11 on the counts: the new arm's counts of a segment, taken together, equal one old clean
    # run's whole set. B1: old_1-2 hold a silk entry, old_3-4 a warning in place of an error; every new run holds both,
    # which no single old run wrote. B2: every new run as old_1
    sets_ = {"name": "counts as one old run's set", "arm": "new", "segment": "signoff", "boards": "all",
             "op": "one_old_run", "units": ["drc-count|"]}
    mix_old = lambda k: {"capped": 1} if k in (1, 2) else ({"v2_severity": "warning"} if k in (3, 4) else {})
    C["excl_counts_set"] = ([B("B1", std(old=mix_old, new=every({"capped": 1, "v2_severity": "warning"}))),
                             B("B2", std(old=mix_old, new=every({"capped": 1})))], {"checks": [sets_]})

    def fs0b(k, bad=None):
        v = {"kicad_steps": copy.deepcopy(ks_pl), "log_step": True, "planted_log": dict(plog), "marker": dict(mk)}
        if k == 2 and bad == "extra":
            v["planted_log_n"] = 2
        if k == 2 and bad == "missing":
            v["planted_log"] = None
        if k == 2 and bad == "content":
            v["planted_log"]["rc"] = 1
        return v
    s0x = {"segments": [s0f],
           "arms": [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                    {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, farm0],
           "by_design": C["forced_s0"][1]["by_design"]}
    C["call_outside"] = ([B("B1", std(n_new=4, new=only([2], {"calls": [{"step": "apply", "rc": -15, "outside": 15}, {"step": "drc", "rc": 0}]})))], {})
    C["planted_record_extra"] = ([
        B("B1", std(new=news0) + [("forced", k, fs0b(k, "extra")) for k in range(1, 4)], seg="S0"),
    ], copy.deepcopy(s0x))
    C["planted_record_missing"] = ([
        B("B1", std(new=news0) + [("forced", k, fs0b(k, "missing")) for k in range(1, 4)], seg="S0"),
        B("B2", std(new=news0) + [("forced", k, fs0b(k, "content")) for k in range(1, 4)], seg="S0"),
    ], copy.deepcopy(s0x))

    # --- the Part 1 check's findings (results\Q2_DRIVER_P1_CHECK\CHECK.md) and the director's U1 ruling, 11-16
    # Y1: a stable entry (in every old run) that vanishes is a difference, never excused; the new entry is excused
    C["allowance_vanish"] = ([B("B1", std(old=noise, new=only([1], {"v2_pad": 3})))], {})
    # Y2: a forced arm on a board whose DRC naming varies: condition 4 finds the DRC call past the planted attempt
    C["forced_naming_noise"] = ([
        B("B1", std(old=noise, new=every(newk)) + [("forced", k, dict(copy.deepcopy(fk), v1_pad=3) if k == 1 else copy.deepcopy(fk))
                                                   for k in range(1, 4)]),
    ], {"arms": [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                 {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, farm],
        "by_design": bd})
    # Y3: by-design entries on @outcome and @calls under item 7
    bd3 = [{"mode": "added", "arms": ["new"], "files": ["@outcome"], "json": "/kind", "source": "router/py/pipeline.py:1841",
            "why": "fixture: both arms write the outcome's kind"},
           {"mode": "added", "arms": ["new"], "files": ["@calls"], "regex": "( --new-flag)", "source": "harness/evaluate.py:26",
            "why": "fixture: the new arm's DRC call gains a flag"}]
    C["by_design_calls_outcome"] = ([
        B("B1", std(old=lambda k: failure("B1"), new=lambda k: dict(failure("B1"), outcome=fail_outcome(kind="exit2")))),
        B("B2", std(new=every({"drc_argv_extra": ["--new-flag"]}))),
        B("B3", std(old=only([3], {"drc_argv_extra": ["--new-flag"]}), new=every({"drc_argv_extra": ["--new-flag"]}))),
    ], {"by_design": bd3})
    # Y4: what each ignore entry removed is listed in the reading; a true/false value is never ignored (2.2.9)
    C["ignore_report"] = ([B("B1", std())], {})
    C["ignore_removes_bool"] = ([B("B1", std())], {"ignore": copy.deepcopy(IGNORE) + [
        {"class": "clock", "files": ["wd/row.json"], "json": "/t_all4_s", "source": "router/py/signoff.py:560", "why": "fixture"}]})
    for nm, ent in (("plan_ignore_outcome_rc", {"class": "clock", "files": ["@outcome"], "json": "/rc"}),
                    ("plan_ignore_hash", {"class": "random_id", "files": ["wd/row.json"], "json": "/board_pcbr_hash"}),
                    ("plan_ignore_reach", {"class": "clock", "files": ["**"], "line_regex": "(.*)"}),
                    ("plan_ignore_entry_key", {"class": "random_id", "files": ["wd/drc/drc.json"], "drc_entry_key": "severity"}),
                    ("plan_ignore_routes_line", {"class": "clock", "files": ["wd/opt.routes"], "line_regex": "^SOURCE ([0-9a-f]+)$"})):
        C[nm] = ([B("B1", std(n_old=2, n_new=3))],
                 {"ignore": copy.deepcopy(IGNORE) + [dict(ent, source="router/py/signoff.py:554", why="fixture")]})
    C["plan_bd_entry_key"] = ([B("B1", std(n_old=2, n_new=3))], {"by_design": [
        {"mode": "removed", "arms": ["new"], "files": ["wd/drc/drc.json"], "drc_entry_key": "severity",
         "source": "harness/kpro_fx.py:6", "why": "fixture"}]})
    # Y5, and the director's U1 ruling of 11-16
    allcrash = lambda k: dict(CRASH)   # noqa: E731
    C["old_short_empty"] = ([
        B("B1", std(n_old=30, old=allcrash)),
        B("B2", std(n_old=30, n_new=9, old=allcrash, new=allcrash)),
        B("B3", std()),
    ], {"checks": [{"name": "new: hook unset", "arm": "new", "segment": "signoff", "boards": "all",
                    "file": "@run", "json": "/env/PCBR_TEST_APPLY_SEGV", "op": "absent"}]})
    C["u1_fail"] = ([B("B1", std(n_old=30, old=lambda k: dict(CRASH) if k <= 21 else {}, new=every({"vias": 121})))], {})
    C["u1_void"] = ([B("B1", old_short()), B("B2", std())], {})
    C["u1_not_set_aside"] = ([
        B("B1", std(n_old=30, old=lambda k: dict(CRASH) if k <= 21 else {}, new=every({"vias": 121}))),
        B("B2", old_short()),
        B("B3", std()),
    ], {})
    # Y6: a struck board stays in when another 2.1.3 line or 2.7.2 puts it in; Y11 needs the ten (a) boards by name
    ten = ["H04_x", "H07_x", "H11_x", "H12_x", "H14_x", "H15_x", "H27_x", "H37_x", "H38_x", "H41_x"]
    C["struck_board"] = ([B(b, std(), lines=["a", "d"] if b == "H14_x" else ["a"]) for b in ten if b != "H11_x"]
                         + [B("H11_x", [], lines=["a"])],
                         {"struck": [{"board": "H11_x", "segment": "signoff", "by": "fixture 2.7.1"},
                                     {"board": "H14_x", "segment": "signoff", "by": "fixture 2.7.1"}],
                          "_board_rule_a": ten})
    C["plan_struck_six"] = ([B(b, [], lines=["a"]) for b in ten],
                            {"struck": [{"board": b, "segment": "signoff", "by": "fixture 2.7.1"} for b in ten[:6]],
                             "_board_rule_a": ten})
    C["plan_board_rule_unknown"] = ([B("B1", std(n_old=2, n_new=3))], {"_board_rule_d_extra": "B9"})
    C["plan_board_rule_a"] = ([B("H04_x", std(n_old=2, n_new=3), lines=["a"])], {"_board_rule_a": ["H04_x"]})
    # Y7: a start with no end is our time limit only with the record of it; else an unknown end (crash-touched)
    C["no_end_evidence"] = ([B("B1", std(n_old=11, old=lambda k: {
        "calls": [{"step": "apply", "rc": None}],
        "outcome": {"ended": "failed", "step": "apply", "rc": -9, "kind": "timeout", "error": "timeout"}} if k == 4 else
        {"calls": [{"step": "apply", "rc": None}]} if k == 5 else {}))], {})
    # Y8: the runs are bound to the plan
    C["runs_other_plan"] = ([B("B1", std(n_old=2, n_new=3, new=only([2], {"rec_plan_sha": "0" * 64})))], {})
    C["runs_other_platform"] = ([B("B1", std(n_old=2, n_new=3, new=only([1], {"rec_platform": "box"})))], {})
    # Y9: a DRC report whose board is not found is a set-up failure, not zero track-naming counts
    C["drc_board_missing"] = ([B("B1", std(old=every({"pcb_absent": True}), new=every({"pcb_absent": True})))], {})
    # Y10: no 2.4.5 self-test result: VOID
    C["selftest_missing"] = ([B("B1", std())], {})
    # C7, C8, C15: plan refusals
    C["plan_coverage_old"] = ([B("B1", std(n_old=2, n_new=3))], {"coverage": [
        {"function": "router/py/signoff.py:signoff", "board": "B1", "arm": "old", "segment": "signoff",
         "evidence": {"file": "@calls", "json": "/n", "op": "present"}}]})
    C["plan_forced_old_code"] = ([B("B1", std(n_old=2, n_new=3))], {"arms": [
        {"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
        {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, dict(copy.deepcopy(farm), code="old")]})
    # Part 6 F-02 (MERGED:486): a planted-record match that does not name the planted try and cause is refused
    loose = copy.deepcopy(farm0)
    loose["forced"]["planted_records"][0]["match"] = {"step": "pass1", "rc": -11}
    C["plan_match_loose"] = ([B("B1", std(n_old=2, n_new=3), seg="S0")], {"segments": [s0f], "arms": [
        {"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
        {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, loose]})
    # ... and one naming a cause other than the one PCBR_TEST_KICAD_PLAN plants
    other = copy.deepcopy(farm0)
    other["forced"]["planted_records"][0]["match"]["cause"] = "exit"
    C["plan_match_other_cause"] = ([B("B1", std(n_old=2, n_new=3), seg="S0")], {"segments": [s0f], "arms": [
        {"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
        {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, other]})
    # Part 6 F-12 (MERGED:436 "one copper record moved 1 nm"): a pcb_move_1nm entry names a copper record (segment,
    # arc, via, zone); one naming none, or another record, is refused
    C["plan_planted_no_record"] = ([B("B1", std(n_old=2, n_new=3))], {"planted": [
        {"segment": "signoff", "kind": "pcb_move_1nm", "file": "wd/out.kicad_pcb"}]})
    C["plan_planted_footprint"] = ([B("B1", std(n_old=2, n_new=3))], {"planted": [
        {"segment": "signoff", "kind": "pcb_move_1nm", "file": "wd/out.kicad_pcb", "record": "footprint"}]})
    C["plan_frozen_text"] = ([B("B1", std(n_old=2, n_new=3))], {"frozen_text": {"path": "D:\\fuether\\pcb-family\\judge_freeze\\MERGED.md",
                                                                                "sha256": "1" * 64}})
    # C11: over the 3x cap. Data changed 16:18 after its first reading, EXPECTED unchanged: the seven new crashes were
    # of a kind no old run showed, which FAILs the board by 2.5.4 and hid the set-up failure the case is for; old_4
    # now shows that kind (11 old starts, 10 clean)
    C["over_cap"] = ([B("B1", std(n_old=11, n_new=10, old=only([4], CRASH), new=only([1, 2, 3, 4, 5, 6, 7], CRASH)))], {})

    # --- the re-check of the Part 1 fixes (results\Q2_DRIVER_P1_RECHECK\RECHECK.md, 11-16 17:05) and the director's
    # ruling on N3 (17:06). Each case is committed before its code and was run on the code before the fix.
    # Y7: the driver's own wall limit (RUN.json driver_killed; the first driver draft also wrote timed_out) never makes a
    # clean run and never widens the old set; the run is replaced like a crash-touched one, counts toward the cap, and
    # is no crash unit. B2: every new run killed so: new short, old not: FAIL
    KILLED = {"rec_driver_killed": True, "rec_timed_out": True, "calls": [{"step": "apply", "rc": None}], "drc": False,
              "outcome": {"ended": "failed", "step": None, "rc": 1, "kind": "driver_killed",
                          "error": "the driver's wall limit 3600 s"}, "vias": 555}
    # P2 check P1 (甲, 11-16 22:18): 2.5.2 "Only a crash (2.5.1) takes a run out of the reading". On the new arm a run the
    # driver ended is read like any run: a KiCad process the driver's kill ended is a crash (a signal the code under test
    # did not send; kind <prog>|<step>|driver_killed), so B1's new_2 is crash-touched with an unseen crash kind (VOID) and
    # B2's nine are (FAIL); B3's new_2 was ended while no KiCad process ran: no crash, it stays in the reading, and its
    # failed outcome and missing report are differences in one run of three (VOID). The old arm keeps R37's strict half:
    # a killed old run enters no old set and shows no crash kind (old_3)
    KILLED_PY = dict(KILLED, calls=[{"step": "apply", "rc": 0}])
    C["driver_killed"] = ([
        B("B1", std(n_old=11, n_new=4, old=only([3], KILLED), new=only([2], KILLED))),
        B("B2", std(n_new=9, new=every(KILLED))),
        B("B3", std(new=only([2], KILLED_PY))),
    ], {})
    # P2 check P15 (乙; RULES_GAPS 11-16 17:06, coordinator 22:18): with no clean old run the old set is empty, so every
    # new value is "a value no old run shows" and a line read against old values holds by construction: FAIL, marked
    # "FAIL without evidence: old arm empty". The checker's example: 30 old starts, all crashed or ended by the driver's
    # wall limit; 3 clean new runs
    C["empty_old_fail"] = ([
        B("B1", std(n_old=30, old=lambda k: dict(CRASH) if k % 2 else dict(KILLED))),
        B("B2", std()),
    ], {})
    # Y7: per call: a start with no end is our own time limit only when the code's own attempt records show a timed-out
    # attempt of that step for it; old_2's apply attempt 1 timed out and the code tried again to a normal end: clean.
    # old_3 has two such starts and one timed-out attempt: the second is an unknown end, crash-touched
    def att_to(k):
        return {"try": k, "rc": None, "timeout": True, "s": 600.0, "report": False, "cause": "timeout"}
    ks1 = [srec("apply", "S6", [att(1)])]
    ks2 = [srec("apply", "S6", [att_to(1), att(2)])]
    rt_calls2 = [{"step": "apply", "rc": None}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}]
    rt_calls3 = [{"step": "apply", "rc": None}, {"step": "apply", "rc": None}, {"step": "apply", "rc": 0}, {"step": "drc", "rc": 0}]
    C["retried_timeout"] = ([B("B1", std(n_old=12, old=lambda k: {"kicad_steps": ks2, "calls": rt_calls2} if k == 2 else
                                         {"kicad_steps": ks2, "calls": rt_calls3} if k == 3 else {"kicad_steps": ks1},
                                         new=every({"kicad_steps": ks1})))],
                            {"_seg_extra": {"timeout_records": [TIMEOUT_RUN, {"file": "wd/pipeline.json", "json": "/kicad_steps",
                                                                              "form": "steps"}]}})
    C["plan_timeout_evidence"] = ([B("B1", [])], {"_seg_extra": {"timeout_evidence": [
        {"file": "@run", "json": "/outcome/kind", "op": "eq", "value": "timeout"}]}})
    C["plan_timeout_records_bad"] = ([B("B1", [])], {"_seg_extra": {"timeout_records": [{"file": "@run", "form": "failure"}]}})
    # N3 (director 17:06): no clean old run and a FAIL line holds: FAIL, never set aside; the read-out gives U1's three
    # items and marks each line: a false check or a planted record is "FAIL with evidence"; a line read against old
    # values holds "without evidence: old arm empty" only when there is no old value to read; 2.5.4 reads every old run
    # (crash-touched included), so B2's crash kind against 30 old runs is with evidence
    C["n3_empty_fail"] = ([
        B("B1", std(n_old=30, old=allcrash)),
        B("B2", std(n_old=30, n_new=5, old=allcrash, new=lambda k: dict(CRASH6) if k <= 2 else {})),
        B("B3", std()),
        # B4: every old start was ended by the driver's wall limit, so no old run was read at all: the crash kind line
        # holds only because the old arm is empty ("FAIL without evidence: old arm empty")
        B("B4", std(n_old=30, n_new=5, old=every(KILLED), new=lambda k: dict(CRASH6) if k <= 2 else {})),
    ], {"checks": [{"name": "new: hook unset", "arm": "new", "segment": "signoff", "boards": ["B1"],
                    "file": "@run", "json": "/env/PCBR_TEST_APPLY_SEGV", "op": "present"}]})
    # N4: the U1 read-out names the units of every FAIL line: a crash kind's kinds, a planted record's detail
    C["u1_kinds"] = ([B("B1", std(n_old=30, n_new=5, old=lambda k: dict(CRASH) if k <= 21 else {},
                                  new=lambda k: dict(CRASH6) if k <= 2 else {}))], {})
    C["u1_planted"] = ([
        B("B1", std(n_old=30, old=lambda k: dict(CRASH) if k <= 21 else {}, new=news0)
          + [("forced", k, fs0b(k, "extra")) for k in range(1, 4)], seg="S0"),
    ], copy.deepcopy(s0x))
    # N8: a run that does not record its run path cannot show 2.0.4's one fixed path: a set-up failure
    C["no_run_path"] = ([B("B1", std(old=every({"no_run_path": True}), new=every({"no_run_path": True})))], {})
    # P2 check P9 (丙): the recorder's list must be the recorder's own: every line whole JSON, every end after its start,
    # one end per start, the end's pid the start's. B1 a half line; B2 an end with no start; B3 a second end for the
    # first call; B4 a start and an end whose pids differ. Each is a set-up failure (its old_2)
    # P2 check P11 (丙): on the PC the recorder puts each KiCad process in a job of its own (so a kill of the recorder
    # takes KiCad with it); its start line says whether it did. new_1's says it did not: a set-up failure
    C["rec_no_job"] = ([B("B1", std(new=only([1], {"call_job": False})))], {})
    # C1 (P2 check, strictest reading, coordinator 22:18): 2.2.6 item 2 removes the `HH:MM:SS: ` prefix KiCad puts on
    # its log lines, at the start of a line only (string start or after a newline). B1: at line starts: removed, PASS.
    # B2: inside a line: compared, a clock reading of each run: every new value is one no old run shows: FAIL
    C["hms_line_start"] = ([
        B("B1", std(old=every({"row_extra": {"klog": "<HMS>: Font 'Lato' not found\n<HMS>: done"}}),
                    new=every({"row_extra": {"klog": "<HMS>: Font 'Lato' not found\n<HMS>: done"}}))),
        B("B2", std(old=every({"row_extra": {"klog": "loaded <HMS>: Font 'Lato' not found"}}),
                    new=every({"row_extra": {"klog": "loaded <HMS>: Font 'Lato' not found"}}))),
    ], {})
    # P2 check P20 (乙): a segment the plan marks as starting KiCad, in which no run of a board recorded a KiCad process
    # (e.g. the helper fails before KiCad, the same in both arms): a set-up failure, as C9 is the other way round.
    # B2 (first, so the coverage entry names it) is normal; every run of B1 records no process
    C["kicad_never"] = ([B("B2", std()), B("B1", std(old=every({"calls": []}), new=every({"calls": []})))], {})
    # Coordinator 11-16 23:49 (JUDGE_MERGED 0.2, JM:36; final audit M60; crash retry 2d41ea8 py/kicad_step.py:366): the
    # new code's failure row has a key outside section 2, kicad_running_at_end (the KiCad step running when the row's
    # process ended, or null). The first Q2 test with it in its new arm lists it in the plan; the comparator reads it as
    # 2.2.6 item 7 reads a key the change adds. Both arms fail the same way (an error with no clock in it); the new rows
    # carry the key: B1 an object (a step was running), B2 null (none was); B0 runs normally
    def quiet_fail(bid, extra=None):
        v = failure(bid)
        v["row_failure"]["error"] = "signoff failed: RuntimeError(\"KiCad python signoff.py failed: KeyError('nets')\")"
        v["outcome"]["error"] = "KiCad python signoff.py failed: KeyError('nets')"
        if extra is not None:
            v["row_extra"] = extra
        return v
    rae = {"step": "apply", "where": "S6", "try": 1, "attempt_cut": True, "bench_timed_out": False}
    rae_runs = [B("B0", std()),                 # first, so the coverage entry names a board that ran normally
                B("B1", std(old=lambda k: quiet_fail("B1"), new=lambda k: quiet_fail("B1", {"kicad_running_at_end": dict(rae)}))),
                B("B2", std(old=lambda k: quiet_fail("B2"), new=lambda k: quiet_fail("B2", {"kicad_running_at_end": None})))]
    rae_bd = [{"mode": "added", "arms": ["new"], "files": ["wd/row.json"], "json": "/kicad_running_at_end",
               "source": "router/py/kicad_step.py:366",
               "why": "M60: the KiCad step running when the row's process ended (crash retry 2d41ea8); JUDGE_MERGED 0.2"}]
    C["running_at_end"] = (copy.deepcopy(rae_runs), {"by_design": rae_bd})
    C["running_at_end_unlisted"] = (copy.deepcopy(rae_runs), {})
    # P2 check P17 (丙; C5, RULES_GAPS 11-16 18:18): a kicad-cli call without -o fails the pass rule (no readable report
    # this attempt wrote): a crash. The new arm's DRC names no report file in every run
    C["drc_no_output"] = ([B("B1", std(new=every({"calls": [{"step": "apply", "rc": 0}, {"step": "drc_noout", "rc": 0}]})))], {})
    # P2 check P10 (丙; JUDGE_MERGED 2.2 'written by this attempt'): a report the attempt did not write (the recorder
    # found it as it was before the call: "stale") is no readable report: a crash, in every new run
    C["report_stale"] = ([B("B1", std(new=every({"calls": [{"step": "apply", "rc": 0},
                                                         {"step": "drc", "rc": 0, "report": "stale"}]})))], {})
    C["rec_lines_bad"] = ([
        B("B1", std(old=only([2], {"calls_raw": ['{"ev": "end", "id": ']}))),
        B("B2", std(old=only([2], {"calls_raw": ['{"ev": "end", "id": "99999.9", "rc": 0, "s": 1.0, "report": null, "pid": 99999}']}))),
        B("B3", std(old=only([2], {"calls_raw": ['{"ev": "end", "id": "<ID0>", "rc": 1, "s": 1.0, "report": null, "pid": <PID0>}']}))),
        B("B4", std(old=only([2], {"calls_raw": [
            '{"ev": "start", "id": "777.1", "prog": "python", "argv": ["x.py"], "pid": 777, "job": true}',
            '{"ev": "end", "id": "777.1", "rc": 0, "s": 1.0, "report": null, "pid": 778}']}))),
    ], {})
    # N2 / C2: a copper record is compared as written (less its uuid): one more space inside it, or a bare token, is a
    # difference
    C["pcb_layout"] = ([
        B("B1", std(new=every({"seg1_ws": True}))),
        B("B2", std(new=every({"seg1_bare": True}))),
    ], {})
    # N2 / C6: a forced "pass" of KiCad's Python is exit 0 only; 5 (kicad-cli's violations code) is no pass for it
    e5 = [{"step": "apply", "rc": 11}, {"step": "apply", "rc": 5}, {"step": "drc", "rc": 0}]
    C["forced_py_viol"] = ([
        B("B1", std(new=every(n11)) + [("forced", k, dict(f11, calls=e5)) for k in range(1, 4)]),
    ], {"arms": [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                 {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, farm11],
        "by_design": C["forced_pc_exit11"][1]["by_design"]})
    # N2 / C13: item 7 reads every old run, the crash-touched ones too: old_4 (crash-touched) writes the "added" key, so
    # it is compared, and the new arm's value is a difference
    C["by_design_old_crash"] = ([B("B1", std(n_old=11, old=lambda k: dict(CRASH, row_extra={"new_key": 7}) if k == 4 else {},
                                             new=every({"row_extra": {"new_key": 7}})))],
                                {"by_design": [bd2[0]]})
    # N2 / C14: item 7 reads the raw content, before any plan entry: a key both arms write is not by design even when an
    # ignore entry also names it; the by-design entry is not active
    C["by_design_under_ignore"] = ([B("B1", std(old=lambda k: {"row_extra": {"t_extra_s": 1.0 + k / 8.0}},
                                                new=lambda k: {"row_extra": {"t_extra_s": 2.0 + k / 8.0}}))],
                                   {"ignore": copy.deepcopy(IGNORE) + [{"class": "clock", "files": ["wd/row.json"], "json": "/t_extra_s",
                                                                        "source": "router/py/signoff.py:563", "why": "fixture"}],
                                    "by_design": [{"mode": "added", "arms": ["new"], "files": ["wd/row.json"], "json": "/t_extra_s",
                                                   "source": "router/py/signoff.py:563", "why": "fixture"}]})
    # C3: a .jsonl is "any other file" of 2.2.2: raw bytes; the same values in other number and space text differ
    C["jsonl_raw"] = ([B("B1", std(old=every({"steps_jsonl": True}), new=every({"steps_jsonl": True, "steps_fmt": "compact"})))],
                      {"ignore": copy.deepcopy(IGNORE) + [{"class": "clock", "files": ["wd/kicad_steps.jsonl"],
                                                           "line_regex": "\"s\": ?([0-9.]+)", "source": "router/py/kicad_step.py:120",
                                                           "why": "fixture"}]})
    # Y4 (re-check V1-V11): the plan check refuses each way past the reach guard
    probes = {
        "plan_ignore_star": {"class": "clock", "files": ["**/*.json"], "json": "/*"},
        "plan_ignore_star2": {"class": "clock", "files": ["**/*.json"], "json": "/*/*"},
        "plan_ignore_hash_glob": {"class": "random_id", "files": ["wd/row.json"], "json": "/board_pcbr_*"},
        "plan_ignore_count": {"class": "clock", "files": ["wd/row.json"], "json": "/vias"},
        "plan_ignore_named_group": {"class": "clock", "files": ["**/pipeline.json"], "json": "/log[*]/result",
                                    "regex": "seconds=(?P<x>.*)"},
        "plan_ignore_nested_group": {"class": "clock", "files": ["**/pipeline.json"], "json": "/log[*]/result",
                                     "regex": "seconds=(?:o(.*))"},
        "plan_ignore_wide_class": {"class": "clock", "files": ["**/pipeline.json"], "json": "/log[*]/result",
                                   "regex": "seconds=([ -~]+)"},
        "plan_ignore_named_line": {"class": "clock", "files": ["wd/apply.log"], "line_regex": "time (?P<x>.*)"},
        "plan_ignore_named_outcome": {"class": "clock", "files": ["@outcome"], "json": "/error", "regex": "at (?P<x>.*)"},
        "plan_ignore_named_calls": {"class": "random_id", "files": ["@calls"], "regex": "--seed (?P<x>.*)"},
        # P2 check P16 (丙): ranges each under the old bound that together cover all printable ASCII, a wide set of
        # ranges, and a count whose name holds a class word (time)
        "plan_ignore_split_class": {"class": "clock", "files": ["**/pipeline.json"], "json": "/log[*]/result",
                                    "regex": "seconds=([ -9:-ST-mn-~]+)"},
        "plan_ignore_wide_set": {"class": "clock", "files": ["**/pipeline.json"], "json": "/log[*]/result",
                                 "regex": "seconds=([0-9A-Za-z_.:/ -]+)"},
        "plan_ignore_time_steps": {"class": "clock", "files": ["wd/row.json"], "json": "/time_steps"},
    }
    for nm, ent in probes.items():
        C[nm] = ([B("B1", [])], {"ignore": copy.deepcopy(IGNORE) + [dict(ent, source="router/py/signoff.py:554", why="fixture")]})
    # Y11: 2.1.3 (b): a plan (not a fixture) must hold the 14 boards of box\q_equiv.json; the right 14 pass
    C["plan_b_empty"] = ([B("B1", [])], {"_no_fixture": True})
    C["plan_b_q_equiv"] = ([B(b, [], lines=["b"]) for b in Q_EQUIV_IDS] + [B("B1", [])],
                           {"_no_fixture": True, "_board_rule_b": Q_EQUIV_IDS})
    C["plan_b_thirteen"] = ([B(b, [], lines=["b"]) for b in Q_EQUIV_IDS[:13]] + [B("B1", [])],
                            {"_no_fixture": True, "_board_rule_b": Q_EQUIV_IDS[:13]})
    # N5: malformed items are refused by name, not by a fault
    C["plan_struck_not_object"] = ([B("B1", [])], {"struck": ["H01"]})
    C["plan_board_rule_c_bad"] = ([B("B1", [])], {"_board_rule_set": {"c": ["x"]}})
    C["plan_board_rule_d_bad"] = ([B("B1", [])], {"_board_rule_set": {"d": ["x"]}})
    # N6: a by-design function entry names project files (1.11: the project copies) only
    C["plan_fn_files_wide"] = ([B("B1", [])], {"by_design": [dict(bd_pc()[0], files=["**"])]})
    # ---- Part 4 (coordinator 11-17 01:2x): the final text
    # V1: the plan names the final MERGED.md; the superseded one (a413ba69...) is refused (C15)
    C["plan_frozen_superseded"] = ([B("B1", std(n_old=2, n_new=3))], {"frozen_text": {
        "path": "D:\\fuether\\pcb-family\\judge_freeze\\MERGED.md", "sha256": MERGED_SHA_SUPERSEDED}})
    # V5 (2.3.5 final): every new run shows values that at most one old run shows each: a shift, though the new runs
    # do not agree on one value. B1: old_1 1234.6, old_2 1234.7, the rest 1234.5678; new_1 / new_3 1234.6, new_2
    # 1234.7. B2: 1234.6 in two old runs, every new run on it: no shift
    C["shift_mixed"] = ([
        B("B1", std(old=lambda k: {"wl": 1234.6} if k == 1 else ({"wl": 1234.7} if k == 2 else {}),
                    new=lambda k: {"wl": 1234.7} if k == 2 else {"wl": 1234.6})),
        B("B2", std(old=lambda k: {"wl": 1234.6} if k in (1, 2) else {}, new=every({"wl": 1234.6}))),
    ], {})
    # V7 (2.5.4 final): "crash rate moved". B1: old 1 crash-touched of 11 starts, new 4 of 7 (4 >= 2 x 1/11 x 7 and
    # 4 >= 7/11 + 3): VOID. B2: new 3 of 6 (3 < 6/11 + 3): not moved, PASS. The kind is the old runs' own
    C["crash_rate_moved"] = ([
        B("B1", std(n_old=11, n_new=7, old=only([4], CRASH), new=only([1, 2, 3, 4], CRASH))),
        B("B2", std(n_old=11, n_new=6, old=only([4], CRASH), new=only([1, 2, 3], CRASH))),
    ], {})
    # V9 (2.4.4 final): the read-out states how many tests the change has had; an earlier FAIL or VOID test of the same
    # change names its units, each a yes/no check with no VOID band (one sighting FAILs); without that statement the
    # earlier verdict stands; the same diff is never tested again
    fn_names = ["router/py/signoff.py:signoff"]
    earlier_void = {"test": "T-earlier", "plan_sha256": "e" * 64, "verdict": "VOID", "platform": "pc",
                    "functions": fn_names, "changed_files_sha256": "f" * 64,
                    "units": [{"board": "B1", "segment": "signoff", "unit": "json|wd/row.json|/vias",
                               "removed_by": "router/py/signoff.py:600"}]}
    C["tests_count"] = ([B("B1", std(new=only([2], {"vias": 121})))], {"earlier_tests": [earlier_void]})
    # Part 6 F-10 (MERGED:431 "no new run may show a value outside the old set, with no VOID band"; an entry 2.3.4
    # excuses is still a value no old run has, :365): allowance's B1, whose new_1 holds a DRC entry no old run has, which
    # the allowance excuses (unit id as the comparator names it, read from allowance's reading at e37); an earlier VOID
    # test names that unit: FAIL:earlier_unit
    ex_unit = "drc-entry|wd/drc/drc.json|c36e7b367a462b9e"
    C["earlier_unit_excused"] = ([B("B1", std(old=noise, new=lambda k: {"v1_pad": {1: 3, 2: 1, 3: 4}[k]}))],
                                 {"earlier_tests": [dict(earlier_void, units=[
                                     {"board": "B1", "segment": "signoff", "unit": ex_unit,
                                      "removed_by": "router/py/signoff.py:600"}])]})
    earlier_fail = dict(earlier_void, test="T-earlier-fail", verdict="FAIL")
    earlier_fail.pop("units")
    C["earlier_stands"] = ([B("B1", std())], {"earlier_tests": [earlier_fail]})
    same = dict(earlier_fail, changed_files_sha256=diff_id(
        [{"path": "router/py/signoff.py", "old_sha256": "a" * 64, "new_sha256": "b" * 64}]))
    C["plan_same_diff"] = ([B("B1", std(n_old=2, n_new=3))], {"earlier_tests": [same]})
    # V6 (2.3.5 final): an earlier PASS on overlapping functions: the shift line is read against the old runs of the
    # oldest such parent kept on the platform too. Own old runs: 1234.6 twice; the parent's old runs: once
    parent_pass = {"test": "T-parent", "plan_sha256": "d" * 64, "verdict": "PASS", "platform": "pc",
                   "functions": fn_names, "changed_files_sha256": "c" * 64, "t0": "2026-11-10T00:00:00Z",
                   "runs": "parent/runs"}
    C["shift_parent"] = ([B("B1", std(old=lambda k: {"wl": 1234.6} if k in (1, 2) else {}, new=every({"wl": 1234.6})))],
                         {"earlier_tests": [parent_pass],
                          "_parent": [B("B1", std(n_new=0, old=lambda k: {"wl": 1234.6} if k == 1 else {}))]})
    # V13 (2.2.6 item 7 final): a renamed key is named as a pair and compared as one unit under the old name. B1: note
    # renamed to remark, same value: PASS; B2: renamed and changed: a difference under /note
    ren = [{"mode": "renamed", "arms": ["new"], "files": ["wd/row.json"], "json": "/note", "new_json": "/remark",
            "source": "router/py/signoff.py:560", "why": "fixture: a renamed row key"}]
    C["by_design_renamed"] = ([B("B1", std(new=every({"row_rename": {"note": "remark"}}))),
                               B("B2", std(new=every({"row_rename": {"note": "remark"}, "note": "ok2"})))],
                              {"by_design": ren})
    # an unpaired added or removed key must name a yes/no check that fixes its value, or say why it is none of
    # 2.2.9's classes (the checker confirms that)
    C["plan_bd_unpaired"] = ([B("B1", [])], {"by_design": [{"mode": "added", "arms": ["new"], "files": ["wd/row.json"],
                                                            "json": "/vias2", "source": "router/py/signoff.py:561",
                                                            "why": "fixture"}], "_strict_bd": True})
    # V15 (1.11 final): a second sign-off arm (the new code reading the pin) is an identity line of its own
    pin_arm = {"name": "new_pin", "code": "new", "switches": [], "env": {"PCBR_REF_PIN": "1"}, "forced": None,
               "segments": ["signoff"]}
    C["second_arm"] = ([B("B1", std() + [("new_pin", k, {"vias": 121}) for k in range(1, 4)])],
                       {"arms": [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                                 {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None}, pin_arm]})
    # 2.0.1 final: each segment says whether the reference is read from a pin or computed
    C["plan_segment_no_reference"] = ([B("B1", [])], {"_seg_extra": {"reference": None}})
    # V12 (2.0.2 final): a staged copy the run rewrote is a set-up failure unless the plan names it as rewritten on
    # purpose; then it is compared as an output and left out of the check
    C["staged_rewritten"] = ([B("B1", std(new=only([2], {"staged_after": True})))], {})
    C["staged_rewritten_named"] = ([B("B1", std(old=every({"staged_after": True}), new=every({"staged_after": True})))],
                                   {"_seg_extra": {"rewritten_inputs": ["board.pcbr"]}})
    # condition 7 (the director 11-18 09:36; the coordinator 09:4x): MERGED 2.1.1 fixes each board's order of arms, so
    # the read-out lists each arm's load at its runs' starts (the quiet check's last sample before each run, from
    # FOREIGN.log), a record only. The new arm's runs start under a higher load than the old arm's; the runs are
    # base_pass's and so is the verdict. The box (load1): old_7's sample has no load1 (its foreign busy cores are
    # taken); old_8's line was written after its run started, old_9's is there twice, old_10 records no check: these
    # three are listed unmatched, not guessed
    l_old = {1: 0.31, 2: 0.42, 3: 0.55, 4: 0.18, 5: 0.27, 6: 0.44, 7: None, 8: 0.35, 9: 0.33}
    l_new = {1: 4.12, 2: 6.05, 3: 5.31}
    C["start_load_box"] = ([B("B1", std(old=lambda k: box_quiet("old", k, l_old[k], {8: "late", 9: "dup"}.get(k))
                                        if k in l_old else {},
                                        new=lambda k: box_quiet("new", k, l_new[k])))], {"_foreign_log": "box"})
    # the PC (q2quiet.ps1's text; load1 is None there): System's cores. old_10's record is cut to its last 2000
    # characters (no whole first line): unmatched
    s_old = {1: 0.05, 2: 0.12, 3: 0.08, 4: 0.1, 5: 0.07, 6: 0.15, 7: 0.06, 8: 0.11, 9: 0.09, 10: 0.04}
    s_new = {1: 0.92, 2: 1.41, 3: 1.13}
    C["start_load_pc"] = ([B("B1", std(old=lambda k: pc_quiet("old", k, s_old[k], "cut" if k == 10 else None),
                                       new=lambda k: pc_quiet("new", k, s_new[k])))], {"_foreign_log": "pc"})
    # R134 (the check of q2load 9144e8c..12f544b, 甲1; the coordinator 11-18 13:4x): a FOREIGN.log that cannot be read
    # stops nothing: every run is listed unmatched, "FOREIGN.log cannot be read: ...", and the verdict is base_pass's.
    # start_load_box's runs; FOREIGN.log a folder (cannot be opened as the log), or the box's log with one line nested
    # past the parser's recursion limit
    for nm, style in (("start_load_unreadable", "dir"), ("start_load_deep", "box_deep")):
        C[nm] = ([B("B1", std(old=lambda k: box_quiet("old", k, l_old[k], {8: "late", 9: "dup"}.get(k))
                              if k in l_old else {},
                              new=lambda k: box_quiet("new", k, l_new[k])))], {"_foreign_log": style})
    C.update(cases_111())
    C.update(cases_r157())
    return C


def cases_111():
    """q2bd (1.11 round 3; the director RULES_GAPS 11-18 20:0x / 20:1x; the coordinator 20:0x and 20:4x), written before
    the code: the bounded recompute calls, value sets, the five recompute files, order-only and changed-value entries,
    the 1.11 allow-list and hunk coverage by changed new-side lines. Board B1 is a class (d) board"""
    C = {}
    calls2 = [{"step": "apply", "rc": 0}, {"step": "refstats", "rc": 0}, {"step": "refdrc", "rc": 0}, {"step": "drc", "rc": 0}]
    st_old = {"row_steps": ["apply", "drc"], "steps_jsonl": True}
    st_new = {"row_steps": ["apply", "ref_stats", "ref_drc", "drc"], "steps_jsonl": True,
              "steps_extra": ["ref_stats", "ref_drc"]}
    calls_x = {"ignore": copy.deepcopy(IGNORE) + [dict(STEPS_IGN)], "by_design": [dict(BD_CALLS)],
               "_seg_patch": {"signoff": {"steps": copy.deepcopy(SIG_STEPS_111)}}}
    # item 1: the new arm's sign-off makes the recompute's 2 calls and writes their 2 step records in the row and in
    # kicad_steps.jsonl: those are left out of the numbering, calls-n and the records (PASS); 3 calls or 1: nothing is
    # left out, FAIL:by_design_count (a yes/no reading) and the calls are differences
    C["bd111_calls_named"] = ([B("B1", std(old=every(st_old), new=every(dict(st_new, calls=calls2))))], copy.deepcopy(calls_x))
    C["bd111_calls_more"] = ([B("B1", std(old=every(st_old), new=every(dict(
        st_new, calls=calls2[:3] + [{"step": "refdrc", "rc": 0}] + calls2[3:]))))], copy.deepcopy(calls_x))
    C["bd111_calls_fewer"] = ([B("B1", std(old=every(st_old), new=every(dict(
        st_new, calls=calls2[:2] + calls2[3:]))))], copy.deepcopy(calls_x))
    # fix round (check 乙1, the coordinator 21:5x): 2 calls of the pattern, both board_stats, no DRC call, with 2 ref_stats
    # records in each place: the counts are per step (1 ref_stats, 1 ref_drc), so nothing is left out: FAIL:by_design_count
    C["bd111_calls_same_step"] = ([B("B1", std(old=every(st_old), new=every(dict(
        st_new, calls=[calls2[0], calls2[1], {"step": "refstats", "rc": 0}, calls2[3]],
        row_steps=["apply", "ref_stats", "ref_stats", "drc"], steps_extra=["ref_stats", "ref_stats"]))))],
        copy.deepcopy(calls_x))

    # items 1-2 (value sets) and 3 (the five files). prime: the old runs' reference cache is noisy (odd runs 8 errors, 6
    # clearance; even runs 9 and 7); its new arm writes the 3 added keys. reference: both arms the same. sign-off: the old
    # arm holds the staged copy (prime old_1's values), the new arm recomputes (all files, the added keys)
    def prime_old(k):
        return {"rs_errors": 8 if k % 2 else 9,
                "rs_by_type": (("error:clearance", 6 if k % 2 else 7), ("warning:silk_over_copper", 2))}

    def vs_case(sig_new=None, ref_old=None, ref_new=None, sig_old=None, entries=None, sig_extra=None):
        sn = dict({"jd_ref": "all", "rs_added": True, "rs_errors": 9,
                   "rs_by_type": (("error:clearance", 7), ("warning:silk_over_copper", 2))}, **(sig_new or {}))
        so = dict({"jd_ref": "stats"}, **(sig_old or {}))
        runs = [B("B1", std(old=every(so), new=every(sn))),
                B("B1", std(old=prime_old, new=every({"rs_added": True})), seg="prime"),
                B("B1", std(old=ref_old or every({}), new=ref_new or every({})), seg="reference")]
        ex = {"by_design": copy.deepcopy(BD_KEYS + BD_FILES + (entries or [VS_REF, VS_FILES]))}
        ex.update(sig_extra or {})
        return runs, ex
    C["bd111_vs_match"] = vs_case()
    # the recomputed ref_stats: errors 9 with clearance 6 (each leaf written by some prime old run, never together)
    C["bd111_vs_ref_mixed"] = vs_case({"rs_by_type": (("error:clearance", 6), ("warning:silk_over_copper", 2))})
    # a value no prime old run wrote (pads 101)
    C["bd111_vs_ref_unwritten"] = vs_case({"rs_pads": 101})
    # the recompute's stats.json: pads 99, no reference new run wrote it
    C["bd111_vs_stats_bad"] = vs_case({"ref_stats_pads": 99})
    # the recompute's DRC counts: reference runs alternate (clearance 2 + silk 1) and (clearance 3); sign-off new writes
    # clearance 3 + silk 1: each count some run wrote, never together
    alt = lambda k: {"ref_drc": (("clearance", 2), ("silk_over_copper", 1)) if k % 2 else (("clearance", 3),)}  # noqa: E731
    C["bd111_vs_drc_mixed"] = vs_case({"ref_drc": (("clearance", 3), ("silk_over_copper", 1))}, ref_old=alt, ref_new=alt)
    # a file of the recompute with no counterpart in the reference runs (a rule file there written only in sign-off):
    # the coordinator's ruling 21:5x (甲4, per 20:1x (1)'s last sentence): a difference (vset-nofile), with its sha256
    C["bd111_vs_no_counterpart"] = vs_case({"ref_dru": True}, entries=[VS_REF, dict(
        VS_FILES, files=VS_FILES["files"] + ["jd/ref/ref.kicad_dru"])])
    # fix round (check 甲2; the checker's demo_shift): 9 of 10 prime old runs write 8 errors / clearance 6, only old_10
    # writes 9 / 7, the value every recompute writes: each value is in the set and the joint set is old_10's, but 2.3.5
    # reads a shift (every new run shows values at most one old run shows)
    C["bd111_vs_shift"] = vs_case()
    C["bd111_vs_shift"][0][1] = B("B1", std(old=lambda k: {"rs_errors": 9 if k == 10 else 8, "rs_by_type": (
        ("error:clearance", 7 if k == 10 else 6), ("warning:silk_over_copper", 2))}, new=every({"rs_added": True})), seg="prime")
    # fix round (check 甲2, the final 2.3.5's parent line on value-set units): this test's prime old runs alternate as in
    # bd111_vs_match (no shift); the kept PASS parent's prime old runs write 9 / clearance 7 once (old_1), the value
    # every recompute writes: FAIL:shift_parent
    C["bd111_vs_shift_parent"] = vs_case()
    C["bd111_vs_shift_parent"][1].update({
        "earlier_tests": [{"test": "T-parent", "plan_sha256": "d" * 64, "verdict": "PASS", "platform": "pc",
                           "functions": ["router/py/signoff.py:signoff"], "changed_files_sha256": "c" * 64,
                           "t0": "2026-11-10T00:00:00Z", "runs": "parent/runs"}],
        "_parent": [B("B1", std(n_new=0, old=lambda k: {"rs_errors": 9 if k == 1 else 8, "rs_by_type": (
            ("error:clearance", 7 if k == 1 else 6), ("warning:silk_over_copper", 2))}), seg="prime")]})
    # fix round (check 甲2, 2.4.4 on value-set units): only new_1's recompute writes 9 errors with clearance 6 (each
    # leaf some prime old run wrote, never together): alone a single difference (VOID); an earlier VOID test of the
    # change names that joint unit, so one sighting FAILs (FAIL:earlier_unit)
    C["bd111_vs_earlier"] = vs_case()
    C["bd111_vs_earlier"][0][0] = B("B1", std(old=every({"jd_ref": "stats"}), new=lambda k: dict(
        {"jd_ref": "all", "rs_added": True, "rs_errors": 9},
        rs_by_type=(("error:clearance", 6 if k == 1 else 7), ("warning:silk_over_copper", 2)))))
    C["bd111_vs_earlier"][1]["earlier_tests"] = [{
        "test": "T-earlier", "plan_sha256": "e" * 64, "verdict": "VOID", "platform": "pc",
        "functions": ["router/py/signoff.py:signoff"], "changed_files_sha256": "f" * 64,
        "units": [{"board": "B1", "segment": "signoff", "unit": "vset-joint|jd/ref/ref_stats.json",
                   "removed_by": "router/py/signoff.py:600"}]}]
    # fix round (check 乙3): the recompute's DRC report in sign-off names a board the run does not hold (check Y9): a
    # set-up failure, though the file is read against the reference segment's runs
    C["bd111_vs_setup"] = vs_case({"ref_drc_source": "gone.kicad_pcb"})
    # G1 (a) (the director 21:5x): the row's ref_* leaves and ref_stats.json together equal ONE prime old run's set. Old
    # sign-off rows hold the staged copy's (prime old_1: 8 errors, clearance 6); the recompute writes 9 / clearance 7
    # (the even prime old runs')
    g1_old = {"row_ref_errors": 8, "row_ref_by_type": (("error:clearance", 6), ("warning:silk_over_copper", 2))}
    C["bd111_g1_same"] = vs_case({"row_ref_errors": 9, "row_ref_by_type": (("error:clearance", 7),
                                                                         ("warning:silk_over_copper", 2))}, sig_old=g1_old)
    C["bd111_g1_cross"] = vs_case({"row_ref_errors": 8, "row_ref_by_type": (("error:clearance", 6),
                                                                          ("warning:silk_over_copper", 2))}, sig_old=g1_old)
    C["bd111_g1_unwritten"] = vs_case({"row_ref_errors": 10, "row_ref_by_type": (("error:clearance", 7),
                                                                               ("warning:silk_over_copper", 2))},
                                      sig_old=g1_old)
    # round 2 (check 乙9, the coordinator 22:5x): the same values as bd111_g1_same, the row's ref_* keys moved to the
    # front in the new rows: their place is still read (the row's key-order unit keeps the 5 ref_* key names)
    C["bd111_g1_keyorder"] = vs_case({"row_ref_errors": 9, "row_ref_first": True,
                                      "row_ref_by_type": (("error:clearance", 7), ("warning:silk_over_copper", 2))},
                                     sig_old=g1_old)
    # round 2 (N1, the director RULES_GAPS 11-18 23:0x (a); the checker's demo_shift3): the reference runs (both arms)
    # alternate clearance 2 + silk 1 and clearance 3; every recompute writes clearance 3, reference new_2's file. A
    # new-arm from-set is read for membership only, no shift line: PASS (FAIL:shift on d5396bf)
    C["bd111_vs_shift3"] = vs_case({"ref_drc": (("clearance", 3),)}, ref_old=alt, ref_new=alt)
    # round 2 (N1 (a), joint matching): the recompute's three files must TOGETHER equal one reference new run's. The
    # reference runs alternate the DRC counts with stats.json's pads (odd: clearance 2 + silk 1 and pads 100; even:
    # clearance 3 and pads 101); the recompute writes the even runs' DRC report and the odd runs' stats.json: each file
    # some run's, the three no one run's: FAIL on vset-files
    alt2 = lambda k: {"ref_drc": (("clearance", 2), ("silk_over_copper", 1)) if k % 2 else (("clearance", 3),),  # noqa: E731
                      "ref_stats_pads": 100 if k % 2 else 101}
    C["bd111_vs_files_cross"] = vs_case({"ref_drc": (("clearance", 3),), "ref_stats_pads": 100}, ref_old=alt2, ref_new=alt2)
    # NOISE (b) (the director 11-19 00:3x): an H12-like set. Every reference run writes 2 clearance entries and 1
    # silk_over_copper entry (equal counts); the clearance entries' places differ by run (k % 3: 1 -> (0.0, 1.0), 2 -> (0.5,
    # 1.0), 0 -> (0.0, 1.5): the 3 new runs one each); the silk entry is the same in every run. A new-arm set: the DRC entries
    # the reference new runs differ on leave the whole set (vset-files) and are read under 2.3 per unit; every count, the
    # other files and the entry the 3 runs agree on stay in it. (i) the recompute's own entries (new_2's first clearance,
    # new_3's second), the counts equal: PASS (FAIL on vset-files on 0448cd9)
    ent3 = {1: {"clearance 0": 0.0, "clearance 1": 0.0}, 2: {"clearance 0": 0.5, "clearance 1": 0.0},
            0: {"clearance 0": 0.0, "clearance 1": 0.5}}
    drc_cs = (("clearance", 2), ("silk_over_copper", 1))
    alt3 = lambda k: {"ref_drc": drc_cs, "ref_drc_x": ent3[k % 3]}  # noqa: E731
    C["bd111_vs_files_entries"] = vs_case({"ref_drc": drc_cs, "ref_drc_x": {"clearance 0": 0.5, "clearance 1": 0.5}},
                                          ref_old=alt3, ref_new=alt3)
    # (ii) the same entries, one count differs (the recompute writes 1 clearance entry, new_2's first): FAIL on the count,
    # its joint and vset-files
    C["bd111_vs_files_entries_count"] = vs_case({"ref_drc": (("clearance", 1), ("silk_over_copper", 1)),
                                                 "ref_drc_x": {"clearance 0": 0.5}}, ref_old=alt3, ref_new=alt3)
    # (iii) the entry the 3 runs agree on (silk_over_copper 0 at x 0.0) moved to x 3.0 in the recompute, the counts equal:
    # it stays in the whole set and is strict: FAIL on vset-files (per unit, read under 2.3, it is unsettled: the report's
    # entries differ among the 3 runs)
    C["bd111_vs_files_agreed_changed"] = vs_case({"ref_drc": drc_cs, "ref_drc_x": {
        "clearance 0": 0.5, "clearance 1": 0.5, "silk_over_copper 0": 3.0}}, ref_old=alt3, ref_new=alt3)
    # (iii) the recompute lacks it (no silk entry): FAIL on vset-files (and the silk count)
    C["bd111_vs_files_agreed_lacked"] = vs_case({"ref_drc": (("clearance", 2),),
                                                 "ref_drc_x": {"clearance 0": 0.5, "clearance 1": 0.5}},
                                                ref_old=alt3, ref_new=alt3)
    # a clearance entry no reference new run wrote (x 0.25), the counts equal: all 3 runs agree it is absent, so it stays in
    # the whole set (the ruling's words: only the entries the runs differ on leave it): FAIL on vset-files; per unit an
    # unsettled difference (2.3.1's VOID band)
    C["bd111_vs_files_entries_unwritten"] = vs_case({"ref_drc": drc_cs, "ref_drc_x": {"clearance 0": 0.25,
                                                                                      "clearance 1": 0.5}},
                                                    ref_old=alt3, ref_new=alt3)
    # R143 (the director RULES_GAPS 11-19 01:3x (i); the coordinator 01:3x): per rule type. The reference new runs differ
    # on the clearance entries, so every clearance entry unit leaves the whole set, one no run wrote included, and is read
    # under 2.3.1 / 2.3.4 / 2.3.6 with the reference new runs in the old runs' place. The sign-off runs as link 2 writes
    # them (the recompute's 2 calls recorded and bounded, bd111_full's set-up)
    full_x = {"ignore": copy.deepcopy(IGNORE) + [dict(STEPS_IGN)],
              "_seg_patch": {"signoff": {"steps": copy.deepcopy(SIG_STEPS_111)}}}

    def t3(sig_new, ref=alt3, entries=None, checks=None):
        sx = copy.deepcopy(full_x)
        if checks:
            sx["checks"] = checks
        return vs_case(dict(st_new, calls=calls2, **sig_new), sig_old=dict(st_old), ref_old=ref, ref_new=ref,
                       entries=entries or [VS_REF, VS_FILES, BD_CALLS], sig_extra=sx)
    novel = {"ref_drc": drc_cs, "ref_drc_x": {"clearance 0": 0.25, "clearance 1": 0.5}}
    # an H12-shaped entry no run wrote (clearance x 0.25), the counts equal: 2.3.4's four conditions hold: PASS
    C["bd111_vs_type_novel"] = t3(novel)
    # the same with one count moved (a third clearance entry, x 2.0): FAIL on the count (and the entries not excused)
    C["bd111_vs_type_novel_count"] = t3(dict(novel, ref_drc=(("clearance", 3), ("silk_over_copper", 1))))
    # a new entry in the rule type the runs agree on (silk_over_copper moved to x 3.0), the counts equal: FAIL
    C["bd111_vs_type_novel_agreed"] = t3(dict(novel, ref_drc_x={"clearance 0": 0.25, "clearance 1": 0.5,
                                                                 "silk_over_copper 0": 3.0}))
    # 2.3.4's input (3) failing: the recompute's rule file (read as a value-set file here) differs from the reference
    # new runs': FAIL on it, and the entry is not excused
    dru3 = lambda k: dict(alt3(k), ref_dru=True)  # noqa: E731
    dru_b = "(version 1)\n(rule fx (constraint clearance (min 0.3mm)))\n"
    C["bd111_vs_type_novel_dru"] = t3(dict(novel, ref_dru=True, ref_dru_text=dru_b), ref=dru3, entries=[
        VS_REF, dict(VS_FILES, files=VS_FILES["files"] + ["jd/ref/ref.kicad_dru"]), BD_CALLS])
    # the same rule-file difference on a plan that reads no rule file (out8i: the value set holds ref.kicad_pcb,
    # stats.json and the report; sign-off's ref.kicad_dru is an added file): (3) still reads it against the reference new
    # runs and fails, so the entry is a difference, unsettled under 2.3.6 (VOID); the same rule file: PASS
    C["bd111_vs_type_novel_dru_unread"] = t3(dict(novel, ref_dru=True, ref_dru_text=dru_b), ref=dru3)
    C["bd111_vs_type_novel_dru_same"] = t3(dict(novel, ref_dru=True), ref=dru3)
    # the coordinator 11-19 02:0x (2), the director agreeing: on such a plan the rule-file difference FAILs the line
    # through the plan's own byte check of the recompute's copy (dru_<seg>_new_jd_ref_ref_<board>, sha256, 20:1x (2));
    # the same for ref.kicad_pro and its pro_ check; the project file the reference runs write: PASS
    dru_a = "(version 1)\n(rule fx (constraint clearance (min 0.2mm)))\n"

    def sha_check(name, f, text):
        return {"name": name, "arm": "new", "segment": "signoff", "boards": ["B1"], "file": f, "op": "sha256",
                "value": hashlib.sha256(text.encode("utf-8")).hexdigest()}
    C["bd111_vs_type_novel_dru_check"] = t3(dict(novel, ref_dru=True, ref_dru_text=dru_b), ref=dru3, checks=[
        sha_check("dru_signoff_new_jd_ref_ref_B1", "jd/ref/ref.kicad_dru", dru_a)])
    pro_a = json.dumps({"board": {"design_settings": {"rules": {"min_clearance": 0.2}}}}, indent=2) + "\n"
    pro_b = json.dumps({"board": {"design_settings": {"rules": {"min_clearance": 0.3}}}}, indent=2) + "\n"
    pro3 = lambda k: dict(alt3(k), files_extra={"judge/B1/ref/ref.kicad_pro": pro_a.encode("utf-8")})  # noqa: E731
    pro_chk = [sha_check("pro_signoff_new_jd_ref_ref_kicad_pro_B1", "jd/ref/ref.kicad_pro", pro_a)]
    C["bd111_vs_type_novel_pro_check"] = t3(dict(novel, files_extra={"judge/B1/ref/ref.kicad_pro": pro_b.encode("utf-8")}),
                                            ref=pro3, checks=copy.deepcopy(pro_chk))
    C["bd111_vs_type_novel_pro_same"] = t3(dict(novel, files_extra={"judge/B1/ref/ref.kicad_pro": pro_a.encode("utf-8")}),
                                           ref=pro3, checks=copy.deepcopy(pro_chk))
    # real shapes (fixtures/real: NOISE's kept prime reports of H12 and H10, an excerpt, link 2's form): the 3 reports
    # stand in for the reference new runs (and the reference old runs, in turn); every sign-off recompute writes the
    # first report with one entry it holds and another run lacks moved by 0.0127 mm (an entry no run wrote, in the rule
    # type the runs differ on: H12 clearance, H10 unconnected_items): PASS; with one entry of that type gone (a count
    # moved): FAIL; with an entry of a type the runs agree on moved instead: FAIL
    ns_ = json.loads(open(os.path.join(REAL, "NOISE_SOURCES.json"), encoding="utf-8").read())

    def noise_ref(tag):
        return lambda k: {"files_extra": {"judge/B1/ref/refdrc/drc.json": real(
            "%s_prime_refdrc_old_%d.json.gz" % (tag, (k - 1) % 3 + 1))}}

    def noise_new(tag, how):
        d_ = json.loads(real("%s_prime_refdrc_old_1.json.gz" % tag).decode("utf-8"))
        L_, i_ = ns_["plant"][tag]["old_1"]
        vt = d_[L_][i_]["type"]
        j_ = i_ if how != "agreed" else next(j for j, e in enumerate(d_["violations"]) if e["type"] != vt)
        e_ = (d_[L_] if how != "agreed" else d_["violations"])[j_]
        e_["items"][0]["pos"]["x"] = round(e_["items"][0]["pos"]["x"] + 0.0127, 4)
        if how == "count":
            del d_[L_][next(j for j, e in enumerate(d_[L_]) if j != i_ and e["type"] == vt)]
        return {"files_extra": {"judge/B1/ref/refdrc/drc.json": (json.dumps(d_, indent=4, ensure_ascii=False)
                                                                 + "\n").encode("utf-8")}}
    C["real_h12_type_novel"] = t3(noise_new("h12", "novel"), ref=noise_ref("h12"))
    C["real_h12_type_count"] = t3(noise_new("h12", "count"), ref=noise_ref("h12"))
    C["real_h12_type_agreed"] = t3(noise_new("h12", "agreed"), ref=noise_ref("h12"))
    C["real_h10_type_novel"] = t3(noise_new("h10", "novel"), ref=noise_ref("h10"))
    # R143 (the director RULES_GAPS 11-19 01:3x (b)): no "t" ignore on kicad_steps.jsonl (no writer fills a "t" there):
    # a "t" key that ever appears is compared. Every run's lines carry "t" 5.0: PASS; the new runs' 6.0: FAIL
    C["steps_t_same"] = ([B("B1", std(old=every({"steps_jsonl": True, "steps_t": 5.0}),
                                      new=every({"steps_jsonl": True, "steps_t": 5.0})))],
                         {"ignore": copy.deepcopy(IGNORE) + [dict(STEPS_IGN)]})
    C["steps_t_compared"] = ([B("B1", std(old=every({"steps_jsonl": True, "steps_t": 5.0}),
                                          new=every({"steps_jsonl": True, "steps_t": 6.0})))],
                             {"ignore": copy.deepcopy(IGNORE) + [dict(STEPS_IGN)]})
    # json+regex on a number leaf (the coordinator 11-19 00:4x (1) B; the director 00:2x (4): "/ingest_one_s: the value
    # only, key presence compared"). The ignore's regex reads the number's JSON text: the key stays a unit, its value goes
    one_rx = {"class": "clock", "files": ["jd/human_stats.json"], "json": "/ingest_one_s", "regex": "^([0-9.]+)$",
              "source": "router/py/ingest.py:4398,4423-4425", "why": "fixture: ingest one seconds, the value only"}
    one_drop = {k_: v_ for k_, v_ in one_rx.items() if k_ != "regex"}
    t_old = lambda k: {"hs_extra": {"ingest_one_s": round(0.5 + 0.01 * k, 2)}}  # noqa: E731
    t_new = lambda k: {"hs_extra": {"ingest_one_s": round(0.9 + 0.01 * k, 2)}}  # noqa: E731
    # (i) the key in every run, other numbers in the new arm: excused (PASS); on 0448cd9 the numbers are compared (FAIL)
    C["num_regex_excused"] = ([B("B1", std(old=t_old, new=t_new))], {"ignore": copy.deepcopy(IGNORE) + [one_rx]})
    # (ii) the key missing in the new arm: a difference (presence compared)
    C["num_regex_missing"] = ([B("B1", std(old=t_old, new=every({})))], {"ignore": copy.deepcopy(IGNORE) + [one_rx]})
    # (iii) null, or a string, where the old runs write a number: a difference
    C["num_regex_null"] = ([B("B1", std(old=t_old, new=every({"hs_extra": {"ingest_one_s": None}})))],
                           {"ignore": copy.deepcopy(IGNORE) + [one_rx]})
    C["num_regex_string"] = ([B("B1", std(old=t_old, new=every({"hs_extra": {"ingest_one_s": "0.93"}})))],
                             {"ignore": copy.deepcopy(IGNORE) + [one_rx]})
    # (iv) a json ignore with no regex still drops the leaf: the key missing in the new arm is not read (PASS)
    C["num_drop_missing"] = ([B("B1", std(old=t_old, new=every({})))], {"ignore": copy.deepcopy(IGNORE) + [one_drop]})

    # R141 U2 (the director RULES_GAPS 11-19 00:4x; the coordinator 00:4x / 00:5x): the removed 'excluded' entry also
    # removes 'comment' on the same entry, value checked: old: excluded true and comment "" or that exclusion's own text
    # in the board's .kicad_pro; new: neither key; anything else a difference (drc-excl|<report>)
    rm_x = {"mode": "removed", "arms": ["new"], "files": ["wd/drc/drc.json", "jd/ref/refdrc/drc.json"],
            "drc_entry_key": "excluded", "drc_entry_keys": ["excluded", "comment"], "source": "harness/kpro.py:136-163",
            "not_2_2_9": "MERGED 1.11:144-145", "why": "fixture: KiCad writes excluded (and comment) only on excluded entries"}
    # R148 (the director RULES_GAPS 11-19 02:2x (1)): the comment equals (parsed) the comment of the entry's own
    # exclusion in the board's .kicad_pro, "" included; v2's own exclusion (a bare key) stands in wd/out.kicad_pro in
    # every run (with_own)
    x_old = with_own(every({"v2_excluded": True, "v2_comment": ""}))
    C["u2_pair"] = ([B("B1", std(old=x_old, new=with_own()))], {"by_design": [dict(rm_x)]})
    # R148: wd/out.kicad_pro holds an exclusion of another entry (v1's key), none of v2: the old entry's comment "" has
    # no exclusion: a difference (5896a6e: "" passed without one)
    excl_v1 = "clearance|10800000|10000000|cccccccc-0000-0000-0000-000000000009|cccccccc-0000-0000-0000-000000000001"
    C["u2_no_exclusion"] = ([B("B1", std(old=every({"v2_excluded": True, "v2_comment": "", "via_uuid": VIA_FX,
                                                    "out_pro": [excl_v1]}),
                                         new=every({"via_uuid": VIA_FX, "out_pro": [excl_v1]})))],
                            {"by_design": [dict(rm_x)]})
    # R143 乙13 (the coordinator 11-19 01:5x): the plan names the keys it removes (drc_entry_keys); an entry naming only
    # "excluded" removes no comment: the old entries' comment "" is compared (FAIL); a key other than comment: refused
    C["u2_excluded_only"] = ([B("B1", std(old=x_old, new=with_own()))], {"by_design": [{k_: v_ for k_, v_ in rm_x.items()
                                                                                         if k_ != "drc_entry_keys"}]})
    C["plan_entry_keys_bad"] = ([B("B1", std(old=x_old, new=with_own()))], {"by_design": [dict(
        rm_x, drc_entry_keys=["excluded", "severity"])]})
    C["u2_old_other_text"] = ([B("B1", std(old=with_own(every({"v2_excluded": True, "v2_comment": "fixture: not its text"})),
                                         new=with_own()))], {"by_design": [dict(rm_x)]})
    C["u2_new_comment"] = ([B("B1", std(old=x_old, new=with_own(every({"v2_comment": ""}))))], {"by_design": [dict(rm_x)]})
    C["u2_old_excl_false"] = ([B("B1", std(old=with_own(every({"v2_excluded": False, "v2_comment": ""})), new=with_own()))],
                              {"by_design": [dict(rm_x)]})
    C["u2_old_no_comment"] = ([B("B1", std(old=with_own(every({"v2_excluded": True})), new=with_own()))],
                              {"by_design": [dict(rm_x)]})
    # v1 (its items cccc...09 and cccc...01 with v1_track off) excluded with a comment: the board's .kicad_pro beside the
    # board the report names (wd/out.kicad_pro) holds that exclusion with that text: PASS; the old comment another: FAIL
    k_v1 = "clearance|10800000|10000000|cccccccc-0000-0000-0000-000000000009|cccccccc-0000-0000-0000-000000000001"
    in_pro = {"boards/B1/out.kicad_pro": (json.dumps({"board": {"design_settings": {"drc_exclusions": [
        [k_v1, "fixture: a reviewed clearance"]]}}}, indent=2) + "\n").encode("utf-8")}
    C["u2_old_own_text"] = ([B("B1", std(old=every({"v1_track": False, "v1_excluded": True, "files_extra": in_pro,
                                                     "v1_comment": "fixture: a reviewed clearance"}),
                                         new=every({"v1_track": False, "files_extra": in_pro})))],
                            {"by_design": [dict(rm_x)]})
    C["u2_old_own_text_wrong"] = ([B("B1", std(old=every({"v1_track": False, "v1_excluded": True, "files_extra": in_pro,
                                                           "v1_comment": "fixture: another text"}),
                                               new=every({"v1_track": False, "files_extra": in_pro})))],
                                  {"by_design": [dict(rm_x)]})
    # real H41 (R5's DIAG pull, reference segment, fixtures/real): the 13 excluded entries of link 1 (excluded true,
    # comment "") and their link 2 twins (neither key); the project copies compared but the list (project_copy)
    pc_ref = {"mode": "project_copy", "arms": ["new"], "files": ["jd/ref/ref.kicad_pro"],
              "source": "harness/kpro.py:179-194", "why": "fixture: MERGED 1.11, the project copies"}

    def h41(r, plant=False):
        d_ = real("h41_ref_refdrc_%s.json.gz" % r)
        if plant:
            doc = json.loads(d_.decode("utf-8"))
            doc["violations"][0]["comment"] = ""
            d_ = (json.dumps(doc, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
        return {"files_extra": {"judge/B1/ref/refdrc/drc.json": d_, "judge/B1/ref/ref.kicad_pro": real(
            "h41_ref_refpro_%s.kicad_pro.gz" % ("old_1" if r.startswith("old") else "new_1"))}}
    C["u2_real_h41"] = ([B("B1", std(old=lambda k: h41("old_1" if k % 2 else "old_2"),
                                     new=lambda k: h41("new_1" if k % 2 else "new_2")), seg="reference")],
                        {"by_design": [dict(rm_x), dict(pc_ref)]})
    # planted: the new reports' first entry carries comment "": FAIL
    C["u2_real_h41_planted"] = ([B("B1", std(old=lambda k: h41("old_1" if k % 2 else "old_2"),
                                             new=lambda k: h41("new_1" if k % 2 else "new_2", plant=True)),
                                  seg="reference")], {"by_design": [dict(rm_x), dict(pc_ref)]})
    # R148 (the director RULES_GAPS 11-19 02:2x (1)): real H37 (fixtures/real, extract_r147.py: R5's rt5d_1118,
    # reference jd/ref/refdrc/drc.json old_1 / old_2 / old_3 / new_1, jd/ref/ref.kicad_pro old_1 / new_1): 107 excluded
    # entries on link 1, 85 with a comment, each equal (parsed) to its own exclusion's comment, 2 starved_thermal keys
    # with a layer after the uuids; neither key on link 2: PASS. The other way: one comment with one more space at its
    # end in the old reports: FAIL; one ""-comment entry's own exclusion left out of the old copies of ref.kicad_pro: FAIL
    import re as _re
    uu_ = _re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
    nil_ = "00000000-0000-0000-0000-000000000000"

    def h37_unlisted(pro_b, drc_b):
        pro = json.loads(pro_b.decode("utf-8"))
        ex_ = pro["board"]["design_settings"]["drc_exclusions"]

        def kid(x):
            p_ = (x[0] if isinstance(x, list) else x).split("|")
            return p_[0], frozenset(u for u in p_[3:] if uu_.fullmatch(u) and u != nil_)
        for e in json.loads(drc_b.decode("utf-8"))["violations"]:
            ids = frozenset(i["uuid"] for i in e.get("items") or [] if i.get("uuid") and i["uuid"] != nil_)
            m_ = [x for x in ex_ if kid(x) == (e["type"], ids)]
            if e.get("comment") == "" and len(m_) == 1:
                ex_.remove(m_[0])
                return (json.dumps(pro, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        raise AssertionError("h37: no \"\"-comment entry with exactly one exclusion")

    def h37_layers(pro_b, cm):
        """R149: the two starved_thermal exclusions (the same type and uuids, the layer after them: F.Cu, B.Cu) get the
        comments cm[layer]; a layer cm leaves out is left out of the list"""
        pro = json.loads(pro_b.decode("utf-8"))
        ds_ = pro["board"]["design_settings"]
        out_, seen = [], set()
        for x in ds_["drc_exclusions"]:
            k_ = x[0] if isinstance(x, list) else x
            if k_.startswith("starved_thermal|"):
                lay = k_.split("|")[-1]
                seen.add(lay)
                if lay not in cm:
                    continue
                x = [k_, cm[lay]]
            out_.append(x)
        assert seen == {"F.Cu", "B.Cu"}, seen
        ds_["drc_exclusions"] = out_
        return (json.dumps(pro, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    def h37(r, text=False, unlisted=False, layers=None, st_comments=None):
        d_ = real("h37_ref_refdrc_%s.json.gz" % r)
        p_ = real("h37_ref_refpro_%s.kicad_pro.gz" % ("old_1" if r.startswith("old") else "new_1"))
        if text or st_comments:
            doc = json.loads(d_.decode("utf-8"))
            if text:
                e_ = next(x for x in doc["violations"] if x.get("comment"))
                e_["comment"] += " "
            if st_comments:
                st_ = [x for x in doc["violations"] if x.get("type") == "starved_thermal"]
                assert len(st_) == len(st_comments) == 2
                for x, c_ in zip(st_, st_comments):
                    x["comment"] = c_
            d_ = (json.dumps(doc, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
        if unlisted:
            p_ = h37_unlisted(p_, real("h37_ref_refdrc_old_1.json.gz"))
        if layers is not None and r.startswith("old"):
            p_ = h37_layers(p_, layers)
        return {"files_extra": {"judge/B1/ref/refdrc/drc.json": d_, "judge/B1/ref/ref.kicad_pro": p_}}
    o37 = ("old_1", "old_2", "old_3")
    C["u2_real_h37"] = ([B("B1", std(old=lambda k: h37(o37[k % 3]), new=lambda k: h37("new_1")), seg="reference")],
                        {"by_design": [dict(rm_x), dict(pc_ref)]})
    C["u2_real_h37_text"] = ([B("B1", std(old=lambda k: h37(o37[k % 3], text=True), new=lambda k: h37("new_1")),
                                seg="reference")], {"by_design": [dict(rm_x), dict(pc_ref)]})
    C["u2_real_h37_unlisted"] = ([B("B1", std(old=lambda k: h37(o37[k % 3], unlisted=True), new=lambda k: h37("new_1")),
                                    seg="reference")], {"by_design": [dict(rm_x), dict(pc_ref)]})
    # R149 (甲6; the director RULES_GAPS 11-19 03:2x): per (type, uuid set) group, the excluded entries' comments a
    # sub-multiset of the group's exclusion comments, each exclusion used once. H37's two starved_thermal entries (the
    # same items and positions) and their two exclusions (F.Cu, B.Cu; the layer is not in the entry). One exclusion (B.Cu
    # left out of the old copies) for the two entries: FAIL. F.Cu "ok", B.Cu "check later", the entries "check later" and
    # "ok": PASS, the group named in the read-out (matched as a multiset); the entries "ok" and "ok": FAIL
    C["u2_real_h37_one_excl"] = ([B("B1", std(old=lambda k: h37(o37[k % 3], layers={"F.Cu": ""}),
                                              new=lambda k: h37("new_1")), seg="reference")],
                                 {"by_design": [dict(rm_x), dict(pc_ref)]})
    lay2 = {"F.Cu": "ok", "B.Cu": "check later"}
    C["u2_real_h37_layers_swapped"] = ([B("B1", std(old=lambda k: h37(o37[k % 3], layers=lay2,
                                                                      st_comments=["check later", "ok"]),
                                                    new=lambda k: h37("new_1")), seg="reference")],
                                       {"by_design": [dict(rm_x), dict(pc_ref)]})
    C["u2_real_h37_layers_dup"] = ([B("B1", std(old=lambda k: h37(o37[k % 3], layers=lay2, st_comments=["ok", "ok"]),
                                                new=lambda k: h37("new_1")), seg="reference")],
                                   {"by_design": [dict(rm_x), dict(pc_ref)]})

    # R142 U1 (the director RULES_GAPS 11-19 00:4x (a)): the uuid value of .kicad_pcb records named a fresh random id; a
    # value masked only where the line's old runs differ among themselves on it
    u_ign = {"ignore": copy.deepcopy(IGNORE) + [dict(UUID_IGN)]}
    pad_o = lambda k: {"fp_pad_uuid": "c0000000-0000-0000-0000-%012d" % k}  # noqa: E731
    pad_n = lambda k: {"fp_pad_uuid": "d0000000-0000-0000-0000-%012d" % k}  # noqa: E731
    # the pad's uuid differs among the old runs and in every new run: PASS (0448cd9: the plan field is refused)
    C["u1_vary"] = ([B("B1", std(old=pad_o, new=pad_n))], copy.deepcopy(u_ign))
    # the footprint's own uuid, the same in every old run, changes in the new runs: a difference
    C["u1_agreed"] = ([B("B1", std(old=pad_o, new=lambda k: dict(pad_n(k), fp_uuid="11111111-2222-3333-4444-999999999999")))],
                      copy.deepcopy(u_ign))
    # the pad's uuid token missing in the new runs: a difference
    C["u1_missing"] = ([B("B1", std(old=pad_o, new=every({"fp_pad_uuid": None})))], copy.deepcopy(u_ign))
    # another token of the masked record (the pad's size) changed: a difference
    C["u1_token"] = ([B("B1", std(old=pad_o, new=lambda k: dict(pad_n(k), fp_pad_size="0.8 1.0")))], copy.deepcopy(u_ign))
    # whole files (S0, whole_files): the whole digest is taken after the mask: PASS; the agreed uuid changed: FAIL
    C["u1_whole"] = ([B("B1", std(old=pad_o, new=pad_n), seg="S0")], copy.deepcopy(u_ign))
    C["u1_whole_agreed"] = ([B("B1", std(old=pad_o, new=lambda k: dict(pad_n(k), fp_uuid="11111111-2222-3333-4444-999999999999")),
                               seg="S0")], copy.deepcopy(u_ign))

    # real H11 (R5's DIAG pull, reference jd/bare.kicad_pcb, an excerpt of whole records: fixtures/real): no two runs
    # byte-equal, the footprints' children's and some drawings' uuids fresh on every load: PASS; one footprint's own uuid
    # (the same in all four runs) changed in the new runs: FAIL
    def h11(r, plant=False):
        t_ = real("h11_ref_bare_%s.kicad_pcb.gz" % r).decode("utf-8")
        if plant:
            import re as _re
            m_ = _re.search(r'\(footprint [\s\S]*?\(uuid "(00000000-0000-0000-0000-[0-9a-f]{12})"\)', t_)
            t_ = t_.replace(m_.group(1), "00000000-0000-0000-0000-0000deadbeef", 1)
        return {"files_extra": {"judge/B1/bare.kicad_pcb": t_.encode("utf-8")}}
    C["u1_real_h11"] = ([B("B1", std(old=lambda k: h11("old_1" if k % 2 else "old_2"),
                                     new=lambda k: h11("new_1" if k % 2 else "new_2")), seg="reference")],
                        copy.deepcopy(u_ign))
    C["u1_real_h11_planted"] = ([B("B1", std(old=lambda k: h11("old_1" if k % 2 else "old_2"),
                                             new=lambda k: h11("new_1" if k % 2 else "new_2", plant=True)),
                                  seg="reference")], copy.deepcopy(u_ign))
    C["u1_real_h11_whole"] = ([B("B1", std(old=lambda k: h11("old_1" if k % 2 else "old_2"),
                                           new=lambda k: h11("new_1" if k % 2 else "new_2")), seg="reference")],
                              dict(copy.deepcopy(u_ign), _seg_patch={"reference": {"whole_files": True}}))
    # R148 (the director RULES_GAPS 11-19 02:2x (2)): real H14 (fixtures/real, extract_r147.py: R5's rt5d_1118, reference
    # jd/bare.kicad_pcb old_1 / old_2 / new_1 / new_2, an excerpt of whole records): a KiCad 5 board, the children's
    # uuids fresh on every load, the fp_text children of footprints U17 and XA1 in another order among the runs: after
    # the mask the children of a record holding a masked uuid are read as a multiset: PASS (5896a6e: the two records
    # differ as written). The other way, in the new runs: U17's fp_text "CTS" at another place; that child dropped; that
    # child twice; a gr_line whose uuid every old run holds (no masked uuid) with its start and end children swapped:
    # FAIL each, on that record; whole files: PASS
    def h14(r, plant=None):
        t_ = real("h14_ref_bare_%s.kicad_pcb.gz" % r).decode("utf-8")
        if plant == "token":
            import re as _re
            t_, n_ = _re.subn(r'(\(fp_text user "CTS"\s+\(at 1\.6 )3\.75', r"\g<1>3.76", t_, count=1)
            assert n_ == 1
        elif plant in ("drop", "dup"):
            i_ = t_.index('(fp_text user "CTS"')
            j_ = form_end(t_, i_)
            s_ = i_
            while t_[s_ - 1] in " \t\r\n":
                s_ -= 1
            t_ = t_[:s_] + t_[j_:] if plant == "drop" else t_[:j_] + t_[s_:j_] + t_[j_:]
        elif plant == "strict":
            a_ = t_.rindex("(gr_line", 0, t_.index(H14_KEPT_LINE))
            b_ = form_end(t_, a_)
            rec = t_[a_:b_]
            s0 = rec.index("(start")
            s1 = form_end(rec, s0)
            e0 = rec.index("(end", s1)
            e1 = form_end(rec, e0)
            t_ = t_[:a_] + rec[:s0] + rec[e0:e1] + rec[s1:e0] + rec[s0:s1] + rec[e1:] + t_[b_:]
        return {"files_extra": {"judge/B1/bare.kicad_pcb": t_.encode("utf-8")}}

    def h14_case(plant=None, extra=None):
        return ([B("B1", std(old=lambda k: h14("old_1" if k % 2 else "old_2"),
                             new=lambda k: h14("new_1" if k % 2 else "new_2", plant)), seg="reference")],
                dict(copy.deepcopy(u_ign), **(extra or {})))
    C["u1_real_h14"] = h14_case()
    C["u1_real_h14_token"] = h14_case("token")
    C["u1_real_h14_drop"] = h14_case("drop")
    C["u1_real_h14_dup"] = h14_case("dup")
    C["u1_real_h14_strict"] = h14_case("strict")
    C["u1_real_h14_whole"] = h14_case(extra={"_seg_patch": {"reference": {"whole_files": True}}})
    # R143 乙14 (the coordinator 11-19 01:5x): the read-out names, per line and file, where the U1 mask does not follow
    # (all strict). The recompute's jd/ref/ref.kicad_pcb, which no clean sign-off old run holds; with the old runs
    # holding it, the value-set from-runs read with the line's keep; a .kicad_pcb no run's text parses as records (raw),
    # one old run's copy not UTF-8
    C["u1_gap_vs"] = vs_case(sig_extra=copy.deepcopy(u_ign))
    C["u1_gap_vs_keep"] = vs_case(sig_old={"jd_ref": "all"}, sig_extra=copy.deepcopy(u_ign))
    raw_pcb = lambda k, arm: {"files_extra": {"boards/B1/out.kicad_pcb": (  # noqa: E731
        b"\xff not a board\n" if (arm, k) == ("old", 1) else b"not a board\n")}}
    C["u1_gap_raw"] = ([B("B1", std(old=lambda k: raw_pcb(k, "old"), new=lambda k: raw_pcb(k, "new")))],
                       copy.deepcopy(u_ign))
    # fix round (check 乙6): a difference whose old set holds 14 values: the reading names them all, not "14 values"
    C["readout_uncapped"] = ([B("B1", std(n_old=14, old=lambda k: {"vias": 100 + k}, new=every({"vias": 999})))], {})

    # item 3 (order-only): the by-type key order reversed in the new arm, the counts the same (PASS); one count differs
    # as well (FAIL on that count)
    bt_row = (("error:clearance", 2), ("warning:silk_over_copper", 1))
    bt_ref = (("error:clearance", 6), ("warning:silk_over_copper", 2))
    o_old = {"jd_ref": "stats", "row_by_type": bt_row, "row_ref_by_type": bt_ref, "rs_by_type": bt_ref}
    o_new = {"jd_ref": "stats", "row_by_type": bt_row[::-1], "row_ref_by_type": bt_ref[::-1], "rs_by_type": bt_ref[::-1]}
    C["bd111_order_ok"] = ([B("B1", std(old=every(o_old), new=every(o_new)))], {"by_design": [dict(ORDER_111)]})
    C["bd111_order_count"] = ([B("B1", std(old=every(o_old), new=every(dict(
        o_new, row_by_type=(("warning:silk_over_copper", 1), ("error:clearance", 3))))))], {"by_design": [dict(ORDER_111)]})

    # item 4 (changed on purpose, value checked): old a..., new b... (PASS); new c... (FAIL); old d... (FAIL)
    C["bd111_changed_ok"] = ([B("B1", std(old=every({"row_rule_sha": "a" * 64}), new=every({"row_rule_sha": "b" * 64})))],
                             {"by_design": [dict(CHANGED_111)]})
    C["bd111_changed_bad_new"] = ([B("B1", std(old=every({"row_rule_sha": "a" * 64}), new=every({"row_rule_sha": "c" * 64})))],
                                  {"by_design": [dict(CHANGED_111)]})
    C["bd111_changed_bad_old"] = ([B("B1", std(old=every({"row_rule_sha": "d" * 64}), new=every({"row_rule_sha": "b" * 64})))],
                                  {"by_design": [dict(CHANGED_111)]})
    # fix round (check 乙2): the named pair on a segment with whole_files true: the file's whole digest leaves the
    # changed leaf out as the universe does (PASS); before, whole|wd/row.json was a difference
    C["bd111_changed_whole"] = ([B("B1", std(old=every({"row_rule_sha": "a" * 64}), new=every({"row_rule_sha": "b" * 64})))],
                                {"by_design": [dict(CHANGED_111)], "_seg_patch": {"signoff": {"whole_files": True}}})

    # all of it together, as the new arm's sign-off on a class (d) board writes it: PASS
    # (G1 (a), fix round: the row's ref_drc_by_type is the recomputed reference's, clearance 7, in reversed key order)
    full_new = dict(st_new, calls=calls2, row_by_type=bt_row[::-1], row_rule_sha="b" * 64,
                    row_ref_by_type=(("warning:silk_over_copper", 2), ("error:clearance", 7)),
                    rs_by_type=(("warning:silk_over_copper", 2), ("error:clearance", 7)))
    full_old = dict(st_old, row_by_type=bt_row, row_ref_by_type=bt_ref, row_rule_sha="a" * 64)
    C["bd111_full"] = vs_case(full_new, sig_old=full_old,
                              entries=[VS_REF, VS_FILES, ORDER_111, CHANGED_111, BD_CALLS],
                              sig_extra={"ignore": copy.deepcopy(IGNORE) + [dict(STEPS_IGN)],
                                         "_seg_patch": {"signoff": {"steps": copy.deepcopy(SIG_STEPS_111)}}})

    # item 4 of 20:0x (hunk coverage): a hunk counts as executed only when a traced line is one of its changed new-side
    # lines. Hunk 1 spans 10-20, changed lines 12 and 15, the traced run executes line 11 only: not executed. Hunk 2
    # (30-40, changed 33) is executed at 33
    hk = [{"file": "router/py/signoff.py", "lines": [10, 20], "new_lines": [12, 15], "lang": "python", "board": "B1",
           "segment": "signoff", "arm": "new", "if_not_run": "fixture"},
          {"file": "router/py/signoff.py", "lines": [30, 40], "new_lines": [33], "lang": "python", "board": "B1",
           "segment": "signoff", "arm": "new", "if_not_run": "fixture"}]
    C["bd111_hunk_span"] = ([B("B1", std())], {"changed_hunks": hk,
                                               "_traced": {1: ("signoff", "B1", [5, 11, 25]), 2: ("signoff", "B1", [33])}})

    # item 6 (the allow-list, a plan that is not a fixture, statement "Q2 test 1.11 ..."): the named list is accepted; a
    # fifth added key of ref_stats.json is refused; the changed-value pointer given as an added key is refused
    allow = (copy.deepcopy(BD_KEYS) + [{"mode": "added", "arms": ["new"], "files": ["wd/row.json"],
                                        "json": "/drc_exclusions_emptied", "source": "router/py/signoff.py:554",
                                        "not_2_2_9": "fixture: a count the plan's check fixes", "why": "fixture"}]
             + [dict(BD_CALLS, steps=["ref_stats", "ref_drc"])] + copy.deepcopy(BD_FILES)
             + [dict(VS_REF), dict(VS_FILES), dict(ORDER_111, segments=["signoff", "prime", "reference"]),
                dict(CHANGED_111)]
             + [{"mode": "removed", "arms": ["new"], "files": ["wd/drc/drc.json", "jd/ref/refdrc/drc.json"],
                 "drc_entry_key": "excluded", "drc_entry_keys": ["excluded", "comment"], "source": "harness/kpro.py:136-163",
                 "not_2_2_9": "MERGED 1.11:144-145", "why": "fixture"},
                {"mode": "project_copy", "arms": ["new"], "files": ["wd/bare.kicad_pro", "jd/ref/ref.kicad_pro"],
                 "source": "harness/kpro.py:179-194", "why": "fixture"}])
    # fix round (check 甲1, the coordinator 21:5x): the 1.11 plan is named by a plan field the generator writes,
    # q2_test "1.11", and its statement's prefix, both
    p111 = {"_no_fixture": True, "_board_rule_b": Q_EQUIV_IDS, "_strict_bd": True, "q2_test": "1.11",
            "_statement": "Q2 test 1.11 on the box: fixture plan check of the allow-list. These are identity runs and "
                          "not a look (v2 F1).",
            "_seg_patch": {"signoff": {"steps": copy.deepcopy(SIG_STEPS_111)}},
            # R151 (the checker's 甲6 (1)): the 1.11 plan names P, driver.read_board_peak_bytes
            "driver": {"read_board_peak_bytes": 12 * 10 ** 9}}
    b111 = [B("B1", []), B("B1", [], seg="prime"), B("B1", [], seg="reference")] + [B(b, [], lines=["b"]) for b in Q_EQUIV_IDS]
    C["plan_111_ok"] = (b111, dict(p111, by_design=copy.deepcopy(allow)))
    fifth = {"mode": "added", "arms": ["new"], "files": ["jd/ref/ref_stats.json"], "json": "/ref_extra",
             "source": "router/py/signoff.py:408", "not_2_2_9": "fixture: a fifth key", "why": "fixture"}
    C["plan_111_fifth_key"] = (b111, dict(p111, by_design=copy.deepcopy(allow) + [fifth]))
    # R143 乙13: the allow-list's excluded item names both keys it removes; given without drc_entry_keys: refused
    C["plan_111_entry_keys_missing"] = (b111, dict(p111, by_design=[
        {k_: v_ for k_, v_ in e.items() if k_ != "drc_entry_keys"} for e in copy.deepcopy(allow)]))
    wrong = {"mode": "added", "arms": ["new"], "files": ["wd/row.json"], "json": "/drc_rule_severity/pro_sha256",
             "source": "harness/evaluate.py:116", "not_2_2_9": "fixture: given as an added key", "why": "fixture"}
    C["plan_111_wrong_kind"] = (b111, dict(p111, by_design=[e for e in copy.deepcopy(allow) if e.get("mode") != "changed"]
                                           + [wrong]))
    # fix round (check 甲1): the named list under a reworded statement, or the statement with one leading space, with
    # q2_test "1.11": refused (the two do not name the 1.11 plan together); the round-3 kinds in a plan that is neither
    # 1.11's nor a fixture: refused
    C["plan_111_reworded"] = (b111, dict(p111, by_design=copy.deepcopy(allow), _statement=(
        "1.11 identity test (Q2): fixture plan check of the allow-list. These are identity runs and not a look (v2 F1).")))
    C["plan_111_space"] = (b111, dict(p111, by_design=copy.deepcopy(allow), _statement=" " + p111["_statement"]))
    other = {k: v for k, v in p111.items() if k != "q2_test"}
    C["plan_bd_kinds_other"] = (b111, dict(other, by_design=[dict(VS_REF)], _statement=(
        "Q2 test 1.12 on the box: fixture plan check of the round-3 kinds outside 1.11. These are identity runs and not "
        "a look (v2 F1).")))
    # fix round (check 乙7): the calls item for arm new only, not new_pin
    pin_arms = [{"name": "old", "code": "old", "switches": [], "env": {}, "forced": None},
                {"name": "new", "code": "new", "switches": [], "env": {}, "forced": None},
                {"name": "new_pin", "code": "new", "switches": [], "env": {}, "forced": None}]
    C["plan_111_calls_pin"] = (b111, dict(p111, arms=pin_arms, by_design=[
        dict(e, arms=["new", "new_pin"]) if e.get("files") == ["@calls"] else e for e in copy.deepcopy(allow)]))
    # round 2 (N2, the coordinator 22:5x; the checker's demo_arms): the two value_set items for arm new only, not new_pin
    C["plan_111_vs_pin"] = (b111, dict(p111, arms=pin_arms, by_design=[
        dict(e, arms=["new", "new_pin"]) if e.get("mode") == "value_set" else e for e in copy.deepcopy(allow)]))
    # fix round (check 甲5; the coordinator 22:0x): wd/kicad_records.jsonl is not a place of the calls item's records
    C["plan_111_records_kr"] = (b111, dict(p111, by_design=[
        dict(e, records=e["records"] + [{"file": "wd/kicad_records.jsonl"}]) if e.get("files") == ["@calls"] else e
        for e in copy.deepcopy(allow)]))
    # R151 (the checker's 甲6 (1), 丙3; the coordinator 11-19 05:5x): P (driver.read_board_peak_bytes) is required by the
    # 1.11 plan and by any plan with driver.read_workers > 0, and is a whole number >= 1 wherever given
    C["plan_111_no_p"] = (b111, dict({k_: v_ for k_, v_ in p111.items() if k_ != "driver"}, by_design=copy.deepcopy(allow)))
    C["plan_read_workers_no_p"] = ([B("B1", [])], {"driver": {"read_workers": 2}})
    C["plan_read_workers_p"] = ([B("B1", [])], {"driver": {"read_workers": 2, "read_board_peak_bytes": 1000}})
    C["plan_p_zero"] = ([B("B1", [])], {"driver": {"read_board_peak_bytes": 0}})
    return C


def cases_r157():
    """R157 (the director RULES_GAPS 11-19 23:4x (1) (2) (3), 11-20 01:2x (a) (b) and 01:3x; the coordinator 11-19 23:4x,
    11-20 01:2x, 01:3x), written before the code: the shift line on units that are unsettled in the runs it is read
    against. Prime boards whose reference DRC report jitters unless said: every run's report holds the entries c0, c1
    (clearance) and s0 (silk_over_copper) and one clearance entry of its own, so every count is equal and the old runs'
    entry multisets are all singletons (the per-file value unsettled); E is one more clearance entry. A lines file
    jd/jit.routes (line 2 a text of each run's own) for the lines cases"""
    C = {}
    COMMON = [("clearance", "c0"), ("clearance", "c1"), ("silk_over_copper", "s0")]
    E = ("clearance", "E")

    def rep(bid, ents, dru=True):
        """a run's parameters: its reference DRC report (judge/<board>/ref/refdrc/drc.json) holding exactly ents, a
        list of (type, tag); the same tag is the same entry in every run (its uuid, dropped by 2.2.2, the tag's too)"""
        viol = [{"description": "fixture %s %s" % (t, g),
                 "items": [{"description": "Pad %s of U9 on F.Cu" % g, "pos": {"x": 1.0, "y": 2.0}, "uuid": uid("r157", t, g)}],
                 "severity": "error", "type": t} for t, g in ents]
        d = {"$schema": "https://schemas.kicad.org/drc.v1.json", "coordinate_units": "mm", "date": "2026-11-20T01:00:00-0800",
             "included_severities": ["error", "warning", "exclusion"], "kicad_version": "9.0.8", "schematic_parity": [],
             "source": "ref.kicad_pcb", "unconnected_items": [], "violations": viol}
        return {"ref_dru": dru,
                "files_extra": {"judge/%s/ref/refdrc/drc.json" % bid: (json.dumps(d, indent=1) + "\n").encode("utf-8")}}

    def own(arm, k, tag="own"):
        return ("clearance", "%s-%s-%d" % (tag, arm, k))

    def jit(arm, k):
        return COMMON + [own(arm, k)]

    def no_c1(arm, k):
        """c1 lacked; a second entry of the run's own in its place (the clearance count kept)"""
        return [COMMON[0], own(arm, k, "lk"), COMMON[2], own(arm, k)]

    def state(n_old):
        return ({"need": {"old": n_old, "new": 3}, "pooled": 0,
                 "rounds": [{"need_old": n} for n in range(10, n_old + 1, 10)]} if n_old > 10 else None)

    def pb(bid, n_old=10, old=None, new=None):
        """a prime board: old run k's report holds old(k), new run k's new(k) (default: jit)"""
        old = old or (lambda k: jit("old", k))
        new = new or (lambda k: jit("new", k))
        return B(bid, std(n_old=n_old, old=lambda k: rep(bid, old(k)), new=lambda k: rep(bid, new(k))), seg="prime",
                 state=state(n_old))

    # (1) / (2): jitter alone is no shift (the per-file value is not read; no entry is in every new run); a lacked entry
    # is a difference, VOID on the unsettled file, accepted once an old run lacks it too; a count one higher in one run;
    # with 2 old runs the per-file value is not unsettled and its line stands (the "three or more" edge)
    C["shift_uns_jitter"] = ([
        pb("B1"),
        pb("B2", new=lambda k: no_c1("new", k) if k == 1 else jit("new", k)),
        pb("B3", old=lambda k: no_c1("old", k) if k == 4 else jit("old", k),
           new=lambda k: no_c1("new", k) if k == 1 else jit("new", k)),
        pb("B4", new=lambda k: jit("new", k) + [("silk_over_copper", "x-new-1")] if k == 1 else jit("new", k)),
        pb("B5", n_old=2),
    ], {})
    # (2) (a): the same rare entry E in every new run: shown by no old run (B1), by one (B2: a shift with PRED 1, none
    # with PRED 0), by two (B3); in two new runs of three (B4); twice in new_2 (B5: each new run's count shown by no old run)
    C["shift_uns_same_entry"] = ([
        pb("B1", new=lambda k: COMMON + [E]),
        pb("B2", old=lambda k: COMMON + [E] if k == 7 else jit("old", k), new=lambda k: COMMON + [E]),
        pb("B3", old=lambda k: COMMON + [E] if k in (7, 8) else jit("old", k), new=lambda k: COMMON + [E]),
        pb("B4", new=lambda k: COMMON + [E] if k <= 2 else jit("new", k)),
        pb("B5", new=lambda k: COMMON + [E, E] if k == 2 else COMMON + [E]),
    ], {})
    # (a) the drop case: every new run lacks c1, which all old runs but one have (count 0 shown by one old run): a shift;
    # at 10 old runs it asks for more controls ((b)), at 50 it does not; two old runs lacking it: no shift
    C["shift_uns_drop"] = ([
        pb("B1", old=lambda k: no_c1("old", k) if k == 10 else jit("old", k), new=lambda k: no_c1("new", k)),
        pb("B2", n_old=50, old=lambda k: no_c1("old", k) if k == 50 else jit("old", k), new=lambda k: no_c1("new", k)),
        pb("B3", old=lambda k: no_c1("old", k) if k in (9, 10) else jit("old", k), new=lambda k: no_c1("new", k)),
    ], {})
    # (b): an element shift (E in every new run and in one old run; nothing else differs or is excused) asks for 10
    # more old runs below 50 clean old runs (10, 20, 40) and not at 50; a jittering file whose new runs are old runs'
    # reports (no element shift) does not ask
    C["shift_uns_mc"] = ([
        pb(b, n_old=n, old=lambda k: COMMON + [E] if k == 7 else jit("old", k), new=lambda k: COMMON + [E])
        for b, n in (("B1", 10), ("B2", 20), ("B3", 40), ("B4", 50))
    ] + [pb("B5", new=lambda k: jit("old", k))], {})
    # (3): counts keep their own line. B1: the silk count 5 in nine old runs, 6 in one and in every new run (each run's
    # sixth silk entry its own): FAIL:shift on the count, no element shift. B2: the count 5 x7, 6, 7, 8 in the old runs
    # (unsettled), 9 in every new run: VOID, no shift (ruling (1) on a single unit)
    S5 = [("silk_over_copper", "s%d" % i) for i in range(5)]

    def b5(arm, k, n_x):
        return [COMMON[0], COMMON[1]] + S5 + [own(arm, k)] + [("silk_over_copper", "u%d-%s-%d" % (i, arm, k))
                                                             for i in range(n_x)]
    C["shift_uns_count"] = ([
        pb("B1", old=lambda k: b5("old", k, 1 if k == 10 else 0), new=lambda k: b5("new", k, 1)),
        pb("B2", old=lambda k: b5("old", k, {8: 1, 9: 2, 10: 3}.get(k, 0)), new=lambda k: b5("new", k, 4)),
    ], {})

    # lines (01:3x): jd/jit.routes, line 2 "J <run>" a text of each run's own (the per-file value unsettled), line 4
    # "B <text>"
    def lf(bid, jt, b, extra=False):
        L = ["PCBR-ROUTES 1", "J " + jt, "A fixed", "B " + b, "C fixed"] + (["D extra"] if extra else []) + ["END"]
        return {"files_extra": {"judge/%s/jit.routes" % bid: ("\n".join(L) + "\n").encode("utf-8")}}

    def lb(bid, n_old=10, old_b=None, new_b=None, new_extra=False):
        old_b = old_b or (lambda k: "x")
        new_b = new_b or (lambda k: "x")
        return B(bid, std(n_old=n_old, old=lambda k: lf(bid, "old-%d" % k, old_b(k)),
                          new=lambda k: lf(bid, "new-%d" % k, new_b(k), new_extra)), seg="prime", state=state(n_old))
    C["shift_uns_lines"] = ([
        lb("B1"),
        lb("B2", old_b=lambda k: "y" if k == 5 else "x", new_b=lambda k: "y"),
        lb("B3", new_b=lambda k: "n%d" % k),
        lb("B4", new_extra=True),
        lb("B5", new_b=lambda k: "z"),
        lb("B6", n_old=50, new_b=lambda k: "z"),
    ], {})
    # D1 (the parent line): the kept PASS parent's prime old runs jitter too (B1), or one of them has E (B2)
    par = {"test": "T-parent", "plan_sha256": "d" * 64, "verdict": "PASS", "platform": "pc",
           "functions": ["router/py/signoff.py:signoff"], "changed_files_sha256": "c" * 64, "t0": "2026-11-10T00:00:00Z",
           "runs": "parent/runs"}

    def ppb(bid, old):
        return B(bid, std(n_new=0, old=lambda k: rep(bid, old(k))), seg="prime")
    C["shift_uns_parent"] = ([
        pb("B1"),
        pb("B2", old=lambda k: COMMON + [E] if k == 7 else jit("old", k), new=lambda k: COMMON + [E]),
    ], {"earlier_tests": [par],
        "_parent": [ppb("B1", lambda k: jit("par", k)), ppb("B2", lambda k: COMMON + [E] if k == 3 else jit("par", k))]})
    # D1 / D3 on the value-set units (an old-arm from-set): the sign-off recompute's DRC report read against prime's old
    # runs (VS_DRC), which jitter; ref_stats.json as in bd111_vs_match (VS_REF), ref.kicad_pcb and stats.json against the
    # reference segment's new runs. B1: the recompute's reports jitter too; B2: every recompute has E, which one prime
    # old run has; B3: no jitter, and ref_stats /drc_errors 8 x7, 9, 10, 11 in prime's old runs, 12 in the recompute.
    # Prime's new run k holds old run k's report (its own line has no element shift)
    sc3 = {"segments": ["signoff"], "boards": ["B1", "B2", "B3"]}
    vs_drc = dict({"mode": "value_set", "arms": ["new"], "files": ["jd/ref/refdrc/drc.json"],
                   "from": {"segment": "prime", "arm": "old"}, "joint": ["drc-count|jd/ref/refdrc/drc.json|"],
                   "source": "router/py/signoff.py:399",
                   "why": "fixture: the recompute's DRC report against prime's old runs (R157)"}, **sc3)
    vs_f2 = dict(VS_FILES, files=["jd/ref/ref.kicad_pcb", "jd/ref/stats.json"], joint=[], **sc3)
    bd_x = copy.deepcopy(BD_KEYS) + [dict(e, **sc3) for e in copy.deepcopy(BD_FILES)] + [
        dict(copy.deepcopy(VS_REF), **sc3), vs_drc, vs_f2]

    def alt_rs(k):
        return {"rs_errors": 8 if k % 2 else 9,
                "rs_by_type": (("error:clearance", 6 if k % 2 else 7), ("warning:silk_over_copper", 2))}

    def vsb(bid, sig_ents, prime_ents, prime_rs=alt_rs, sig_rs=None):
        sn = dict({"jd_ref": "all", "rs_added": True, "rs_errors": 9,
                   "rs_by_type": (("error:clearance", 7), ("warning:silk_over_copper", 2))}, **(sig_rs or {}))
        return [B(bid, std(old=every({"jd_ref": "stats"}), new=lambda k: dict(sn, **rep(bid, sig_ents(k), dru=False)))),
                B(bid, std(old=lambda k: dict(prime_rs(k), **rep(bid, prime_ents(k), dru=False)),
                           new=lambda k: dict({"rs_added": True}, **rep(bid, prime_ents(k), dru=False))), seg="prime"),
                B(bid, std(), seg="reference")]
    fix_rs = {"rs_by_type": (("error:clearance", 6), ("warning:silk_over_copper", 2))}
    C["bd111_vs_shift_uns"] = (
        vsb("B1", lambda k: jit("sig", k), lambda k: jit("pold", k))
        + vsb("B2", lambda k: COMMON + [E], lambda k: COMMON + [E] if k == 7 else jit("pold", k))
        + vsb("B3", lambda k: list(COMMON), lambda k: list(COMMON),
              prime_rs=lambda k: dict(fix_rs, rs_errors={8: 9, 9: 10, 10: 11}.get(k, 8)), sig_rs=dict(fix_rs, rs_errors=12)),
        {"by_design": bd_x})

    # real shapes (fixtures/real: NOISE's kept prime reports of H12 and H10; R143's excerpts): the three reports as old_1-3
    # (each multiset its own: the per-file value unsettled at 3 old runs; the old arm short of its 10); B1 each new run
    # one old run's report, B2 every new run old_3's
    def rb(bid, tag, new):
        return B(bid, std(n_old=3, old=lambda k: {"ref_dru": True, "files_extra": {
            "judge/%s/ref/refdrc/drc.json" % bid: real("%s_prime_refdrc_old_%d.json.gz" % (tag, k))}},
            new=lambda k: {"ref_dru": True, "files_extra": {
                "judge/%s/ref/refdrc/drc.json" % bid: real("%s_prime_refdrc_old_%d.json.gz" % (tag, new(k)))}}), seg="prime")
    C["real_h12_shift_uns"] = ([rb("B1", "h12", lambda k: k), rb("B2", "h12", lambda k: 3)], {})
    C["real_h10_shift_uns"] = ([rb("B1", "h10", lambda k: k)], {})
    return C


def diff_id(changed_files):
    """V9: a diff's id, as q2plan.diff_id: sha256 of the changed files (path, old and new sha256) as sorted JSON"""
    rows = sorted([[x["path"], x["old_sha256"], x["new_sha256"]] for x in changed_files])
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()


# a stand-in with the contract of Q1's function (harness/kpro.py project_text: bytes -> (bytes, n emptied)) for the
# fixtures of the director's 11-16 ruling on 1.11; it empties the list in place and keeps every other byte
KPRO_FX = '''"""fixture stand-in for Q1's function (MERGED 1.2): bytes of a .kicad_pro -> (bytes the function writes, n)"""
import json
import re


def project_text(data):
    obj = json.loads(data.decode("utf-8"))
    lst = ((obj.get("board") or {}).get("design_settings") or {}).get("drc_exclusions")
    if not lst:
        return data, 0
    return re.sub(rb'"drc_exclusions": \\[[^\\]]*\\]', b'"drc_exclusions": []', data, count=1), len(lst)
'''


# ------------------------------------------------------------------------------------------------------------------
# condition 7 (the director 11-18 09:36): the quiet checks before each run, as RUN.json (quiet) and FOREIGN.log hold them

def box_sample(t, load1, ok, foreign=0.12):
    """box/quiet.py's sample (POSIX), as the box's quiet check takes it (q2drive.quiet_gate without argv)"""
    top = [{"pid": 4242, "name": "sshd", "cores": 0.08}]
    if not ok:
        top = [{"pid": 4343, "name": "apt-check", "cores": 0.71}] + top
    return {"t": t, "window_s": 5.002, "platform": "posix", "ok": ok, "broken": [] if ok else ["single"],
            "foreign_sum": foreign if ok else round(foreign + 0.71, 3), "max_single": 0.08 if ok else 0.71,
            "system_cores": None, "load1": load1, "own": 3, "over_half": 0 if ok else 1, "top": top}


def box_quiet(arm, k, load1, mode=None):
    """a run's two checks on the box: one that fails (a foreign process above 0.5 core, a higher load), then the one
    that passes; load1 is the run's start load"""
    t = "2026-11-18T1%d:%02d:%%02dZ" % (0 if arm == "old" else 1, k)
    return {"quiet": [box_sample(t % 0, None if load1 is None else round(load1 + 1.5, 2), False),
                      box_sample(t % 6, load1, True)], "quiet_log": mode}


def pc_block(t, system, ok, own_n=2):
    """q2quiet.ps1's lines for one check: its first line, the busiest foreign processes, our own"""
    head = ("[2026-11-18 %s -07:00] q2 run  free_GB=21.37 commit_headroom_GB=33.05  System(pid 4)_cores=%s  "
            "foreign_sum_cores=0.11 (excl. pid 0, pid 4 and our own %d pids)  max_single=0.07  -> %s" % (
                t, system, own_n, "PASS" if ok else "FAIL"))
    top = [("MsMpEng", 3120, 0.07), ("explorer", 5216, 0.03)]
    lines = [head] + ["    %-40s pid %-7s %s cores" % (n, p, c) for n, p, c in top]
    lines.append("    own: " + ", ".join("python:%d=0.0" % (2000 + i) for i in range(own_n)))
    return "\n".join(lines)


def pc_quiet(arm, k, system, mode=None):
    """a run's two checks on the PC: one that fails (System at 2.4 cores), then the one that passes; System's cores
    are the run's start load. "cut": the passing check names so many processes of our own that the driver keeps only
    the last 2000 characters of its text, so the record holds no whole first line"""
    h_ = 10 if arm == "old" else 11
    own = 160 if mode == "cut" else 2
    return {"quiet": [{"t": "2026-11-18T%02d:%02d:00Z" % (h_ + 7, k), "rc": 1, "out": pc_block("%02d:%02d:00" % (h_, k), 2.4, False)},
                      {"t": "2026-11-18T%02d:%02d:06Z" % (h_ + 7, k), "rc": 0,
                       "out": pc_block("%02d:%02d:06" % (h_, k), system, True, own)}], "quiet_log": mode}


def foreign_log_bytes(style, boards):
    """<case>/FOREIGN.log: per run in start order its checks' lines (the box: each sample a JSON line, phase pre,
    next_start the run's start; the PC: each check's text), then one line of the monitor during the run (JSON, phase
    run, a higher load: never a start sample). A run's quiet_log: "late" writes its last check's line as one written
    after the run started (next_start one more), "dup" writes it twice; "cut" (the PC) writes it whole. On the PC every
    line ends in CRLF and the file starts with a BOM (q2quiet.ps1 makes it: Add-Content -Encoding utf8)"""
    rows = sorted(((start, b, arm, k, var) for b in boards for start, (arm, k, var) in enumerate(b["runs"], 1)),
                  key=lambda x: (x[0], x[1]["id"]))
    out = []
    for start, b, arm, k, var in rows:
        q = var.get("quiet")
        if not q:
            continue
        mode = var.get("quiet_log")
        for i, s in enumerate(q):
            last = i == len(q) - 1
            n = 2 if last and mode == "dup" else 1
            for _ in range(n):
                if "out" in s:
                    out += s["out"].split("\n")
                else:
                    out.append(json.dumps(dict(s, phase="pre", next_start=start + (1 if last and mode == "late" else 0)),
                                          sort_keys=True))
        if style == "pc":
            mon = {"t": "2026-11-18T19:%02d:30Z" % start, "window_s": 5.001, "platform": "win", "ok": True, "broken": [],
                   "foreign_sum": 0.2, "max_single": 0.1, "system_cores": 0.33, "load1": None, "own": 6, "over_half": 0,
                   "top": [{"pid": 3120, "name": "MsMpEng.exe", "cores": 0.1}]}
        else:
            ld = q[-1].get("load1")
            mon = dict(q[-1], t="2026-11-18T12:%02d:30Z" % start, load1=None if ld is None else round(ld + 2.0, 2))
        mon.update(phase="run", seg=b["seg"], board=b["id"], arm=arm, k=k, start=start, traced=False)
        out.append(json.dumps(mon, sort_keys=True))
    if style == "box_deep":
        # R134: one line nested past the JSON parser's recursion limit (json.loads raises RecursionError, not ValueError)
        out.append('{"phase": "pre", "deep": ' + "[" * 50000 + "]" * 50000 + "}")
    eol = "\r\n" if style == "pc" else "\n"
    return (("\ufeff" if style == "pc" else "") + "".join(x + eol for x in out)).encode("utf-8")


def write_case(out, name, boards, extra):
    cdir = os.path.join(out, name)
    os.makedirs(cdir)
    extra = dict(extra)
    code = extra.pop("_code", {})
    parent = extra.pop("_parent", None)
    flog = extra.pop("_foreign_log", None)
    traced = extra.pop("_traced", None)
    plan = plan_for(name, boards, extra)
    pbytes = (json.dumps(plan, indent=1) + "\n").encode("utf-8")
    with open(os.path.join(cdir, "plan.json"), "wb") as f:
        f.write(pbytes)
    psha = hashlib.sha256(pbytes).hexdigest()
    arm_code = {a["name"]: a["code"] for a in plan["arms"]}
    written = []
    for rel, text in sorted(code.items()):      # code-tree files a plan names (the by-design function)
        p = os.path.join(cdir, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(text.encode("utf-8"))
        written.append(p)
    for b in boards:
        bdir = os.path.join(cdir, "runs", b["seg"], b["id"])
        os.makedirs(os.path.join(bdir, "runs"))
        if b.get("state"):
            with open(os.path.join(bdir, "STATE.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(b["state"], f, indent=1)
        for start, (arm, k, var) in enumerate(b["runs"], 1):
            P = dict(copy.deepcopy(BASE))
            P.update(copy.deepcopy(var))
            files = run_files(name, b["seg"], b["id"], arm, k, P)
            rj = json.loads(files["RUN.json"].decode("utf-8"))
            rj["start"] = start
            # the plan the run was made under (Y8): its sha256, the platform and the arm's code commit
            rj["plan_sha256"] = P["rec_plan_sha"] or psha
            rj["platform"] = P["rec_platform"] or plan["platform"]
            rj["commit"] = plan["commits"][arm_code.get(arm, "new")]
            files["RUN.json"] = (json.dumps(rj, indent=1) + "\n").encode("utf-8")
            rdir = os.path.join(bdir, "runs", "%s_%d" % (arm, k))
            for rel, data in files.items():
                p = os.path.join(rdir, *rel.split("/"))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(data)
                written.append(p)
    # q2bd (2.1.4; the coordinator 20:0x item 4): hunk i's traced run <seg>/<board>/traced/hunk_<i>, a new run whose
    # trace.json (q2trace.py's form) lists the executed lines of router/py/signoff.py
    for i, (sg, bid, tl) in sorted((traced or {}).items()):
        P = dict(copy.deepcopy(BASE))
        files = run_files(name, sg, bid, "new", 0, P)
        rj = json.loads(files["RUN.json"].decode("utf-8"))
        rj.update(start=0, plan_sha256=psha, platform=plan["platform"], commit=plan["commits"]["new"], traced=i)
        files["RUN.json"] = (json.dumps(rj, indent=1) + "\n").encode("utf-8")
        files["trace.json"] = (json.dumps({"format": "q2-trace/1", "files": {"router/py/signoff.py": list(tl)},
                                           "script": "/fix/code/new/router/py/signoff.py"}, indent=1) + "\n").encode("utf-8")
        for rel, data in files.items():
            p = os.path.join(cdir, "runs", sg, bid, "traced", "hunk_%d" % i, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
            written.append(p)
    if flog == "dir":
        # R134: a folder named FOREIGN.log, which cannot be opened as the log
        q = os.path.join(cdir, "FOREIGN.log", "README.txt")
        os.makedirs(os.path.dirname(q))
        with open(q, "wb") as f:
            f.write(b"FOREIGN.log is a folder here: it cannot be read as the log (R134)\n")
        written.append(q)
    elif flog:
        p = os.path.join(cdir, "FOREIGN.log")
        with open(p, "wb") as f:
            f.write(foreign_log_bytes(flog, boards))
        written.append(p)
    # V6 (2.3.5): an earlier PASS test's kept runs (its own plan, sha256 'p' x 64, old commit '0' x 40), under
    # <case>/parent/runs, the path the plan's earlier_tests entry names relative to the test's output folder
    for b in parent or []:
        bdir = os.path.join(cdir, "parent", "runs", b["seg"], b["id"], "runs")
        for start, (arm, k, var) in enumerate(b["runs"], 1):
            P = dict(copy.deepcopy(BASE))
            P.update(copy.deepcopy(var))
            files = run_files(name + "_parent", b["seg"], b["id"], arm, k, P)
            rj = json.loads(files["RUN.json"].decode("utf-8"))
            rj.update(start=start, plan_sha256="d" * 64, platform=plan["platform"], commit="0" * 40)
            files["RUN.json"] = (json.dumps(rj, indent=1) + "\n").encode("utf-8")
            for rel, data in files.items():
                p = os.path.join(bdir, "%s_%d" % (arm, k), *rel.split("/"))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(data)
                written.append(p)
    return written


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    out = os.path.abspath(argv[1])
    if os.path.exists(out):
        raise SystemExit("exists: %s" % out)
    os.makedirs(out)
    allw = []
    only = argv[argv.index("--only") + 1].split(",") if "--only" in argv else None
    for name, (boards, extra) in sorted(cases().items()):
        if only and name not in only:
            continue
        allw += write_case(out, name, boards, extra)
    if "--manifest" in argv:
        man = {}
        for root, _, fs in os.walk(out):
            for fn in fs:
                p = os.path.join(root, fn)
                with open(p, "rb") as f:
                    man[os.path.relpath(p, out).replace(os.sep, "/")] = hashlib.sha256(f.read()).hexdigest()
        tree = hashlib.sha256("".join("%s %s\n" % kv for kv in sorted(man.items())).encode()).hexdigest()
        with open(argv[argv.index("--manifest") + 1], "w", encoding="utf-8", newline="\n") as f:
            json.dump({"files": len(man), "tree_sha256": tree}, f, indent=1)
            f.write("\n")
        print("files %d tree_sha256 %s" % (len(man), tree))
    print("cases %d, files %d, in %s" % (len(cases()), len(allw), out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
