"""F1 judge fixture as a test (design\\FABFLOOR_LEAKWL_FABLE.md section 1): fab_floor's clearance count on the
synthetic boards of tools\\f1_fixture against section 1's lines. Judge fixture; not a reading of any arm.

It joins the judge's tests once F1 has passed on the box. Skipped without KiCad (harness kicad_env.py's kicad-cli and
KiCad python missing) or with F1_SKIP=1; the skip check starts no process.

  pytest tools/f1_fixture/test_f1_fab_floor.py          (pytest, where installed)
  venv python -I tools/f1_fixture/test_f1_fab_floor.py  (plain: exit 0 pass or skip, 1 fail)

It runs f1_run.run on this judge tree (the repo root: harness/, tools/, router/py) for groups d75 and dunset (24
cases + 6 controls; the x100 info group is not a line) into a temporary dir, and asserts: the geometry is confirmed
by KiCad (probe actual within 50 nm of the intended gap, on the intended pair), and fab_floor_clearance is 0 at 100
and 400 nm, 1 at 600 and 1000 nm, 0 at the controls. Minutes of KiCad (one kicad-cli DRC and two KiCad python runs
per case)."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))  # tools/f1_fixture -> the judge repo root
sys.path.insert(0, HERE)
import f1_run  # noqa: E402


def skip_reason():
    if os.environ.get("F1_SKIP") == "1":
        return "F1_SKIP=1"
    return f1_run.kicad_missing(ROOT)


try:
    import pytest
    pytestmark = pytest.mark.skipif(skip_reason() is not None, reason="F1 needs KiCad: %s" % skip_reason())
except ImportError:  # plain run (no pytest in the venv)
    pytest = None


def check(s):
    rows = [r for r in s["rows"] if r["line"] in ("section 1", "control")]
    assert len(rows) == 30, "expected 24 cases + 6 controls, ran %d" % len(rows)
    geo = [r["case"] for r in rows if not r["geometry_ok"]]
    assert not geo, "KiCad did not confirm the fixture geometry: %s" % geo
    bad = ["%s: fab_floor_clearance %s, line %s" % (r["case"], r["fab_floor_clearance"], r["expected"])
           for r in rows if r["fab_floor_clearance"] != r["expected"]]
    assert not bad, "section 1's lines fail: %s" % "; ".join(bad)
    for r in rows:  # the lines themselves, from the deficits (not from cases.json)
        assert r["fab_floor_clearance"] == (1 if r["deficit_nm"] >= 600 else 0), r["case"]
    assert s["verdict"] == "PASS", s["why"]


def run_lines(out):
    """f1_run on this tree, groups d75 and dunset, into <out>/f1 (kept for reading)."""
    return f1_run.run(ROOT, HERE, os.path.join(out, "f1"), groups=["d75", "dunset"])


def test_f1_lines(tmp_path):
    check(run_lines(str(tmp_path)))


if __name__ == "__main__":
    why = skip_reason()
    if why:
        print("SKIP: F1 needs KiCad: %s" % why)
        sys.exit(0)
    out = tempfile.mkdtemp(prefix="f1_test_")
    try:
        check(run_lines(out))
    except (AssertionError, f1_run.Stop) as ex:
        print("FAIL: %s (outputs in %s)" % (ex, out))
        sys.exit(1)
    print("PASS: F1 (fab_floor_clearance on section 1's lines, 24 cases + 6 controls; outputs in %s)" % out)
    sys.exit(0)
