"""Replayable strict-interior Ref-Max state. Each station is in millimetres."""
import math
from collections import defaultdict

def scalar(v):
    return type(v) in (float,int) and math.isfinite(v)

def check(ok):
    if not ok:
        raise ValueError('invalid reference event evidence')

def continuous(blocks,ordinary,certified,w,reference,cap):
    """One decay per uninterrupted positive copper interval. A certified hole
    has zero weight and does not reset or decay the debt. Both directions count.
    """
    check(scalar(w) and w>0 and isinstance(blocks,list))
    by_block=defaultdict(list)
    for items,is_hole in [(ordinary,False),(certified,True)]:
        for q in items:
            j=q['block']
            a,b=q['station_mm']
            check(type(j)is int and 0<=j<len(blocks) and scalar(a) and scalar(b) and b>a)
            layer=blocks[j]['layer']
            check(q['layer']==layer and scalar(q['length_mm']) and abs(b-a-q['length_mm'])<1e-8)
            if is_hole:
                check(q['kind'] in ('PTH','via') and q['uuid'] and q['ref']==reference[layer] and b-a<=cap+1e-9)
            else:
                check(q['reference']==reference[layer])
            by_block[j].append((a,b,is_hole))
    peaks=[0.,0.]
    end=0.;last=None
    for j,blk in enumerate(blocks):
        layer=blk['layer'];lo,hi=blk['station_mm']
        check(layer in reference and layer!=last and scalar(lo) and scalar(hi) and hi>lo and abs(lo-end)<1e-8)
        last=layer;end=hi
        stream=[];pos=lo
        for a,b,hole in sorted(by_block[j]):
            check(pos<=a+1e-9 and b<=hi+1e-9)
            if a>pos:stream.append(('C',a-pos))
            stream.append(('H' if hole else 'G',b-a));pos=b
        for direction,seq in enumerate((stream,reversed(stream))):
            debt=0.
            for tag,length in seq:
                if tag=='G':
                    debt+=length
                    peaks[direction]=max(peaks[direction],debt)
                elif tag=='C':
                    debt*=max(0.,1.-length/w)
                # H is an identity operation, even when it abuts another gap.
    return peaks
