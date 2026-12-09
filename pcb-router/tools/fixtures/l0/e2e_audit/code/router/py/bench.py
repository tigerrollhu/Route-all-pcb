"""FX-L0 audit stub of router/py/bench.py: evaluate_row returns the row's _fx_e; stale_rows lists rows marked _fx_stale."""


def evaluate_row(r, hs_dir=None, fr=False, human=None):
    if r is None:
        raise TypeError("no row")
    return dict(r["_fx_e"])


def human_stats(wd):
    return {}


def stale_rows(rows):
    out = {"before_v7": [], "pre_landing": [], "no_fab": []}
    for bid, r in rows.items():
        if r.get("_fx_stale"):
            out["no_fab"].append(bid)
    return out
