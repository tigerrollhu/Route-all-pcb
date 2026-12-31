#!/usr/bin/env bash
# WSL2 Ubuntu, cgroup v2. Build networking only. No model requests.
set -euo pipefail
cd "$(dirname "$0")/../.."
bash harbor/docker/build_images.sh "$@"
s=for_score/benchmark_v1.7.6
docker run --rm --network=none pcb-bench-verifier:v1.8 sh -ec '
  test ! -e catalog
  test ! -e private/organizer.key
  test ! -e /work
  test -x /tests/test.sh
  python -c "from init_cases import verify_engine; verify_engine()"
'
docker run --rm -i --network=none --memory=8589934592 --memory-swap=8589934592 \
  -v "$PWD/$s/examples/compiled/exam:/exam:ro" pcb-bench-agent:v1.8 bash -seu <<'AGENT'
test "$(id -un)" = agent
test "$(id -u)" != 0
test "$PWD" = /work
touch /work/writable
if touch /exam/forbidden 2>/dev/null; then exit 1; fi
test "$(cat /sys/fs/cgroup/memory.max)" = 8589934592
test "$(cat /sys/fs/cgroup/memory.swap.max)" = 0
test "$(pi --version)" = 1.3.0
test "$(node -p 'process.versions.node.split(".")[0]')" = 22
test -z "$(find / -xdev \( -name for_score -o -name fixed -o -name organizer.key -o -name waivers.json -o -name complete.kicad_pcb \) -print 2>/dev/null)"
python - <<'PY'
import os, socket, numpy, shapely
assert not any(k.endswith("_API_KEY") for k in os.environ)
assert numpy.__version__ == "2.4.6" and shapely.__version__ == "2.1.2"
assert {name for _, name in socket.if_nameindex()} == {"lo"}
with socket.socket() as s:
    s.settimeout(2)
    assert s.connect_ex(("1.1.1.1", 443)) != 0
print("Agent isolation, Pi, network and cgroup limits OK")
PY
for run in 1 2; do
    timeout 120 pcb_freerouting.py /exam/input.kicad_pcb "routed$run.kicad_pcb" 2>ki.log || {
        cat ki.log fr-*/router.log; exit 1;
    }
done
pcb_drc.py routed2.kicad_pcb -o drc.json
python - <<'PY'
import json, pathlib, pcbnew
calls = list(pathlib.Path.cwd().glob("fr-*/call.json"))
assert len(calls) == 2
for call in calls:
    assert json.loads(call.read_text())["tracks"] > 0
    for name in ("local.dsn", "result.ses"):
        assert call.with_name(name).stat().st_size
b = pcbnew.LoadBoard("/work/routed2.kicad_pcb")
assert {t.GetNetname() for t in b.GetTracks()} == set(json.load(open("/exam/challenge.json"))["editable"])
drc = json.load(open("drc.json"))
assert not drc["unconnected_items"]
assert all(v["severity"] != "error" for v in drc["violations"]), drc["violations"]
print("Two independent round-trips OK", [v["type"] for v in drc["violations"]])
PY
AGENT
python3 -B -X utf8 harbor/tests/docker_lifecycle.py
