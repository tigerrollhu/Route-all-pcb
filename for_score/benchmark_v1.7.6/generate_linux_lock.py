"""Freeze the scorer runtime inside the trusted Linux KiCad 10.0.6 container."""
import os
import tempfile

from common17 import BASE, configure, dump, engine_sha, environment_lock_path, jdump, read, require
from init_cases import ENGINE_LOCKS


def main():
    require(os.name == 'posix', 'Generate the Linux lock only inside the Linux KiCad 10.0.6 container.')
    with tempfile.TemporaryDirectory(dir=BASE) as work:
        configure(work)
        import pcbnew as k
        require(k.GetBuildVersion().startswith('10.0.6'), 'Linux lock requires KiCad 10.0.6.')
        from runtime_id import runtime_lock
        lock = runtime_lock()
    expected = read(ENGINE_LOCKS)
    path = environment_lock_path()
    dump(path, lock, pretty=True)
    expected['linux'] = engine_sha()
    dump(ENGINE_LOCKS, expected, pretty=True)
    print(jdump(dict(platform=lock['platform'], arch=lock['arch'], kicad=lock['kicad'],
                     environment_lock=path.name, engine_sha=expected['linux'])))


if __name__ == '__main__':
    main()
