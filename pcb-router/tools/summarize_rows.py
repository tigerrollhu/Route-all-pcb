"""Legacy, not a source (JUDGE_MERGED.md X1, 4.1). Summarize baseline rows (jsonl) against the five criteria; write a markdown table.

  python summarize_rows.py <rows.jsonl> <out.md> [--title T] --legacy

1115g (coordinator 11-15): this summary judges rows without the fab floor and without the router contract
(bench.evaluate_row has both), so it is legacy: without --legacy it prints the banner and exits 2; with --legacy the
banner heads the table and the printed line. Reported numbers come from bench.evaluate_row only.

Criterion 2 here = zero *excess* error-level DRC items: for each error type,
max(0, routed - human_reference). Pre-existing footprint/library errors of the human board do
not count against the router. Unconnected items are criterion 1, not 2.
PCBWorld-style DRV (their 8-provider subset + unconnected) is reported too.
"""
import argparse
import json
import sys

LEGACY = "legacy: no fab floor / router contract; not for reported numbers"
PCBWORLD_TYPES = {"clearance", "shorting_items", "tracks_crossing", "track_width", "via_diameter",
                  "annular_width", "drill_out_of_range", "microvia_drill_out_of_range",
                  "hole_to_hole", "hole_clearance", "isolated_copper", "starved_thermal",
                  "net_conflict", "zones_intersect"}


def excess(row, ref_by_type):
    """Error-level DRC items beyond the human reference, per type, counted separately for
    routing-attributable items (a track/arc/via among the items) and the rest."""
    route = row.get("drc_route_by_type")
    ref_route = row.get("ref_drc_route_by_type") or {}
    ex = 0
    for k, v in (row.get("drc_by_type") or {}).items():
        sev, typ = k.split(":", 1)
        if sev != "error":
            continue
        if route is None:
            ex += max(0, v - ref_by_type.get(k, 0))
        else:
            r = route.get(k, 0)
            R = ref_route.get(k, 0)
            ex += max(0, r - R) + max(0, (v - r) - (ref_by_type.get(k, 0) - R))
    return ex


def pw_drv(row):
    n = row.get("unconnected", 0) or 0
    for k, v in (row.get("drc_by_type") or {}).items():
        sev, typ = k.split(":", 1)
        if sev == "error" and typ in PCBWORLD_TYPES:
            n += v
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rows")
    ap.add_argument("out")
    ap.add_argument("--title", default="Baseline")
    ap.add_argument("--legacy", action="store_true", help="run anyway: " + LEGACY)
    a = ap.parse_args()
    if not a.legacy:
        print(LEGACY + " (pass --legacy to run it anyway)", file=sys.stderr)
        sys.exit(2)
    rows = [json.loads(l) for l in open(a.rows, encoding="utf-8") if l.strip()]
    lines = ["**" + LEGACY + "**", "", "# " + a.title, "",
             "| id | L | pads | compl. | unconn | excess DRC | PW-DRV | vias (ref) | WL mm (ref) | time s | C1 | C2 | C3 | C5 | note |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    agg = {"n": 0, "c1": 0, "c2": 0, "c3": 0, "c5": 0, "all4": 0, "err": 0}
    for r in rows:
        agg["n"] += 1
        if r.get("error"):
            agg["err"] += 1
            lines.append("| %s | %s | %s | - | - | - | - | - | - | %s | n | n | n | n | %s; %s |" % (
                r["id"], r.get("layers"), r.get("pads"), round(r.get("time_s") or 0),
                r["error"], {k: v for k, v in r.items() if k.startswith("fr_")}))
            continue
        refbt = r.get("ref_drc_by_type")
        if refbt is None:
            try:
                import os
                rs = os.path.join(os.path.dirname(r["board"]), "ref_stats.json")
                refbt = json.load(open(rs, encoding="utf-8")).get("drc_by_type", {})
            except Exception:
                refbt = {}
        ex = excess(r, refbt)
        c1 = r.get("unconnected", 1) == 0
        c2 = ex == 0
        c3 = r["vias"] <= r["vias_ref"] and r["wl_mm"] <= r["wl_ref_mm"]
        c5 = (r.get("time_s") or 1e9) <= 3600
        agg["c1"] += c1
        agg["c2"] += c2
        agg["c3"] += c3
        agg["c5"] += c5
        agg["all4"] += c1 and c2 and c3 and c5
        lines.append("| %s | %s | %s | %.3f | %s | %s | %s | %s (%s) | %s (%s) | %s | %s | %s | %s | %s | %s |" % (
            r["id"], r.get("layers"), r.get("pads"), r["completion"], r["unconnected"], ex, pw_drv(r),
            r["vias"], r["vias_ref"], r["wl_mm"], r["wl_ref_mm"], round(r.get("time_s") or 0),
            "y" if c1 else "n", "y" if c2 else "n", "y" if c3 else "n", "y" if c5 else "n",
            "timeout" if r.get("timed_out") else ""))
    lines += ["", "boards %(n)d; C1 complete %(c1)d; C2 no excess DRC %(c2)d; C3 vias+WL <= human %(c3)d; "
              "C5 <= 1 h %(c5)d; C1+C2+C3+C5 all %(all4)d; no result %(err)d" % agg]
    open(a.out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(LEGACY + ": " + lines[-1])


if __name__ == "__main__":
    main()
