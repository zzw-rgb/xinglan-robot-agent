"""Read-only diagnostics tested with archived depth and synthetic corruption."""
import time,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
import numpy as np
from depth_audit import depth_packet,areas,compare_zone,WINDOW
from space_ui import Workspace
from dual_view import Review,BASE
from spatial import X,Y,VIEWS
from vision_intent import intent
from qwen import skyRoute

class AuditTests(unittest.TestCase):
    def test_ee_model_comparison(self):
        from depth_audit import model_delta
        from scene_plan import position
        from twin import HOME
        transform=np.eye(4).flatten()
        transform[12:15]=position(HOME)/1000.
        transform[13]+=.003
        raw=dict(q=list(HOME),O_T_EE=transform,mode='Idle',error=0)
        self.assertEqual(model_delta(raw,True),3.)
        self.assertIsNone(model_delta(raw,False))
        self.assertIsNone(model_delta({**raw,'error':1},True))
        self.assertIsNone(model_delta({**raw,'q':[float('nan')]*7},True))
    def setUp(self):
        self.w=Workspace(NS(m=NS(),u=NS(log=Mock()),review=Review()))
        self.d=self.w.audit
        self.k={};self.z={}
        for i in VIEWS:
            with np.load(BASE/f'assets/cup/train{i}.npz') as f:
                self.k[i]=f['K'].tolist()
                self.z[i]=np.rint(f['depth'][Y,X].astype(float)*f['sc']*1000)
    def feed(self,n=WINDOW,delay=0):
        for k in range(n):
            for i in VIEWS:
                p=depth_packet(i,self.k[i],self.z[i])
                p['stamp']=400*(k+1)+(delay if i==2 else 0)
                self.w.depth_frame(i,p)
        return self.d.snapshot()
    def test_unchanged_not_authorized(self):
        snap=self.feed()
        self.assertFalse(snap['valid_for_motion'])
        self.assertGreater(snap['gap_mm'],10)
        for i in VIEWS:
            metrics=snap['cameras'][i]['metrics']
            self.assertEqual(metrics['table']['median_mm'],0.)
            self.assertEqual(metrics['plane_delta_mm'],0.)
        self.w.restart_audit()
        self.assertIsNone(self.d.snapshot()['gap_mm'])
    def test_regions_independent(self):
        z=self.z[0]
        upper,table=areas(0,z)
        z[upper]+=500
        current=self.feed()['cameras'][0]['metrics']
        self.assertAlmostEqual(current['upper']['median_mm'],500)
        self.assertEqual(current['table']['median_mm'],0.)
        self.assertIsNone(compare_zone(z,np.zeros_like(z),table))
    def test_stale(self):
        self.feed()
        self.assertIsNone(self.d.snapshot(time.monotonic()+2)['gap_mm'])
        for k,reason in [('serial','序列号'),('K','内参')]:
            p=depth_packet(2,self.k[2],self.z[2])
            p.update(stamp=8000)
            p[k]=('other' if k=='serial' else [1,1,1,1])
            self.w.depth_frame(2,p)
            self.assertIn(reason,self.d.snapshot()['cameras'][2]['status'])
            self.assertIsNone(self.d.snapshot()['gap_mm'])
    def test_different_times(self):
        self.assertIsNone(self.feed(delay=1000)['gap_mm'])
    def test_gap_and_duplicates(self):
        self.feed()
        p=depth_packet(0,self.k[0],self.z[0]);p['stamp']=400*WINDOW
        self.w.depth_frame(0,p)
        self.assertIsNone(self.d.snapshot()['cameras'][0]['metrics'])
        p['stamp']+=3000
        self.w.depth_frame(0,p)
        self.assertEqual(len(self.d.windows[0]),1)
    def test_routing(self):
        for s in ('打开标定诊断','检查标定','星澜，查看相机标定状态'):
            self.assertEqual(intent(s),('space_check',''))
            self.assertEqual(skyRoute(s,True),'vision')
        self.assertIsNone(intent('不要打开标定诊断'))
