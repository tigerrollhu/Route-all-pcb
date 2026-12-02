"""End-to-end calibration checks using the real KiCad DRC executable."""
import copy
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import score
from metrics import narrow_channels
from metrics import Measurements
from shapely.geometry import Polygon
from board import k

HERE=Path(__file__).resolve().parent/'example'
EXPECTED={'CP':100,'Rout':100,'DRV':0,'WL':142,'Via':4,'Esc-k':100,'Neck-L':2,
          'SPC':0,'Ref-Max':0,'RVR':100,'XT-L':20,'BOL':10,'UCL-Max':0,'SCV':1,
          'Pair-Skew':0,'DQ-Mar':2,'CA-Mar':0,'Topo-Pass':100,'Stub-L':2,'V-Stub':0,
          'Dec-L':1,'Dec-Via':100,'Pwr-W':0,'HS-Pass':100}


def check():
    import json
    import shutil
    import subprocess
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        for p in HERE.glob('*'):
            if p.suffix in ('.kicad_pcb','.kicad_pro','.json'):
                shutil.copyfile(p,root/p.name)
        conf=score.read(root/'task.json')
        base=conf['boards'][0]
        # Introduce an open and a second GND via at the wrong location.
        board=k.LoadBoard(str(root/'routed.kicad_pcb'))
        for track in list(board.GetTracks()):
            if track.GetNetname()=='DQ' and track.GetLength()>5e6:
                board.Remove(track)
            elif isinstance(track,k.PCB_VIA) and track.GetNetname()=='GND' and track.GetPosition().x==14000000:
                track.SetPosition(k.VECTOR2I(20_000_000,23_000_000))
        k.SaveBoard(str(root/'open.kicad_pcb'),board,True)
        # Move the calibration signal's B.Cu segment to In1. Its through barrel
        # still reaches B.Cu. Use the saved board as the immutable test input.
        import re
        content=(root/'routed.kicad_pcb').read_text(encoding='utf-8')
        content,n=re.subn(r'(\(start 14 21\)\s*\(end 24 21\)\s*\(width 0.25\)\s*\(layer )"B.Cu"',
                          r'\1"In1.Cu"',content)
        assert n==1
        (root/'stub.kicad_pcb').write_text(content,encoding='utf-8')
        base['runs']+=[dict(id='open',board='open.kicad_pcb',elapsed_s=1),
                       dict(id='late',board='routed.kicad_pcb',elapsed_s=61)]
        # Second task: real geometry, deliberately different formal constraints.
        altered=copy.deepcopy(base)
        altered['id']='stricter'
        altered['runs']=base['runs'][:1]
        rules={r['metric']:r for r in altered['rules']}
        rules['UCL-Max'].update(distance_mm=.3,tolerance_mm=.05)
        rules['SPC']['reference']['F.Cu']['net']='VDD'
        rules['Ref-Max']['reference']['F.Cu']['net']='VDD'
        rules['Pair-Skew']['other']='CA1'
        rules['Dec-Via']['planes']['GND']='B.Cu'
        rules['Pwr-W']['min_mm']=.35
        rules['Pwr-W']['cuts']=[]
        rules['V-Stub']['z_mm'].pop('B.Cu')
        rules['RVR']['transitions']['B.Cu/F.Cu']=None
        conf['boards'].append(altered)
        stub=copy.deepcopy(base)
        stub.update(id='residual-barrel',runs=[dict(id='blind-route',board='stub.kicad_pcb',elapsed_s=1)],
                    rules=[dict(id='barrel',metric='V-Stub',hard=True,limit=.4,net='TRANS',
                                z_mm={'F.Cu':0,'In1.Cu':.2,'B.Cu':1.6})])
        conf['boards'].append(stub)
        (root/'case.json').write_text(json.dumps(conf),encoding='utf-8')
        subprocess.run([sys.executable,str(Path(score.__file__)),str(root/'case.json'),
                        '--out',str(root/'out')],check=True)
        report=score.read(root/'out/scores.json')
        good,absent,broken,late=report['boards'][0]['runs']
        assert set(EXPECTED)==set(good['metrics'])
        for m,n in EXPECTED.items():
            assert abs(good['metrics'][m]['value']-n)<1e-7,(m,good['metrics'][m])
        assert broken['metrics']['Rout']['value']<100
        assert broken['metrics']['RVR']['value']==0
        assert broken['metrics']['DQ-Mar']['status']=='unverified'
        assert broken['metrics']['DRV']['value']>0
        assert absent['metrics']['HS-Pass']['value']==late['metrics']['HS-Pass']['value']==0
        assert late['metrics']['CP']['value']==100
        changed=report['boards'][1]['runs'][0]['metrics']
        for m,v in {'UCL-Max':20,'SPC':1,'Ref-Max':20,'Pair-Skew':50,'Dec-Via':0,
                    'Pwr-W':1,'HS-Pass':0}.items():
            assert abs(changed[m]['value']-v)<1e-7,(m,changed[m])
        assert changed['V-Stub']['status']=='unverified'
        assert changed['RVR']['status']=='not_applicable'
        assert abs(report['boards'][2]['runs'][0]['metrics']['V-Stub']['value']-1.4)<1e-8
        assert report['macro_percent']=={'CP':50,'HS-Pass':25/3}
    neck=Polygon([(0,0),(2,0),(2,.8),(4,.8),(4,0),(6,0),(6,2),(4,2),
                  (4,1.2),(2,1.2),(2,2),(0,2)])
    assert sum(narrow_channels(neck,.5))>=1
    assert sum(narrow_channels(neck,.3))==0
    print('PASS: 24 reference values, open and displaced via, model gaps, thresholds, timeout and macro aggregation.')


if __name__=='__main__':
    check()

