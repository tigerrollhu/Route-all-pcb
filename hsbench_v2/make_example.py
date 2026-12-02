"""Generate a small four-layer calibration board and V2 manifest."""
import json
from pathlib import Path
import wx
wx.Log.SetActiveTarget(wx.LogStderr())
import pcbnew as k


def generate(folder):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    b=k.BOARD()
    b.SetCopperLayerCount(4)
    vec=lambda x,y:k.VECTOR2I(round(x*1e6),round(y*1e6))
    nets={}
    def net(n):
        if n not in nets:
            nets[n]=k.NETINFO_ITEM(b,n)
            b.Add(nets[n])
        return nets[n]
    def pad(id,n,x,y,layer=k.F_Cu):
        f=k.FOOTPRINT(b)
        f.SetReference(id)
        f.SetValue('test')
        f.SetFPID(k.LIB_ID('Test',id))
        f.SetPosition(vec(x,y))
        f.Reference().SetVisible(False)
        f.Value().SetVisible(False)
        p=k.PAD(f)
        p.SetNumber('1')
        p.SetAttribute(k.PAD_ATTRIB_SMD)
        p.SetShape(k.PAD_SHAPE_CIRCLE)
        p.SetSize(vec(.6,.6))
        layers=k.LSET()
        layers.AddLayer(layer)
        p.SetLayerSet(layers)
        p.SetPosition(vec(x,y))
        p.SetNet(net(n))
        f.Add(p)
        b.Add(f)
    def track(n,a,c,w=.25,layer=k.F_Cu):
        t=k.PCB_TRACK(b)
        t.SetStart(vec(*a))
        t.SetEnd(vec(*c))
        t.SetWidth(round(w*1e6))
        t.SetLayer(layer)
        t.SetNet(net(n))
        b.Add(t)
    def via(n,x,y):
        v=k.PCB_VIA(b)
        v.SetPosition(vec(x,y))
        v.SetWidth(800000)
        v.SetDrill(400000)
        v.SetNet(net(n))
        b.Add(v)
    for a,c in zip([(0,0),(36,0),(36,30),(0,30)],[(36,0),(36,30),(0,30),(0,0)]):
        s=k.PCB_SHAPE()
        s.SetShape(k.SHAPE_T_SEGMENT)
        s.SetLayer(k.Edge_Cuts)
        s.SetStart(vec(*a))
        s.SetEnd(vec(*c))
        b.Add(s)
    for n,y in [('P',4),('N',5),('DQ',7),('CA',10),('SERP',15)]:
        pad(n+'A',n,4,y)
        pad(n+'B',n,24,y)
    pad('CA1','CA',14,12)
    pad('RA','TRANS',4,21)
    pad('RB','TRANS',24,21,k.B_Cu)
    pad('CP1','VDD',6,26)
    pad('CG1','GND',12,26)
    for name,layer in [('GND',k.In1_Cu),('GND',k.In2_Cu),('VDD',k.B_Cu)]:
        z=k.ZONE(b)
        z.SetLayer(layer)
        z.SetNet(net(name))
        z.SetPadConnection(k.ZONE_CONNECTION_FULL)
        z.SetIslandRemovalMode(k.ISLAND_REMOVAL_MODE_NEVER)
        z.Outline().NewOutline()
        for x,y in [(1,1),(35,1),(35,29),(1,29)]:
            z.Outline().Append(vec(x,y))
        b.Add(z)
    k.SaveBoard(str(folder/'initial.kicad_pcb'),b)
    for n,y in [('P',4),('N',5),('DQ',7)]:
        track(n,(4,y),(6,y),.2)
        track(n,(6,y),(24,y))
    for a,c in [((4,10),(14,10)),((14,10),(24,10)),((14,10),(14,12))]:
        track('CA',a,c)
    for a,c in zip([(4,15),(14,15),(14,16),(8,16),(8,18),(24,18)],
                   [(14,15),(14,16),(8,16),(8,18),(24,18),(24,15)]):
        track('SERP',a,c)
    track('TRANS',(4,21),(14,21))
    via('TRANS',14,21)
    track('TRANS',(14,21),(24,21),layer=k.B_Cu)
    via('GND',14,23)
    for n,x in [('VDD',6),('GND',12)]:
        track(n,(x,26),(x+1,26))
        via(n,x+1,26)
    k.SaveBoard(str(folder/'routed.kicad_pcb'),b,True)
    rules=[]
    def rule(metric,limit,**params):
        rules.append(dict(id=metric,metric=metric,hard=True,limit=limit,**params))
    box=[[2,2],[7,2],[7,8],[2,8]]
    paths={n:[n+'A.1',n+'B.1'] for n in ['P','N','DQ','CA','SERP']}
    paths['T']=['RA.1','RB.1']
    paths['CA1']=['CAA.1','CA1.1']
    rule('Esc-k',100,boundary=box,pins=['PA.1','NA.1'])
    rule('Neck-L',2.1,path='P',nominal_mm={'F.Cu':.25},region=box)
    for m in ['SPC','Ref-Max']:
        rule(m,0,path='P',reference={'F.Cu':dict(net='GND',layer='In1.Cu')})
    rule('RVR',100,path='T',radius_mm=2.1,transitions={'B.Cu/F.Cu':dict(refs=[
        dict(net='GND',layer='In1.Cu'),dict(net='GND',layer='In2.Cu')])})
    rule('XT-L',21,path='P',other='DQ',distance_mm=3,angle_deg=5)
    rule('BOL',21,path='P',other='T',distance_mm=18,angle_deg=5,layers=['F.Cu','B.Cu'])
    rule('UCL-Max',1,path='P',other='N',distance_mm=.75,tolerance_mm=.06,angle_deg=5)
    rule('SCV',1,path='SERP',distance_mm=.9,angle_deg=5,min_parallel_mm=4)
    rule('Pair-Skew',1,path='P',other='N')
    rule('DQ-Mar',0,path='DQ',ref=['P','N'],window_ps=[-2,2])
    rule('CA-Mar',0,path='CA1',ref=['P','N'],window_ps=[-50,50])
    for m,limit in [('Topo-Pass',100),('Stub-L',2.1)]:
        rule(m,limit,backbone='CA',loads=['CA1.1'],type='flyby')
    rule('V-Stub',.01,net='TRANS',z_mm={'F.Cu':0,'B.Cu':1.6})
    for m,limit in [('Dec-L',1.1),('Dec-Via',100)]:
        rule(m,limit,caps=[['CP1.1','CG1.1']],planes={'VDD':'B.Cu','GND':'In1.Cu'})
    rule('Pwr-W',0,net='VDD',min_mm=.2,cuts=[dict(layer='B.Cu',xy=[[2,24],[30,24]])])
    spec=dict(id='calibration',initial='initial.kicad_pcb',budget_s=60,nets=list(nets),
              timing=dict(mm_per_ps={'F.Cu':.16,'B.Cu':.16},via_ps={'B.Cu/F.Cu':8},include_package=False),
              paths=paths,rules=rules,runs=[dict(id='routed',board='routed.kicad_pcb',elapsed_s=5),
                                           dict(id='timeout',elapsed_s=61)])
    (folder/'task.json').write_text(json.dumps({'boards':[spec]},indent=2),encoding='utf-8')


if __name__=='__main__':
    import sys
    generate(sys.argv[1])

