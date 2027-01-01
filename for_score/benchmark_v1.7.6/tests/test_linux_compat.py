"""Platform checks that also run without a KiCad installation."""
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common17 as common
import generate_linux_lock as generator
import init_cases
import runtime_id
import tournament


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=common.BASE / 'tests')))
        # Do not replace os.name globally. pathlib must keep using the host filesystem.
        self.host = SimpleNamespace(name='posix', environ={}, access=Mock(), X_OK=os.X_OK)
        self.enterContext(patch.object(common, 'os', self.host))

    def test_cli_precedence(self):
        self.host.name = 'nt'
        self.host.environ['KICAD_CLI'] = 'override'
        self.assertEqual(common.find_kicad_cli('argument'), Path('argument'))
        self.assertEqual(common.find_kicad_cli(), Path('override'))
        self.host.environ.clear()
        self.assertEqual(common.find_kicad_cli(), Path(sys.executable).with_name('kicad-cli.exe'))
        self.host.name = 'posix'
        with patch.object(shutil, 'which', return_value='path-entry') as which:
            self.assertEqual(common.find_kicad_cli(), Path('path-entry'))
            which.assert_called_once_with('kicad-cli')

    def test_cli_sibling_must_be_executable(self):
        sibling = self.root / 'kicad-cli'
        sibling.touch()
        with patch.object(shutil, 'which', return_value=None), patch.object(sys, 'executable', str(self.root / 'python')):
            self.host.access.return_value = True
            self.assertEqual(common.find_kicad_cli(), sibling)
            self.host.access.return_value = False
            with self.assertRaisesRegex(ValueError, 'KICAD_CLI'):
                common.find_kicad_cli()

    def test_frozen_windows_lock_and_pin(self):
        self.host.name = 'nt'
        self.assertEqual(common.platform_tag(), 'windows')
        self.assertEqual(common.environment_lock_path(), common.BASE / 'environment_lock.json')
        self.assertEqual(common.sha(common.environment_lock_path()),
                         '623a8ab1843de8947af7d9d3896f373d0fceffce0bb00a8f288159e926c5741a')
        init_cases.verify_engine()

    def test_active_lock_and_source_identity(self):
        for p in common.BASE.glob('*.py'):
            shutil.copyfile(p, self.root / p.name)
        shutil.copyfile(common.BASE / 'config.json', self.root / 'config.json')
        with patch.multiple(common, BASE=self.root, VENDOR=self.root / 'vendor'):
            windows = self.root / 'environment_lock.json'
            linux = self.root / 'environment_lock.linux.json'
            self.assertEqual(common.environment_lock_path(), linux)
            windows.write_bytes(b'original')
            with self.assertRaisesRegex(ValueError, 'generate_linux_lock.py'):
                common.engine_sha()
            linux.write_bytes(b'original')
            first = common.engine_sha()
            windows.write_bytes(b'changed')
            self.assertEqual(common.engine_sha(), first)
            self.host.name = 'nt'
            second = common.engine_sha()
            linux.write_bytes(b'changed')
            self.assertEqual(common.engine_sha(), second)
            windows.write_bytes(b'original')
            self.assertNotEqual(common.engine_sha(), second)
            self.host.name = 'posix'
            self.assertNotEqual(common.engine_sha(), first)
            linux.write_bytes(b'original')
            (self.root / 'init_cases.py').write_bytes(b'changed')
            self.assertNotEqual(common.engine_sha(), first)

    def test_linux_pin_generation_and_enforcement(self):
        pins = self.root / 'engine_locks.json'
        lock = self.root / 'environment_lock.linux.json'
        common.dump(pins, dict(windows='keep', linux=None))
        runtime = dict(platform='linux', arch='x86_64', kicad='10.0.6')
        pcbnew = SimpleNamespace(GetBuildVersion=lambda: runtime['kicad'])
        self.enterContext(patch.dict(sys.modules, pcbnew=pcbnew))
        self.enterContext(patch.object(runtime_id, 'runtime_lock', return_value=runtime))
        self.enterContext(patch.object(common, 'environment_lock_path', return_value=lock))
        self.enterContext(patch.object(init_cases, 'ENGINE_LOCKS', pins))
        self.enterContext(patch.multiple(generator, os=self.host, BASE=self.root, ENGINE_LOCKS=pins,
                                         environment_lock_path=lambda: lock, configure=Mock()))
        self.host.name = 'nt'
        with self.assertRaisesRegex(ValueError, 'Linux'):
            generator.main()
        self.host.name = 'posix'
        with patch.object(pcbnew, 'GetBuildVersion', return_value='10.0.5'):
            with self.assertRaisesRegex(ValueError, '10.0.6'):
                generator.main()
        self.assertFalse(lock.exists())
        common.dump(lock, {})
        with self.assertRaisesRegex(ValueError, 'unset.*generate_linux_lock.py'):
            init_cases.verify_engine()
        with patch('sys.stdout', new_callable=io.StringIO) as out:
            generator.main()
        self.assertEqual(common.read(lock), runtime)
        self.assertEqual(common.read(pins), dict(windows='keep', linux=common.engine_sha()))
        self.assertEqual(common.parse(out.getvalue())['engine_sha'], common.engine_sha())
        init_cases.verify_engine()
        common.dump(lock, {})
        with self.assertRaisesRegex(ValueError, 'mismatch.*generate_linux_lock.py'):
            init_cases.verify_engine()

    def test_linux_runtime_inventory(self):
        def file(name):
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(name.encode())
            return p

        python, cli = file('bin/python3'), file('bin/kicad-cli')
        pcb, ext = file('pcbnew.py'), file('_pcbnew.so')
        sh_ext, np_ext = file('shapely/lib.so'), file('numpy/_core/_multiarray_umath.so')
        kiface = file('lib/x86_64-linux-gnu/kicad/_pcbnew.kiface')
        plugin = file('lib/kicad/libcommon.so.10')
        linked = file('lib/libkicad_common.so.10')
        geos, bundled = file('lib/libgeos.so.3'), file('shapely.libs/libgeos_c.so.1')
        blas = file('numpy.libs/libblas.so.1')
        unrelated = file('bin/unrelated.so')
        core = SimpleNamespace(_multiarray_umath=SimpleNamespace(__file__=np_ext))
        np = SimpleNamespace(__file__=file('numpy/__init__.py'), __version__='2', _core=core)
        sh = SimpleNamespace(__file__=file('shapely/__init__.py'), __version__='2',
                             geos_version_string='3', lib=SimpleNamespace(__file__=sh_ext))
        modules = {'pcbnew': SimpleNamespace(__file__=pcb, GetBuildVersion=lambda: '10.0.6'),
                   '_pcbnew': SimpleNamespace(__file__=ext), 'wx': SimpleNamespace(version=lambda: '4'),
                   'numpy': np, 'numpy._core': core, 'numpy._core._multiarray_umath': core._multiarray_umath,
                   'shapely': sh, 'shapely.lib': sh.lib}
        self.enterContext(patch.dict(sys.modules, modules))
        self.enterContext(patch.object(runtime_id, 'os', self.host))
        self.enterContext(patch.object(sys, 'executable', str(python)))
        self.host.environ['KICAD_CLI'] = str(cli)
        outputs = [f'libc => {unrelated} (0x123)\n', f'libkicad => {linked} (0x234)\n', f'{geos} (0x345)\n']
        ldd = Mock(side_effect=outputs)
        with patch.object(runtime_id, 'subprocess', SimpleNamespace(check_output=ldd)):
            lock = runtime_id.runtime_lock()
        self.assertEqual(ldd.call_args_list, [call(['ldd', str(p)], text=True) for p in (cli, ext, sh_ext)])
        self.assertEqual(lock['platform'], 'linux')
        self.assertEqual(lock['arch'], runtime_id.platform.machine())
        files = [python, cli, pcb, ext, sh_ext, np_ext, kiface, plugin, linked, geos, bundled]
        self.assertEqual(lock['binaries'], {str(p.resolve()): common.sha(p) for p in files})
        trees = lock['package_trees']
        self.assertEqual(set(trees), {'numpy', 'shapely', 'numpy.libs', 'shapely.libs'})
        file('numpy.libs/ignored.txt')
        self.assertEqual(trees['numpy.libs'], runtime_id._linux_tree(blas.parent))
        blas.write_bytes(b'changed')
        self.assertNotEqual(trees['numpy.libs'], runtime_id._linux_tree(blas.parent))


