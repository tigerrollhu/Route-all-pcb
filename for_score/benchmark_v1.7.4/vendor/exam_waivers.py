"""Object-scoped blank-board waivers and Copper-DRV accounting for Benchmark v1."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

PROTECTED={"shorting_items","unconnected_items"}
# Categories below are counted in the separate non-copper/HS diagnostics if not waived.
NON_COPPER={"solder_mask_bridge","silk_over_copper","silk_overlap","silk_edge_clearance",
    "courtyards_overlap","malformed_courtyard","missing_courtyard","pth_inside_courtyard","npth_inside_courtyard",
    "footprint_type_mismatch","lib_footprint_issues","lib_footprint_mismatch","text_height","text_thickness",
    "text_on_edge_cuts","length_out_of_range","skew_out_of_range","unresolved_variable"}
PAD_TECH={"annular_width","drill_out_of_range","hole_clearance","hole_to_hole","holes_co_located","padstack","clearance","copper_edge_clearance"}
GROUPS=["shorting_items","unconnected_items","annular_ring","copper_edge_clearance","clearance","track_width","other_copper"]


def issues(report):
    for field in ("violations","unconnected_items","schematic_parity"):
        for item in report[field]:
            if item["severity"]=="error":yield item


def waiver_identity(issue,roles,paired_fixed=False):
    kind=issue["type"]
    if kind in PROTECTED:return None
    items=issue.get("items",[])
    objects=[roles.get(i.get("uuid")) for i in items]
    if not objects or not all(objects):return None
    kinds={o[0] for o in objects}
    if kind in NON_COPPER and kind not in {"length_out_of_range","skew_out_of_range"}:
        if not kinds<={"pad","footprint","fixed_graphic","edge"}:return None
    elif kind in {"starved_thermal","isolated_copper"}:
        # A fixed pad with too few spokes to a fixed copper area, or a piece of a fixed area that touches no pad. The entries and
        # their number come from the empty board: a spoke cut or a piece split off by submitted tracks still counts as an error.
        if kinds!=({"pad","zone"} if kind=="starved_thermal" else {"zone"}):return None
    elif kind=="items_not_allowed":
        if not kinds<={"pad","footprint","fixed_graphic"}:return None
    elif kind in PAD_TECH:
        if kind in {"clearance","copper_edge_clearance"}:
            if not kinds&{"pad","fixed_graphic"} or not kinds<={"pad","edge","fixed_graphic"}:return None
        elif "pad" not in kinds or not kinds<={"pad","edge"}:return None
        if kind=="clearance":
            # Do not waive contacts masquerading as a zero-clearance violation.
            match=re.search(r"(?:actual|实际)\s*[:：]?\s*([0-9]+(?:[.,]\d+)?)\s*mm",issue.get("description",""),re.I)
            if not match or float(match[1].replace(",","."))<=0:return None
    elif paired_fixed and kind=="zones_intersect":
        # The benchmark restores both exact zone outlines and priorities from
        # the frozen template. Only the reproduced pair is eligible.
        if len(items)!=2 or kinds!={"zone"}:return None
    elif paired_fixed and kind in {"connection_width","track_width","microvia_drill_out_of_range","via_diameter",
                                   "item_on_disabled_layer","through_hole_pad_without_hole"}:
        if not kinds<={"pad","footprint","fixed_graphic","edge"}:return None
    else:return None
    parts=sorted((role,key,round(item["pos"]["x"],4),round(item["pos"]["y"],4))
                 for (role,key),item in zip(objects,items) if "pos" in item)
    if len(parts)!=len(items):return None
    return json.dumps([kind,parts,issue["severity"]],ensure_ascii=False,separators=(",",":"))


def make_waivers(report,roles):
    counts=Counter();proof={}
    for key in ("violations","unconnected_items","schematic_parity"):
        for v in report[key]:
            if v["severity"] not in ("warning","error"):continue
            identity=waiver_identity(v,roles)
            if identity:
                counts[identity]+=1
                proof[identity]=dict(type=v["type"],severity=v["severity"],items=v["items"],description=v["description"])
    return dict(schema="fixed-objects/v1",protected=sorted(PROTECTED),entries=[
        dict(signature=s,count=n,evidence=proof[s]) for s,n in sorted(counts.items())])


def add_paired_waivers(policy,blank_views,human):
    """Add fixed-object signatures reproduced in the routed reference at the same severity."""
    def signatures(report,roles):
        groups={}
        for v in issues(report):
            key=waiver_identity(v,roles,paired_fixed=True)
            if key:groups.setdefault(key,[]).append(v)
        return groups

    reference=signatures(*human)
    recorded={e['signature']:e for e in policy['entries']}
    for report,roles in blank_views:
        for key,items in signatures(report,roles).items():
            if key not in reference:continue
            n=min(len(items),len(reference[key]))
            v=items[0]
            old=recorded.get(key)
            if old:
                old['observed_on_human']=True
                old['count']=max(old['count'],n)
            else:
                recorded[key]=dict(signature=key,count=n,observed_on_human=True,
                    evidence={k:v[k] for k in ('type','severity','items','description')})
    policy['entries']=[recorded[key] for key in sorted(recorded)]
    policy['paired_fixed']=True


def classify(report,roles,waivers):
    if waivers.get("schema")!="fixed-objects/v1":raise ValueError("wrong waiver schema")
    pool=Counter()
    for row in waivers["entries"]:
        if json.loads(row["signature"])[0] in PROTECTED or row['evidence']['type'] in PROTECTED:
            raise ValueError("electrical waiver forbidden")
        pool[row["signature"]]+=row["count"]
    detail=Counter();waived=Counter();other=Counter();errs=[]
    for v in issues(report):
        t=v["type"];key=waiver_identity(v,roles,waivers.get('paired_fixed',False))
        if key and pool[key]>0:
            pool[key]-=1;waived[t]+=1;continue
        if t in NON_COPPER or t.startswith("silk_"):
            other[t]+=1;continue
        detail[t]+=1
        errs.append([t,sorted(i["uuid"] for i in v.get("items",[]) if i.get("uuid"))])
    buckets=dict.fromkeys(GROUPS,0)
    for t,n in detail.items():
        label="annular_ring" if t=="annular_width" else t if t in GROUPS else "other_copper"
        buckets[label]+=n
    return dict(buckets=buckets,types=dict(detail),waived=dict(waived),diagnostic=dict(other),
                raw_errors=sum(1 for _ in issues(report)),copper_drv=sum(buckets.values())),errs
