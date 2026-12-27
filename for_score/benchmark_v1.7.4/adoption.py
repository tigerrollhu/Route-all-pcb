"""Detached issuer records for new design engineering obligations.
An unauthenticated intent JSON, even if marked "approved", cannot enable a hard condition.
The organiser must review the evidence independently and retain its exact byte digest.
"""
from common17 import *
def identity(blank,design):
    pro=blank.with_suffix('.kicad_pro');dru=blank.with_suffix('.kicad_dru')
    return dict(candidate=VERSION,board_id=design.get('board_id',design['id']),id=design['id'],design_sha=digest(design),
                pcb_sha=sha(blank),pro_sha=sha(pro),dru_sha=sha(dru) if dru.exists()else None)
def check_adoption(blank,design):
    hard=[r for r in design.get('A',[]) if r.get('required')]
    if not hard:return None
    requested=identity(blank,design);path=DB/'adoptions'/(digest(requested)+'.json')
    require(path.is_file(),'missing independent adoption record')
    record=opened('adoption',read(path))
    require(record['binding']==requested and record['ids']==sorted(x['id'] for x in hard),'changed contract scope')
    require(record['reviewed'] is True and record['issuer'] and re.fullmatch('[a-f0-9]{64}',record['evidence_sha']),'adoption missing evidence')
    require(record['issuer']!=record['author'] and record['measurements_supported'] is True,'not independently reviewed')
    if record.get('test_only'):
        require(str(design['id']).startswith('synthetic_') and all(x['source'].startswith('SYNTHETIC') for x in hard),'test authorisation cannot be transferred')
    return {k:record[k] for k in ('issuer','evidence_sha','binding','ids','test_only')}
