"""Run with python -B tests/test_tof.py. No solver or external input is used."""
from pathlib import Path
import sys, math, unittest, copy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tof_dq as dq
from common17 import read, BASE
from protocol import utility, intervals
from design17 import validate
layers=['F.Cu','In1.Cu','In2.Cu','B.Cu']
stack=dict(layers=layers,centres_mm=[.01,.13,.35,.47],copper_mm=[.02]*4,
           gaps=[dict(height_mm=.1,media=[[.1,4.]]),dict(height_mm=.2,media=[[.1,4.],[.1,9.]]),dict(height_mm=.1,media=[[.1,4.]])])
def path(ly,length=30.,width=.15,via=False):
    return dict(dq_segments=[[ly,length,width]],layers_mm={ly:length},error=None,transitions=[['B.Cu','F.Cu','v']]if via else [])
class TestDq(unittest.TestCase):
    def setUp(self):self.model=dq.prepare_stack(stack,layers)
    def test_vertical(self):
        d=dq.leg(self.model,path(layers[0],via=True))[1]
        expected=(.24*2+.22*2.5)/.299792458
        self.assertAlmostEqual(d,expected,12)
    def test_stripline(self):
        er=(4/.1+(.2/(.1/4+.1/9))/.2)/(1/.1+1/.2)
        self.assertAlmostEqual(dq.time_per_mm(self.model[layers[1]],.2),math.sqrt(er)/.299792458,12)
    def test_hammerstad(self):
        # Width-to-height ratio 1, Dk 4
        u=1.;a=1+math.log((1+1/52**2)/1.432)/49+math.log1p((1/18.1)**3)/18.7
        ee=2.5+1.5*11**(-a*.564*(3.1/7)**.053)
        self.assertAlmostEqual(dq.time_per_mm(self.model[layers[0]],.1),math.sqrt(ee)/.299792458,12)
    def test_dqs_mean(self):
        a,b,c=path('F.Cu'),path('F.Cu',28),path('F.Cu',32)
        value,proof=dq.measure(self.model,[a,b,c])
        self.assertAlmostEqual(value,0.,11)
        self.assertAlmostEqual(dq.measure(self.model,[a,b])[0],2*dq.time_per_mm(self.model['F.Cu'],.15),11)
    def test_equal_length_different_time(self):
        self.assertGreater(dq.measure(self.model,[path('F.Cu'),path('In1.Cu')])[0],1.)
    def test_split_and_width(self):
        a=path('F.Cu');b=path('F.Cu');b['dq_segments']=[['F.Cu',10,.15],['F.Cu',20,.15]]
        self.assertAlmostEqual(dq.measure(self.model,[a,b])[0],0.,11)
        b['dq_segments'][0][-1]=.4
        self.assertGreater(dq.measure(self.model,[a,b])[0],0.)
    def test_tamper(self):
        a=path('F.Cu');b=path('B.Cu',via=True)
        v,d=dq.measure(self.model,[a,b]);dq.verify(self.model,[a,b],v,d)
        d['via_ps'][1]=0
        with self.assertRaises(ValueError):dq.verify(self.model,[a,b],v,d)
        b['dq_segments'][0][1]+=1
        with self.assertRaises(ValueError):dq.leg(self.model,b)
        with self.assertRaises(ValueError):dq.verify(self.model,[a,dict(error='no path')],0,d)
    def test_stack_errors(self):
        for key,wrong in [('copper_mm',[0]*4),('layers',layers[::-1]),('centres_mm',[0,1,2,3]),('gaps',[])]:
            with self.assertRaises(ValueError):dq.prepare_stack(dict(stack,**{key:wrong}),layers)
        for x in [1,0,None,True,float('nan'),float('inf')]:
            bad=copy.deepcopy(stack);bad['gaps'][0]['media'][0][1]=x
            with self.assertRaises(ValueError):dq.prepare_stack(bad,layers)
    def test_thresholds(self):
        c=read(BASE/'catalog/08/exam/challenge.json')
        validate(c)
        r=next(a for a in c['B']if dq.is_dq(a))
        self.assertEqual(r['unit'],'ps')
        self.assertEqual(r['B'],6.5*r['mm_B'])
        self.assertEqual(r['k'],6.5*r['mm_k'])
        self.assertEqual(utility(r['B'],r,'B'),.9)
        self.assertEqual(intervals(None,r,'B'),('UNKNOWN',0.,1.))
        r['B']*=6.5
        with self.assertRaises(ValueError):validate(c)
    def test_modes(self):
        for i,method in [('08',dq.TOF),('01',dq.FALLBACK),('103',dq.NA)]:
            s=read(BASE/'catalog'/i/'exam/challenge.json');validate(s)
            self.assertEqual(s['dq_mar']['method'],method)
            self.assertTrue(all(r['unit']=='mm' for r in s['B']if r['m']=='DQ-Mar'and (method==dq.FALLBACK or r['role']=='DM_DBI')))
if __name__=='__main__':unittest.main()
