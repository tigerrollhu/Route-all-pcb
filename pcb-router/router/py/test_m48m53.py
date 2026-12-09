"""AUDIT_MERGED M48 / M53, router side: bench.evaluate_row, bench.augment and bench.fab_floor's build 2, against
test_fixtures/m48m53/expected.json (written before the code). Interface: the judge repo's design/JUDGE_FIX_BUILD_LOG.md
"M48/M53 interface for K" (master d1abaf1); final JUDGE_MERGED 1.4, 1.5, 1.8, 1.11, 2.4.

Runs in a combined tree (judge repo tools/combo_tree.py: this router/py beside the judge harness/, tools/, box/). No
KiCad and no pcbr process: evaluate.fab_floor_check and bench.fab_floor are replaced by stand-ins.

  venv python -B -I <combo>/router/py/test_m48m53.py
"""
import copy
import hashlib
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="m48m53_")
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
os.environ.pop("PCB_JENV", None)
import bench  # noqa: E402
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(HERE)), "harness"))   # the combo tree's harness
import evaluate  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "test_fixtures", "m48m53", "expected.json"), encoding="utf-8"))
RES = []
FAB = ("fab_floor_width", "fab_floor_clearance", "impedance_neck", "pair_neck_mismatch")
KEYS = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
        "ref_drc_route_by_type", "ref_drc_capped_types", "wl_ref_trim_kicad_mm")


def case(name, got, want):
    RES.append((name, got == want, got, want))


