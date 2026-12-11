"""Read-only verification and submission scoring entry point for the Benchmark v1.0 package."""
import argparse
from collections import Counter
import hashlib
from itertools import chain
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import NAMESPACE_URL, uuid5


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


def verify_admission(data):
    admitted = data['boards']
    quarantined = data['quarantine']
    pending = data['pending_confirmation']
    ids = [item['id'] for item in admitted + quarantined + pending]
    counts = Counter(item['tier'] for item in admitted)
    if counts.keys() - {'Tier1-Gold', 'Tier2-Silver', 'Tier3-OpenReal'}:
        raise ValueError('invalid admitted tier')
    counts.update(Quarantine=len(quarantined), PendingConfirmation=len(pending))
    if len(ids) != data['cohort_size'] or len(set(ids)) != len(ids) or counts != Counter(data['counts']):
        raise ValueError('admission cohort does not reconcile')
    policy = data['admission_policy']
    minimum = policy['min_human_rout_percent']
    max_silver = policy.get('tier2_silver_max_human_copper_drv')
    for item in admitted:
        rout = item['human_rout']
        if item['blank_copper_drv'] or (rout is not None and rout < minimum):
            raise ValueError(f"admitted board has a blocker: {item['id']}")
        if policy.get('quarantine_human_electrical_shorts') and (item.get('human_shorting_items') or 0) > 0:
            raise ValueError(f"admitted board has electrical shorts: {item['id']}")
        if max_silver is not None:
            drv = item.get('human_copper_drv') or 0
            if item['tier'] == 'Tier1-Gold' and drv != 0:
                raise ValueError(f"Tier1-Gold board has copper DRV: {item['id']}")
            if item['tier'] == 'Tier2-Silver' and not (0 < drv <= max_silver):
                raise ValueError(f"Tier2-Silver board DRV out of policy range: {item['id']}")
            if item['tier'] == 'Tier3-OpenReal' and policy.get('quarantine_human_severe_drc'):
                raise ValueError(f"Tier3-OpenReal not admitted under v1.5 policy: {item['id']}")
        if item.get('admission_evidence', {}).get('reasons'):
            raise ValueError(f"admitted board has isolation reasons: {item['id']}")
    for item in quarantined:
        if item['tier'] != 'Quarantine' or {'task', 'input', 'files_sha256'} & item.keys():
            raise ValueError(f"invalid quarantined entry: {item['id']}")
        if 'admission_evidence' in item:
            evidence = item['admission_evidence']
            nets = evidence['native_disconnected_high_speed_nets']
            rout = evidence['human_rout']
            reasons = set()
            if item['blank_copper_drv']:
                reasons.add('native_fixed_copper_short')
            if rout is not None and rout < minimum:
                reasons.add('human_rout_lt_95' if minimum == 95 else 'human_rout_below_minimum')
            if nets:
                reasons.add('native_disconnected_high_speed_nets')
            if policy.get('quarantine_human_electrical_shorts') and (evidence.get('human_shorting_items') or item.get('human_shorting_items') or 0) > 0:
                reasons.add('human_reference_electrical_shorts')
            if policy.get('quarantine_human_severe_drc') and max_silver is not None and (evidence.get('human_copper_drv') or item.get('human_copper_drv') or 0) > max_silver:
                reasons.add('human_reference_severe_drc')
            if policy.get('quarantine_legacy_pro_rules') and evidence.get('rules_source') == 'legacy_pro':
                reasons.add('legacy_pro_missing_native_kicad_pro_rules')
            if (not reasons or reasons != set(evidence['reasons']) or item['reason'] != evidence['reasons']
                    or evidence['native_disconnected_high_speed_net_count'] != len(set(nets))
                    or evidence['min_human_rout_percent'] != minimum or item['human_rout'] != rout):
                raise ValueError(f"invalid quarantine evidence: {item['id']}")


