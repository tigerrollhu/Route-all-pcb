import json
import sys
sys.path.insert(0, r"D:\fuether\pcb-route\harness")
import evaluate

for b in sys.argv[1:]:
    ids = evaluate.route_uuids(b)
    txt = open(b, encoding="utf-8", errors="replace").read()
    n = txt.count("\n\t(segment") + txt.count("\n\t(arc") + txt.count("\n\t(via")
    print(b[-60:], "uuids", len(ids), "blocks", n)
