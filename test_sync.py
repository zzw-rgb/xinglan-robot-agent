"""Local action routing and snapshot checks, without SSH or a device connection."""
import unittest
from types import SimpleNamespace
import numpy as np
from skydive import Sandbox
from qwen import skyRoute,proposal_json

class SyncTest(unittest.TestCase):
    def test_live_to_twin(self):
        for text in ('你可以控制仿真机械臂到真机的位置吗','同步真机姿态','请让数字孪生和真机一样。','对齐真机','星澜，把真机的七轴角度复制到仿真。'):
            for voice in (False,True):
                self.assertEqual(skyRoute(text,voice),'sync',text)
        self.assertEqual(proposal_json('{"tool":"sync"}'),'{"tool":"sync"}')
    def test_distinguish_questions_and_compound_instructions(self):
        for text in ('控制真机到仿真的位置','怎么同步真机姿态','先不要同步真机姿态','让真机跟随仿真机械臂','同步姿态后再沿X走30毫米'):
            self.assertNotEqual(skyRoute(text),'sync')
    def test_single_snapshot(self):
        u=SimpleNamespace(page='sky',q=[0.,.2,.4,.6,.8,.5,.1],bot=None,msgs=[],log=lambda *_:None,
                          proc=object(),fresh=lambda _:True)
        s=SimpleNamespace(ui=u,syncPending=(0,None),reset=lambda:None)
        Sandbox.checkSync(s)
        self.assertTrue(np.array_equal(u.q,s.seed))
        u.q[1]=1.
        self.assertEqual(s.seed[1],.2)
        self.assertIsNone(s.syncPending)
    def test_no_stale_copy(self):
        u=SimpleNamespace(page='sky',q=[9]*7,bot=None,msgs=[],proc=None,fresh=lambda _:False)
        s=SimpleNamespace(ui=u,seed=np.zeros(7),syncPending=(0,None))
        Sandbox.checkSync(s)
        self.assertFalse(s.seed.any())
        self.assertIn('保留',u.msgs[-1][1])

if __name__=='__main__':unittest.main()