def verify_package(root,board=None):
    root=root.resolve()
    manifest=root/"benchmark_manifest.json"
    if sha(manifest)!=(root/"benchmark_manifest.sha256").read_text(encoding='ascii').split()[0]:
        raise ValueError("manifest digest mismatch")
    data=json.loads(manifest.read_text(encoding='utf8'))
    if 'admission_policy' in data:
        verify_admission(data)
    paths=dict(data['shared_sha256'])
    declared=set(paths)|{'benchmark_manifest.json','benchmark_manifest.sha256'}
    tasks=[]
    for case in data['boards']:
        declared.update(case['files_sha256'])
        if board is None or case['id']==board:
            paths.update(case['files_sha256'])
            if 'task' in case:
                tasks.append((case['id'],case['task']))
    actual={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    if actual!=declared:raise ValueError("package file set differs from manifest")
    for rel,expected in paths.items():
        p=(root/rel).resolve()
        if not p.is_relative_to(root) or not p.is_file() or sha(p)!=expected:raise ValueError(f"frozen file mismatch: {rel}")
    for case_id,rel in tasks:
        p=(root/rel).resolve()
        if not p.is_relative_to(root):raise ValueError(f"invalid task path: {rel}")
        task=json.loads(p.read_text(encoding='utf-8-sig'))
        if 'boards' not in task:continue
        specs=task['boards']
        if not isinstance(specs,list) or not specs:raise ValueError(f"invalid boards in task: {rel}")
        for spec in specs:
            budget=spec.get('budget_s') if isinstance(spec,dict) else None
            if type(budget) not in (int,float) or not math.isfinite(budget) or budget<=0:
                raise ValueError(f"missing or invalid budget_s: {case_id}")
    if 'subsets/dev.json' in data['shared_sha256'] and 'subsets/test.json' in data['shared_sha256']:
        dev=json.loads((root/'subsets/dev.json').read_text(encoding='utf8'))['boards']
        test=json.loads((root/'subsets/test.json').read_text(encoding='utf8'))['boards']
        admitted_ids={c['id'] for c in data['boards']}
        if set(dev)&set(test) or (set(dev)|set(test))!=admitted_ids or len(dev)!=len(set(dev)) or len(test)!=len(set(test)):
            raise ValueError("dev/test subsets do not partition admitted boards")
        fam={c['id']:c.get('family_id',c['id']) for c in data['boards']}
        if {fam[i] for i in dev}&{fam[i] for i in test}:
            raise ValueError("family leakage between dev and test subsets")
    return data


def restore(root,case,submitted,dest):
    """Validate the submitted geometry against one of the two frozen views before restoring pours."""
    from board import Copper,k
    from score import same_design
    from legacy_ids import normalize
    full=root/case['scoring_initial'];exam=root/case['input']
    src=Copper(submitted,set(),full,refill=False)
    canonical=Copper(full,set(),refill=False)
    complete=same_design(canonical,src)
    if not complete:
        view=Copper(exam,set(),full,refill=False)
        if not same_design(view,src):raise ValueError("fixed layout or zone outlines differ from both frozen views")
    # Reserve canonical fixed IDs so restoring copper preserves object-scoped waivers.
    if len(canonical.board.GetTracks()):raise ValueError("scoring template is not blank")
    footprints=canonical.board.GetFootprints()
    used_uuids={item.m_Uuid.AsString() for item in chain(
        footprints,canonical.board.Zones(),canonical.board.GetDrawings())}
    for f in footprints:
        used_uuids.update(item.m_Uuid.AsString() for item in chain(
            f.Pads(),f.GraphicalItems(),f.GetFields(),f.Zones()))
    for t in src.board.GetTracks():
        ni=canonical.board.FindNet(t.GetNetname()) if t.GetNetname() else canonical.board.FindNet(0)
        if ni is None:raise ValueError("submitted routing net is missing from the frozen board")
        original=t.m_Uuid.AsString()
        uid=original
        counter=0
        while uid in used_uuids:
            uid=str(uuid5(NAMESPACE_URL,f'restore-track:{original}:{counter}'))
            counter+=1
        used_uuids.add(uid)
        q=t.Duplicate()
        q.SetParent(canonical.board);q.SetUuidDirect(t.m_Uuid if uid==original else k.KIID(uid));q.SetNet(ni)
        canonical.board.Add(q)
    if not k.SaveBoard(str(dest),canonical.board,True):raise RuntimeError("cannot save canonical submission")
    check=Copper(dest,set(),full,refill=False)
    if not same_design(canonical,check):raise ValueError("restored submission failed fixed-design check")
    return 'complete_zone_view' if complete else 'restored_from_verified_exam_view'


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--package',type=Path,default=Path(__file__).resolve().parent)
    ap.add_argument('--verify',action='store_true');ap.add_argument('--board');ap.add_argument('--pcb',type=Path)
    ap.add_argument('--elapsed-s',type=float);ap.add_argument('--reference-replay',action='store_true');ap.add_argument('--out',type=Path)
    a=ap.parse_args();root=a.package.resolve()
    manifest=verify_package(root,a.board)
    if a.verify:
        print("Verified file digests",manifest['version'],manifest['release_status']);return
    matches=[c for c in manifest['boards'] if c['id']==a.board]
    if len(matches)!=1 or not a.pcb or not a.out:ap.error("choose an admitted board, a PCB and a new output directory")
    case=matches[0]
    if a.out.resolve().is_relative_to(root):ap.error("results must be outside the read-only package")
    if a.reference_replay:
        if sha(a.pcb)!=case['human_sha256']:ap.error("reference replay requires the exact audited human submission")
    elif a.elapsed_s is None or not 0<=a.elapsed_s<float("inf"):ap.error("measured elapsed seconds required")
    os.environ['KICAD_CONFIG_HOME']=str(a.out.resolve()/'kicad-settings')
    deps=os.environ.get('HSBENCH_DEPS')
    sys.path[:0]=[str(root/'engine'),*([deps] if deps else [])]
    sys.dont_write_bytecode=True
    import wx
    wx.Log.SetActiveTarget(wx.LogStderr())
    lock=json.loads((root/'environment_lock.json').read_text(encoding='utf8'))
    if runtime_lock()!=lock:raise RuntimeError("KiCad/Python/geometry runtime differs from the locked profile")
    dest=a.out.resolve();dest.mkdir(parents=True,exist_ok=False)
    fixed=root/case['scoring_initial']
    spec=json.loads((root/case['task']).read_text(encoding='utf8'))['boards'][0]
    ready=dest/'submission.kicad_pcb'
    view=restore(root,case,a.pcb.resolve(),ready)
    run=dict(id="human-reference-replay" if a.reference_replay else "submission",board=str(ready))
    if a.reference_replay:run["kind"]="human_reference"
    else:run["elapsed_s"]=a.elapsed_s
    spec.update(initial=str(fixed),waiver_file=str(root/case['waivers']),runs=[run])
    task=dest/'run.json';task.write_text(json.dumps(dict(boards=[spec]),ensure_ascii=False),encoding='utf8')
    subprocess.run([sys.executable,'-B',str(root/'engine/score.py'),str(task),'--out',str(dest/'scores'),
                    '--kicad-cli',str(Path(sys.executable).with_name('kicad-cli.exe'))],check=True)
    (dest/'provenance.json').write_text(json.dumps(dict(manifest=sha(root/'benchmark_manifest.json'),
          submitted_sha256=sha(a.pcb),restored_sha256=sha(ready),zone_view=view),indent=2))


if __name__=='__main__':main()
