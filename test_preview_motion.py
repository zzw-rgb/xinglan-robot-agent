"""Offline checks. No Qt window, telemetry, network or robot access required."""
import json,unittest
import numpy as np
from skydive import tip,HOME
from preview_plan import ZERO,request,build,command,Unreachable,NoMotion

def generate(position=ZERO,q=HOME,**params):
    plan=request(json.dumps(dict(tool='preview',**params)),position,tip(q)[:3,3]*1000)
    gen=build(np.array(HOME),np.array(q),*plan)
    try:
        while True:next(gen)
    except StopIteration as done:return done.value

class MotionTest(unittest.TestCase):
    def test_circle(self):
        t=generate(mode='circle',diameter=300,seconds=10,duration=60,repeat=0)
        self.assertEqual(t.total,60)
        self.assertAlmostEqual(t.times[-1],10)
        np.testing.assert_allclose(t.qs[0],t.qs[-1])
        tip_mm=np.array([tip(q)[:3,3]*1000 for q in t.qs])
        np.testing.assert_allclose(np.ptp(tip_mm,axis=0),[300,300,0],atol=.3)
    def test_increment(self):
        a=generate(points=[[0,500,0]])
        b=generate(a.path[-1],a.qs[-1],points=[[0,-80,0]])
        np.testing.assert_allclose(b.qs[0],a.qs[-1])
        self.assertAlmostEqual(b.path[-1,1],420)
    def test_limit(self):
        with self.assertRaises(Unreachable):generate(points=[[1500,0,0]])
        t=generate(mode='jog',velocity=[10,0,0])
        self.assertTrue(t.boundary)
        self.assertGreater(t.path[-1,0],50)
    def test_loop(self):
        t=generate(points=[[0,0,72]],repeat=0)
        self.assertTrue(np.isinf(t.total))
        np.testing.assert_allclose(t.qs[0],t.qs[-1])
    def test_controls(self):
        self.assertEqual(command('星澜，复位。'),'reset')
        self.assertEqual(command('继续刚才的动作，速度慢一点。'),'resume_slow')
        self.assertEqual(command('一直往左移动，直到我说停。'),'')
        self.assertEqual(command('停止。'),'stop')
        with self.assertRaises(NoMotion):generate(points=[[0,0,0]])
        for pt in [[True,0,0],[float('nan'),0,0],[1,2,3,4,5,6,90]]:
            with self.assertRaises(ValueError):generate(points=[pt])

if __name__=='__main__':unittest.main()

