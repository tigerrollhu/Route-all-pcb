"""Every place under box/ that starts KiCad, and whether it goes through the private-config helper (JM 3.4 bullet 5:
"every KiCad process we start, scored or not, has KICAD_CONFIG_HOME and KICAD_CACHE_HOME set to a private copy of the
pinned template"; coordinator 11-17 01:58 on J's line 25). Static, standard library only.

A KiCad start:
  - .py: a call of subprocess.run / Popen / call / check_call / check_output / os.system whose command (the first
    argument, or what the function assigns to the name passed there) names kicad-cli or KiCad's python: KICAD_CLI,
    KICAD_PY, KPY, KCLI, kicad_cli, kicad_py, PCB_KICAD_PY, "kicad-cli" or "pcbnew".
    Routed when its env= is harness kicad_env() (kicad_env(...) / ke.kicad_env(...)), a job's kcfg pair
    (["env"] / ["judge_env"] of box/kcfg.job_env, job_env(...)), or a name the function assigns from one of them.
  - .sh: a line, outside heredoc bodies and comments, that runs kicad-cli (kicad-cli <subcommand>, or $v <subcommand>
    with v a loop variable over kicad-cli paths), or a python whose -c code or heredoc imports pcbnew.
    Routed when the start is preceded on its line by the helper: `kicad_env.py" run --`, `kicad_env.py run --`, or
    `kpriv ` (a shell function of the same file whose body runs harness/kicad_env.py run --).
  python -B -I kstart.py <box dir>   -> JSON {"starts": [...], "unrouted": [...]}
"""
import ast
import json
import os
import re
import sys

KTOK = re.compile(r"KICAD_CLI|KICAD_PY|\bKPY\b|\bKCLI\b|\bkicad_cli\b|\bkicad_py\b|PCB_KICAD_PY|kicad-cli|pcbnew")
ROUTED_PY = re.compile(r"kicad_env\s*\(|private_config\s*\(|\[\s*[\"'](?:env|judge_env)[\"']\s*\]|job_env\s*\(")
ROUTED_CMD = re.compile(r"kicad_env\.py|\bKENV\b")   # the command is the helper itself: kicad_env.py run -- ...
SUBPROC = {"run", "Popen", "call", "check_call", "check_output", "system"}
SKIP_DIRS = {"kcfg_templates", "__pycache__", ".git"}


def _src(text, node):
    return ast.get_source_segment(text, node) or ""


def _assigned(fn_node, text, name):
    out = []
    for n in ast.walk(fn_node):
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            out.append(_src(text, n.value))
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and isinstance(n.target, ast.Name) and n.target.id == name:
            out.append(_src(text, n.value) if n.value is not None else "")
        elif isinstance(n, ast.arg) and n.arg == name:
            out.append("<param>")
    return out


