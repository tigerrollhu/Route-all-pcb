"""run_tests.py (s5prof builder, 11-16): the plan script's fixtures (design/S5_ROUTE_A_FABLE.md 8.2), each with its
expected output written before chkprof_plan.py.

  python -I run_tests.py            all cases under tests/plan and tests/reduce

tests/plan/<case>/REDUCED.json      `chkprof_plan.py plan --in REDUCED.json --out <tmp>`
tests/reduce/<case>/P.json          `chkprof_plan.py all --p P.json --out <tmp>` (reduce, then plan)
<case>/expected.json                line: the last `S5F_PLAN ` line of stdout; exit: the exit code; parts_key: whether
                                    PLAN.json has a `parts` key; reduced (reduce cases): values REDUCED.json must hold
                                    (numbers to 1e-9, others equal; keys not named are not compared).
Last stdout line: `S5P_TESTS PASS <n>/<n>` or `S5P_TESTS FAIL <k>/<n>`; exit 0 only on PASS.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PLAN = os.path.join(HERE, "chkprof_plan.py")


def jl(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def plan_line(out):
    ls = [x.strip() for x in out.splitlines() if x.startswith("S5F_PLAN ")]
    return ls[-1] if ls else None


def run(args):
    p = subprocess.run([sys.executable, "-I", PLAN] + args, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def same(exp, got, path, errs):
    """exp's keys must be in got with equal values (numbers to 1e-9)."""
    if isinstance(exp, dict):
        if not isinstance(got, dict):
            errs.append("%s: expected an object, got %r" % (path, got))
            return
        for k, v in exp.items():
            if k not in got:
                errs.append("%s.%s: missing" % (path, k))
            else:
                same(v, got[k], "%s.%s" % (path, k), errs)
    elif isinstance(exp, bool) or exp is None or isinstance(exp, str):
        if exp != got:
            errs.append("%s: expected %r, got %r" % (path, exp, got))
    elif isinstance(exp, (int, float)):
        if isinstance(got, bool) or not isinstance(got, (int, float)) or abs(exp - got) > 1e-9:
            errs.append("%s: expected %r, got %r" % (path, exp, got))
    else:
        if exp != got:
            errs.append("%s: expected %r, got %r" % (path, exp, got))


def check(case, exp, rc, out, err, outdir):
    errs = []
    line = plan_line(out)
    if line != exp["line"]:
        errs.append("line: expected %r, got %r" % (exp["line"], line))
    if rc != exp["exit"]:
        errs.append("exit: expected %d, got %d" % (exp["exit"], rc))
    pj = os.path.join(outdir, "PLAN.json")
    if not os.path.exists(pj):
        errs.append("no PLAN.json")
    else:
        has = "parts" in jl(pj)
        if has != exp["parts_key"]:
            errs.append("PLAN.json parts key: expected %s, got %s" % (exp["parts_key"], has))
    if "reduced" in exp:
        rj = os.path.join(outdir, "REDUCED.json")
        if not os.path.exists(rj):
            errs.append("no REDUCED.json")
        else:
            same(exp["reduced"], jl(rj), "REDUCED", errs)
    if errs and err.strip():
        errs.append("stderr: " + err.strip()[-800:])
    return errs


def main():
    cases = []
    for kind in ("plan", "reduce"):
        d = os.path.join(HERE, "tests", kind)
        for c in sorted(os.listdir(d)):
            if os.path.isdir(os.path.join(d, c)):
                cases.append((kind, c, os.path.join(d, c)))
    bad = 0
    root = tempfile.mkdtemp(prefix="s5p_tests_")  # kept: the harness deletes nothing
    for kind, c, d in cases:
        exp = jl(os.path.join(d, "expected.json"))
        outdir = os.path.join(root, "%s_%s" % (kind, c))
        if kind == "plan":
            rc, out, err = run(["plan", "--in", os.path.join(d, "REDUCED.json"), "--out", outdir])
        else:
            rc, out, err = run(["all", "--p", os.path.join(d, "P.json"), "--out", outdir])
        errs = check(c, exp, rc, out, err, outdir)
        print("%-6s %-3s %s  %s" % (kind, c, "PASS" if not errs else "FAIL", plan_line(out)))
        for e in errs:
            print("        " + e)
        bad += bool(errs)
    print("outputs in %s" % root)
    n = len(cases)
    print("S5P_TESTS %s %d/%d" % ("PASS" if not bad else "FAIL", n - bad if not bad else bad, n))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