class RouterTests(unittest.TestCase):
    def test_timeout_kills_descendants_and_reaps_leader(self):
        cmd = ['router']
        log = object()
        host = SimpleNamespace(name='posix', killpg=Mock())
        signals = SimpleNamespace(SIGTERM=15, SIGKILL=9)
        timeout = subprocess.TimeoutExpired(cmd, 1)
        with patch.object(tournament, 'os', host), patch.object(tournament, 'signal', signals), \
                patch.object(subprocess, 'Popen') as launch:
            p = launch.return_value
            p.pid = 123
            for after_term in (0, subprocess.TimeoutExpired(cmd, 5)):
                host.killpg.reset_mock()
                p.wait.reset_mock()
                p.wait.side_effect = [timeout, after_term, -9]
                with self.assertRaises(subprocess.TimeoutExpired) as raised:
                    tournament.run_router(cmd, Path('work'), {}, log, 1, 8192)
                self.assertIs(raised.exception, timeout)
                launch.assert_called_with(cmd, cwd='work', env={}, stdin=subprocess.DEVNULL,
                                          stdout=log, stderr=log, start_new_session=True)
                self.assertEqual(host.killpg.call_args_list, [call(123, 15), call(123, 9)])
                self.assertEqual(p.wait.call_args_list, [call(timeout=1), call(timeout=5), call()])

    @unittest.skipUnless(os.name == 'posix', 'requires a live POSIX process group')
    def test_live_process_group(self):
        import select
        child = "import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); print('ready',flush=True); time.sleep(30)"
        parent = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}]); time.sleep(30)"
        # EOF proves the SIGTERM-resistant descendant closed its inherited log descriptor.
        r, w = os.pipe()
        with os.fdopen(r, 'rb', buffering=0) as reader:
            with os.fdopen(w, 'wb') as log, self.assertRaises(subprocess.TimeoutExpired):
                tournament.run_router([sys.executable, '-c', parent], common.BASE, dict(os.environ), log, 2, 8192)
            self.assertEqual(reader.read(6), b'ready\n')
            self.assertTrue(select.select([reader], [], [], 2)[0], 'descendant survived timeout')
            self.assertEqual(reader.read(1), b'')


if __name__ == '__main__':
    unittest.main()
