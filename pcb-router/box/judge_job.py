"""judge_job.py: the scored setup of a judge-only driver, one implementation for the rejudge drivers (JUDGE_MERGED.md
1.1, 1.8, 3.1-3.7, 5.7; owner G).

  scored(jenv, pin, pin_root, template=None, boards=None)  before the first board: JENV.json read (environment id =
        its sha256), the config template's listing hash checked against it, the language in force against its
        language (harness/kicad_env.language_now, as box/run_set.py start checks it), every 3.2 item measured again
        (box/jenv.py remeasure; any difference: SystemExit; M15, JM:234), the pin's manifest loaded
        (sha256) and, with `boards`, every board checked against the pin (pinseed.preflight). Any problem: SystemExit,
        before a board starts. -> cfg {environment_id, jenv, template, template_sha256, pin {id, manifest,
        manifest_sha256, root}}
  job(out, bid, cfg, base)  a fresh job dir <out>\\kcfg\\<id>[.r<n>] with its config copies (box/kcfg.py: a rerun is a
        new job, 3.4); -> (the env of the job's process: base + the judge copy's variables + PCB_JENV, meta with
        kicad_cli {path, sha256, version}, M15)
  env_job(job_dir, jenv, template=None)  the same for a judge-only driver without a pin (3.2's code line: run_judge,
        m5c_judge, m5c_s0j, abj_humans): JENV.json's template, hash-checked, a fresh job dir job_dir[.r<n>]; -> (the
        variables to set on the job's process: the judge copy's + PCB_JENV, meta)
  seed(cfg, bid, jd)        the board's pinned files into its judge dir, checked (pinseed.seed; the manifest must
        still have the sha256 the run recorded)
  write_run_record(path, argv, env, meta, **extra)  the job's run record (RUN_RECORDS.md rules 1-2, M15) before its
        process starts: box/jenv.py run_record + job_dir, kcfg, environment_id and extra
  row_language(env=None)    a row's kicad_language: the language the job's config copy names (Windows), else None
  kept_files(bd, row)       5.7: the copper the run kept: kept.routes and kept_board.pcbr (board.pcbr when the
        candidate's board was the board's own) where a candidate was kept, else opt.routes and board.pcbr
Imports kicad_env from the caller's sys.path (the code dir's harness, put first by the driver's setup).
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.append(HERE)
import kcfg  # noqa: E402
import pinseed  # noqa: E402


def read_jenv(jenv, template=None):
    """-> (environment id, JENV.json content, template dir, its listing hash); the template's hash is checked."""
    if not jenv:
        raise SystemExit("a judge-only driver needs --jenv, the pinned environment's JENV.json (JUDGE_MERGED 3.2, 3.8)")
    with open(jenv, "rb") as f:
        jb = f.read()
    j = json.loads(jb.decode("utf-8"))
    t = j.get("kicad_config_template") or {}
    tpl = os.path.abspath(template or t.get("path") or "")
    want = t.get("listing_sha256")
    try:
        kcfg.check(tpl, want)
    except ValueError as e:
        raise SystemExit("config template: %s" % e)
    return hashlib.sha256(jb).hexdigest(), j, tpl, want


def _fresh(d):
    base_d, n = d, 0
    while os.path.exists(d):
        n += 1
        d = "%s.r%d" % (base_d, n)
    return d


def env_job(job_dir, jenv, template=None):
    eid, _, tpl, want = read_jenv(jenv, template)
    d = _fresh(job_dir)
    j = kcfg.job_env(d, tpl, want)
    v = dict(j["judge_env"], PCB_JENV=os.path.abspath(jenv))
    return v, {"job_dir": d, "kcfg": j["kcfg"]["judge"], "environment_id": eid, "template_sha256": want}


