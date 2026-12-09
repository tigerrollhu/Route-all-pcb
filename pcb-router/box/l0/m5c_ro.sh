#!/bin/bash
# m5c_ro.sh: the pair-close read-out (section 4.7) -- before the marker: progress (ENV lines, walls per arm, judge jobs);
# after M5CLOSE_825e58a_DONE: ENV tail, M5CLOSE.md, the guards PASS / FAIL and denominators from M5CLOSE.json per arm,
# report / judge log tails; then a light pack (no KiCad boards) -> outbox/m5close_825e58a_light.tgz (G)
R=/root/pcbr/data/runs/box; O=$R/m5close_825e58a; P=/root/pcbr/outbox/m5close_825e58a_light.tgz
PY=/root/pcbr/venv/bin/python
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg
[ -d $O ] || { echo "no $O"; exit 1; }
if [ ! -s $R/M5CLOSE_825e58a_DONE ]; then
  echo "== not done; ENV tail"; tail -n 4 $O/ENV.txt | cut -c1-300
  for A in dflt dash ball; do [ -d $O/c0_$A ] && echo "$A walls $(grep -c . $O/c0_$A/walls.txt 2>/dev/null) of 14; max wall $(grep -o 'wall=[0-9.]*' $O/c0_$A/walls.txt 2>/dev/null | cut -d= -f2 | sort -n | tail -n 1)"; done
  [ -f $O/judge/judge_runs.jsonl ] && echo "judge jobs $(grep -c . $O/judge/judge_runs.jsonl) of 42, rc 0: $(grep -c '"rc": 0' $O/judge/judge_runs.jsonl)"
  exit 0
fi
cat $R/M5CLOSE_825e58a_DONE
echo "== ENV tail"; tail -n 10 $O/ENV.txt | cut -c1-300
echo "== report.log tail"; tail -n 5 $O/report.log
echo "== judge.log tail"; tail -n 5 $O/judge.log | cut -c1-300
for A in dflt dash ball; do echo "== TALLY_$A"; head -n 30 $O/TALLY_$A.txt | cut -c1-300; done
echo "== M5CLOSE.md (after the ENV block)"; awk 'f>=2 {print} /^```/ {f++}' $O/M5CLOSE.md | head -c 14000
$PY - $O/M5CLOSE.json <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
print("== guards per arm (M5CLOSE.json); judges", d.get("judges"), "router tag", d.get("router_tag"))
for a, r in d["arms"].items():
    t = r["totals"]; tg = r["timing_guards"]
    print("%s: pcbr %s -> %s of %s / %s counted; lost %d gained %d; KiCad %s -> %s lost %d gained %d" % (
        a, t.get("pcbr_off"), t.get("pcbr_on"), t.get("pairs_off"), t.get("pairs_on"), len(r["pcbr_lost"]),
        len(r["pcbr_gained"]), t.get("kicad_off"), t.get("kicad_on"), len(r["kicad_lost"]), len(r["kicad_gained"])))
    print("   wall<=900 %s | H40 ratio %s (%s) | off fields %s | guard failed %s" % (
        tg["wall_le_900"]["verdict"], tg["h40_seconds_ratio_le_1.05"]["verdict"], tg["h40_seconds_ratio_le_1.05"]["ratio"],
        r["off_fields"]["verdict"], r["guard_failed_boards"] or "none"))
    for j in d.get("judges") or []:
        print("   %s totals %s -> %s; new on %d removed %d" % (
            j, r["fab_totals"][j]["off"], r["fab_totals"][j]["on"], len(r.get("detail_new_on", {}).get(j, [])),
            len(r.get("detail_removed_on", {}).get(j, []))))
EOF
[ -e $P ] || { tar -czf $P -C $R --exclude='*.kicad_pcb' --exclude='*.kicad_pro' --exclude='*.kicad_prl' --exclude='*.kicad_sch' m5close_825e58a M5CLOSE_825e58a_DONE; }
sha256sum $P; stat -c %s $P
