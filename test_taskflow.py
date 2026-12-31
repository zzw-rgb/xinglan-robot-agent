"""Run offline with Qt. No model, audio, cameras, network or robot."""
import json, unittest, time
import numpy as np
from PyQt5.QtWidgets import QApplication, QWidget
from types import SimpleNamespace
import preview_plan as p
from skydive import Sandbox, HOME
from qwen import skyRoute,proposal_json,asrCommand
from task_spec import parse,options

def step(z):
    return dict(tool='preview',seconds=.5,points=[[0,0,z]])

class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.page='sky';self.stopping=False;self.bot=None;self.proc=None;self.scale=1.
        self.recorder=SimpleNamespace(active=False,sinks=[],toggle=lambda:None,folder='',openFolder=lambda:None)
        self.msgs=[];self.notify=self.log=lambda *_:None
        self.q=HOME.copy();self.fresh=lambda _:False
        self.s=Sandbox(self)
    def connectDevice(self,*_):raise AssertionError('unexpected connection')

class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.u=Window();self.s=self.u.s;self.f=self.s.flow
    def tearDown(self):
        self.s.stopPreview();self.u.close();self.u.deleteLater();self.app.processEvents()
    def launch(self,*steps,text='预演'):
        raw=proposal_json(json.dumps(dict(tool='sequence',steps=steps)))
        self.s.receivePlan(raw,text)
        for _ in range(100):
            if self.f.phase!='校验整条路径':break
            self.f.tick()
    def advance(self):
        self.s.stamp-=100;p.advance(self.s);self.f.tick()
    def test_options(self):
        self.assertEqual(options('打开 SkyDive，同步真机姿态，开始录像，画一个五角星，最后回到起点。'),
                         dict(sync=True,record=True,back=True))
        self.assertFalse(any(options('不同步真机姿态，不要录像，不回到起点').values()))
        self.assertEqual(skyRoute('取消任务',True),'motion:stop')
        self.assertEqual(skyRoute(asrCommand('星兰，取消任务。'),True),'motion:stop')
        self.assertEqual(skyRoute('星澜，任务进度',True),'task')
        self.assertFalse(skyRoute('同步真机姿态，录制并画圆',True))
        self.assertFalse(options('查看上次的录像文件')['record'])
        self.assertFalse(options('不要录屏，画一个圆，录像目录在哪里')['record'])
    def test_no_foreign_tools(self):
        for obj in ({'tool':'record'},{'tool':'execute'},{'tool':'sync'}):
            with self.assertRaises(ValueError):
                parse(json.dumps(dict(tool='sequence',steps=[obj])),'仿真')
        with self.assertRaises(ValueError):parse(json.dumps(step(5)),'让真机移动')
    def test_sequence(self):
        self.launch(step(10),step(20),text='先预演，最后回到起点')
        self.assertEqual(len(self.f.tracks),3)
        self.advance();self.assertAlmostEqual(self.s.pose[2],10)
        self.advance();self.assertAlmostEqual(self.s.pose[2],30)
        self.advance();self.assertTrue(self.f.last['complete'])
        self.assertAlmostEqual(self.s.pose[2],0)
        self.assertEqual(self.f.history[0]['id'],self.f.last['id'])
    def test_mismatch(self):
        self.launch(step(8),step(20))
        self.s.stamp-=2;p.advance(self.s);self.s.q[1]+=.01;self.f.tick()
        self.assertFalse(self.f.active or self.s.playing or self.f.last['complete'])
    def test_infinite_followed_by_another_action(self):
        self.launch(dict(step(10),repeat=0),step(30))
        self.assertFalse(self.f.active or self.s.playing)
        self.assertIn('时长',self.f.last['result'])
    def test_unreachable_second_aborts_before_first(self):
        self.launch(step(10),step(5000))
        self.assertFalse(self.f.active or self.s.playing)
        self.assertFalse(self.f.last['complete'])
        np.testing.assert_allclose(self.s.pose,p.ZERO)
    def test_no_auto_sync_from_model(self):
        self.s.receivePlan(json.dumps(dict(step(10),from_live=True)),'仿真画圆')
        self.assertFalse(self.f.active)
    def test_snapshot(self):
        self.u.lastSnapshot=(time.monotonic(),np.array(self.u.q),'12:00:01')
        self.launch(step(5),text='先对齐真机再抬高五毫米')
        self.assertEqual(self.s.source,'离线快照  12:00:01')
        self.advance();self.assertTrue(self.f.last['complete'])
    def test_snapshot_lost(self):
        self.u.proc=object()
        self.u.lastSnapshot=(time.monotonic(),np.array(self.u.q),'12:00:01')
        self.launch(step(5),text='先同步真机姿态然后抬高')
        self.assertFalse(self.s.syncPending)
        self.assertFalse(self.f.active or self.s.playing)
        self.assertFalse(self.f.last['complete'])
    def test_stale_snapshot(self):
        self.u.lastSnapshot=(time.monotonic()-31,np.array(self.u.q),'12:00:01')
        self.launch(step(5),text='先同步真机姿态然后抬高')
        self.assertFalse(self.f.active or self.s.playing)
        self.assertFalse(self.f.last['complete'])
    def test_revocation(self):
        self.launch(step(10),step(30))
        self.s.stopPreview()
        for _ in range(5):self.f.tick()
        self.assertFalse(self.s.playing or self.f.active)
        self.assertFalse(self.f.last['complete'])
    def test_edit(self):
        self.launch(step(15),step(10),text='预演后返回起点')
        self.s.stamp-=.1
        self.f.editing('改成抬高5毫米')
        self.assertTrue(self.s.paused)
        start=self.s.pose[2]
        self.launch(step(5),text='改成抬高5毫米')
        self.assertEqual(self.f.revision,2)
        self.advance();self.assertAlmostEqual(self.s.pose[2],start+5)
        self.advance();self.assertAlmostEqual(self.s.pose[2],start+15)
        self.advance();self.assertAlmostEqual(self.s.pose[2],0)
    def test_one_confirmation(self):
        self.s.autoPreview=False
        self.launch(step(10),step(20))
        self.assertIsNotNone(self.s.proposal)
        self.s.proposal.accept()
        self.advance();self.advance()
        self.assertTrue(self.f.last['complete']);self.assertIsNone(self.s.proposal)
    def test_simulation_direct_by_default(self):
        self.assertTrue(self.s.autoPreview and self.s.autoButton.isChecked())
        self.launch(step(10),step(20))
        self.assertTrue(self.s.playing)
        self.assertIsNone(self.s.proposal)
        self.advance();self.advance()
        self.assertTrue(self.f.last['complete'])
    def test_remember_mode(self):
        from PyQt5.QtCore import QSettings
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.u.prefs=QSettings(d+'/preferences.ini',QSettings.IniFormat)
            self.s.setAuto(False)
            self.assertFalse(Sandbox(self.u).autoPreview)
            self.s.setAuto(True)
            self.assertTrue(Sandbox(self.u).autoPreview)
            self.s.setAuto(False,remember=False)
            self.assertTrue(Sandbox(self.u).autoPreview)
    def test_mode_commands(self):
        from table_words import dispatch
        for text,mode in [('星澜，以后不用确认','on'),('直接预演','on'),('先确认','off'),('关闭自动预演','off')]:
            self.assertEqual(skyRoute(text,True),'mission')
            self.assertEqual(dispatch(text),mode)
        self.assertIsNone(dispatch('不要直接执行'))
        self.assertIsNone(dispatch('真机不用确认'))
    def test_reject(self):
        self.s.autoPreview=False
        self.launch(step(5))
        self.s.proposal.reject();self.f.tick()
        self.assertFalse(self.s.playing or self.f.active)
    def test_recording_ownership(self):
        self.u.recorder.sinks=[object()];self.u.recorder.active=True
        self.launch(step(20),text='录下预演')
        self.assertFalse(self.f.active)
        self.assertTrue(self.u.recorder.active)
    def test_mixed_geometry(self):
        self.launch(dict(tool='preview',mode='polygon',vertices=5,skip=2,diameter=70),
                    dict(tool='preview',mode='circle',plane='XY',diameter=80,seconds=4))
        self.assertIn('5角星',self.f.line())
        self.advance();self.advance()
        self.assertTrue(self.f.last['complete'])
        np.testing.assert_allclose(self.s.pose,p.ZERO,atol=.01)
