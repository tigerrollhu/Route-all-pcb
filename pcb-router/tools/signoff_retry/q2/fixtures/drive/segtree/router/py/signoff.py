"""signoff.py of the stub code tree for q2seg.py's fixtures (P2 check P22): the two functions q2seg.py calls from a
tree's signoff module, recording how they were called (one JSON line per call to env Q2SEG_STUB_LOG, else to
<judge dir>/stub_calls.jsonl). Not the router's code; it only answers like it.

S2: the ref_cache API, with the router's own parameter names (9c73490 / 0efc440 signoff.py:368 and :287):
signoff(wd, orig, routes_path, ref_cache, ref_from, time_s, out, judge_dir) and ref_stats(orig, cache_dir, ref_from). As
the router does (:398), the sign-off reads its reference through ref_cache, else <judge dir>/ref: ref_stats.json there
when present (the cache), else made from the board's bytes; the row names the sha256 of the reference it read."""
import hashlib
import json
import os


def _log(jd, fn, **kw):
    p = os.environ.get("Q2SEG_STUB_LOG")
    if not p:
        os.makedirs(jd, exist_ok=True)      # a judge dir the run has not made yet (the router makes its ref folder)
        p = os.path.join(jd, "stub_calls.jsonl")
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(kw, fn=fn, file=os.path.abspath(__file__)), default=str) + "\n")


def _ref(orig, cache_dir):
    """the reference in cache_dir: its ref_stats.json when there (the router's cache), else made from the board"""
    os.makedirs(cache_dir, exist_ok=True)
    p = os.path.join(cache_dir, "ref_stats.json")
    if not os.path.exists(p):
        with open(orig, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"wl": 2.0, "board_sha256": h}, f)
    with open(p, "rb") as f:
        b = f.read()
    return json.loads(b.decode("utf-8")), hashlib.sha256(b).hexdigest()


def signoff(wd, orig, routes_path=None, ref_cache=None, ref_from=None, time_s=None, out=None, judge_dir=None):
    jd = judge_dir or wd
    _log(jd, "signoff", wd=wd, orig=orig, routes=routes_path, ref_cache=ref_cache, ref_from=ref_from, time_s=time_s,
         out=out, judge_dir=judge_dir)
    if os.environ.get("Q2SEG_STUB_RAISE"):
        raise ValueError("stub signoff failed")
    ref, rsha = _ref(orig, ref_cache or os.path.join(jd, "ref"))
    rp = routes_path or os.path.join(wd, "opt.routes")
    with open(rp, "rb") as f:
        routes_sha = hashlib.sha256(f.read()).hexdigest()
    row = {"ok": True, "wl": 1.0, "ref_wl": ref.get("wl"), "ref_sha256": rsha, "routes_sha256": routes_sha}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(row, f)
    return row


def ref_stats(orig, cache_dir, ref_from=None):
    _log(os.path.dirname(os.path.abspath(cache_dir)), "ref_stats", orig=orig, ref_dir=cache_dir, ref_from=ref_from)
    return _ref(orig, cache_dir)[0], 1.234
