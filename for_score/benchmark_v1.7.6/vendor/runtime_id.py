"""KiCad runtime identity from the project archive."""
import sys,hashlib,os,platform,subprocess
from pathlib import Path
def sha(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def _linked_libraries(binary):
    output=subprocess.check_output(['ldd',str(binary)],text=True)
    for line in output.splitlines():
        if '=> not found' in line:
            raise ValueError(f'Unresolved dependency of {binary}: {line.strip()}')
        path=Path(line.split('=>',1)[-1].strip().split(' (0x',1)[0])
        if path.is_absolute():
            yield path


def _linux_libraries(cli,pcbnew_ext,shapely_ext,shapely_libs):
    # KiCad loads kifaces dynamically, so they need not appear in ldd output.
    linked=set(_linked_libraries(cli)) | set(_linked_libraries(pcbnew_ext))
    kicad={p for p in linked if 'kicad' in p.name or 'pcbnew' in p.name or 'kicad' in p.parts}
    dirs={p.parent for p in kicad if p.parent.name=='kicad'}
    for root in (cli.parent.parent/'lib',cli.parent.parent/'lib64'):
        dirs.add(root/'kicad')
        dirs.update(root.glob('*/kicad'))
    for directory in dirs:
        for pattern in ('*.kiface','*.so','*.so.*'):
            kicad.update(p for p in directory.rglob(pattern) if p.is_file())
    kicad.update(p for p in cli.parent.glob('*.kiface') if p.is_file())
    geos=set(shapely_libs.glob('libgeos*.so*'))
    geos.update(p for p in _linked_libraries(shapely_ext) if p.name.startswith('libgeos'))
    if not kicad or not geos:
        raise ValueError('Cannot identify KiCad or GEOS shared libraries for the Linux runtime lock')
    return kicad | geos


def _linux_tree(directory):
    h=hashlib.sha256()
    for p in sorted(directory.rglob('*')):
        if p.is_file() and (p.suffix in ('.py','.so') or '.so.' in p.name):
            h.update((p.relative_to(directory).as_posix()+' '+sha(p)+'\n').encode())
    return h.hexdigest()


def runtime_lock():
    import pcbnew as k
    import _pcbnew
    import numpy as np
    import shapely as sh
    import shapely.lib
    import wx
    import numpy._core._multiarray_umath as np_core
    if os.name!='nt':
        from common17 import find_kicad_cli
        cli=find_kicad_cli().resolve()
        pcbnew_ext=Path(_pcbnew.__file__).resolve()
        shapely_ext=Path(sh.lib.__file__).resolve()
        files={Path(sys.executable),cli,pcbnew_ext,Path(k.__file__),shapely_ext,Path(np_core.__file__)}
        files.update(_linux_libraries(cli,pcbnew_ext,shapely_ext,Path(sh.__file__).parent.parent/'shapely.libs'))
        native={str(p):sha(p) for p in sorted({f.resolve() for f in files})}
        trees={}
        for name,module in (('numpy',np),('shapely',sh)):
            directory=Path(module.__file__).parent
            trees[name]=_linux_tree(directory)
            libs=directory.parent/(name+'.libs')
            if libs.is_dir():trees[libs.name]=_linux_tree(libs)
        return dict(platform='linux',arch=platform.machine(),kicad=k.GetBuildVersion(),python=sys.version.split()[0],
                    numpy=np.__version__,shapely=sh.__version__,geos=sh.geos_version_string,wx=wx.version(),
                    binaries=native,package_trees=trees)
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
                geos=sh.geos_version_string,wx=wx.version(),
                binaries=native,package_trees={x:tree(d) for x,d in (
                ('numpy',Path(np.__file__).parent),('numpy.libs',Path(np.__file__).parent.parent/'numpy.libs'),
                ('shapely',Path(sh.__file__).parent))})


