#!/bin/bash
# go_r2.sh: put the fixed abj_humans_r2.py and netp_wrap.py in place (new names, nothing overwritten), check the
# prerequisites, then start hum_r2.sh and m6_netp_r2.sh detached beside the ROLES gate (G, 11-15)
T=/root/pcbr/tmp
[ -e /root/pcbr/abj/tools/abj_humans_r2.py ] && { echo "exists abj_humans_r2.py"; exit 1; }
cp $T/abj_humans_r2.py /root/pcbr/abj/tools/abj_humans_r2.py
ls -la /root/.config/kicad $T/m6_judge_md.py $T/netp_wrap.py $T/hum_r2.sh $T/m6_netp_r2.sh | head -n 12
sha256sum /root/pcbr/abj/tools/abj_humans_r2.py $T/netp_wrap.py $T/hum_r2.sh $T/m6_netp_r2.sh | cut -c1-16
/root/pcbr/venv/bin/python -c "import ast,sys; [ast.parse(open(f).read()) for f in sys.argv[1:]]; print('py ok')" /root/pcbr/abj/tools/abj_humans_r2.py $T/netp_wrap.py
bash -n $T/hum_r2.sh && bash -n $T/m6_netp_r2.sh && echo "sh ok"
cd /root
setsid nohup bash $T/hum_r2.sh > /root/hum_r2.out 2>&1 < /dev/null &
setsid nohup bash $T/m6_netp_r2.sh > /root/pcbr/data/runs/box/m6_netp1_r2.out 2>&1 < /dev/null &
sleep 5; pgrep -af 'hum_r2.sh|m6_netp_r2.sh' | grep -v pgrep
