"""FX-INSTALLGATE: box/install.sh starts KiCad only on a private copy of the pinned box template that came with the
code package (coordinator 11-17 02:4x on J's line 29; JUDGE_MERGED:246, JM 3.4 bullet 5 "every KiCad process we
start ... a private copy of the pinned template"), against expected.json (written before the code).

  venv python -B -I tools/fixtures/installgate/run_fx.py [--work DIR] [--bash PATH]

Static: install.sh calls pinned_gate at top level before its first KiCad start (a top-level line that starts
KiCad, or calls kpriv, kicad_ok or build_kicad_source); kpriv has no fallback of its own (no empty private dir: it
runs harness/kicad_env.py run -- from code/current, or refuses); the gate's line and its non-zero exit. Shell (Git
bash): install.sh's own kpriv and pinned_gate, cut from the file, run with a fake $BOX, a fake kicad-cli that logs
every call, and a python3 stand-in that acts as kicad_env.py run -- does on the box (rc 78 "kicad_env refused" for
a package whose template is not the pinned one; else the command on a private KICAD_CONFIG_HOME): no package, a
package that kicad_env refuses, a package it accepts. The package case (pack.py packs box/kcfg_templates/box_first_908,
its listing hash kicad_env.BOX_TEMPLATE's) is FX-CAPL's since Line 48 (coordinator 11-18 02:5x): it reads the judge
repo's git HEAD, and this is a pack set. kicad_env.py's own Linux check of the hash is FX-PCCFG's. Light: no KiCad.
Nothing is deleted.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_installgate_")
BASH = ARGV[ARGV.index("--bash") + 1] if "--bash" in ARGV else r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\bin\bash.exe"
os.makedirs(WORK, exist_ok=True)
EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
RES = []
LINE = "no pinned template, KiCad not started"


def case(name, got):
    RES.append((name, got == EXP[name], got, EXP[name]))


SRC = open(os.path.join(R, "box", "install.sh"), encoding="utf-8").read().replace("\r\n", "\n")
L = SRC.split("\n")


def functions(lines):
    """{name: (first line index, last line index)} of the shell functions defined over several lines at column 0"""
    out, cur = {}, None
    for i, x in enumerate(lines):
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\(\) \{(.*)$", x)
        if cur is None and m:
            if m.group(2).rstrip().endswith("}"):
                continue   # one line
            cur = (m.group(1), i)
        elif cur is not None and x == "}":
            out[cur[0]] = (cur[1], i)
            cur = None
    return out


F = functions(L)
inside = set(i for a, b in F.values() for i in range(a, b + 1))
START = re.compile(r"\b(kpriv|kicad_ok|build_kicad_source)\b|kicad-cli|import pcbnew")
top = [(i, x) for i, x in enumerate(L) if i not in inside and not x.lstrip().startswith("#")]
gate = [i for i, x in top if re.match(r"^\s*pinned_gate\s*$", x)]
first = [i for i, x in top if START.search(x) and not re.match(r"^[A-Za-z_]+\(\) \{", x)]
case("static: pinned_gate is called at top level before the first KiCad start",
     {"gate_defined": "pinned_gate" in F, "gate_calls": len(gate),
      "gate_before_first_start": bool(gate) and bool(first) and gate[0] < first[0]})
kp = "\n".join(L[F["kpriv"][0]:F["kpriv"][1] + 1]) if "kpriv" in F else ""
case("static: kpriv runs harness/kicad_env.py run -- from code/current and has no fallback of its own",
     {"runs_helper": 'harness/kicad_env.py" run --' in kp, "no_empty_dir": "mktemp" not in kp and "kcfg_auto" not in kp,
      "sets_no_kicad_vars": "KICAD_CONFIG_HOME" not in kp})
gb = "\n".join(L[F["pinned_gate"][0]:F["pinned_gate"][1] + 1]) if "pinned_gate" in F else ""
case("static: the gate prints the line and exits non-zero", {"line": LINE in gb, "exit_nonzero": re.search(r"\bexit [1-9]", gb) is not None})


# ---- shell: install.sh's own kpriv and pinned_gate with stand-ins
def posix(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/" + p[0].lower() + p[2:] if re.match(r"^[A-Za-z]:", p) else p


def wfile(p, text, exe=False):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if exe:   # Line 53 (coordinator 11-18 06:2x): on Linux PATH finds only an executable stand-in (Git bash on the PC
        # takes any file); without this the real python3 / kicad-cli ran instead of the stand-ins
        os.chmod(p, 0o755)


BIN = os.path.join(WORK, "bin")
LOG = os.path.join(WORK, "kicad_cli_calls.txt")
wfile(os.path.join(BIN, "kicad-cli"), '#!/bin/bash\necho "kicad-cli $* KICAD_CONFIG_HOME=${KICAD_CONFIG_HOME:-unset}" >> "%s"\necho 9.0.8\n' % posix(LOG),
      exe=True)
# python3 as kicad_env.py run -- acts on the box: the package's mode file says refuse (78) or accept
wfile(os.path.join(BIN, "python3"), r'''#!/bin/bash
[ "$1" = -B ] && shift
k=$1; shift
[ "$1" = run ] && [ "$2" = -- ] || { echo "usage" >&2; exit 2; }
shift 2
m=$(cat "$(dirname "$k")/MODE" 2>/dev/null)
if [ "$m" != accept ]; then echo "kicad_env refused: the template is not the pinned box template (stand-in)" >&2; exit 78; fi
d=$(dirname "$(dirname "$k")")/priv
mkdir -p "$d/config/kicad" "$d/cache/kicad"
KICAD_CONFIG_HOME=$d/config/kicad KICAD_CACHE_HOME=$d/cache/kicad "$@"
''', exe=True)
cut = "\n".join("\n".join(L[a:b + 1]) for a, b in [F[n] for n in ("kpriv", "pinned_gate") if n in F])


def shell(name, mode):
    box = os.path.join(WORK, name, "box")
    os.makedirs(os.path.join(box, "code"), exist_ok=True)
    if mode:
        pkg = os.path.join(box, "code", "pkg1")
        wfile(os.path.join(pkg, "harness", "kicad_env.py"), "# stand-in: bin/python3 acts for it\n")
        wfile(os.path.join(pkg, "harness", "MODE"), mode)
        with open(os.path.join(box, "code", "current_target.txt"), "w") as f:
            f.write("pkg1")
    if os.path.exists(LOG):
        os.replace(LOG, LOG + "." + name + ".before")
    script = os.path.join(WORK, name, "t.sh")
    wfile(script, "set -uo pipefail\nBOX=%s\nexport PATH=%s:$PATH\n%s\n%s\n%s\npinned_gate\necho GATE_PASSED\nkpriv kicad-cli version\necho rc=$?\n"
          % (posix(box), posix(BIN), "[ -f \"$BOX/code/current_target.txt\" ] && ln -sfn \"$BOX/code/$(cat \"$BOX/code/current_target.txt\")\" \"$BOX/code/current\"",
             'note() { echo "[install] $*"; }', cut))
    p = subprocess.run([BASH, posix(script)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    calls = open(LOG, encoding="utf-8").read().splitlines() if os.path.exists(LOG) else []
    return {"rc": p.returncode, "line": LINE in p.stdout, "gate_passed": "GATE_PASSED" in p.stdout,
            "kicad_cli_calls": len(calls), "private_config": bool(calls) and "/priv/config/kicad" in calls[-1],
            "out": p.stdout[-300:], "err": p.stderr[-300:]}


def view(o):
    return {k: v for k, v in o.items() if k not in ("out", "err")}


S = {}
for nm, mode in (("no_package", None), ("refused", "refuse"), ("accepted", "accept")):
    S[nm] = shell(nm, mode)
case("shell: no code package: the line, exit non-zero, no KiCad start", view(S["no_package"]))
case("shell: a package whose template kicad_env refuses: the line, exit non-zero, no KiCad start", view(S["refused"]))
case("shell: a package with the pinned template: the gate passes, KiCad on the private copy", view(S["accepted"]))

nbad = [x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %s, want %s)" % (json.dumps(got), json.dumps(want))))
for nm in S:
    if any(not x[1] for x in RES if x[0].startswith("shell")):
        print("  %s: stdout %r stderr %r" % (nm, S[nm]["out"], S[nm]["err"]))
print("FX-INSTALLGATE %s: %d cases, %d failed (work %s)" % ("PASS" if not nbad else "FAIL", len(RES), len(nbad), WORK))
sys.exit(1 if nbad else 0)
