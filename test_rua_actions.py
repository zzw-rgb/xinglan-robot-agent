"""RUA console commands, no robot, network, media files or UI required."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from qwen import skyRoute
from rua_actions import commands,model_page
from rua_control import Control
from vision_intent import intent
from recording import Recorder

class ConsoleTests(unittest.TestCase):
    def test_real_conversation(self):
        for s in ('你好，切换到深度相机界面然后连接真机','你好星澜！切换到深度相机界面，连接真机。','能不能切换到深度相机界面并连接真机','星澜，你好，切换到深度相机界面连接真机'):
            self.assertEqual(commands(s),('cams','connect'),s)
            self.assertEqual(skyRoute(s,True),'console')
            self.assertEqual(skyRoute(s),'console')
        for s in ('你可以开启三机位吗','打开三机位','你好，开三机位','切到三机位'):
            self.assertEqual(intent(s),('grid',''),s)
        self.assertEqual(intent('你可以开启三号机位吗'),('select','2'))
        self.assertEqual(intent('切换到03机位'),('select','2'))
        self.assertEqual(intent('你可以开启两机位吗'),('split',''))
        self.assertEqual(intent('你可以看到几个画面'),('count_views',''))
    def test_input_items(self):
        from qwen import user_content
        images=[('机位 01','AAAA'),('机位 02','BBBB'),('机位 03','CCCC')]
        for ids in [(1,),(0,1),(2,0),(1,2),(0,1,2)]:
            parts=user_content('请描述画面',[images[i] for i in ids])
            urls=[x['image_url']['url'].split(',')[-1] for x in parts if x['type']=='image_url']
            self.assertEqual(urls,[images[i][1] for i in ids])
            self.assertEqual([x['text'] for x in parts[1:-1:2]],[images[i][0] for i in ids])
    def test_unverified(self):
        from rua_actions import unverified_claim,control_request
        self.assertTrue(unverified_claim('页面已切换到深度相机，但真机连接失败了'))
        self.assertTrue(control_request('麻烦替我点一下那个连接真机的小按钮'))
        self.assertFalse(control_request('为什么没有切换到深度相机界面'))
        self.assertFalse(commands('你好，先别切换到深度相机界面然后连接真机'))
    def test_no_missing_view_fallback(self):
        from multi import Multi
        from PyQt5.QtGui import QImage
        m=Multi.__new__(Multi);m.proc=True;m.stopping=False;m.focus=False;m.split=False
        image=QImage(64,64,QImage.Format_RGB32);image.fill(0)
        m.get=lambda i,k:image if i!=1 else None
        self.assertFalse(m.selected_images())
        self.assertEqual(len(m.selected_images((0,2))),2)
        m.stopping=True
        self.assertFalse(m.selected_images((0,2)))
    def test_navigation(self):
        for text,action in [('切换到深度相机界面','cams'),('星澜，帮我把界面切换到深度相机','cams'),
                         ('切换到机械臂界面','robot'),('回到千跃中枢','dive'),('切回 SkyDive','sky'),
                         ('打开模型/API','settings'),('打开GPT接口设置','gpt'),('查看设备日志','logs'),
                         ('返回上一页','back'),('按一下连接 FR3 按钮','connect'),('帮我连接真机','connect'),
                         ('请你点击连接真机（只读）','connect'),('断开与FR3的连接','disconnect'),
                         ('开始录制','record'),('停止录制','end_record'),('关闭动效','effects_off')]:
            self.assertEqual(commands(text),(action,),text)
            for speech in (False,True):self.assertEqual(skyRoute(text,speech),'console',text)
        self.assertEqual(skyRoute('打开深度相机'),'vision')
    def test_compound(self):
        self.assertEqual(commands('切换到深度相机界面，然后选择01+02+03，再连接真机'),('cams','group:012','connect'))
        self.assertEqual(commands('先连接FR3再切到深度相机界面'),('connect','cams'))
    def test_no_partial_commands(self):
        for t in ('不要连接真机','怎么连接真机','连接真机了吗','别按连接真机按钮','为什么不能切到深度相机界面','连接真机再移动100毫米','连接真机然后画圆','打开真机手控并移动','断开真机会怎么样'):
            self.assertFalse(commands(t),t)
    def test_model_pages_only(self):
        def nav(t,k):return model_page(t,dict(tool='navigate',page=k))
        self.assertEqual(nav('带我去能看视频的地方','cams'),'cams')
        self.assertIsNone(nav('打开远程控制','connect'))
        self.assertIsNone(nav('不要打开相机','cams'))
        self.assertIsNone(model_page('看看状态',dict(tool='navigate',page='cams',cmd='connect')))
    def test_feedback(self):
        ui=SimpleNamespace(proc=None,bot=None,stopping=False,sky=SimpleNamespace(handLink=SimpleNamespace(pending=False),syncPending=None,flow=SimpleNamespace(active=False)),
            msgs=[],log=Mock(),update=Mock(),fresh=Mock(return_value=False))
        ui.connectDevice=Mock(side_effect=lambda readonly:setattr(ui,'proc',object()))
        c=Control(ui)
        c.feedback(True);c.feedback(True);c.tick()
        self.assertNotIn('已连接',c.receipt)
        ui.connectDevice.assert_called_once_with(True)
        ui.fresh.return_value=True;c.tick()
        self.assertIn('已连接',c.receipt)
        c.feedback(True);self.assertEqual(ui.connectDevice.call_count,1)
        ui.fresh.return_value=False;c.feedback(True);c.ended(ui.proc,'未收到反馈')
        self.assertEqual(c.receipt,'未收到反馈')
    def test_groups(self):
        for nums in ['01','02','03','01+02','01+03','02+03','01+02+03']:
            ids=tuple(int(i)-1 for i in nums.split('+'))
            expected=('select',str(ids[0])) if len(ids)==1 else ('group',ids)
            self.assertEqual(intent('选择'+nums),expected)
            self.assertEqual(intent('用'+nums+'跟踪绿色杯子'),('group_track',(ids,'绿色杯子')))
            m=SimpleNamespace(visible=lambda:ids,get=lambda *_:True)
            self.assertEqual(Recorder.source(SimpleNamespace(ui=SimpleNamespace(multi=m))),list(ids))
        self.assertEqual(intent('用三号和二号机位看图'),('group_scene',((2,1),'')))
        self.assertEqual(intent('选一号和二号机位'),('group',(0,1)))
        self.assertEqual(intent('选01加02加03'),('group',(0,1,2)))
        for text in ('不要选01+02','选02+02','选04','1+2','选01并移动到绿杯上方'):
            self.assertIsNone(intent(text),text)
