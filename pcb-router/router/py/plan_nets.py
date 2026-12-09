"""S1, M2 subset (ARCH §4.3, §5.2 M2): net classes and their rules, the two budgets, the via price.

plan(wd, stage_routes) reads <wd>\\board.pcbr, human_stats.json, human_trim.routes and (after S3)
the stage's routes and writes <wd>\\plan.json:
  classes   per net class: nets, pads, the routing profiles (width / clearance per profile id),
            the human's vias and WL on the class's nets, flags (`no_profile`: a net of the class has
            no profile on some signal layer; `wide`: widest profile >= 2x the board's narrowest);
  budgets   V_h, WL_h (human copper trimmed like ours, criterion 3) and the internal targets
            V* = V_h - round(0.03 V_h), WL* = 0.97 WL_h (the 3 % is the S6 reserve);
  lambda    lambda_0 = clamp(WL_h / V_h, 1, 50) mm, and after a stage the adapted price
            lambda = clamp(lambda_0 * exp(2 (m_W - m_V)), lambda_0 / 4, 4 lambda_0) with
            m_V = 1 - V / V*, m_W = 1 - WL / WL* (vias get dearer while the via margin is the
            smaller one, cheaper while the length margin is); V* = 0 counts every via as -1 margin.
pipeline.py passes lambda to S5 as PCBR_LAMBDA_NM (opt clamps it to [lambda_0 / 4, 4 lambda_0]).

Leak guard (coordinator 11-14): by default nothing here reads the human's numbers (no human_stats.json, human
routes, RULE human_vias / human_wl): no budgets, lambda_0 = lambda = LAMBDA_FREE_NM (50 mm per via, interim,
leak-free baseline, the same constant as C's S3 and D's opt/mod.rs), classes without human per-class counts.
PCBR_HUMAN_REF=1 restores the behaviour above, for measurement only.

CLI: plan_nets.py <workdir> [<stage.routes>]  -> plan.json, prints lambda_nm. Owner: A (S5 side: D).
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
LAMBDA_FREE_NM = 50e6   # interim, leak-free baseline: 50 mm per via (= pipeline.LAMBDA_FREE_MM, opt/mod.rs LAMBDA_FREE_NM)


def human_ref():
    return os.environ.get("PCBR_HUMAN_REF", "").strip() == "1"


def _dec(tok):
    try:
        import pcbr_io
        return pcbr_io.dec(tok)
    except Exception:  # noqa: BLE001
        return tok


def read_board(path):
    b = {"nets": {}, "classes": {}, "profiles": {}, "pads": {}, "layers": [], "rules": {}}
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            k = t[0]
            if k == "NET" and len(t) >= 6:
                b["nets"][int(t[1])] = {"name": _dec(t[2]), "cls": int(t[3]), "vcap": int(t[4]), "kind": t[5]}
            elif k == "CLASS" and len(t) >= 3:
                b["classes"][int(t[1])] = {"name": _dec(t[2])}
            elif k == "PROFILE" and len(t) >= 5:
                b["profiles"][int(t[1])] = {"cls": int(t[2]), "width": int(t[3]), "clr": int(t[4])}
            elif k == "PAD" and len(t) >= 9:
                net = int(t[4])
                b["pads"][net] = b["pads"].get(net, 0) + 1
            elif k == "LAYER" and len(t) >= 5:
                b["layers"].append({"id": int(t[1]), "name": t[3], "type": t[4]})
            elif k == "RULE" and len(t) >= 3:
                try:
                    b["rules"][t[1]] = int(t[2])
                except ValueError:
                    pass
    return b


def routes_counts(path):
    """(vias, wl_nm, per-net vias, per-net wl) of a routes file."""
    v, wl, nv, nw = 0, 0.0, {}, {}
    stat_wl = None
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "V":
                v += 1
                n = int(t[1])
                nv[n] = nv.get(n, 0) + 1
            elif t[0] == "T" and len(t) >= 10:
                n = int(t[1])
                ax, ay, bx, by = map(int, t[6:10])
                d = math.hypot(ax - bx, ay - by)
                wl += d
                nw[n] = nw.get(n, 0.0) + d
            elif t[0] == "STAT" and len(t) >= 3 and t[1] == "wl_nm":
                try:
                    stat_wl = float(t[2])
                except ValueError:
                    pass
    return {"vias": v, "wl_nm": stat_wl if stat_wl is not None else wl, "net_vias": nv, "net_wl": nw}


def lambda0(wl_h, v_h):
    l0 = wl_h / v_h if v_h > 0 and wl_h > 0 else 50e6
    return min(max(l0, 1e6), 50e6)


def adapt(lam, lam0, v, wl, v_t, wl_t):
    m_v = (1.0 - v / v_t) if v_t > 0 else (0.0 if v == 0 else -1.0)
    m_w = (1.0 - wl / wl_t) if wl_t > 0 else 0.0
    x = lam * math.exp(2.0 * (m_w - m_v))
    return min(max(x, lam0 / 4.0), 4.0 * lam0), m_v, m_w


def plan(wd, stage_routes=None, write=True):
    b = read_board(os.path.join(wd, "board.pcbr"))
    href = human_ref()
    ht = hr = None
    if href:  # PCBR_HUMAN_REF=1 only: the human's vias / WL (measurement)
        v_h = b["rules"].get("human_vias")
        wl_h = None
        hs_path = os.path.join(wd, "human_stats.json")
        if os.path.exists(hs_path):
            with open(hs_path, encoding="utf-8") as f:
                hs = json.load(f)
            if v_h is None:
                v_h = int(hs.get("vias", 0))
        ht = routes_counts(os.path.join(wd, "human_trim.routes"))
        hr = routes_counts(os.path.join(wd, "human.routes"))
        if ht:
            wl_h = ht["wl_nm"]
        elif "human_wl" in b["rules"]:
            wl_h = float(b["rules"]["human_wl"])
        v_h = int(v_h or 0)
        wl_h = float(wl_h or 0.0)
        v_t = v_h - int(round(0.03 * v_h))
        wl_t = 0.97 * wl_h
        lam0 = lambda0(wl_h, v_h)
    else:  # leak-free (interim baseline): a constant price, no budgets, no adaptation
        v_h = wl_h = v_t = wl_t = None
        lam0 = LAMBDA_FREE_NM
    # classes and their rules
    min_w = min((p["width"] for p in b["profiles"].values()), default=0)
    classes = {}
    for cid, c in sorted(b["classes"].items()):
        nets = [n for n, x in b["nets"].items() if x["cls"] == cid and n != 0]
        profs = {pid: p for pid, p in b["profiles"].items() if p["cls"] == cid}
        hv = sum((hr or {}).get("net_vias", {}).get(n, 0) for n in nets) if hr else None
        hw = sum((ht or {}).get("net_wl", {}).get(n, 0.0) for n in nets) if ht else None
        flags = []
        if nets and not profs:
            flags.append("no_profile")
        if profs and min_w and max(p["width"] for p in profs.values()) >= 2 * min_w:
            flags.append("wide")
        classes[c["name"]] = {
            "cid": cid, "nets": len(nets), "pads": sum(b["pads"].get(n, 0) for n in nets),
            "profiles": {str(pid): {"width_nm": p["width"], "clr_nm": p["clr"]} for pid, p in sorted(profs.items())},
            "human_vias": hv, "human_wl_mm": round(hw * 1e-6, 3) if hw is not None else None, "flags": flags,
        }
    out = {
        "classes": classes,
        "n_classes_used": sum(1 for c in classes.values() if c["nets"]),
        "budgets": ({"V_h": v_h, "WL_h_mm": round(wl_h * 1e-6, 3), "V_star": v_t, "WL_star_mm": round(wl_t * 1e-6, 3)}
                    if href else None),
        "lambda0_nm": round(lam0),
        "lambda_nm": round(lam0),
        "lambda_src": "human" if href else "interim leak-free constant",
    }
    if stage_routes:
        rc = routes_counts(stage_routes)
        if rc:
            out["stage"] = {"routes": os.path.basename(stage_routes), "vias": rc["vias"], "wl_mm": round(rc["wl_nm"] * 1e-6, 3)}
            if href:
                lam, m_v, m_w = adapt(lam0, lam0, rc["vias"], rc["wl_nm"], v_t, wl_t)
                out["stage"].update({"m_V": round(m_v, 4), "m_W": round(m_w, 4)})
                out["lambda_nm"] = round(lam)
    if write:
        with open(os.path.join(wd, "plan.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    p = plan(argv[1], argv[2] if len(argv) > 2 else None)
    print(p["lambda_nm"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
