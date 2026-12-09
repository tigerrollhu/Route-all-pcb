"""netp_wrap.py: a code tree's router/py/tune_m6.py run on the box with its PC paths mapped (owner G, 11-15).

  python netp_wrap.py <code tree> <pcbr binary> <tune_m6.py args...>

tune_m6.py and tune_prep.py hard-code the PC's data root (T-NETP's first box run, m6_netp1, ended rc=1 on all three
boards: tune_prep.HT is C:\\Users\\...\\pcbr_ht\\boards), and tools/judge_hard.py's judge() binds the PC's K9 / PCBR_ROOT /
CACHE as default arguments. Here, before tune_m6.main runs:
  tune_prep.HT, tune_prep.K9 (unless PCBR_TUNE_K9), tune_m6.DATA / K9 / PCBR, judge_hard.DATA / K9 / PCBR_ROOT /
  CACHE / FROMTO_LOG_DIR / PCBR  -> plat.data(...) and the given pcbr binary (as box/run_judge.py and run_pair.setup do),
  judge_hard.judge -> the same function with k9 / pcbr_root / cache passed explicitly.
Nothing else changes: same stages, same arguments, the code tree's own files.
"""
import functools
import os
import sys

CODE = os.path.abspath(sys.argv[1])
PCBR = os.path.abspath(sys.argv[2])
PY = os.path.join(CODE, "router", "py")
for p in (os.path.join(CODE, "harness"), os.path.join(CODE, "tools"), PY):
    if p not in sys.path:
        sys.path.insert(0, p)
os.chdir(PY)
import plat  # noqa: E402
import tune_prep  # noqa: E402

K9 = plat.data("boards", "hardtier_k9")
tune_prep.HT = plat.data("runs", "pcbr_ht", "boards")
if not os.environ.get("PCBR_TUNE_K9"):
    tune_prep.K9 = K9
import tune_m6  # noqa: E402

tune_m6.DATA = plat.DATA
tune_m6.K9 = K9
tune_m6.PCBR = PCBR
import judge_hard as J  # noqa: E402

J.DATA = plat.DATA
J.K9 = K9
J.PCBR_ROOT = plat.data("runs", "pcbr_ht", "boards")
J.CACHE = plat.data("runs", "judge_hard", "human_cache")
J.FROMTO_LOG_DIR = plat.data("runs", "judge_hard", "fromto_false")
J.PCBR = PCBR
J.judge = functools.partial(J.judge, k9=J.K9, pcbr_root=J.PCBR_ROOT, cache=J.CACHE)
print("netp_wrap: HT %s K9 %s PCBR %s CACHE %s" % (tune_prep.HT, K9, PCBR, J.CACHE), flush=True)
argv = [os.path.join(PY, "tune_m6.py")] + sys.argv[3:]
sys.exit(tune_m6.main(argv))
