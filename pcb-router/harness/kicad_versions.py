"""Which KiCad runs a step: the version registry (user 12-08: support each new KiCad release without per-release work).

Two roles, kept apart:
  - the JUDGE version (JUDGE, 9.0.8) measures every scored number (HT-35 U, DRC counts). It never changes with a new
    KiCad release, so a release never forces a re-measure. Moving the judge is a separate, deliberate decision.
  - an I/O version reads and writes a user's board. A board saved by a newer KiCad (its `(version N)` header is newer
    than the judge's newest readable format) is opened by the oldest SUPPORTED install that can read it.

The registry is <data root>/kicad_versions.json, written only by tools/kicad_bump/bump.py after a version passes its
checks. The judge's entry is built in (today's paths), so with no registry file and no PCB_KICAD_VER nothing changes.

Selection works through the overrides harness/kicad_env.py and harness/kicad_guard.py already read (PCB_KICAD_ROOT,
PCB_KICAD_CLI, PCB_KICAD_PY), plus PCB_KICAD_VER, PCB_KICAD_CFGDIR (the config folder name, "9.0" / "10.0"),
PCB_KICAD_TEMPLATE and PCB_KICAD_TEMPLATE_SHA (that version's pinned config template). apply() puts them into
os.environ, so this process, the launch guard and every child process agree on one install. Call it before the first
`import kicad_env` of the process.

Standard library only; no KiCad is started here.
"""
import json
import os
import re

JUDGE = "9.0.8"
JUDGE_BOARD_FORMAT = 20241229   # the newest .kicad_pcb `(version N)` KiCad 9.0.x reads and writes
OK_STATUSES = ("SUPPORTED", "SUPPORTED_SHIM")
KEYS = ("PCB_KICAD_VER", "PCB_KICAD_ROOT", "PCB_KICAD_CLI", "PCB_KICAD_PY", "PCB_KICAD_CFGDIR", "PCB_KICAD_TEMPLATE",
        "PCB_KICAD_TEMPLATE_SHA")


class UnsupportedBoardVersion(RuntimeError):
    """the board was saved by a KiCad newer than every SUPPORTED install"""


def data_root(env=None):
    env = os.environ if env is None else env
    if env.get("PCBR_DATA"):
        return env["PCBR_DATA"]
    return r"C:\Users\notin\pcb-route-data" if os.name == "nt" else os.path.expanduser("~/pcb-route-data")


def registry_path(env=None):
    env = os.environ if env is None else env
    return env.get("PCB_KICAD_REGISTRY") or os.path.join(data_root(env), "kicad_versions.json")


def cfg_dir(ver):
    """KiCad's config folder name for a version: 9.0.8 -> "9.0", 10.0.6 -> "10.0" """
    p = ver.split(".")
    return "%s.%s" % (p[0], p[1] if len(p) > 1 else "0")


def load(env=None):
    """{version: entry}. The judge's entry is always present; registry entries never replace it."""
    reg = {}
    try:
        with open(registry_path(env), encoding="utf-8") as f:
            reg = json.load(f).get("versions") or {}
    except (OSError, ValueError):
        reg = {}
    reg = {k: v for k, v in reg.items() if k != JUDGE}
    reg[JUDGE] = {"status": "SUPPORTED", "role": "judge", "board_format": JUDGE_BOARD_FORMAT, "builtin": True}
    return reg


def save_entry(ver, entry, env=None):
    """bump.py's write: one version's entry (never the judge's)."""
    if ver == JUDGE:
        raise ValueError("the judge entry is built in")
    p = registry_path(env)
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = {"versions": {}}
    doc.setdefault("versions", {})[ver] = entry
    tmp = p + ".tmp"
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
    os.replace(tmp, p)


_HDR = re.compile(r"\(\s*kicad_pcb\b.*?\(\s*version\s+(\d+)\s*\)(?:.*?\(\s*generator_version\s+\"([^\"]*)\"\s*\))?",
                  re.S)


def board_file_version(path):
    """(N, generator_version or None) from a .kicad_pcb header; (None, None) when it has none (a legacy file)."""
    with open(path, "rb") as f:
        head = f.read(8192).decode("utf-8", "replace")
    m = _HDR.search(head)
    if not m:
        return None, None
    return int(m.group(1)), m.group(2)


