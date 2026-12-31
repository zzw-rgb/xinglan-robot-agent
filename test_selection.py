"""Offline regression tests for the 2.6.1 vision-to-simulator boundary."""
import unittest
from types import SimpleNamespace as NS
import numpy as np
from candidate import Selector,read_vote
from mission_intent import parse,route
from qwen import skyRoute,asrCommand
from rua_actions import unverified_claim
from dual_view import Review,SERIALS
from scene_plan import Scene,plan
from twin import HOME

def mask(x,color=1):
    return dict(valid=98,cloud=[[x,5,170]]*60,colors=[int(j==color) for j in range(3)])

class Selection(unittest.TestCase):
    def setUp(self):
        self.r=Review()
        self.r.cal={key:dict(camera_K=np.eye(3),T_base_color_approx=np.eye(4)) for key in SERIALS.values()}
        self.s=Selector(NS(review=self.r,name='蓝色杯子'))
        self.put(0,mask(500))
    def put(self,i,*obs,stamp=10):
        self.s.put(i,dict(objects=obs,K=[1,1,0,0],stamp=stamp),None)
    def test_background_and_duplicate(self):
        self.put(2,mask(1300),mask(534),mask(535))
        self.assertEqual(len(self.r.views),2)
        self.assertEqual(self.r.views[2][2][0,0],534)
    def test_missing_invalid_or_wrong_color(self):
        for m in (mask(750),mask(501,0),dict(mask(529),valid=0),dict(mask(529),cloud=[])):
            self.put(2,mask(531));self.put(2,m)
            self.assertFalse(self.r.views)
    def test_ambiguous_abstains(self):
        self.put(2,mask(450),mask(520))
        self.assertFalse(self.r.views)
        self.assertTrue(self.s.ambiguous)
    def test_vote_validation(self):
        self.assertEqual(read_vote('{"id":2}',2),1)
        for raw in ('{"id":0}','{"id":true}','{"id":3}','{"id":1,"x":4}','{"id":"1"}'):
            self.assertIsNone(read_vote(raw,2))
    def test_anchor_rechecked(self):
        self.s.anchor=np.array([[500,5,170],[518,5,170]])
        self.put(2,mask(450),mask(520))
        self.assertEqual(self.r.views[2][2][0,0],520)
        self.put(2,mask(450))
        self.assertFalse(self.r.views)
    def test_stale_or_desynchronised(self):
        self.put(2,mask(501),stamp=460)
        self.assertFalse(self.r.views)
        self.put(2,mask(501))
        t,*rest=self.s.raw[0];self.s.raw[0]=(t-2,*rest)
        self.put(2,mask(501))
        self.assertFalse(self.r.views)
    def test_voice_and_chat(self):
        for text in ('帮我抓取红色杯子','预演抓取蓝色杯子','抓取它','锁定蓝色的。','预演蓝色杯子并记录','移动到右边的杯子上方'):
            for voice in (True,False):self.assertEqual(skyRoute(text,voice),'mission')
        self.assertTrue(parse('锁定蓝色的。').lock)
        self.assertTrue(parse('预演抓取蓝色杯子').grasp)
        self.assertTrue(parse('预演蓝色杯子并记录').record)
        self.assertEqual(route('我电红色这。'),'unclear')
        self.assertEqual(asrCommand('打开声音像机。'),'打开深度相机。')
        self.assertTrue(unverified_claim('好的，目标锁定为红色杯子'))
    def test_dont_act(self):
        for text in ('让真机抓取红色杯子','你支持抓取红色杯子吗','不要抓取蓝色杯子','刚才抓取成功了吗','如何抓取蓝色杯子','抓取蓝色杯子放到桌面','抓取红色杯子和蓝色杯子'):
            with self.assertRaises(ValueError,msg=text):parse(text)
    def test_gripper(self):
        top=np.array([500.,0.,185.])
        points=np.mgrid[480:521:5,-24:25:5,165:185:6].reshape(3,-1).T
        scene=Scene(np.array([top,top]),top,np.array([[0,0,90]]*2),np.array([[[465,-34,90],[535,34,185]]]),points)
        path=plan(scene,HOME,68,150,grasp=True)
        self.assertTrue(path.check(scene,68,0))
        self.assertEqual(path.widths.max(),80)
        self.assertLess(path.widths[-1],80)
        self.assertGreater(path.tcp[-1,2]-path.tcp[path.attached,2],145)
        self.assertTrue(np.all(np.diff(path.times)>0))
        scene.boxes=np.concatenate((scene.boxes,[[[537,-28,90],[580,28,188]]]))
        self.assertFalse(path.check(scene,68,0))
