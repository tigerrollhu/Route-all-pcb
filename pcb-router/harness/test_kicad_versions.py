"""python -m pytest harness/test_kicad_versions.py  (no KiCad needed)"""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kicad_versions as kv  # noqa: E402


def _board(tmp_path, n, gen="9.0"):
    p = tmp_path / ("b%s.kicad_pcb" % n)
    p.write_text('(kicad_pcb\n\t(version %s)\n\t(generator "pcbnew")\n\t(generator_version "%s")\n)\n' % (n, gen))
    return str(p)


def _reg(tmp_path, monkeypatch, versions):
    p = tmp_path / "reg.json"
    p.write_text(json.dumps({"versions": versions}))
    monkeypatch.setenv("PCB_KICAD_REGISTRY", str(p))
    return p


def _e(fmt, status="SUPPORTED"):
    return {"status": status, "board_format": fmt, "root": "/opt/kicad/x", "py": "/opt/kicad/x/bin/kpython",
            "cli": "/opt/kicad/x/bin/kicad-cli", "template": "/t", "template_sha256": "ab"}


def test_header(tmp_path):
    assert kv.board_file_version(_board(tmp_path, 20241229)) == (20241229, "9.0")
    p = tmp_path / "legacy.kicad_pcb"
    p.write_text("PCBNEW-BOARD Version 1\n")
    assert kv.board_file_version(str(p)) == (None, None)


def test_judge_board_stays_on_judge(tmp_path, monkeypatch):
    _reg(tmp_path, monkeypatch, {"10.0.6": _e(20260206)})
    assert kv.pick(20241229) == kv.JUDGE
    assert kv.pick(20240108) == kv.JUDGE
    assert kv.pick(None) == kv.JUDGE


def test_newer_board_oldest_supported(tmp_path, monkeypatch):
    _reg(tmp_path, monkeypatch, {"10.0.8": _e(20260206), "10.0.6": _e(20260206), "10.0.7": _e(20260206, "BROKEN"),
                                 "11.0.0": _e(20270101)})
    assert kv.pick(20260206) == "10.0.6"
    assert kv.pick(20261001) == "11.0.0"
    with pytest.raises(kv.UnsupportedBoardVersion):
        kv.pick(20280101)


def test_no_registry_newer_board_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("PCB_KICAD_REGISTRY", str(tmp_path / "none.json"))
    with pytest.raises(kv.UnsupportedBoardVersion):
        kv.pick(20260206)


def test_registry_cannot_replace_judge(tmp_path, monkeypatch):
    _reg(tmp_path, monkeypatch, {kv.JUDGE: _e(1, "BROKEN")})
    assert kv.load()[kv.JUDGE]["status"] == "SUPPORTED"
    with pytest.raises(ValueError):
        kv.save_entry(kv.JUDGE, {})


def test_apply_and_jenv(tmp_path, monkeypatch):
    _reg(tmp_path, monkeypatch, {"10.0.6": _e(20260206)})
    env = {"PCB_KICAD_ROOT": "/old"}
    kv.apply("10.0.6", env)
    assert env["PCB_KICAD_VER"] == "10.0.6" and env["PCB_KICAD_ROOT"] == "/opt/kicad/x"
    assert env["PCB_KICAD_CFGDIR"] == "10.0"
    with pytest.raises(kv.UnsupportedBoardVersion):
        kv.apply("10.0.6", {"PCB_JENV": "/j.json"})


def test_auto_for_board(tmp_path, monkeypatch):
    _reg(tmp_path, monkeypatch, {"10.0.6": _e(20260206)})
    env = {}
    assert kv.auto_for_board(_board(tmp_path, 20241229), env)[0] == kv.JUDGE and env == {}
    assert kv.auto_for_board(_board(tmp_path, 20260206, "10.0"), env)[0] == "10.0.6"
    assert env["PCB_KICAD_VER"] == "10.0.6"


def test_board_net_table(tmp_path):
    p = tmp_path / "n.kicad_pcb"
    p.write_text('(kicad_pcb\n\t(version 20241229)\n\t(net 0 "")\n\t(net 2 "/B")\n\t(net 1 "/A \\"x\\"")\n'
                 '\t(footprint "R" (pad "1" smd (net 1 "/A \\"x\\"")))\n)\n')
    assert kv.board_net_table(str(p)) == ['/A "x"', "/B"]
    q = tmp_path / "m.kicad_pcb"
    q.write_text('(kicad_pcb\n\t(version 20260206)\n\t(footprint "R" (pad "1" smd (net "/A")))\n)\n')
    assert kv.board_net_table(str(q)) == []
    env = {}
    path = kv.net_order_file(str(p), env)
    assert env["PCBR_NET_ORDER"] == path and json.load(open(path)) == ['/A "x"', "/B"]
    assert kv.net_order_file(str(q), {}) is None


def _kicad_env_values(extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PCB_")}
    env.update(extra)
    code = ("import sys; sys.path.insert(0, %r); import kicad_env as k; import json; "
            "print(json.dumps([k.KICAD_VER, k.KICAD_VERSION_DIR, k.KICAD_ROOT, k.PC_TEMPLATE[1], k.BOX_TEMPLATE[1]]))"
            % HERE)
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def test_kicad_env_default_unchanged():
    rc, out, err = _kicad_env_values({})
    assert rc == 0, err
    ver, cfgdir, root, pc_sha, box_sha = json.loads(out)
    assert (ver, cfgdir) == ("9.0.8", "9.0")
    assert root.endswith("KiCad9") or "PCB_KICAD_ROOT" in os.environ
    assert pc_sha.startswith("de5f9fa0") and box_sha.startswith("9ca2a6d0")


def test_kicad_env_other_version():
    rc, out, err = _kicad_env_values({"PCB_KICAD_VER": "10.0.6", "PCB_KICAD_CFGDIR": "10.0", "PCB_KICAD_ROOT": "X:\\k10",
                                      "PCB_KICAD_TEMPLATE": "X:\\t", "PCB_KICAD_TEMPLATE_SHA": "cafe"})
    assert rc == 0, err
    ver, cfgdir, root, pc_sha, box_sha = json.loads(out)
    assert (ver, cfgdir, root, pc_sha, box_sha) == ("10.0.6", "10.0", "X:\\k10", "cafe", "cafe")


def test_kicad_env_refuses_other_version_without_template_or_under_jenv():
    rc, out, err = _kicad_env_values({"PCB_KICAD_VER": "10.0.6"})
    assert rc != 0 and "PCB_KICAD_TEMPLATE" in err
    rc, out, err = _kicad_env_values({"PCB_KICAD_VER": "10.0.6", "PCB_KICAD_TEMPLATE": "t", "PCB_KICAD_TEMPLATE_SHA": "s",
                                      "PCB_JENV": "j.json"})
    assert rc != 0 and "PCB_JENV" in err
