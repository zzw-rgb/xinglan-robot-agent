"""Offline console tests. No inference, SSH, microphone or camera access."""
import time,unittest
from types import SimpleNamespace
from qwen import skyRoute
from vision_intent import intent,target_prompt
from vision_ui import Sight,associate

class VisionTests(unittest.TestCase):
    def test_target(self):
        for text,name in [('星澜，帮我盯着绿色杯子。','绿色杯子'),('帮我找一下桌上的红色方块','红色方块'),('绿色杯子离相机有多远？','绿色杯子')]:
            self.assertEqual(intent(text),('track',name))
            self.assertEqual(skyRoute(text,True),'vision')
        self.assertEqual(target_prompt('绿色杯子'),'green cup')
        self.assertEqual(target_prompt('红色方块'),'red block')
        self.assertEqual(target_prompt('不锈钢扳手'),'')
    def test_scene(self):
        self.assertEqual(intent('星澜，看看桌面上有什么？')[0],'scene')
        self.assertEqual(intent('我刚才移动了什么东西？')[0],'movement')
        self.assertEqual(intent('它离相机有多远？')[0],'status')
        self.assertEqual(intent('停止跟踪')[0],'stop')
    def test_no_trigger(self):
        for text in ('先不要打开相机','如何开启相机','先别看桌面','不要跟踪杯子','假设桌上有什么东西','将夹爪移动到绿色杯子上方','仿真画个圆','停止任务','对齐真机','模型在哪里','我要你做什么'):
            self.assertIsNone(intent(text),text)
    def test_association(self):
        def item(x):return dict(score=.92,box=[x,15,30,40])
        a=[item(10),item(180)]
        n=associate(a,[],0)
        for i in range(4):
            b=[item(180),item(34)]
            n=associate(b,a,n);a=b
        self.assertEqual([(x['id'],x['moved']) for x in a],[(1,4),(2,0)])
        c=[item(440)]
        self.assertEqual(associate(c,a,n),3)
    def test_range_expiry(self):
        m=SimpleNamespace(proc=True,ui=None,get=lambda *_:True)
        s=Sight(m);s.stage='result';s.when=time.monotonic()
        s.items=[dict(id=1,score=.90,xyz_mm=[300,0,400])]
        self.assertIn('500 毫米',s.report())
        self.assertEqual(s.summary()['frame'],'camera_optical')
        s.when-=2
        self.assertFalse(s.summary()['fresh'])
        self.assertNotIn('500',s.report())
    def test_depth_missing_and_multiple(self):
        m=SimpleNamespace(proc=True,ui=None,get=lambda *_:True)
        s=Sight(m);s.stage='result';s.when=time.monotonic()
        s.items=[dict(id=1)]
        self.assertIn('深度不足',s.report())
        s.items.append(dict(id=2))
        self.assertIn('2 个候选',s.report())
    def test_stale_packet(self):
        s=Sight(SimpleNamespace(ui=None));s.epoch=2;s.stage='loading'
        s.receive(0,{'epoch':1,'stage':'result'})
        self.assertFalse(s.live())
