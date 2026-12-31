"""Pure offline tests. No physical device or controller is instantiated."""
import unittest, math
from unittest.mock import Mock
from types import SimpleNamespace as NS
import numpy as np
from real_signals import Signals,Wrist,hand_reading,proximity,describe
from real_ui import Desk
from calibration_capture import Batch,Reject
from qwen import skyRoute

def telemetry(i,held=True,w=29.):
    return dict(hand=dict(width_mm=w,max_mm=81.,t_ms=i+1,age_ms=40,grasped=held),contact=False,collision=False)

def wrist(i,depth=True):
    obj=dict(colors=[.9,.04,.03],valid=76,box=[300,349,80,82])
    if depth:obj['xyz_mm']=[5,40,345]
    return dict(camera=1,epoch=4,stamp=1000+i*200,age_ms=130,objects=[obj],K=[600,600,320,240])

class RealTests(unittest.TestCase):
    def test_default_unknown(self):
        self.assertFalse(Signals().summary(1)['fresh'])
        self.assertIsNone(hand_reading(dict(grasped=True)))
        for k,v in [('width_mm',float('nan')),('max_mm',-1),('grasped',1),('age_ms',300),('t_ms',0)]:
            h=telemetry(0)['hand'];h[k]=v
            self.assertIsNone(hand_reading(h))
    def test_gripper_loss(self):
        s=Signals()
        for i in range(5):s.feed(telemetry(i),i*.1)
        self.assertIn('持续',s.summary(.4)['state'])
        s.feed(telemetry(5,False),.5)
        self.assertIn('丢失',s.summary(.6)['warning'])
        self.assertIsNone(s.summary(1.)['hand'])
        s.reset()
        self.assertFalse(s.summary(1.)['warning'])
    def test_external_force(self):
        s=Signals()
        s.feed(dict(telemetry(1),force_base=[3,4,0,1,2,3]),1)
        self.assertEqual(s.summary(1.01)['force_norm_n'],5.)
        s.feed(dict(telemetry(2),force_base=[float('nan')]*6),1.1)
        self.assertIsNone(s.summary(1.15)['force_norm_n'])
        self.assertIsNone(s.summary(2.).get('force_norm_n'))
        s.feed(telemetry(3),3.)
        self.assertEqual(len(s.history),1)
    def test_tcp_opening(self):
        from calibration_analysis import summarize
        def row(i,w):
            return dict(id=i,pose_mm=np.eye(4).tolist(),jaw_mm=w,probe_mm=12.)
        same=summarize([row(i,80.) for i in range(5)],True)
        self.assertEqual(same['tcp']['distinct'],1)
        self.assertIn('不足',same['tcp']['status'])
        for w in (None,79.4):
            d=summarize([row(1,80.),row(2,w)],True)
            self.assertFalse(d['consistent_width'])
            self.assertIn('开度',d['tcp']['status'])
            self.assertFalse(d['valid_for_motion'])
    def test_width_drift(self):
        s=Signals()
        for i in range(5):s.feed(telemetry(i),i*.1)
        s.feed(telemetry(5,w=27),.5)
        self.assertIn('疑似',s.summary(.52)['warning'])
        s.feed(telemetry(5),.6)
        self.assertIsNone(s.summary(.63)['hand'])
    def test_control_signals(self):
        s=Signals()
        s.feed(dict(telemetry(0),contact=True,collision=True),.2)
        s.feed(telemetry(1),.3)
        self.assertTrue(s.summary(.31)['collision_seen'])
        self.assertTrue(s.summary(.31)['contact_seen'])
        self.assertIsNone(s.summary(1.)['collision'])
        with self.assertRaises(Reject):Batch({}).state(dict(mode='Idle',error=0,collision=True))
    def test_wrist(self):
        w=Wrist()
        for i in range(3):w.put(wrist(i),'红杯',i*.2)
        self.assertEqual(w.summary(.45)['xyz_mm'],[5,40,345])
        self.assertNotIn('xyz_mm',w.summary(2.))
        w.put(wrist(3,False),'红杯',.6)
        self.assertNotIn('xyz_mm',w.summary(.65))
        self.assertEqual(w.summary(.65)['offset_px'],[20.,150.])
        self.assertIn('像素',describe(Signals().summary(0),w.summary(.65)))
    def test_wrist_conflicts(self):
        w=Wrist()
        for i in range(3):w.put(wrist(i),'蓝杯',i*.2)
        self.assertNotIn('offset_px',w.summary(.5))
        r=wrist(3);r['objects']*=2
        w.put(r,'红杯',.6)
        self.assertIn('不唯一',w.summary(.7)['status'])
        w.put(wrist(4),'红杯',.8)
        w.put(wrist(4),'红杯',.9)
        self.assertNotIn('xyz_mm',w.summary(.9))
    def test_surfaces(self):
        f=NS(stamp=1000,arrived=1.,points=np.ones((250,3))*[140,0,0])
        world=NS(frames={0:f,2:f},errors={})
        raw=dict(O_T_EE=np.eye(4).flatten(),observed_at=1.,mode='Idle',error=0)
        self.assertIn('盲区',proximity(world,raw,1.1))
        self.assertIn('有表面',proximity(world,raw,1.1,[50,0,0]))
        self.assertIn('不匹配',proximity(world,raw,5))
    def test_readonly_query(self):
        for t in ('打开真机反馈','查看夹爪开度','现场回执','抓住了吗','腕部偏差','夹爪现在开了多少','末端外力有多大','有没有碰撞'):
            self.assertEqual(skyRoute(t),'vision')
    def test_grasp_before_enable_asks_for_button(self):
        u=NS(field=NS(opened=False,hint=Mock()),capturing=False,stopping=False,proc=None,page='robot')
        d=Desk(u)
        self.assertTrue(d.handle_goal('帮我抓取红色杯子'));u.field.hint.assert_called_once()
        self.assertFalse(d.handle_goal('预演抓取红杯'))
        u.page='sky';self.assertFalse(d.handle_goal('抓取红杯'))
