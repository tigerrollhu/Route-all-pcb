"""On PYTHONPATH only for a non-judge KiCad (harness/kicad_env.kicad_env): patch pcbnew with kcompat.patch right after
its import. Nothing else happens in this process; without a `import pcbnew` this file does nothing."""
import importlib.abc
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


class _PcbnewPatch(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name != "pcbnew":
            return None
        spec = None
        for f in sys.meta_path:
            if f is self or not hasattr(f, "find_spec"):
                continue
            spec = f.find_spec(name, path, target)
            if spec is not None:
                break
        if spec is None or spec.loader is None:
            return spec
        exec0 = spec.loader.exec_module

        def exec_module(module):
            exec0(module)
            if _HERE not in sys.path:
                sys.path.append(_HERE)
            import kcompat
            kcompat.patch(module)
        spec.loader.exec_module = exec_module
        return spec


sys.meta_path.insert(0, _PcbnewPatch())
