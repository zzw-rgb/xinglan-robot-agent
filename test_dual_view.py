"""Offline checks for observation gates and silent TTS warmup."""
import unittest
from unittest.mock import patch,Mock
import numpy as np
from dual_view import Review,SERIALS
from vision_intent import intent
import speech_brief as speech

class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.r=Review()
        self.r.cal={sn:dict(camera_K=np.eye(3),T_base_color_approx=np.eye(4)) for sn in SERIALS.values()}
        self.checks={i:'参考差 3 mm' for i in SERIALS}
        for i in SERIALS:self.put(i)
    def put(self,i,stamp=30,valid=85,count=1,x=0,k=1):
        self.r.put(i,dict(stamp=stamp,K=[k,1,0,0],objects=[dict(valid=valid,cloud=[[x,1,700]]*55)]*count))
    def test_pair(self):
        self.put(2,x=28)
        self.assertEqual(self.r.pair(self.checks)[2],28)
        self.assertIsNone(self.r.pair({0:'参考差 3 mm',2:'场景变化'}))
    def test_bad_data_removes_old_point(self):
        for opts in [dict(valid=64),dict(count=0),dict(count=2),dict(k=2),dict(x=float('nan'))]:
            self.put(2)
            self.put(2,**opts)
            self.assertNotIn(2,self.r.views)
            self.assertIsNone(self.r.pair(self.checks))
    def test_time_and_distance(self):
        self.put(2,stamp=500)
        self.assertIsNone(self.r.pair(self.checks))
        self.put(2,x=151)
        self.assertIsNone(self.r.pair(self.checks))
        self.put(2)
        t,*rest=self.r.views[0]
        self.r.views[0]=(t-1,*rest)
        self.assertIsNone(self.r.pair(self.checks))
    def test_speech_commands(self):
        self.assertEqual(intent('星澜，在数字孪生里显示目标。'),('twin',''))
        self.assertEqual(intent('双视角复核'),('compare',''))
        self.assertIsNone(intent('不要显示双机位点云'))
    def test_silent_preheat(self):
        with patch.object(speech,'_worker',None),patch.object(speech,'request') as req:
            speech.warmup(4)
            req.assert_called_once_with('我在。',4,background=True,refresh=True)
        child=Mock()
        child.poll.return_value=None
        with patch.object(speech,'_worker',child),patch.object(speech,'request') as req:
            speech.warmup()
            req.assert_not_called()
            self.assertEqual(speech.model_status(),'预热中')
            with patch.object(speech,'_ready',child):
                self.assertEqual(speech.model_status(),'已就绪')
