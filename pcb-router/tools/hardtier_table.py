"""Hard-tier table: human reference (ref_table.jsonl) joined with Freerouting rows (fr_hard_rows.jsonl).

  python hardtier_table.py <out.md>
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from summarize_rows import excess  # noqa: E402


def load(p):
    if not os.path.exists(p):
        return []
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def main():
    # an id's FIRST row is its row; later rows are listed under the table, never read (JUDGE_MERGED 5.3, JM:330;
    # coordinator 11-17 14:1x on J's line 39; v2 F7 fix, before: the last row of a board won in both files)
    refs, fr, later = {}, {}, []
    for n, r in enumerate(load(os.path.join(ROOT, "hardtier", "ref_table.jsonl")), 1):
        if r["slug"] in refs:
            later.append("ref_table.jsonl: %s row %d" % (r["slug"], n))
        else:
            refs[r["slug"]] = r
    for n, r in enumerate(load(os.path.join(ROOT, "baseline", "fr_hard_rows.jsonl")), 1):
        rid = r.get("id") or os.path.basename(os.path.dirname(r.get("board") or r.get("orig") or ""))
        key = rid[1:] if rid.startswith("H") else rid
        if key in fr:
            later.append("fr_hard_rows.jsonl: %s row %d" % (key, n))
        else:
            fr[key] = r
    lines = ["# Hard tier: human reference vs Freerouting 2.5.0 (1 h cap)", "",
             "| board | L | pads | nets | human vias | human WL m | human DRC err (saved) | FR result | FR unconn / FR unrouted | FR excess DRC | FR vias | FR WL m | FR time min |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for slug in sorted(refs):
        h = refs[slug]
        f = fr.get(slug)
        if h.get("error") or h.get("pads") is None:
            hrow = "| %s | - | - | - | - | - | ref error |" % slug
        else:
            ds = h.get("drc_saved") or {}
            hrow = "| %s | %s | %s | %s | %s | %.1f | %s |" % (
                slug, h["layers"], h["pads"], h.get("nets"), h["vias"], h["wl_mm"] / 1000.0, ds.get("errors"))
        if f is None:
            frow = " not run | | | | | |"
        elif f.get("error"):
            frow = " %s | - / %s | - | - | - | %.0f |" % (
                f["error"] + (" (timeout)" if f.get("timed_out") else ""), f.get("fr_unrouted"),
                (f.get("time_s") or 0) / 60.0)
        else:
            ex = excess(f, f.get("ref_drc_by_type") or {})
            frow = " %s | %s / %s | %s | %s | %.1f | %.0f |" % (
                "timeout" if f.get("timed_out") else "finished", f.get("unconnected"), f.get("fr_unrouted"), ex,
                f.get("vias"), (f.get("wl_mm") or 0) / 1000.0, (f.get("time_s") or 0) / 60.0)
        lines.append(hrow + frow)
    if later:
        lines += ["", "Later rows (not read; an id's first row is its row, JM:330): " + "; ".join(later) + "."]
    out = sys.argv[1]
    open(out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
