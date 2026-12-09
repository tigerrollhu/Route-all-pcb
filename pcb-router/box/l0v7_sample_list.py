"""l0v7_sample_list.py: the file list of the L0v7 sample (coordinator 11-15). Owner G. Reads only PC copies.

  python -I l0v7_sample_list.py --table results\\L0\\L0_TABLE_v7.json --rows <L0_rows_fd79fd0 data\\runs\\box>
      --human <vip7_A_1115j\\human_pw679.jsonl> --out LIST.txt [--new 20 --newn 10]

LIST.txt, one line per file: <group> <box path>. Groups:
  flip_pw679_old  the PW-679 OLD boards that flip in L0_TABLE_v7.json "flips" (43)   <set>/boards/<id>/out.kicad_pcb
  flip_pwm_old    the PW-M OLD boards that flip (6)
  new_vias        the --new PW-679 NEW boards with the most vias (row "vias"; ties by id)
  newn_vias       the --newn PW-679 NEW-N boards with the most vias
  human_ii        the human source boards (processed_v9_guide_v3.kicad_pcb, the row's "path") of the 10 boards with
                  the most type (ii) vias (list_ii) in human_pw679.jsonl (ties by id)
Set paths are relative to /root/pcbr/data/runs/box; human paths are absolute box paths."""
import argparse
import json
import os


def last_rows(path):
    out = {}
    for ln in open(path, encoding="utf-8"):
        ln = ln.strip()
        if ln:
            r = json.loads(ln)
            out[r["id"]] = r
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", required=True)
    ap.add_argument("--rows", required=True)
    ap.add_argument("--human", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--new", type=int, default=20)
    ap.add_argument("--newn", type=int, default=10)
    a = ap.parse_args()
    t = json.load(open(a.table, encoding="utf-8"))
    lines = []
    for grp, key, s in (("flip_pw679_old", "PW-679 OLD", "pw679_fd79fd0_L0old"), ("flip_pwm_old", "PW-M OLD", "pwm36_fd79fd0_L0old")):
        for i in sorted(t["flips"][key]):
            lines.append((grp, "%s/boards/%s/out.kicad_pcb" % (s, i)))
    for grp, s, n in (("new_vias", "pw679_fd79fd0_L0new", a.new), ("newn_vias", "pw679_fd79fd0_L0newn", a.newn)):
        rows = last_rows(os.path.join(a.rows, s, "rows.jsonl"))
        top = sorted((r for r in rows.values() if isinstance(r.get("vias"), int)), key=lambda r: (-r["vias"], r["id"]))[:n]
        for r in top:
            lines.append((grp, "%s/boards/%s/out.kicad_pcb" % (s, r["id"])))
            print("%s %s vias=%d" % (grp, r["id"], r["vias"]))
    hum = [json.loads(x) for x in open(a.human, encoding="utf-8") if x.strip()]
    for r in sorted(hum, key=lambda r: (-(r.get("list_ii") or 0), r["id"]))[:10]:
        lines.append(("human_ii", r["path"]))
        print("human_ii %s list_ii=%s" % (r["id"], r.get("list_ii")))
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join("%s %s\n" % x for x in lines))
    print("%d files" % len(lines))


if __name__ == "__main__":
    main()
