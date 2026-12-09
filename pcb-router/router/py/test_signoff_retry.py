"""Unit tests of what is left in signoff.py of 83cada5's apply retry after the crash-retry phase A (judge repo
design/CRASH_RETRY_FABLE.md 1.1: signoff.py loses APPLY_TRIES and _kpy_apply; pcb-family/judge_freeze/JUDGE_MERGED.md
2.1 / 2.6: every KiCad run of signoff.py is a step of py/kicad_step.py, so _kpy goes too). Pure Python: no process
starts.

  venv python -I test_signoff_retry.py [py dir]

Moved: 83cada5's cases 1-7 and 10 (the apply's retry, its row fields apply_tries / apply_rcs / apply_attempts) are
test_kicad_step.py (the helper) and test_signoff_kicad.py (the sign-off's records, against 83cada5's signoff.py), with
expected outputs committed before the code. 83cada5's _kpy checks (the M3 zone export and power apply) are gone with
_kpy; test_signoff_kicad.py's m3_zone_export checks the zone export's helper call. Kept here: the in-process test hook
PCBR_TEST_APPLY_SEGV (MERGED.md Q2 2.5.5's forced-crash arm uses it) and the source check of the KiCad calls.
Not covered here: kicad_apply itself (it needs pcbnew; the hook's place is checked as source text) and the real
self-SIGSEGV (faked; test_signoff_kicad.py makes it for real in a child process)."""
import os
import re
import signal
import sys
import tempfile

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
PY = ARGS[0] if ARGS else os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
import signoff  # noqa: E402
import kicad_step  # noqa: E402
kicad_step.USER_CFG_WIN = False   # the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests: test_kicad_step's case user_config runs it on a fake folder; never the user's own

FAIL = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


tmp = tempfile.mkdtemp(prefix="sotest_")

# 1. every KiCad python run of signoff.py is a kicad_step step, with KiCad's python as argv[0]
src = open(signoff.__file__, encoding="utf-8").read()
kcalls = [ln.strip() for ln in src.splitlines() if 'os.path.abspath(__file__), "--kicad-' in ln]   # the KiCad calls
check("four KiCad calls, each kicad_step.run(<step>, [KICAD_PY, ...]): apply, zone_export (2), apply_nofill",
      len(kcalls) == 4 and all("kicad_step.run(" in x and "[KICAD_PY, os.path.abspath(__file__)" in x for x in kcalls)
      and sorted(re.findall(r'kicad_step\.run\("(\w+)"', src)) == ["apply", "apply_nofill", "zone_export", "zone_export"])
check("no _kpy, _kpy_run, _kpy_apply or APPLY_TRIES left",
      not any(n in src for n in ("_kpy(", "_kpy_run(", "_kpy_apply", "APPLY_TRIES")))

# 2. the test hook: no effect unless PCBR_TEST_APPLY_SEGV is set; set, it kills once per marker file
kills = []
real_kill = os.kill
os.kill = lambda pid, sig: kills.append((pid, sig))
try:
    os.environ.pop(signoff.TEST_SEGV_ENV, None)
    signoff._test_segv_once()
    check("hook unset: no kill", kills == [])
    os.environ[signoff.TEST_SEGV_ENV] = ""
    signoff._test_segv_once()
    check("hook empty: no kill", kills == [])
    marker = os.path.join(tmp, "segv.marker")
    os.environ[signoff.TEST_SEGV_ENV] = marker
    signoff._test_segv_once()
    check("hook set: SIGSEGV to itself, marker written", kills == [(os.getpid(), signal.SIGSEGV)] and os.path.exists(marker))
    signoff._test_segv_once()
    check("hook set, marker there: no second kill", len(kills) == 1)
finally:
    os.kill = real_kill
    os.environ.pop(signoff.TEST_SEGV_ENV, None)
check("hook: called once, only on the fill path of kicad_apply",
      sum(1 for ln in src.splitlines() if ln.strip() == "_test_segv_once()") == 1
      and "    if fill:\n        _test_segv_once()\n    zones = " in src)

print("temp files (a few KB, left in place): %s" % tmp)
print("FAILED: %s" % FAIL if FAIL else "all ok")
sys.exit(1 if FAIL else 0)