_NETROW = re.compile(r'^\s*\(net\s+(\d+)\s+"((?:[^"\\]|\\.)*)"\s*\)\s*$', re.M)


def board_net_table(path):
    """The net names of a board file's own `(net N "name")` table, by N (9.0 and older formats); [] when the file
    has none (KiCad 10 writes `(net "name")` with no numbers). Read from the text, no KiCad."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    rows = sorted((int(n), re.sub(r'\\(.)', r'\1', s)) for n, s in _NETROW.findall(text))
    return [s for n, s in rows if n > 0]


def net_order_file(board, env=None):
    """pipeline.py on a non-judge KiCad: write the board's own net order (board_net_table) to a temp JSON file and set
    PCBR_NET_ORDER to it, so router/py/ingest.py numbers nets as 9.0.8 does. -> the path, or None (no table)."""
    env = os.environ if env is None else env
    names = board_net_table(board)
    if not names:
        return None
    import tempfile
    fd, p = tempfile.mkstemp(prefix="pcbr_net_order_", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(names, f)
    env["PCBR_NET_ORDER"] = p
    return p


def _vkey(v):
    return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))


def pick(board_format, reg=None):
    """The version that runs a board of this format: the judge when it can read it, else the oldest SUPPORTED install
    whose board_format is at least the board's (oldest = closest to the judge's behaviour)."""
    reg = load() if reg is None else reg
    if board_format is None or board_format <= JUDGE_BOARD_FORMAT:
        return JUDGE
    ok = sorted((v for v, e in reg.items() if e.get("status") in OK_STATUSES and (e.get("board_format") or 0) >= board_format),
                key=_vkey)
    if not ok:
        known = ", ".join("%s (%s, format %s)" % (v, e.get("status"), e.get("board_format")) for v, e in sorted(reg.items()))
        raise UnsupportedBoardVersion(
            "the board's format (version %s) is newer than every supported KiCad: %s. Run tools/kicad_bump/bump.py for "
            "the KiCad release that saved it." % (board_format, known))
    return ok[0]


def env_for(ver, reg=None):
    """The override variables for one version ({} for the judge: today's defaults)."""
    if ver == JUDGE:
        return {}
    reg = load() if reg is None else reg
    e = reg.get(ver)
    if not e or e.get("status") not in OK_STATUSES:
        raise UnsupportedBoardVersion("KiCad %s is not a SUPPORTED entry of %s" % (ver, registry_path()))
    return overrides(ver, e)


def overrides(ver, e):
    """The override variables of one install entry (bump.py uses it for a candidate before it is registered)."""
    out = {"PCB_KICAD_VER": ver, "PCB_KICAD_ROOT": e["root"], "PCB_KICAD_CFGDIR": cfg_dir(ver),
           "PCB_KICAD_TEMPLATE": e["template"], "PCB_KICAD_TEMPLATE_SHA": e["template_sha256"]}
    if os.name != "nt":
        out["PCB_KICAD_CLI"] = e["cli"]
        out["PCB_KICAD_PY"] = e["py"]
    return out


def apply(ver, env=None):
    """Put one version's overrides into `env` (os.environ by default) and drop the others' -> the version."""
    env = os.environ if env is None else env
    if ver != JUDGE and env.get("PCB_JENV"):
        raise UnsupportedBoardVersion("KiCad %s under PCB_JENV: a scored or pinned job runs only on the judge %s"
                                      % (ver, JUDGE))
    for k in KEYS:
        if k in env and ver != JUDGE:
            env.pop(k)
    env.update(env_for(ver))
    return ver


def auto_for_board(path, env=None):
    """pipeline entry for a user's board: honour an explicit PCB_KICAD_VER, else pick by the board's header.
    -> (version, why)."""
    env = os.environ if env is None else env
    if env.get("PCB_KICAD_VER"):
        return env["PCB_KICAD_VER"], "PCB_KICAD_VER"
    n, gen = board_file_version(path)
    ver = pick(n)
    if ver != JUDGE:
        apply(ver, env)
    return ver, "board format %s (generator %s)" % (n, gen)


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "pick":
        n, gen = board_file_version(sys.argv[2])
        print(json.dumps({"board_format": n, "generator_version": gen, "version": pick(n)}))
    else:
        print(json.dumps(load(), indent=2, sort_keys=True))
