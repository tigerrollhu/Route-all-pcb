"""KiCad runtime identity from the project archive."""
import sys,hashlib
from pathlib import Path
def sha(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def runtime_lock():
    import pcbnew as k
    import _pcbnew
    import numpy as np
    import shapely as sh
    import shapely.lib
    import wx
    import numpy._core._multiarray_umath as np_core
    bin_dir=Path(sys.executable).parent
    files=[Path(sys.executable),bin_dir/"kicad-cli.exe",Path(_pcbnew.__file__),Path(k.__file__),
           Path(sh.lib.__file__),Path(np_core.__file__)]
    files+=sorted((Path(sh.__file__).parent.parent/"shapely.libs").glob("*geos*.dll"))
    native={p.name:sha(p) for p in files}
    for p in sorted(bin_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in ('.dll','.kiface'):native['kicad-bin/'+p.name]=sha(p)
    def tree(directory):
        h=hashlib.sha256()
        for p in sorted(directory.rglob('*')):
            if p.is_file() and p.suffix.lower() in ('.py','.dll','.pyd'):
                h.update((p.relative_to(directory).as_posix()+' '+sha(p)+'\n').encode())
        return h.hexdigest()
    return dict(kicad=k.GetBuildVersion(),python=sys.version.split()[0],numpy=np.__version__,shapely=sh.__version__,
                geos=sh.geos_version_string,wx=wx.version(),system_language=wx.Locale.GetSystemLanguage(),
                binaries=native,package_trees={x:tree(d) for x,d in (
                ('numpy',Path(np.__file__).parent),('numpy.libs',Path(np.__file__).parent.parent/'numpy.libs'),
                ('shapely',Path(sh.__file__).parent))})


