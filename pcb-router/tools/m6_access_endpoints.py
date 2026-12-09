"""S3's pin endpoints with and without PCBR_NECK_FIXED=1, from a `pcbr tune access` report (M6, coordinator 11-15: why
DQ1 / DQ3 / DQ14 on H20 stay open with C's switch while the proxy cleared them). Diagnostic, read from detail.rs:

- build_access (detail.rs): a node inside the pad copper is free access (no stub); any other node gets a dogleg stub
  from the pad centre, its profile chosen by static legality only: the default profile first (straight-first
  variant, then diagonal-first), the neck only if no default variant is statically legal.
- group_endpoints: a stub with a hard routed conflict (fixed copper: the `--pre` escapes) drops the endpoint. The
  switch (0419119) changes seg_eval only, so this stays as it is with the switch on.
- seg_eval with the switch: a first move whose default profile hits fixed copper tries the neck.

Per pin: nodes; free nodes; stub nodes; stubs lost to fixed copper (the chosen default stub hits it), and of those
the ones whose neck stub is clean (static and routed); endpoints left; endpoints left with a first move, off and on.

  venv python m6_access_endpoints.py <access report> [--nets 205,206,225] [--json out.json]
"""
import argparse
import json
import re


def parse_acc(s):
    """[Ps:ok/fix2,Pd:static,...] -> {('P','s'): (static_ok, fix)}"""
    out = {}
    for x in s.split(","):
        m = re.match(r"([PN])([sd]):(ok|static)(?:/fix(\d+))?$", x)
        if m:
            out[(m.group(1), m.group(2))] = (m.group(3) == "ok", int(m.group(4) or 0))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("report")
    ap.add_argument("--nets", default="")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    sel = set(int(x) for x in a.nets.split(",") if x)
    pins, names = {}, {}
    for ln in open(a.report, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t:
            continue
        if t[0] == "PIN":
            names[int(t[2])] = t[3]
            continue
        if t[0] != "ACC" or (sel and int(t[2]) not in sel):
            continue
        key = (int(t[2]), int(t[4]), t[5])
        p = pins.setdefault(key, {"nodes": 0, "free": 0, "stub": 0, "stub_lost_fixed": 0, "stub_lost_neck_clean": 0,
                                  "endpoints_off": 0, "endpoints_on": 0, "ep_with_move_off": 0, "ep_with_move_on": 0})
        p["nodes"] += 1
        kind = t[11]
        mv = re.findall(r"k\d=([^|\s]+)\|(\S+)", ln)
        move_off = any(s3 in ("P", "N") for s3, _ in mv)
        move_on = move_off or any(s3.startswith("Pfix") and nk == "n" for s3, nk in mv)
        if kind == "in":
            p["free"] += 1
            ok = True
        else:
            p["stub"] += 1
            acc = parse_acc(re.search(r"\[(.*?)\]", ln).group(1))
            chosen = None
            for tag in ("P", "N"):
                for v in ("s", "d"):
                    x = acc.get((tag, v))
                    if x and x[0]:
                        chosen = (tag, v, x[1])
                        break
                if chosen:
                    break
            if chosen is None:
                continue
            ok = chosen[2] == 0
            if not ok:
                p["stub_lost_fixed"] += 1
                if chosen[0] == "P" and any(acc.get(("N", v), (False, 1)) == (True, 0) for v in ("s", "d")):
                    p["stub_lost_neck_clean"] += 1
        if ok:
            p["endpoints_off"] += 1
            p["endpoints_on"] += 1
            p["ep_with_move_off"] += int(move_off)
            p["ep_with_move_on"] += int(move_on)
    out = []
    for (net, pid, lay), p in sorted(pins.items()):
        rec = dict(p, net=names.get(net, str(net)), nid=net, pid=pid, layer=lay)
        out.append(rec)
        print("%s pid %d %s nodes %d free %d stubs %d lost_to_fixed %d (neck stub clean %d) endpoints %d with_first_move off %d on %d" % (
            rec["net"], pid, lay, p["nodes"], p["free"], p["stub"], p["stub_lost_fixed"], p["stub_lost_neck_clean"], p["endpoints_off"],
            p["ep_with_move_off"], p["ep_with_move_on"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
    return 0


if __name__ == "__main__":
    main()
