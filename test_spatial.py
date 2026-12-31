"""Station reference frames and synthetic motion only. No device connection."""
import base64,time,unittest
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np
from dual_view import Review,BASE,SERIALS
from spatial import X,Y,Map,Memory
from space_ui import Workspace
from vision_intent import intent
from qwen import skyRoute,asrCommand

def packet(i,cal):
    with np.load(BASE/'assets/cup'/f'train{i}.npz') as f:
        z=np.rint(f['depth'][Y,X]*f['sc']*1000).astype('<u2')
    k=np.array(cal[SERIALS[i]]['camera_K'])
    return dict(serial=SERIALS[i],stamp=100,K=[k[0,0],k[1,1],k[0,2],k[1,2]],
                pixels=base64.b64encode(z.tobytes()+bytes(X.size*3)))

class SpatialTests(unittest.TestCase):
    def setUp(self):
        self.checks={0:'参考差 3 mm',2:'参考差 2 mm'}
        self.world=Map(Review().cal)
        for i in SERIALS:self.world.put(i,packet(i,self.world.cal))
    def test_reference_planes(self):
        reason,gap=self.world.quality(self.checks)
        self.assertEqual(reason,'')
        self.assertTrue(10<gap<30)
        for f in self.world.frames.values():
            self.assertGreater(len(f.points),9000)
            self.assertLess(f.noise,5)
    def test_depth_camera_or_identity_invalid(self):
        src=packet(0,self.world.cal)
        for change in (dict(serial=SERIALS[2]),dict(K=[1,2,3,4]),dict(pixels=b'bad'),
                       dict(pixels=base64.b64encode(bytes(X.size*5)))):
            self.world.put(0,dict(src,**change))
            self.assertNotIn(0,self.world.frames)
            self.assertTrue(self.world.quality(self.checks)[0])
        self.world.put(1,src)
        self.assertNotIn(1,self.world.frames)
    def test_bad_pairs(self):
        a=self.world.frames[0]
        self.assertIn('场景变化',self.world.quality({0:'场景变化'})[0])
        a.plane[2]-=75
        self.assertIn('不一致',self.world.quality(self.checks)[0])
        a.stamp+=850
        self.assertIn('时间差',self.world.quality(self.checks)[0])
        a.arrived-=2
        self.assertIn('过期',self.world.quality(self.checks)[0])
    def test_memory_displacement(self):
        m=Memory()
        def feed(pair,steps=5):
            m.reset()
            for j in range(steps):m.push('cup',(j*80,j*80+35),pair)
        a=np.array([600.,0.,130.])
        feed({0:a,2:a+10})
        self.assertTrue(m.save('cup','杯子'))
        self.assertEqual(m.compare('cup')[0],'未见明显位移')
        feed({0:a+[50,0,0],2:a+[60,10,10]})
        self.assertEqual(m.compare('cup')[0],'两路均观察到位移')
        self.assertTrue(np.allclose(m.compare('cup')[1],[50,50]))
        feed({0:a,2:a+[60,10,10]})
        self.assertEqual(m.compare('cup')[0],'变化不确定')
        feed({0:a,2:a+10},4)
        self.assertFalse(m.save('cup','杯子'))
        self.assertIsNone(m.compare('cup')[1])
        self.assertIn('cup',m.refs)
    def test_repeated_or_inconsistent_samples(self):
        m=Memory()
        for j in range(9):m.push('cup',(j,0),{0:[1,1,1],2:[1,1,1]})
        self.assertIsNone(m.current)
        for j in range(9):m.push('cup',(j,j),{0:[1,1,1],2:[500,1,1]})
        self.assertFalse(m.save('cup','杯子'))
    def test_unstable_or_renamed(self):
        m=Memory()
        for j in range(6):
            pt=[50*(j%2),0,0]
            m.push('cup',(j,j),{0:pt,2:pt})
        self.assertIsNone(m.current)
        m.push('bottle',(6,6),{0:pt,2:pt})
        self.assertEqual(len(m.samples),1)
    def test_routes(self):
        for q,out in [('星澜，打开空间工作台','space_open'),('检查一下标定','space_check'),('它移动了吗？','space_diff'),
                      ('记住绿杯现在的位置','space_save'),('它上次在哪','space_recall'),('帮我记住绿色杯子的位置','space_save'),
                      ('记住当前位置','space_save'),('清空空间记忆','space_clear'),('查看空间记忆','space_list')]:
            self.assertEqual(intent(q)[0],out,q)
            self.assertEqual(skyRoute(asrCommand(q),True),'vision',q)
        self.assertEqual(intent('记住绿杯现在的位置')[1],'绿杯')
        self.assertEqual(intent('先检查标定，然后记住绿色杯子的位置'),('space_save','绿色杯子'))
        for q in ('不要打开空间工作台','不要记住绿色杯子的位置','怎么重建桌面','记住机械臂当前位置','记住仿真位置','移动到杯子上方'):
            self.assertFalse((intent(q) or ('',))[0].startswith('space_'),q)
    def test_no_camera_on_conflict(self):
        u=SimpleNamespace(sky=SimpleNamespace(flow=SimpleNamespace(active=True)))
        m=Mock()
        s=SimpleNamespace(m=m,u=u,review=Review(),say=Mock())
        ws=Workspace(s)
        ws.handle('space_open')
        m.switch.assert_not_called()
        m.proc.write.assert_not_called()
        self.assertFalse(ws.enabled)
    def test_old_review_cannot_write(self):
        r=Review()
        now=time.monotonic()
        for i in SERIALS:r.views[i]=(now,100,np.ones((51,3)))
        m=SimpleNamespace(checks=self.checks)
        s=SimpleNamespace(m=m,u=SimpleNamespace(archive=Mock()),review=r,say=Mock(),name='杯子',stage='result',channels=(0,1,2))
        ws=Workspace(s)
        ws.world=self.world;ws.enabled=True;ws.job=('space_save','cup',now+10)
        ws.after={0:100,2:100}
        for j in range(6):ws.tick(now)
        self.assertFalse(ws.memory.refs)
        for j in range(5):
            for i in SERIALS:r.views[i]=(now,110+j*10,np.ones((51,3)))
            ws.tick(now)
        self.assertIn('cup',ws.memory.refs)
        self.assertIsNone(ws.job)
        r.put(2,dict(objects=[]))
        ws.tick(now)
        self.assertIsNone(ws.pair)
        self.assertIn('未找到',ws.memory.why)
        self.assertIsNone(ws.memory.current)
        r.put(2,dict(objects=[{},{}]))
        ws.tick(now)
        self.assertIn('不唯一',ws.memory.why)
        m.checks[0]='场景变化';ws.tick(now)
        self.assertIsNone(ws.pair)
        self.assertIsNone(ws.memory.current)
        self.assertIn('cup',ws.memory.refs)