def scored(jenv, pin, pin_root, template=None, boards=None):
    import kicad_env
    if not jenv or not pin or not pin_root:
        raise SystemExit("a judge-only scored driver needs --jenv, --pin and --pin-root (JUDGE_MERGED 1.1, 3.8)")
    eid, j, tpl, want = read_jenv(jenv, template)
    probe = kcfg.env_for(tpl, os.path.join(tpl, "_probe_cache"), tpl, os.name == "nt")
    now = kicad_env.language_now(dict(os.environ, **probe))
    if now != j.get("language"):
        raise SystemExit("language in force %r is not JENV.json's %r (JUDGE_MERGED 3.6)" % (now, j.get("language")))
    import jenv as jenv_mod
    diff = jenv_mod.remeasure(j, template=tpl)   # M15 (JM:234, J-A-31): every 3.2 item again, before the first board
    if diff:
        raise SystemExit("JENV.json %s: this machine measures %d of its items differently, the run does not start "
                         "(JUDGE_MERGED 3.2, M15): %s" % (jenv, len(diff), diff[:12]))
    man, msha = pinseed.load(os.path.abspath(pin))
    root = os.path.abspath(pin_root)
    if boards is not None:
        probs = pinseed.preflight(man, root, boards)
        if probs:
            raise SystemExit("pin %s: %d problems before the first board, the run does not start (1.8): %s" % (
                man.get("pin_id"), len(probs), probs[:5]))
    return {"environment_id": eid, "jenv": os.path.abspath(jenv), "template": tpl,
            "template_sha256": want, "kicad_cli": (j.get("kicad") or {}).get("kicad_cli"),
            "pin": {"id": man.get("pin_id"), "manifest": os.path.abspath(pin), "manifest_sha256": msha, "root": root}}


def job(out, bid, cfg, base):
    import jenv as jenv_mod
    d = _fresh(os.path.join(out, "kcfg", bid))
    j = kcfg.job_env(d, cfg["template"], cfg["template_sha256"])
    env = {k: v for k, v in base.items() if k not in kcfg.PER_JOB_KEYS}
    env.update(j["judge_env"])   # every KiCad step of a rejudge is a judge step
    env["PCB_JENV"] = cfg["jenv"]
    return env, {"job_dir": d, "kcfg": j["kcfg"]["judge"], "environment_id": cfg["environment_id"],
                 "kicad_cli": jenv_mod.kicad_cli_record(cfg["kicad_cli"], env=env)}   # M15: the job ledger's kicad-cli


def write_run_record(path, argv, env, meta, **extra):
    """RUN_RECORDS.md rules 1-2 (AUDIT_MERGED M15, JM 5.6; JM 3.4: the job's copy): a rejudge job's run record at
    path, next to its log, before its process starts: box/jenv.py run_record of the process plus the job's job_dir,
    kcfg and environment_id (job()'s meta) and extra. -> the record."""
    import jenv as jenv_mod
    rec = jenv_mod.run_record(argv, cwd=os.getcwd(), env=env, extra=dict(
        extra, job_dir=meta.get("job_dir"), kcfg=meta.get("kcfg"), environment_id=meta.get("environment_id")))
    jenv_mod.write_run_record(path, rec)
    return rec


def row_language(env=None):
    """The row's `kicad_language` (RULES_GAPS 11-16 18:18; the pin manifest's name): the language the job's config
    copy in force names (kcfg.env_language: Windows only, else None)."""
    return kcfg.env_language(dict(os.environ) if env is None else env)


def seed(cfg, bid, jd):
    man, msha = pinseed.load(cfg["pin"]["manifest"])
    if msha != cfg["pin"]["manifest_sha256"]:
        return {"ok": False, "pin_id": man.get("pin_id"), "manifest_sha256": msha, "files": 0,
                "problems": ["manifest sha256 %s, the run recorded %s" % (msha, cfg["pin"]["manifest_sha256"])]}
    return pinseed.seed(man, msha, cfg["pin"]["root"], bid, jd)


def kept_files(bd, row):
    """-> (routes path, board path, label) of the copper the run kept (5.7; tools/valid.py kept_files' rule)."""
    if row.get("kept_gen") not in (None, "base"):
        kb = os.path.join(bd, "kept_board.pcbr")
        return (os.path.join(bd, "kept.routes"), kb if os.path.exists(kb) else os.path.join(bd, "board.pcbr"),
                "kept %s" % row.get("kept_gen"))
    return os.path.join(bd, "opt.routes"), os.path.join(bd, "board.pcbr"), "base"
