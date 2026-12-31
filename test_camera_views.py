"""Camera commands, without a GUI session or hardware."""
import unittest,time
from types import SimpleNamespace
from unittest.mock import Mock
from multi import Multi
from qwen import skyRoute,asrCommand
from vision_ui import Sight
from vision_intent import intent

class ViewsTest(unittest.TestCase):
    def test_conversation(self):
        for text,action in [('你可以看到什么','scene'),('可以开多机位吗','grid'),('星澜，可以同时打开三个摄像头吗？','grid'),
                   ('开双机位','split'),('我想看双机位','split'),('能不能开两个摄像头','split'),('双机位看图','split_scene'),
                   ('多机位看图','grid_scene'),('用双机位盯着绿色杯子','pair_track'),('关闭多机位','close'),('切到02号机位','select')]:
            self.assertEqual(intent(text)[0],action,text)
            for voice in (False,True):self.assertEqual(skyRoute(text,voice),'vision',text)
        self.assertEqual(intent(asrCommand('星蓝，可以开多机位吗？')),('grid',''))
    def test_not_a_request(self):
        for text in ['别开双机位','怎么开多机位','如果同时打开三个机位','不要用双机位跟踪杯子','为什么打不开双机位','你有没有多机位功能','预演完再开多机位','双机位好像不行','我有3个杯子','双机位录像']:
            self.assertIsNone(intent(text),text)
    def setUp(self):
        m=self.m=Multi.__new__(Multi)
        m.ui=SimpleNamespace(page='cams',sky=SimpleNamespace(flow=SimpleNamespace(active=False),playing=False,proposal=None))
        m.proc=object();m.stopping=False;m.active=1;m.focus=True;m.errors=set()
        m.split=False;m.depth=[False]*3;m.shared=False
        m.sight=Sight(m);m.sight.say=Mock();m.switch=Mock()
        m.get=lambda i,k:True if i!=1 else None
    def test_grid_incomplete(self):
        m=self.m
        m.sight.handle(*intent('可以开多机位吗'))
        self.assertEqual(m.visible(),(0,1,2))
        m.sight.say.assert_not_called()
        m.pending_view=(m.visible(),time.monotonic()-1);m.confirm_view()
        self.assertIn('02 暂无画面',m.sight.say.call_args.args[0])
        m.switch.assert_not_called()
    def test_idempotent_split(self):
        m=self.m
        for _ in range(2):
            m.sight.handle(*intent('可以开双机位吗'))
            self.assertEqual(m.visible(),(0,2))
            self.assertEqual(m.status()['displayed'],[1,3])
            self.assertIsNone(m.sight.scene)
        m.switch.assert_not_called()
    def test_bad_frame(self):
        s=self.m.sight;s.paired=True;s.i=0
        s.side={2:(time.monotonic()-2,None,[dict(z_mm=555)])}
        self.assertIsNone(s.observations(2))
    def test_recording(self):
        self.m.ui.recorder=SimpleNamespace(active=True)
        self.m.close=Mock()
        self.m.sight.handle('close')
        self.m.close.assert_not_called()
