"""Offline tests. All scenes and camera positions here are synthetic."""
import unittest,json,time,tempfile
from types import SimpleNamespace as NS
from unittest.mock import Mock
from PyQt5.QtCore import QSettings
import numpy as np
from twin import HOME,LIMITS
from scene_plan import Scene,plan,position,clearance,obstacles
from scene_archive import Archive
from mission_intent import parse,Goal
from qwen import skyRoute
from autonomous import Mission

def scene(boxes=()):
    return Scene(np.array([[670.,0.,150.],[680.,0.,153.]]),np.array([669.,0.,185.]),
                 np.array([[0.,0.,100.]]*2),np.array(boxes),None)

class PlanTest(unittest.TestCase):
    def test_voice(self):
        s='星澜，找到绿色杯子，把机械臂移动到它正上方 15 厘米，然后绕着它观察一圈'
        for voice in (True,False):self.assertEqual(skyRoute(s,voice),'mission')
        self.assertEqual(parse(s),Goal('绿色杯子',150,35))
        self.assertEqual(parse('移动到红色方块上方二十厘米，逆时针绕一圈，半径5厘米'),Goal('红色方块',200,50,False))
        self.assertEqual(parse('移动到蓝色水瓶上方0.2米'),Goal('蓝色水瓶',200))
        self.assertEqual(parse('移动到它上方120毫米'),Goal('它',120))
    def test_ambiguous(self):
        for cmd in ('不要移动到绿色杯子上方','如何到绿色杯子上方','把真机移到杯子上方','移动到杯子上方-10厘米','移动到杯子上方200','移动到杯子上方15厘米再抓取','移动到杯子和方块上方','移动到杯子上方10毫米'):
            with self.assertRaises(ValueError,msg=cmd):parse(cmd)
    def test_model_cannot_invent(self):
        s='移动到绿色杯子上方'
        valid=dict(target='绿色杯子',steps=['observe','hover'])
        self.assertEqual(parse(s,json.dumps(valid)),Goal('绿色杯子'))
        for bad in (dict(target='红色杯子'),dict(target='杯子'),dict(steps=['observe','hover','orbit']),dict(xyz=[100]*3)):
            with self.assertRaises(ValueError):parse(s,json.dumps(dict(valid,**bad)))
    def test_orbit(self):
        sc=scene()
        path=plan(sc,HOME,68,150,35)
        self.assertTrue(np.allclose(path.tcp[-1],sc.top+[0,0,150],atol=.3))
        self.assertTrue(np.all(np.diff(path.times)>0))
        lo,hi=np.array(LIMITS).T
        for t in np.linspace(0,path.duration,150):
            q,_=path.at(t)
            self.assertTrue(np.all(q>=lo)&np.all(q<=hi))
            self.assertGreater(clearance(q,68,sc),8)
        self.assertGreater(path.tcp[:,1].max(),34)
        self.assertLess(path.tcp[:,1].min(),-34)
        self.assertLess(np.linalg.norm(position(path.at(1e4)[0])-path.goal),.5)
    def test_reroute(self):
        sc=scene([[[540,-40,100],[560,40,480]]])
        path=plan(sc,HOME,68,150)
        self.assertEqual(path.path,'侧向绕行')
        self.assertGreater(path.clearance,8)
    def test_reject_blocked_or_unreachable(self):
        with self.assertRaises(ValueError):plan(scene([[[615,-70,0],[705,70,450]]]),HOME,68,150)
        bad=scene();bad.top[0]=1500
        with self.assertRaises(ValueError):plan(bad,HOME,68,150)
        with self.assertRaises(InterruptedError):plan(scene(),HOME,68,150,cancelled=lambda:True)
    def test_unsupported_height(self):
        for height in (0,401,np.nan):
            with self.assertRaises(ValueError):plan(scene(),HOME,68,height)
    def test_suspended_points(self):
        xyz=np.mgrid[400:450:6,100:140:5,131:200:7].reshape(3,-1).T
        surf=scene().plates
        self.assertEqual(len(obstacles(xyz,surf)),1)
        self.assertEqual(len(obstacles(xyz+[0,0,250],surf)),0)
    def test_archive(self):
        with tempfile.TemporaryDirectory() as d:
            prefs=QSettings(d+'/prefs.ini',QSettings.IniFormat)
            ref={'cup':('杯子','12:22',np.ones((2,3)))}
            u=NS(multi=NS(sight=NS(space=NS(memory=NS(refs=ref)),say=Mock())),sky=NS(flow=NS(history=[dict(id='1',goal='测试',complete=True,result='完成',files=['sensitive.mp4'])])))
            a=Archive(prefs);a.write(u)
            self.assertFalse(Archive(prefs).refs)
            a.toggle(u)
            self.assertIn('cup',Archive(prefs).refs)
            self.assertEqual(Archive(prefs).tasks[0]['files'],[])
            a.toggle(u)
            self.assertFalse(Archive(prefs).tasks)
    def test_target_change_and_dropout(self):
        space=NS(memory=NS(current=scene().centers.copy(),reset=Mock()),enabled=True,pair=(1,2),reason='')
        sight=NS(space=space,stage='result',m=NS(stopping=False),epoch=7,say=Mock())
        u=NS(multi=NS(sight=sight),log=Mock())
        m=Mission(NS(ui=u,q=np.array(HOME),width=68))
        m.epoch=7;m.phase='预演中';m.last=time.monotonic();m.path=plan(scene(),HOME,68,150)
        space.memory.current=None;m.tick(m.last+.1)
        self.assertEqual(m.elapsed,0.)
        self.assertTrue(m.hold)
        space.memory.current=scene().centers+[40,0,0];m.tick(m.last+.1)
        self.assertEqual(m.revisions,1)
        self.assertEqual(m.phase,'定位目标')
        self.assertIsNone(m.path)
