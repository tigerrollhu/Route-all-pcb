"""B's pair_m5.py with the judge, on the box (owner: G). Any python >= 3.8.

  python run_pair.py --code <code dir> --set <out_root> --boards H37,... [--jobs N] [--variant NAME:K=V,...] [pair_m5 options]
  python run_pair.py --code <code dir> <Hxx> <out_dir> [pair_m5 options]

pair_m5.py (router/py of <code dir>, B's file) unchanged, run in this process after one patch: tools\\judge_hard.py
hard-codes the PC's data paths (DATA, K9, PCBR_ROOT, CACHE, FROMTO_LOG_DIR, PCBR) and its judge() / resolve_slug()
bind them as defaults, so they are set from plat.data (and PCBR from $PCBR_PAIR_PCBR) and those two functions
get the box paths as defaults, as run_judge.py does. In set mode pair_m5 starts every board as `<its __file__> <Hxx>
<out>`; __file__ points here, so each child gets the same patch (code dir via $PCBR_PAIR_CODE).
"""
import os
import sys


def setup(code):
    for p in (os.path.join(code, "router", "py"), os.path.join(code, "tools"), os.path.join(code, "harness"),
              os.path.join(code, "constraints")):
        if p not in sys.path:
            sys.path.insert(0, p)
    import plat
    import judge_hard as J
    J.DATA = plat.DATA
    J.K9 = plat.data("boards", "hardtier_k9")
    J.PCBR_ROOT = plat.data("runs", "pcbr_ht", "boards")
    J.CACHE = plat.data("runs", "judge_hard", "human_cache")
    J.FROMTO_LOG_DIR = plat.data("runs", "judge_hard", "fromto_false")
    if os.environ.get("PCBR_PAIR_PCBR"):
        J.PCBR = os.environ["PCBR_PAIR_PCBR"]
    judge0, slug0 = J.judge, J.resolve_slug

    def judge(*a, **kw):
        kw.setdefault("k9", J.K9)
        kw.setdefault("pcbr_root", J.PCBR_ROOT)
        kw.setdefault("cache", J.CACHE)
        return judge0(*a, **kw)

    def resolve_slug(slug, k9=None):
        return slug0(slug, k9 or J.K9)

    J.judge, J.resolve_slug = judge, resolve_slug
    import pair_m5
    pair_m5.__file__ = os.path.abspath(__file__)   # set mode: every board's process runs this wrapper
    return pair_m5


def main(argv):
    code = os.environ.get("PCBR_PAIR_CODE")
    if len(argv) > 2 and argv[1] == "--code":
        code, argv = argv[2], [argv[0]] + argv[3:]
    if not code:
        raise SystemExit("--code <code dir> (or $PCBR_PAIR_CODE)")
    os.environ["PCBR_PAIR_CODE"] = os.path.abspath(code)
    return setup(os.environ["PCBR_PAIR_CODE"]).main(["pair_m5.py"] + argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv) or 0)
