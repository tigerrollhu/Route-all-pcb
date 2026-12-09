#!/bin/bash
# chk21.sh: stage /root/pcbr/rr_tools (route_gate.py with --ids) and check the run_set process pattern (G)
mkdir -p /root/pcbr/rr_tools && cp /root/pcbr/tmp/route_gate_ids.py /root/pcbr/rr_tools/route_gate.py
sha256sum /root/pcbr/rr_tools/route_gate.py /root/pcbr/tmp/route_gate.py | cut -c1-16,65-
bash -n /root/pcbr/tmp/rerun_alone.sh && bash -n /root/pcbr/tmp/roles_rerun.sh && echo syntax-ok
/root/pcbr/venv/bin/python -m py_compile /root/pcbr/rr_tools/route_gate.py && echo compile-ok
echo "run_set.py run procs: $(pgrep -fc '[r]un_set.py run')"; pgrep -af run_set.py | cut -c1-160 | head -4
