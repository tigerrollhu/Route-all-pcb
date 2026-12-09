#!/usr/bin/env python3
"""ht35diag.py (G, 11-16): the HT-35 arm I failure diagnostic on the box, one KiCad step at a time, alone.
Report only; nothing in the gate's sets is changed. Everything is written under a NEW dir (refuses an existing one).

  seg   the 4 segfaults, the failing step only, under arm I's env (PCBR_ROLES=interim, the worker's KiCad config and
        cache copied as they are now), KiCad python with -X faulthandler, PYTHONFAULTHANDLER=1, RUST_BACKTRACE=1;
        up to 3 tries per board, stopping at the first crash:
          H14  ingest.py one   on a copy of arm I's stripped input
          H11, H15, H27  ingest.py ref  <orig> <fresh judge dir>
  sign  the 6 sign-off failures: signoff.py --kicad-apply on a copy of arm I's bare.* + apply.json, once per cell.
        H04, H37, H41 (fail alone too): four cells, env source (arm I's or arm M's worker env: its env assignments
        and a copy of its KiCad config / cache) x PCBR_ROLES (interim, merged). H07, H12, H38: arm I's own cell only.
  Each run: rc, seconds, peak RSS of the KiCad process (polled 0.5 s; killed by its PID above 6 GB), stdout, stderr.

Usage: venv python -I ht35diag.py <out_dir> [seg|sign|all]
"""
import json, os, re, shutil, subprocess, sys, time

R = "/root/pcbr/data/runs/box/"
RI = R + "ht35_9c73490_RI/"
CODE = "/root/pcbr/code/9c73490-202611151253/router/py/"
KPY = os.environ.get("PCB_KICAD_PY", "/usr/bin/python3")
# JM 3.4 bullet 5 (J's line 25, 11-17): every KiCad start goes through harness/kicad_env.py run -- (a private copy of the
# pinned box template; the worker config copied by base_env is replaced by it)
KENV = os.path.join(os.path.dirname(os.path.dirname(CODE.rstrip("/"))), "harness", "kicad_env.py")
KBIN = "/usr/local/bin" if os.path.exists("/usr/local/bin/kicad-cli") else "/usr/bin"
CAP_GB = 6.0
SEG = (("H14_zynqpcb-dftboard-juliancoy", "one"), ("H11_antmicro-arv-som-starfive-jh7100", "ref"),
       ("H15_olimex-imx8mp-som-rev-b", "ref"), ("H27_antmicro-lpddr5-testbed", "ref"))
SIX = ("H04_antmicro-rdimm-ddr5-tester", "H07_antmicro-osm-l-bmc-som", "H12_antmicro-stm32h7-hdmi-board",
       "H37_thunderscope-rev-5-3", "H38_haasoscope-pro-adc-fpga-board", "H41_antmicro-oculink-10gbe-adapter")


def worker_env(bid, arm="RI"):
    """An arm's env for this board, from its bench.log command line: the env assignments it ran with."""
    cmd = open(R + "ht35_9c73490_" + arm + "/boards/" + bid + "/bench.log").read().split("\n", 1)[0]
    kv = dict(re.findall(r'"([A-Z0-9_]+)=([^"]*)"', cmd))
    orig = re.findall(r'"([^"]+\.kicad_pcb)"', cmd)[0]
    return kv, orig


def base_env(kv, d, roles):
    env = dict(os.environ)
    for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(k, None)
    env["PATH"] = KBIN + os.pathsep + env.get("PATH", "")
    env["OPENBLAS_NUM_THREADS"] = env["OMP_NUM_THREADS"] = "1"
    if os.environ.get("PCB_KICAD_LANG"):  # as harness/kicad_env.kicad_env does on the box
        env["LC_ALL"] = env["LANG"] = os.environ["PCB_KICAD_LANG"]
    for k in ("PCBR_A16", "PCBR_S3_ADAPT"):
        if k in kv:
            env[k] = kv[k]
    env["PCBR_ROLES"] = roles
    # the worker's KiCad config and cache, copied as they are now
    for k in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        src = kv.get(k)
        dst = os.path.join(d, "xdg", k.split("_")[1].lower())
        if src and os.path.isdir(src):
            shutil.copytree(src, dst, symlinks=True)
        else:
            os.makedirs(dst)
        env[k] = dst
    env["PYTHONFAULTHANDLER"] = "1"
    env["RUST_BACKTRACE"] = "1"
    return env


def rss_gb(pid):
    try:
        for ln in open("/proc/%d/status" % pid):
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1]) / 1048576.0
    except OSError:
        pass
    return 0.0