def wjson(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


S1 = {"vias_ref": 12, "wl_ref_mm": 120.0, "wl_ref_trim_mm": 101.0, "wl_ref_trim_src": "pcbr-opt-human",
      "ref_unconnected": 0, "ref_drc_by_type": {"error:clearance": 2}, "ref_drc_route_by_type": {"error:clearance": 2},
      "ref_drc_capped_types": []}
ZERO = {t: 0 for t in FAB}
BASE = dict(S1, id="x", unconnected=0, vias=10, wl_exact_mm=100.0, time_s=10.0,
            drc_by_type={"error:clearance": 2}, drc_route_by_type={"error:clearance": 2},
            fab_floor_by_type=dict(ZERO), fab_floor={"fab_floor_version": 7},
            router_contract_by_type={"via_below_class": 0, "via_in_pad": 0}, router_contract_checked=True)
K1 = dict(BASE, wl_ref_trim_kicad_mm=100.9)   # a pinned row: the pin's KiCad length beside the pcbr one


def unstable(row, **s2):
    """the row of a board marked "reference unstable": ref2_* = the row's own values changed by s2; fab build 2"""
    r = dict(row, ref_marks=["reference unstable"])
    r.update({"ref2_" + k: copy.deepcopy(row.get(k)) for k in KEYS})
    r.update({"ref2_" + k: v for k, v in s2.items()})
    r["fab_floor_build2"] = {"fab_floor_version": 7}
    r["fab_floor_by_type_build2"] = dict(ZERO)
    return r


def own_set(row):
    return {k: copy.deepcopy(row[k]) for k in KEYS if k in row}


E06 = unstable(K1, wl_ref_trim_mm=99.0, wl_ref_trim_kicad_mm=99.0)
E07 = unstable(K1, ref_drc_by_type={"error:clearance": 1}, ref_drc_route_by_type={"error:clearance": 1})
E08 = unstable(K1)
E08["fab_floor_by_type_build2"] = dict(ZERO, fab_floor_width=1)
E09 = unstable(K1)
del E09["fab_floor_build2"], E09["fab_floor_by_type_build2"]
E10 = unstable(K1)
E11 = unstable(K1)
E11["ref_register_sets"] = [dict(own_set(K1), vias_ref=9)]
E12 = dict(BASE, ref_register_sets=[dict(own_set(BASE), ref_drc_by_type={"error:clearance": 1},
                                         ref_drc_route_by_type={"error:clearance": 1})])
ROWS = {
    "E01 stable row, no wl_ref_trim_kicad_mm key (a dev or old row): C3 as today": dict(BASE),
    "E02 M53: KiCad length 99.5 below the pcbr length decides C3": dict(BASE, wl_ref_trim_kicad_mm=99.5),
    "E03 M53: KiCad length 102.0 above: the pcbr length 101.0 decides": dict(BASE, wl_ref_trim_kicad_mm=102.0),
    "E04 M53: the KiCad key present and null: no like-for-like length, C3 not checked": dict(BASE, wl_ref_trim_kicad_mm=None),
    "E05 M53: compared as printed (ours 100.00004 against KiCad 100.0)": dict(BASE, wl_exact_mm=100.00004,
                                                                               wl_ref_trim_kicad_mm=100.0),
    "E06 M48: unstable, the second build's trimmed length 99.0 fails C3 that build 1 passes": E06,
    "E07 M48: unstable, the second build's clearance count 1 fails C2": E07,
    "E08 M48: build 2's fab_floor_width 1 fails C2": E08,
    "E09 M48: second build's values, no fab_floor_by_type_build2: C2 fails as fab_floor_check_error": E09,
    "E10 M48: both builds pass: C2, C3 and all4 hold": E10,
    "E11 M45 register set with vias_ref 9 decides C3, stricter than both builds": E11,
    "E12 register set with the human's clearance count 1 decides C2 (build 1's fab output beside it)": E12,
    "E13 reference unstable, one build: no C2 and no C3": dict(BASE, ref_marks=["reference unstable, one build"]),
    "E14 K reading: marked reference unstable with no ref2_* on the row: C2 and C3 not checked":
        dict(BASE, ref_marks=["reference unstable"]),
}
EV = {}
for name, row in ROWS.items():
    try:
        e = bench.evaluate_row(copy.deepcopy(row))
    except Exception as ex:  # noqa: BLE001
        e = {"_raised": repr(ex)}
    EV[name] = e
    w = EXP["evaluate_row"][name]
    case("evaluate_row " + name, {k: e.get(k) for k in w}, w)


def by_set(name, key):
    return [s.get(key) for s in (EV[name].get("by_set") or [])]


B = EXP["by_set"]
case("by_set E06 c3_wl", by_set("E06 M48: unstable, the second build's trimmed length 99.0 fails C3 that build 1 passes",
                                "c3_wl"), B["E06 by_set c3_wl in set order"])
case("by_set E07 c2", by_set("E07 M48: unstable, the second build's clearance count 1 fails C2", "c2"),
     B["E07 by_set c2 in set order"])
case("by_set E11 c3_vias", by_set("E11 M45 register set with vias_ref 9 decides C3, stricter than both builds", "c3_vias"),
     B["E11 by_set c3_vias in set order"])


def alone_rows(r):
    """valid 5.5b's black box: the row with one value set at a time (build 1; build 2 with its fab output; each register
    set with build 1's fab output); none carries ref2_*, *_build2, ref_register_sets or ref_marks"""
    one = {k: v for k, v in r.items() if not k.startswith("ref2_") and not k.endswith("_build2")
           and k not in ("ref_register_sets", "ref_marks")}
    out = [one]
    if any(k.startswith("ref2_") for k in r):
        two = dict(one)
        two.update({k[5:]: v for k, v in r.items() if k.startswith("ref2_")})
        two["fab_floor"], two["fab_floor_by_type"] = r.get("fab_floor_build2"), r.get("fab_floor_by_type_build2")
        out.append(two)
    for s in r.get("ref_register_sets") or []:
        x = {k: v for k, v in one.items() if k not in KEYS}
        x.update(s)
        out.append(x)
    return out


bb = True
for name in [n for n in ROWS if n[:3] in ("E06", "E07", "E08", "E09", "E10", "E11", "E12")]:
    e = EV[name]
    es = [bench.evaluate_row(copy.deepcopy(x)) for x in alone_rows(ROWS[name])]
    for k in ("c2", "c3", "all4"):
        if e.get(k) is not all(bool(x.get(k)) for x in es) or len(es) < 2:
            bb = False
            print("black box %s %s: row %r, alone %r" % (name[:3], k, e.get(k), [x.get(k) for x in es]))
case("black box E06-E12", bb, EXP["black_box"]["E06-E12: c2, c3 and all4 on the row = the AND of evaluate_row on each "
                                               "set alone (valid 5.5b's form)"])

# ---- bench.augment with a seal (a pinned judge dir), bench.fab_floor replaced
SEALED = ("wl_ref_trim_kicad_mm", "ref_register_sets", "ref_marks", "pin_confirm_seq")


def pinned_wd(name, seal_extra):
    wd = os.path.join(TMP, name, "boards", "b1")
    jd = os.path.join(TMP, name, "judge", "b1")
    wjson(os.path.join(wd, "row.json"), {})
    with open(os.path.join(wd, "out.kicad_pcb"), "w") as f:
        f.write("(kicad_pcb)\n")
    if seal_extra is not None:
        wjson(os.path.join(jd, "ingest_report.json"), {"b": 1})
        wjson(os.path.join(jd, "via_in_pad_decl.json"), {"fp_field": [], "board_setup": False})
        seal = {"pin_id": "PX", "manifest_sha256": "0" * 64, "board": "b1",
                "files": {"ingest_report.json": sha(os.path.join(jd, "ingest_report.json")),
                          "via_in_pad_decl.json": sha(os.path.join(jd, "via_in_pad_decl.json"))}}
        seal.update(seal_extra)
        wjson(os.path.join(jd, "PIN.json"), seal)
    else:
        os.makedirs(jd, exist_ok=True)
    return wd


CALLS = []


def fake_fab_floor(row, wd, outdir=None, lock=True, build=1, fail2=False):
    CALLS.append(build)
    if build == 2:
        if fail2:
            raise RuntimeError("fx build 2")
        return {"fab_floor_build2": {"fab_floor_version": 7, "build": 2}, "fab_floor_by_type_build2": dict(ZERO)}
    return {"fab_floor_by_type": dict(ZERO), "fab_floor": {"fab_floor_version": 7},
            "router_contract_by_type": {"via_below_class": 0, "via_in_pad": 0}, "router_contract_checked": True}


J1 = dict(S1, wl_ref_trim_kicad_mm=100.9)
J2 = dict(J1, wl_ref_trim_mm=99.0, wl_ref_trim_kicad_mm=99.1)
SEAL_U = {"judged": J1, "ref2": {"ref2_" + k: J2[k] for k in KEYS}, "marks": ["reference unstable"],
          "register_sets": [{"vias_ref": 9}], "pin_confirm_seq": 3}
SEAL_O = {"judged": J2, "ref2": {}, "marks": ["reference unstable, one build"], "register_sets": [], "pin_confirm_seq": 3}
SEAL_S = {"judged": J1, "ref2": {}, "marks": [], "register_sets": [], "pin_confirm_seq": 3}
real_ff = bench.fab_floor
A = EXP["augment"]


def run_augment(name, seal_extra, fail2=False):
    del CALLS[:]
    wd = pinned_wd(name, seal_extra)
    row = {k: copy.deepcopy(v) for k, v in BASE.items() if not k.startswith("fab_floor") and not k.startswith("router_contract")}
    bench.fab_floor = lambda r, w, outdir=None, lock=True, build=1: fake_fab_floor(r, w, outdir, lock, build, fail2)
    try:
        bench.augment(row, wd)
        err = None
    except Exception as ex:  # noqa: BLE001
        err = repr(ex)
    finally:
        bench.fab_floor = real_ff
    if err:
        print("augment %s raised %s" % (name, err))
    return row, list(CALLS)


row, calls = run_augment("a1", SEAL_U)
w = A["A1 unstable seal: the row fields from the seal"]
case("augment A1 unstable seal: row fields", {k: row.get(k) for k in w}, w)
w = A["A2 unstable seal: fab_floor runs for build 1 and build 2, two steps"]
case("augment A2 unstable seal: two fab_floor runs", {"builds": calls, "fab_floor_build2": row.get("fab_floor_build2"),
                                                      "fab_floor_by_type_build2": row.get("fab_floor_by_type_build2")}, w)
row, calls = run_augment("a3", SEAL_O)
case("augment A3 one-build seal", {"builds": calls, "ref2": sorted(k for k in row if k.startswith("ref2_")),
                                   "ref_marks": row.get("ref_marks")},
     A["A3 one-build seal: fab_floor runs once, no ref2_*"])
row, calls = run_augment("a4", SEAL_S)
case("augment A4 stable seal", {"builds": calls, "ref2": sorted(k for k in row if k.startswith("ref2_")),
                                "ref_register_sets": row.get("ref_register_sets")},
     A["A4 stable seal: fab_floor runs once, no ref2_*, ref_register_sets []"])
row, calls = run_augment("a5", SEAL_U, fail2=True)
case("augment A5 build 2 fails", {"builds": calls, "fab_floor_build2_error": row.get("fab_floor_build2_error"),
                                  "fail_bench_process": (row.get("fail_bench") or {}).get("process"),
                                  "has_fab_floor_by_type": isinstance(row.get("fab_floor_by_type"), dict),
                                  "c2_drc_clean": row.get("c2_drc_clean")},
     A["A5 build 2 fails: fab_floor_build2_error set, fail_bench a bench failure, build 1's output kept"])
row, calls = run_augment("a6", None)
case("augment A6 unpinned", {"builds": calls, "written": sorted(k for k in row if k in SEALED or k.startswith("ref2_"))},
     A["A6 unpinned work dir: none of the seal fields written"])

# ---- bench.fab_floor build 2, evaluate.fab_floor_check replaced
F = EXP["fab_floor_build2"]
seen = []


def fake_check(routed, judge_report, workdir, **kw):
    seen.append({"report": os.path.basename(judge_report), "step": kw.get("step", "fab_floor"),
                 "out": os.path.basename(workdir)})
    return {"by_type": dict(ZERO), "fab_floor_version": 7, "router_contract": {"via_below_class": 0, "via_in_pad": 0}}


real_chk = evaluate.fab_floor_check
evaluate.fab_floor_check = fake_check
try:
    wd = pinned_wd("f1", {})
    jd = os.path.join(TMP, "f1", "judge", "b1")
    wjson(os.path.join(jd, "ingest_report.build2.json"), {"b": 2})
    seal = json.load(open(os.path.join(jd, "PIN.json"), encoding="utf-8"))
    seal["files"]["ingest_report.build2.json"] = sha(os.path.join(jd, "ingest_report.build2.json"))
    wjson(os.path.join(jd, "PIN.json"), seal)
    try:
        out = bench.fab_floor({"id": "b1"}, wd, build=2)
        got = dict(seen[-1], keys=sorted(out)) if seen else None
    except Exception as ex:  # noqa: BLE001
        got = repr(ex)
    case("fab_floor F1 build 2", got, F["F1 build 2: report ingest_report.build2.json, step fab_floor.build2, out <judge dir>/fab_floor_build2, two keys"])
    del seen[:]
    bench.fab_floor({"id": "b1"}, wd)
    case("fab_floor F2 build 1", seen[-1] if seen else None,
         F["F2 build 1: report ingest_report.json, step fab_floor, out <judge dir>/fab_floor"])
    wd3 = pinned_wd("f3", {})
    try:
        bench.fab_floor({"id": "b1"}, wd3, build=2)
        raised = False
    except TypeError:
        raised = None
    except Exception:  # noqa: BLE001
        raised = True
    case("fab_floor F3 build 2 with no build2 report raises", raised, F["F3 build 2 with no pinned build2 report raises"])
finally:
    evaluate.fab_floor_check = real_chk

bad = [x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("TEST_M48M53 %s: %d cases, %d failed (tmp %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), TMP))
sys.exit(1 if bad else 0)
