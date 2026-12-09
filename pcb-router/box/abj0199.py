"""abj0199.py ABJ.json: where 0199 sits in the L1 A/B (head and dev verdicts per set), compact (G)."""
import json
import sys

J = json.load(open(sys.argv[1], encoding="utf-8"))


def walk(x, path):
    if isinstance(x, dict):
        for k, v in x.items():
            if "0199" in str(k):
                s = json.dumps(v)
                print("/".join(path + [str(k)]), s[:600])
            else:
                walk(v, path + [str(k)])
    elif isinstance(x, list):
        for i, v in enumerate(x):
            if isinstance(v, dict) and "0199" in str(v.get("id", "")) + str(v.get("board", "")):
                print("/".join(path + [str(i)]), json.dumps(v)[:600])
            else:
                walk(v, path + [str(i)])


walk(J, [])
