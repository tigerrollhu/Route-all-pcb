"""FX-DRIVERS: box/judge_job.env_job and the four 3.2 drivers against expected.json (written before the code).

  venv python -B -I tools/fixtures/drivers/run_fx.py [--work DIR]

No KiCad; everything under --work (default a new temp folder); nothing is deleted.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(R, "box"))
import kcfg  # noqa: E402
import judge_job  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_drivers_")
RES = []


def case(name, got, want):
    RES.append((name, got == want, got, want))


def w(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


TPL = os.path.join(WORK, "tpl")
w(os.path.join(TPL, "kicad", "9.0", "kicad_common.json"),   # RULES_GAPS 18:18: a PC template names its language
  json.dumps({"system": {"language": "简体中文"}}) + "\n")
TH = kcfg.listing(TPL)["listing_sha256"]
JENV = os.path.join(WORK, "JENV.json")
w(JENV, json.dumps({"kicad_config_template": {"path": TPL, "listing_sha256": TH}}))
BAD = os.path.join(WORK, "JENV_bad.json")
w(BAD, json.dumps({"kicad_config_template": {"path": TPL, "listing_sha256": "0" * 64}}))


def copy_dir(v):
    return os.path.dirname(v["KICAD_CONFIG_HOME"]) if v.get("KICAD_CONFIG_HOME") else v.get("XDG_CONFIG_HOME")


E = EXP["env_job"]
jd = os.path.join(WORK, "out", "b1", "kcfg_job")
v1, m1 = judge_job.env_job(jd, JENV)
v2, m2 = judge_job.env_job(jd, JENV)
d1, d2 = copy_dir(v1), copy_dir(v2)
case("env_job: two fresh jobs", m1["job_dir"] != m2["job_dir"] and d1 != d2
     and kcfg.listing(d1)["listing_sha256"] == TH == kcfg.listing(d2)["listing_sha256"],
     E["two jobs get two fresh dirs, each copy with the template's listing hash"])
case("env_job: variables", v1.get("PCB_JENV") == os.path.abspath(JENV) and bool(d1)
     and v1.get("PCBR_KICAD_JOBDIR") == os.path.join(m1["job_dir"], "judge"),   # coordinator 18:34 (乙): the side's folder
     E["the job's variables: PCB_JENV, the config copy, PCBR_KICAD_JOBDIR = the judge side's own folder <job>/judge"])
try:
    judge_job.env_job(os.path.join(WORK, "out", "b2", "kcfg_job"), BAD)
    refused = False
except SystemExit:
    refused = True
case("env_job: bad template", refused, E["a template whose hash is not JENV.json's is refused"])

for rel, want in EXP["drivers"].items():
    src = open(os.path.join(R, *rel.split("/")), encoding="utf-8").read()
    got = {"reads the user's live KiCad config": "~/.config" in src or "copytree(src" in src,
           "takes --jenv": '"--jenv"' in src,
           "uses judge_job.env_job per job": "judge_job.env_job(" in src}
    case("driver %s" % rel, got, want)

bad = [x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("FX-DRIVERS %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), WORK))
sys.exit(1 if bad else 0)
