"""FX-KPRO: harness/kpro.py (MERGED.md Q1 1.2, 1.5, 1.8), evaluate.strict_project (1.3) and run_freerouting.copy_project
(1.3's stored-reference sha256) against expected.json, written before the code. Judge fixture; no KiCad process.

  venv python -B -I tools/fixtures/kpro/run_fx.py      exit 0 PASS, 1 FAIL
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "harness"))
RESULTS = []


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def rb(p):
    with open(p, "rb") as f:
        return f.read()


def main():
    import kpro
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    tmp = tempfile.mkdtemp(prefix="fxkpro_")
    try:
        for name, c in exp["write_project"].items():
            dst = os.path.join(tmp, "out.kicad_pro")
            n = kpro.write_project(os.path.join(HERE, c["src"]), dst)
            case(name + ": bytes", rb(dst) == rb(os.path.join(HERE, c["want_bytes_of"])), True)
            case(name + ": n", n, c["n"])
            src_text, _ = kpro.project_text(rb(os.path.join(HERE, c["src"])))
            case(name + ": project_text agrees", src_text == rb(dst), True)
        dst = os.path.join(tmp, "stale.kicad_pro")
        open(dst, "wb").write(b"{}")
        r = kpro.write_project(os.path.join(HERE, "missing.kicad_pro"), dst)
        case("K5 no source: dst removed, returns None", r is None and not os.path.exists(dst),
             exp["K5 no source: dst removed, returns None"])
        try:
            kpro.project_text(b"{ not json")
            raised = False
        except ValueError:
            raised = True
        case("K6 unreadable JSON raises ValueError", raised, exp["K6 unreadable JSON raises ValueError"])
        src = os.path.join(HERE, "k_rules.kicad_dru")
        h0 = hashlib.sha256(rb(src)).hexdigest()
        dd = os.path.join(tmp, "bare.kicad_dru")
        ok = kpro.copy_rule_file(src, dd)
        case("D1 copy is byte-equal, source untouched",
             ok is True and rb(dd) == rb(src) and hashlib.sha256(rb(src)).hexdigest() == h0,
             exp["rule_file"]["D1 copy is byte-equal, source untouched"])
        ok = kpro.copy_rule_file(os.path.join(HERE, "missing.kicad_dru"), dd)
        case("D2 no source: dst removed, returns False", ok is False and not os.path.exists(dd),
             exp["rule_file"]["D2 no source: dst removed, returns False"])
        ok = kpro.copy_rule_file(os.path.join(HERE, "missing.kicad_dru"), dd)
        case("D3 no source, no dst: returns False", ok is False and not os.path.exists(dd),
             exp["rule_file"]["D3 no source, no dst: returns False"])
        for f, want in exp["exclusions"].items():
            case("exclusions %s" % f, kpro.exclusions(os.path.join(HERE, f)), want)
        import evaluate
        s = exp["strict_project"]
        dst = os.path.join(tmp, "strict.kicad_pro")
        before = evaluate.strict_project(os.path.join(HERE, s["src"]), dst)
        case("strict_project before", before, s["before"])
        want = json.loads(rb(os.path.join(HERE, "k3_two.expected.kicad_pro")).decode("utf-8"))
        for t in evaluate.STRICT_TYPES:
            want["board"]["design_settings"]["rule_severities"][t] = "error"
        case("strict_project json", json.loads(rb(dst).decode("utf-8")), want)
        import run_freerouting as RF
        c = exp["run_freerouting_copy_project"]
        od = os.path.join(tmp, "orig")
        os.makedirs(od)
        shutil.copyfile(os.path.join(HERE, c["src_stem"] + ".kicad_pro"), os.path.join(od, "b.kicad_pro"))
        open(os.path.join(od, "b.kicad_pcb"), "w").write("(kicad_pcb)")
        wd = os.path.join(tmp, "wd")
        os.makedirs(wd)
        open(os.path.join(wd, "ref.kicad_dru"), "w").write("stale")
        sha = RF.copy_project(os.path.join(od, "b.kicad_pcb"), wd, "ref")
        case("run_freerouting ref.kicad_pro bytes", rb(os.path.join(wd, "ref.kicad_pro")) ==
             rb(os.path.join(HERE, c["ref_pro_bytes_of"])), True)
        case("run_freerouting returns the sha256", sha, hashlib.sha256(rb(os.path.join(HERE, c["returns_sha256_of"]))).hexdigest())
        case("run_freerouting stale ref.kicad_dru removed", os.path.exists(os.path.join(wd, "ref.kicad_dru")), c["ref_dru_present"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-KPRO %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-KPRO FAIL: %r" % (ex,))
        sys.exit(1)