def scan_py(path, text):
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return [{"file": path, "line": getattr(e, "lineno", 0), "kind": "py", "routed": False, "why": "syntax error",
                 "text": ""}]
    parents = {}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p):
            parents[c] = p

    def scope(n):
        while n in parents:
            n = parents[n]
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return n
        return tree

    def name_src(sc, node):
        """the source of node, plus what its scope and the scopes around it assign to it when it is a name"""
        s = [_src(text, node)]
        if isinstance(node, ast.Name):
            s += _assigned(sc, text, node.id)
            up = sc
            while up in parents:
                up = parents[up]
                if isinstance(up, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    s += _assigned(up, text, node.id)
        return s

    def callers(fn, idx, kw):
        """the sources (and their names' assignments) of argument idx / keyword kw at every call of function fn"""
        out = []
        for c in ast.walk(tree):
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == fn:
                node = c.args[idx] if idx < len(c.args) else next((k.value for k in c.keywords if k.arg == kw), None)
                if node is not None:
                    out += name_src(scope(c), node)
        return out

    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        nm = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
        base = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
        if nm not in SUBPROC or base not in ("subprocess", "os", "sp") or not n.args:
            continue
        sc = scope(n)
        a0 = n.args[0]
        cmd = name_src(sc, a0)
        params = [x.arg for x in sc.args.args] if isinstance(sc, (ast.FunctionDef, ast.AsyncFunctionDef)) else []
        if isinstance(a0, ast.Name) and a0.id in params:   # the command is a parameter: what the callers pass
            cmd += callers(sc.name, params.index(a0.id), a0.id)
        if any(ROUTED_CMD.search(s) for s in cmd[:1]):
            routed, why = True, "the helper (kicad_env.py run --)"
        elif not any(KTOK.search(s) for s in cmd):
            continue
        else:
            env = [k for k in n.keywords if k.arg == "env"]
            routed, why = False, "no env="
            if env:
                srcs = name_src(sc, env[0].value)
                if isinstance(env[0].value, ast.Name) and env[0].value.id in params:
                    srcs += callers(sc.name, params.index(env[0].value.id), env[0].value.id)
                routed = any(ROUTED_PY.search(s) for s in srcs)
                why = "env=%s" % srcs[0][:80]
        out.append({"file": path, "line": n.lineno, "kind": "py", "routed": routed, "why": why,
                    "text": text.splitlines()[n.lineno - 1].strip()[:160]})
    return out


PYCMD = r"(?:(?:[\w./${}-]*/)?python3?(?:\.\d+)?|\$\{?\w*PY\w*\}?%s)"
SH_ROUTE = re.compile(r"kicad_env\.py\"?\s+run\s+--|\bkpriv\s")
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")


def scan_sh(path, text):
    lines = text.splitlines()
    out = []
    kpriv_ok = bool(re.search(r"kpriv\s*\(\)\s*\{(?:.|\n)*?kicad_env\.py\"?\s+run\s+--", text))
    cli_vars = set(re.findall(r"for\s+(\w+)\s+in\s+[^;]*kicad-cli", text))
    py_vars = set(re.findall(r"for\s+(\w+)\s+in\s+[^;]*python3", text))
    pyv = "".join("|\\$\\{?%s\\}?" % re.escape(v) for v in sorted(py_vars))
    pycmd = PYCMD % pyv
    cli_re = re.compile(r"(?<![\w./-])(?:[\w./${}-]*/)?kicad-cli\s+(?:version|pcb|sch|sym|fp|jobset)\b" +
                        "".join(r"|\$\{?%s\}?\s+(?:version|pcb|sch|sym|fp)\b" % re.escape(v) for v in sorted(cli_vars)))
    pyc_re = re.compile(pycmd + r"(?=[\s)])[^|;&]*?\s-c\s+(['\"])(?:(?!\1).)*pcbnew")
    py_any = re.compile(pycmd + r"(?=[\s)])")
    written = {}   # path -> True when a heredoc written there imports pcbnew
    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        body, nxt = "", i + 1
        m = HEREDOC.search(ln) if not s.startswith("#") else None
        if m:
            j = i + 1
            while j < len(lines) and lines[j].strip() != m.group(1):
                j += 1
            body, nxt = "\n".join(lines[i + 1:j]), j + 1
            w = re.search(r"cat\s+>\s*(\S+)\s*<<", ln)
            if w and "pcbnew" in body:
                written[w.group(1).strip("'\"")] = True
        if s and not s.startswith("#"):
            hits = [x.start() for x in cli_re.finditer(ln)] + [x.start() for x in pyc_re.finditer(ln)]
            if m and "pcbnew" in body and not re.search(r"cat\s+>", ln[:m.start()]):
                hits += [x.start() for x in py_any.finditer(ln[:m.start()])][:1]
            for wp in written:
                for x in py_any.finditer(ln):
                    if wp in ln[x.end():]:
                        hits.append(x.start())
            for h in sorted(set(hits)):
                r = SH_ROUTE.search(ln[:h])
                routed = bool(r) and (not r.group(0).startswith("kpriv") or kpriv_ok)
                out.append({"file": path, "line": i + 1, "kind": "sh", "routed": routed, "text": s[:160],
                            "why": "helper" if routed else "no helper before the start"})
        i = nxt
    return out


def scan(box):
    res = []
    for dp, dn, fn in os.walk(box):
        dn[:] = sorted(d for d in dn if d not in SKIP_DIRS)
        for n in sorted(fn):
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, box).replace(os.sep, "/")
            if n.endswith(".py"):
                res += scan_py(rel, open(p, encoding="utf-8", errors="replace").read())
            elif n.endswith(".sh"):
                res += scan_sh(rel, open(p, encoding="utf-8", errors="replace").read())
    return res


def main():
    box = sys.argv[1]
    res = scan(box)
    print(json.dumps({"starts": res, "unrouted": [r for r in res if not r["routed"]]}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
