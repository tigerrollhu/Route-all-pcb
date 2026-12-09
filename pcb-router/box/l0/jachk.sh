#!/bin/bash
# jachk.sh: why the T-NETP r2 ja judge has no judge.json on H07 (and H13?), and the 0199 NEW out.kicad_pcb diff (G)
R=/root/pcbr/data/runs/box; J=$R/m6_netp1_ja_r2
grep -o -E '"(id|rc|wall_s|judge_json)": [^,]*' $J/runs.jsonl | paste - - - - ; cat $J/JUDGE_DONE.json | head -c 400; echo
for h in H07 H13; do echo "== $h"; ls $J/$h $J/$h/judge 2>&1 | head -n 12; tail -n 15 $J/$h/judge_stdout.txt | cut -c1-300; done
echo "== m6_ja1 H07 for comparison"; ls $R/m6_ja1/H07/judge | head; tail -n 3 $R/m6_ja1/H07/judge_stdout.txt 2>/dev/null | cut -c1-200
b=0199_kitspace_USB-LED-Otter
echo "== 0199 NEW out.kicad_pcb diff"; diff $R/pw679_4307add_G2new/boards/$b/out.kicad_pcb $R/pw679_05a3269_L1new/boards/$b/out.kicad_pcb | head -n 16 | cut -c1-200
diff $R/pw679_4307add_G2new/boards/$b/out.kicad_pcb $R/pw679_05a3269_L1new/boards/$b/out.kicad_pcb | grep -c '^<'
