"""p5adm_picks.py <P5 PW-679 rows.jsonl> <out dir>: the admitted-list replay's changed picks (coordinator 11-15 ~22:40Z,
from the P5 check, judge e5f9f16: F with G1b and G_R100 dropped) as the three files box/l0/vip7_p5.sh reads:
adm_picks.tsv (all 14: "<id>\\t<new gen>", base = L0 NEW's row), adm_new.tsv (the 12 non-base new picks, for
rejudge_cand.py) and adm_ctl.tsv (the kept candidate of the same 12 boards: the control). Each new pick must be one of
the board's own candidates in its P5 ledger (cands), and the kept generator must be G1b or G_R100. Read-only (G)."""
import json
import os
import sys

NEW = {"0255": "base", "0306": "base", "0147": "G_R25", "0418": "G_R25", "0435": "G_R25", "0453": "G_R25", "0542": "G_R25",
       "0256": "G_S5R", "0452": "G_S5R", "0496": "G_S5R", "0534": "G_S5R", "0642": "G_S5R", "0469": "G_VIA", "0651": "G1a"}
rows = {}
for ln in open(sys.argv[1], encoding="utf-8"):
    if ln.strip():
        r = json.loads(ln)
        rows[r["id"]] = r
full = {i[:4]: i for i in rows}
out = sys.argv[2]
picks, new, ctl = [], [], []
for k, g in sorted(NEW.items()):
    i = full[k]
    r = rows[i]
    gens = [c.get("gen") for c in r.get("cands") or []]
    if g not in gens:
        sys.exit("%s: %s is not one of its candidates %s" % (i, g, gens))
    if r.get("kept_gen") not in ("G1b", "G_R100"):
        sys.exit("%s: kept %s, not a dropped generator" % (i, r.get("kept_gen")))
    picks.append((i, g))
    if g != "base":
        new.append((i, g))
        ctl.append((i, r["kept_gen"]))
for name, lst in (("adm_picks.tsv", picks), ("adm_new.tsv", new), ("adm_ctl.tsv", ctl)):
    with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
        for i, g in lst:
            f.write("%s\t%s\n" % (i, g))
    print(name, len(lst), [(i[:4], g) for i, g in lst])
