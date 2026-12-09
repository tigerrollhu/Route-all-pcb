"""Rebuild the WL-only c3 leak sets of LEAK_WINBACK on the v7 router contract.

Rule (coordinator, 11-15): a board stays in a c3 leak set OLD->X only if OLD's copper
on it has no via_in_pad type (ii) (fab_floor v7 listing, list_ii == 0). OLD's wins with a
type (ii) via are leak-era vias in pads and are not wins we must win back.
Wins by P8 / P3 sources and generators are kept as G's LEAK_WINBACK.json records them;
they are only intersected with the rebuilt sets.

Usage: python -I leak_v7.py LEAK_WINBACK.json L0old_listing.jsonl L0_TABLE_v7.json out_prefix
"""
import json
import sys


def main():
    wb_path, lst_path, v7_path, out = sys.argv[1:5]
    wb = json.load(open(wb_path, encoding="utf-8"))
    ii = {}
    for line in open(lst_path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        ii[r["id"]] = int(r["list_ii"])
    v7 = json.load(open(v7_path, encoding="utf-8"))
    flips = set(v7["flips"]["PW-679 OLD"].keys())

    res = {"rule": __doc__.strip().splitlines()[2:5], "inputs": [wb_path, lst_path, v7_path], "sets": {}}
    md = ["# WL-only c3 leak sets rebuilt on v7 (via_in_pad type (ii) on OLD removes the board)", ""]
    for sname, s in wb["sets"].items():
        ids = list(s["wl_only_ids"])
        missing = [i for i in ids if i not in ii]
        if missing:
            raise SystemExit(f"no listing row for {missing}")
        removed = [i for i in ids if ii[i] > 0]
        kept = [i for i in ids if ii[i] == 0]
        kset = set(kept)
        removed_not_flip = [i for i in removed if i not in flips]
        per_src = {}
        union = set()
        for src, d in wb["sources"].items():
            if src.startswith("union"):
                continue  # recomputed below from the single sources
            won = set(d.get(sname, [])) & kset
            per_src[src] = sorted(won)
            union |= won
        gens = wb["generators alone (not a selector result)"][sname]["per generator"]
        per_gen = {g: sorted(set(v) & kset) for g, v in gens.items()}
        gen_union = set().union(*[set(v) for v in per_gen.values()]) if per_gen else set()
        remaining = sorted(kset - union)
        res["sets"][sname] = {
            "pre_v7": len(ids), "removed_type_ii": removed, "removed_not_in_all4_flips": removed_not_flip,
            "v7": len(kept), "v7_ids": kept,
            "won_per_source": per_src, "union_selector": sorted(union),
            "won_per_generator": per_gen, "union_generators_alone": sorted(gen_union),
            "remaining_after_selector_union": remaining,
            "remaining_after_generators_alone": sorted(kset - gen_union),
        }
        md += [f"## {sname}, WL only: {len(ids)} -> {len(kept)} on v7", "",
               f"Removed (OLD has a type (ii) via): {len(removed)}"
               + (f"; of them not among the all4 flips: {len(removed_not_flip)} ({' '.join(x[:4] for x in removed_not_flip)})" if removed_not_flip else "")
               + f": {' '.join(x[:4] for x in removed)}", "",
               "| source | won back | remain |", "|---|---|---|"]
        for src, won in per_src.items():
            md.append(f"| {src} | {len(won)} | {len(kept) - len(won)} |")
        md.append(f"| union of the selector results | {len(union)} | {len(remaining)} |")
        md += ["", f"Context, not a selector result: generators alone win {len(gen_union)}, {len(kept) - len(gen_union)} remain; per generator: "
               + ", ".join(f"{g} {len(v)}" for g, v in per_gen.items()) + ".", "",
               f"Remaining after the selector union ({len(remaining)}): {' '.join(x[:4] for x in remaining)}", ""]
    json.dump(res, open(out + ".json", "w", encoding="utf-8", newline="\n"), indent=1)
    open(out + ".md", "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
