"""M0b target 3: length.rs vs KiCad 9 DRC lengths, diff-pair gaps and uncoupled lengths. Owner: B.

Probe boards = the reference board with its own .kicad_dru plus catch-all rules appended (later rules win):
  probe1: `length (min 9999mm)` on every net -> KiCad prints every net's length;
          `diff_pair_gap (min 0) (max 100mm)` + `diff_pair_uncoupled (max 0)` on diff pairs -> every pair's uncoupled length;
  probe2: `diff_pair_gap (min 100mm)` on diff pairs -> every coupled segment pair with its gap.
Modes (venv):
  probe   <ref.kicad_pcb> <outdir>          write probe1/2 boards, run kicad-cli DRC on each (one at a time)
  compare <outdir> <calib_hard export dir>  pcbr length on the export, compare -> length_result.json
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import calib_hard as ch  # noqa: E402

RULES = {
    "probe1": '\n(rule "B_len_all"\n\t(constraint length (min 9999mm)))\n\n(rule "B_dp_unc"\n\t(condition "A.inDiffPair(\'*\')")\n'
              '\t(constraint diff_pair_gap (min 0mm) (max 100mm))\n\t(constraint diff_pair_uncoupled (max 0mm)))\n',
    "probe2": '\n(rule "B_dp_gap"\n\t(condition "A.inDiffPair(\'*\')")\n\t(constraint diff_pair_gap (min 100mm)))\n',
}
NUM = re.compile(r"(-?\d+\.\d+)\s*mm")


def mode_probe(argv):
    src, out = argv[0], argv[1]
    sys.path.insert(0, ch.HARNESS)
    from kicad_env import KICAD_CLI, kicad_env
    os.makedirs(out, exist_ok=True)
    stem = os.path.splitext(src)[0]
    dru = open(stem + ".kicad_dru", encoding="utf-8").read() if os.path.exists(stem + ".kicad_dru") else "(version 1)\n"
    times = {}
    for name, extra in RULES.items():
        shutil.copyfile(src, os.path.join(out, name + ".kicad_pcb"))
        if os.path.exists(stem + ".kicad_pro"):
            shutil.copyfile(stem + ".kicad_pro", os.path.join(out, name + ".kicad_pro"))
        with open(os.path.join(out, name + ".kicad_dru"), "w", encoding="utf-8", newline="\n") as f:
            f.write(dru.rstrip() + "\n" + extra)
        t0 = time.time()
        p = subprocess.run([KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm", "--all-track-errors",
                            "-o", os.path.join(out, name + "_drc.json"), os.path.join(out, name + ".kicad_pcb")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=kicad_env())
        times[name] = round(time.time() - t0, 1)
        print(name, "rc", p.returncode, times[name], "s", flush=True)
    with open(os.path.join(out, "probe_times.json"), "w") as f:
        json.dump(times, f)


def mode_compare(argv):
    out, ex = argv[0], argv[1]
    rc, so, se = ch.run_pcbr(["length", os.path.join(ex, "board.pcbr"), os.path.join(ex, "human.routes"), "--report", os.path.join(out, "pcbr_length.txt")])
    if rc != 0:
        print("pcbr length failed", rc, se[-500:])
        return
    with open(os.path.join(ex, "items.json"), encoding="utf-8") as f:
        items = json.load(f)
    tnet, vnet = [], []
    with open(os.path.join(ex, "human.routes"), encoding="ascii") as f:
        for line in f:
            t = line.split()
            if t and t[0] == "T":
                tnet.append(int(t[1]))
            elif t and t[0] == "V":
                vnet.append(int(t[1]))
    u2net = {}
    for u, n in zip(items["T"], tnet):
        u2net[u] = n
    for u, n in zip(items["V"], vnet):
        u2net[u] = n
    u2t = {}
    for i, u in enumerate(items["T"]):
        u2t.setdefault(u, []).append(i)
    ours_len, ours_gap, ours_unc = {}, {}, {}
    with open(os.path.join(out, "pcbr_length.txt"), encoding="utf-8") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "NETLEN":
                ours_len[int(t[1])] = float(t[3])
            elif t[0] == "DPGAP":
                # key = (uuid P parent, uuid N parent); one KiCad track may be several of our chords: keep the first
                up, un = items["T"][int(t[3][1:])], items["T"][int(t[4][1:])]
                ours_gap.setdefault((up, un), int(t[6]))
            elif t[0] == "DPUNC":
                ours_unc[(int(t[1]), int(t[2]))] = dict(tp=int(t[3]), tn=int(t[4]), coupled=int(t[5]), unc=int(t[6]))
    res = {}
    # lengths
    with open(os.path.join(out, "probe1_drc.json"), encoding="utf-8") as f:
        r1 = json.load(f)
    klen = {}
    kunc = {}
    name2net = {}
    with open(os.path.join(out, "pcbr_length.txt"), encoding="utf-8") as f:
        for line in f:
            t = line.split()
            if t and t[0] == "NETLEN":
                name2net[t[2]] = int(t[1])
    netre = re.compile(r"\[(.*)\]\s*$")
    for v in r1["violations"]:
        nums = [float(x) for x in NUM.findall(v.get("description", ""))]
        nets = {u2net.get(it.get("uuid")) for it in v["items"]} - {None}
        if v["type"] == "length_out_of_range" and nums:
            # items are the net's end pads: the net name is in brackets at the end of their description
            for it in v["items"]:
                m = netre.search(it.get("description", ""))
                if m and m.group(1) != "<no net>":
                    n = name2net.get(ch.enc(m.group(1)))
                    if n is not None:
                        nets.add(n)
                    else:
                        klen.setdefault(("unmatched", m.group(1)), int(round(nums[-1] * 1e6)))
            for n in nets:
                klen[n] = int(round(nums[-1] * 1e6))
        elif v["type"] == "diff_pair_uncoupled_length_too_long" and nums:
            kunc[tuple(sorted(nets))] = int(round(nums[-1] * 1e6))
    dl = []
    unmatched = {k[1]: v for k, v in klen.items() if isinstance(k, tuple)}
    klen = {k: v for k, v in klen.items() if not isinstance(k, tuple)}
    for n, kv in klen.items():
        ov = ours_len.get(n, 0.0)
        dl.append((abs(ov - kv), n, kv, ov))
    dl.sort(reverse=True)
    bad = [x for x in dl if x[0] > 1000]
    res["length"] = {"kicad_nets": len(klen), "ours_nets": len(ours_len), "within_1um": sum(1 for x in dl if x[0] <= 1000),
                     "max_abs_diff_nm": dl[0][0] if dl else None, "worst": dl[:10], "missing_in_kicad": sorted(set(ours_len) - set(klen))[:20],
                     "n_missing_in_kicad": len(set(ours_len) - set(klen)), "kicad_unmatched": list(unmatched.items())[:20],
                     "n_kicad_unmatched_nonzero": sum(1 for v in unmatched.values() if v)}
    # uncoupled (KiCad prints only pairs with uncoupled > 0)
    du = []
    for (p, n), o in ours_unc.items():
        k = kunc.get(tuple(sorted((p, n))))
        du.append(dict(p=p, n=n, ours=o["unc"], kicad=k if k is not None else 0, printed=k is not None, diff=abs(o["unc"] - (k or 0)), **o))
    du.sort(key=lambda x: -x["diff"])
    res["uncoupled"] = {"pairs": len(du), "kicad_printed": len(kunc), "within_1um": sum(1 for x in du if x["diff"] <= 1000), "worst": du[:12]}
    # gaps
    if os.path.exists(os.path.join(out, "probe2_drc.json")):
        with open(os.path.join(out, "probe2_drc.json"), encoding="utf-8") as f:
            r2 = json.load(f)
        kg = {}
        for v in r2["violations"]:
            if v["type"] != "diff_pair_gap_out_of_range" or len(v["items"]) != 2:
                continue
            nums = [float(x) for x in NUM.findall(v.get("description", ""))]
            us = [it.get("uuid") for it in v["items"]]
            kg[tuple(us)] = int(round(nums[-1] * 1e6))
        dg = []
        miss_k = []
        for key, kv in kg.items():
            o = ours_gap.get(key)
            if o is None:
                o = ours_gap.get((key[1], key[0]))
            if o is None:
                miss_k.append((key, kv))
                continue
            dg.append((abs(o - kv), key, kv, o))
        extra_ours = [k for k in ours_gap if k not in kg and (k[1], k[0]) not in kg]
        dg.sort(reverse=True)
        res["gap"] = {"kicad_pairs": len(kg), "ours_pairs": len(ours_gap), "matched": len(dg), "within_1um": sum(1 for x in dg if x[0] <= 1000),
                      "worst": dg[:10], "kicad_only": miss_k[:20], "n_kicad_only": len(miss_k), "n_ours_only": len(extra_ours), "ours_only": extra_ours[:20]}
    with open(os.path.join(out, "length_result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, default=str)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk not in ("worst", "kicad_only", "ours_only", "missing_in_kicad")} for k, v in res.items()}))


def main():
    mode, argv = sys.argv[1], sys.argv[2:]
    {"probe": mode_probe, "compare": mode_compare}[mode](argv)


if __name__ == "__main__":
    main()
