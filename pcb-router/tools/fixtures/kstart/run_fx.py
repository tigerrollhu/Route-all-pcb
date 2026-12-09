"""FX-KSTART: every KiCad start under box/ goes through the private-config helper (coordinator 11-17 01:58 on J's
line 25; JUDGE_MERGED:246, JM 3.4 bullet 5), against expected.json (written before the code).

  venv python -B -I tools/fixtures/kstart/run_fx.py [--work DIR]

Light: no KiCad; the helper CLI runs a python child only. Nothing is deleted.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(R, "box"))
import kstart  # noqa: E402
import kcfg  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_kstart_")
os.makedirs(WORK, exist_ok=True)
RES = []


def case(name, got, want):
    RES.append((name, got == want, got, want))


KP = ('kpriv() {\n  local c; c=$(readlink -f /root/pcbr/code/current)\n'
      '  python3 -B "$c/harness/kicad_env.py" run -- "$@"\n}\n')
SH = {
    "sh: kicad-cli version with no helper: a start, not routed": "kicad-cli version | head -1\n",
    "sh: kpriv kicad-cli version, kpriv defined with kicad_env.py run --: routed": KP + "kpriv kicad-cli version\n",
    "sh: kpriv used but not defined in the file: not routed": "kpriv kicad-cli version\n",
    "sh: python3 -c 'import pcbnew' inside $(...) with no helper: not routed":
        "echo \"pcbnew $(timeout 60 /usr/bin/python3 -c 'import pcbnew; print(pcbnew.Version())')\"\n",
    "sh: kpriv timeout 60 /usr/bin/python3 -c 'import pcbnew': routed":
        KP + "echo \"$(kpriv timeout 60 /usr/bin/python3 -c 'import pcbnew; print(1)')\"\n",
    "sh: a python heredoc that imports pcbnew, no helper: not routed": "/usr/bin/python3 - <<'EOF'\nimport pcbnew\nEOF\n",
    "sh: kpriv python3 - <<'EOF' heredoc that imports pcbnew: routed":
        KP + "kpriv timeout 9 /usr/bin/python3 - > out.txt 2>&1 <<'EOF'\nimport pcbnew\nEOF\n",
    "sh: a loop over kicad-cli paths running $c version: not routed":
        "for c in /usr/local/bin/kicad-cli /usr/bin/kicad-cli; do [ -x $c ] && echo \"$($c version)\"; done\n",
    "sh: a file written by cat > f <<EOF importing pcbnew, then python3 f: not routed":
        "cat > /tmp/t.py <<'EOF'\nimport pcbnew\nEOF\ntimeout 60 /usr/bin/python3 /tmp/t.py\n",
    "sh: command -v kicad-cli, ls of kicad-cli, pgrep kicad-cli, a comment: no start":
        "command -v kicad-cli && echo yes\nls /usr/bin/kicad-cli\necho \"$(pgrep -fc kicad-cli)\"\n# kicad-cli version\n",
    "sh: the helper inline (python3 \"$c/harness/kicad_env.py\" run -- kicad-cli version): routed":
        "python3 -B \"$c/harness/kicad_env.py\" run -- kicad-cli version\n",
}
PY = {
    "py: subprocess.run([KICAD_PY, ...], env=kicad_env()): routed":
        "import subprocess\nfrom kicad_env import KICAD_PY, kicad_env\nsubprocess.run([KICAD_PY, 'x.py'], env=kicad_env())\n",
    "py: subprocess.run([KICAD_CLI, 'version']) with no env: not routed":
        "import subprocess\nfrom kicad_env import KICAD_CLI\nsubprocess.run([KICAD_CLI, 'version'])\n",
    "py: subprocess.run(cmd, env=env) with cmd = [KPY, ...] and env = dict(os.environ): not routed":
        "import os, subprocess\nKPY = '/usr/bin/python3'\ncmd = [KPY, 'x.py']\nenv = dict(os.environ)\n"
        "subprocess.run(cmd, env=env)\n",
    "py: subprocess.run(cmd, env=job['judge_env']) with cmd naming kicad-cli: routed":
        "import subprocess\njob = {}\ncmd = ['kicad-cli', 'version']\nsubprocess.run(cmd, env=job['judge_env'])\n",
    "py: a run(argv, env) helper whose callers pass [KPY, ...] and an env made by hand: not routed":
        "import os, subprocess\ndef run(argv, env):\n    return subprocess.Popen(argv, env=env)\n"
        "KPY = '/usr/bin/python3'\ndef go():\n    e = dict(os.environ)\n    run([KPY, 'a.py'], e)\n",
    "py: subprocess.Popen([sys.executable, KENV, 'run', '--'] + argv): routed (the helper itself)":
        "import subprocess, sys\ndef run(argv, env):\n    return subprocess.Popen([sys.executable, KENV, 'run', '--'] + argv, env=env)\n"
        "KPY = '/usr/bin/python3'\nKENV = 'kicad_env.py'\ndef go():\n    run([KPY, 'a.py'], {})\n",
    "py: subprocess.run(['git', 'status']): no start": "import subprocess\nsubprocess.run(['git', 'status'])\n",
}
S = EXP["scanner"]
for k, t in SH.items():
    case(k, [[r["line"], r["routed"]] for r in kstart.scan_sh("t.sh", t)], S[k])
for k, t in PY.items():
    case(k, [[r["line"], r["routed"]] for r in kstart.scan_py("t.py", t)], S[k])

B = EXP["box tree"]
res = kstart.scan(os.path.join(R, "box"))
bad = ["%s:%d %s" % (r["file"], r["line"], r["text"][:90]) for r in res if not r["routed"]]
case("box: unrouted", bad, B["every KiCad start under box/ goes through the helper (the unrouted list)"])
files = {r["file"] for r in res}
case("box: starts found", len(res) >= 20 and "box.sh" in files and "install.sh" in files and any(f.endswith(".py") for f in files),
     B["the scan finds starts in box.sh, install.sh and the .py drivers (at least 20)"])

H = EXP["helper CLI"]
KENV = os.path.join(R, "harness", "kicad_env.py")
PCT = os.path.join(R, "box", "kcfg_templates", "pc_first_908")
BXT = os.path.join(R, "box", "kcfg_templates", "box_first_908")
# Line 53 (coordinator 11-18 06:2x): each platform's own pinned template and wants. On the PC: the pinned PC template
# is copied, and with no pair and no template the helper refuses. On Linux kicad_env copies only the pinned box
# template, and with no template at all it copies that one (JM 3.4 bullet 5, 01:58), so its refusal is a template
# that is not the pinned box template (the PC's)
ON_PC = os.name == "nt"
if not ON_PC:
    H = EXP["helper CLI (Linux)"]
tpl = os.path.join(WORK, "pc_pinned_copy" if ON_PC else "box_pinned_copy")
if not os.path.exists(tpl):
    kcfg.fresh_copy(PCT if ON_PC else BXT, tpl)
other = os.path.join(WORK, "pc_template_on_linux")
if not ON_PC and not os.path.exists(other):
    kcfg.fresh_copy(PCT, other)
root = os.path.join(WORK, "kcfg_root")
probe = [sys.executable, "-c", "import os; print('CFG=' + os.environ.get('KICAD_CONFIG_HOME', ''))"]
base = {k: v for k, v in os.environ.items() if not k.startswith(("KICAD_", "PCB_KICAD", "PCB_JENV", "XDG_",
                                                                 "PCBR_KICAD_JOBDIR"))}   # no job key (Line 53)


def helper(args, env):
    return subprocess.run([sys.executable, "-B", KENV] + args, capture_output=True, text=True, env=env, timeout=120)


p = helper(["run", "--"] + probe, dict(base, PCB_KICAD_TEMPLATE=tpl, PCB_KICAD_CFG_ROOT=root))
cfg = [x[4:] for x in p.stdout.splitlines() if x.startswith("CFG=")]
case("CLI: a private copy", p.returncode == 0 and bool(cfg) and os.path.normcase(cfg[0]).startswith(os.path.normcase(root))
     and kcfg.listing(os.path.dirname(cfg[0]))["listing_sha256"] == kcfg.listing(PCT if ON_PC else BXT)["listing_sha256"],
     H["kicad_env.py run -- <python printing its KICAD_CONFIG_HOME>, PC, PCB_KICAD_TEMPLATE = the pinned PC template's bytes: "
       "rc 0, a private copy under PCB_KICAD_CFG_ROOT"] if ON_PC else
     H["kicad_env.py run -- <python printing its KICAD_CONFIG_HOME>, Linux, PCB_KICAD_TEMPLATE = the pinned box template's "
       "bytes: rc 0, a private copy under PCB_KICAD_CFG_ROOT"])
p = helper(["run", "--"] + probe, dict(base, PCB_KICAD_CFG_ROOT=root) if ON_PC else
           dict(base, PCB_KICAD_TEMPLATE=other, PCB_KICAD_CFG_ROOT=root))
case("CLI: refused", p.returncode == 78 and p.stderr.startswith("kicad_env refused") and "CFG=" not in p.stdout,
     H["kicad_env.py run -- <command>, PC, no pair and no template: rc 78, stderr starts 'kicad_env refused', the command not run"]
     if ON_PC else
     H["kicad_env.py run -- <command>, Linux, PCB_KICAD_TEMPLATE = a template that is not the pinned box template (the "
       "PC's): rc 78, stderr starts 'kicad_env refused', the command not run"])
p = helper(probe[1:], dict(base, PCB_KICAD_TEMPLATE=tpl, PCB_KICAD_CFG_ROOT=root))
case("CLI: usage", p.returncode == 2 and "CFG=" not in p.stdout, H["kicad_env.py with no 'run --': rc 2, the command not run"])

nbad = [x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("FX-KSTART %s: %d cases, %d failed (work %s)" % ("PASS" if not nbad else "FAIL", len(RES), len(nbad), WORK))
sys.exit(1 if nbad else 0)