def run(argv, env, d, tag, timeout=1800):
    t0 = time.time()
    fo = open(os.path.join(d, tag + ".stdout.txt"), "w")
    fe = open(os.path.join(d, tag + ".stderr.txt"), "w")
    p = subprocess.Popen([sys.executable, "-B", KENV, "run", "--"] + argv, env=env, cwd=d, stdout=fo, stderr=fe,
                         stdin=subprocess.DEVNULL)
    peak, killed = 0.0, None
    while p.poll() is None:
        g = rss_gb(p.pid)
        peak = max(peak, g)
        if g > CAP_GB and killed is None:
            killed = "rss %.2f GB > %.1f" % (g, CAP_GB)
            p.kill()
        if time.time() - t0 > timeout and killed is None:
            killed = "timeout"
            p.kill()
        time.sleep(0.5)
    fo.close(); fe.close()
    err = open(os.path.join(d, tag + ".stderr.txt"), errors="replace").read()
    r = {"tag": tag, "rc": p.returncode, "s": round(time.time() - t0, 2), "peak_rss_gb": round(peak, 2),
         "killed": killed, "argv": argv, "roles": env.get("PCBR_ROLES"),
         "faulthandler": "Fatal Python error" in err, "stderr_tail": err[-4000:]}
    print("%s rc %s s %.1f peak %.2f GB faulthandler %s" % (tag, r["rc"], r["s"], peak, r["faulthandler"]), flush=True)
    return r


def do_seg(out, res):
    for bid, step in SEG:
        kv, orig = worker_env(bid)
        for k in range(1, 4):
            d = os.path.join(out, "seg", bid, "try%d" % k)
            os.makedirs(d)
            env = base_env(kv, d, "interim")
            if step == "one":
                # the pipeline's layout: <wd>/input/input.kicad_pcb (ingest strip's output), `one` writes into <wd>
                wd = os.path.join(d, "wd")
                os.makedirs(wd)
                shutil.copytree(RI + "boards/" + bid + "/input", os.path.join(wd, "input"))
                argv = [KPY, "-X", "faulthandler", CODE + "ingest.py", "one", os.path.join(wd, "input", "input.kicad_pcb"),
                        wd, "--id", bid]
            else:
                jd = os.path.join(d, "judge")
                os.makedirs(jd)
                argv = [KPY, "-X", "faulthandler", CODE + "ingest.py", "ref", orig, jd, "--id", bid]
            r = run(argv, env, d, step)
            r.update(board=bid, step=step, attempt=k, worker_cfg=kv.get("XDG_CONFIG_HOME"))
            res.append(r)
            json.dump(r, open(os.path.join(d, "rc.json"), "w"), indent=1)
            if r["rc"] is not None and r["rc"] < 0:
                break


DET = ("H04_antmicro-rdimm-ddr5-tester", "H37_thunderscope-rev-5-3", "H41_antmicro-oculink-10gbe-adapter")


def do_sign(out, res):
    """Four cells on the 3 boards that fail alone (env source I or M x PCBR_ROLES interim or merged); arm I's own cell
    only on the 3 that passed alone. Inputs: arm I's bare.* + apply.json (byte-equal to arm M's on H04 and H41)."""
    for bid in SIX:
        cells = [("I", "interim"), ("I", "merged"), ("M", "interim"), ("M", "merged")] if bid in DET else [("I", "interim")]
        for src, roles in cells:
            kv, orig = worker_env(bid, arm="RM" if src == "M" else "RI")
            d = os.path.join(out, "sign", bid, "%senv_%s" % (src, roles))
            os.makedirs(d)
            for n in ("bare.kicad_pcb", "bare.kicad_pro", "bare.kicad_prl", "bare.kicad_dru", "apply.json"):
                if os.path.exists(RI + "boards/" + bid + "/" + n):
                    shutil.copy2(RI + "boards/" + bid + "/" + n, os.path.join(d, n))
            env = base_env(kv, d, roles)
            argv = [KPY, "-X", "faulthandler", CODE + "signoff.py", "--kicad-apply", os.path.join(d, "bare.kicad_pcb"),
                    os.path.join(d, "apply.json"), os.path.join(d, "out.kicad_pcb"), os.path.join(d, "out_stats.json")]
            r = run(argv, env, d, "kicad_apply")
            r.update(board=bid, step="kicad-apply", env_src=src, out_stats=os.path.exists(os.path.join(d, "out_stats.json")),
                     worker_cfg=kv.get("XDG_CONFIG_HOME"))
            res.append(r)
            json.dump(r, open(os.path.join(d, "rc.json"), "w"), indent=1)
            # out.kicad_pcb is only evidence that the apply finished; keep it (deletions wait for the user)


def main():
    out = sys.argv[1]
    what = sys.argv[2] if len(sys.argv) > 2 else "all"
    if os.path.exists(out):
        raise SystemExit("exists: " + out)
    os.makedirs(out)
    res = []
    meta = {"t0": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kicad_py": KPY, "code": CODE, "what": what,
            "load": open("/proc/loadavg").read().split()[:3]}
    try:
        if what in ("seg", "all"):
            do_seg(out, res)
        if what in ("sign", "all"):
            do_sign(out, res)
    finally:
        meta["t1"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        json.dump({"meta": meta, "runs": res}, open(os.path.join(out, "DIAG.json"), "w"), indent=1)
        print("DIAG done", out, len(res), "runs", flush=True)


if __name__ == "__main__":
    main()
