"""仿真预演 with a scripted model. No network, no robot, no camera."""
import time,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import numpy as np
import test_field_session as base
from test_agent_loop import Script,goal,step,to,HOLD,OPEN,put,R,G,B
from field_session import WORK
from rehearsal import Rehearsal,Runner,REST
from scene_plan import position
from fake_table import Table

LATE=.9     # s, slower pictures than usual

class Practice(unittest.TestCase):
    def setUp(self):
        self.clock=time.monotonic();clock=NS(monotonic=lambda:self.clock,strftime=time.strftime)
        base.FieldTests.setUp(self);u=self.u;u.proc=None;u.fr3=Mock();u.probe=NS(data=dict(vlm=True));u.enterSimulation=Mock();u.pageTo=Mock()
        for m in ('rehearsal','field_agent','field_session','autonomous'):q=patch(m+'.time',clock);q.start();self.addCleanup(q.stop)
        q=patch('agent.Agent.clock',staticmethod(lambda:self.clock));q.start();self.addCleanup(q.stop)
        q=patch('field_agent.Brain');q.start().return_value.open=Mock();self.addCleanup(q.stop)
        self.a=a=Rehearsal(self.s);self.s.proposal=None;self.s.job=None
        self.assertTrue(a.open());self.brain=a.crew.agent.brain=Script();a.arm.rate=3.
    def said(self):return ' '.join(str(c.args[0]) for c in self.u.controls.say.call_args_list)
    def run_until(self,f,n=6000):
        for _ in range(n):
            if f():return
            self.clock+=.04;self.brain.tick();self.a.tick(self.clock)
        self.fail((self.a.phase,self.a.info,self.a.crew.agent.hist))
    def plan(self,*r):self.brain.replies=list(r)
    def clean(self):w=self.a.world;self.assertEqual((w.hits,w.falls,w.crushed),([],[],[]))
    def stack(self):
        self.plan(goal((R,G,None),say='红色放到绿色上'),step(to(R),HOLD,to(G,'on_top'),OPEN));self.assertTrue(self.a.direct('把红色杯子放到绿色杯子上面'))
        self.assertEqual(self.a.phase,WORK);self.run_until(lambda:not self.a.active)
    def test_same_agent_no_robot(self):
        self.stack();self.assertEqual(self.a.phase,'已完成');self.assertEqual(self.a.world.on(R),G);self.clean()
        self.assertNotIn('真机',self.said()+self.a.info+self.a.progress());self.assertEqual(self.u.fr3.mock_calls,[]);last=self.s.flow.history[0];self.assertTrue(last['simulation_only'] and last['complete']);self.assertIn('秒',last['result'])
        self.assertTrue(np.allclose(position(self.a.q),self.a.tcp(),atol=1.))
    def test_moves_stop_and_pause(self):
        a=self.a;self.assertTrue(a.direct('向上 2 厘米'));self.run_until(lambda:not a.active);self.assertAlmostEqual(a.tcp()[2],REST[2]+20,1)
        a.direct('向下 10 厘米');[self.run_until(lambda n=self.clock:self.clock>n) for _ in range(3)];z=a.tcp()[2];a.transport('pause')
        [self.run_until(lambda n=self.clock:self.clock>n) for _ in range(9)];self.assertEqual(a.tcp()[2],z);a.transport('resume');a.transport('stop');self.run_until(lambda:not a.active)
        self.assertEqual(a.phase,'已停止');self.assertGreater(a.tcp()[2],REST[2]-79)
        a.direct('向上 30 厘米');self.assertIn('超出',self.said());self.assertFalse(a.active)
    def test_question_and_follow_up(self):
        a=self.a;self.assertTrue(a.direct('桌上现在什么情况'));self.assertIn('仿真桌上红色杯子在桌面',self.said());self.assertFalse(a.direct('你叫什么名字'))
        self.assertFalse(a.follow('放回去'));old=a.world.cups[R][:2].copy();self.stack()
        self.assertTrue(a.reads('放回去'));self.plan(goal((R,'桌面',dict(of=R,before=1))),step(to(R),HOLD,put('目标位置'),OPEN));a.direct('放回去');self.run_until(lambda:a.active)
        self.run_until(lambda:not a.active);self.assertIn('把红色杯子放到绿色杯子上面',str(self.brain.asked));self.assertLess(np.linalg.norm(a.world.cups[R][:2]-old),12)      # the invented cameras are a centimetre off
    def test_asks_before_clearing(self):
        a=self.a;self.plan(*[goal((G,'桌面',dict(of=R,dx=0,dy=0)),say='绿色放到红色的位置')]*4)
        a.direct('把绿色杯子放到红色杯子的位置');self.run_until(lambda:not a.active);self.assertIn('要我先把红色杯子挪开吗',self.said());self.assertTrue(a.reads('好'))
        self.assertFalse(a.offered('好像不对'));self.plan(goal((R,'桌面',dict(x=330,y=200)),(G,'桌面',dict(of=R,dx=0,dy=0))));self.assertTrue(a.direct('好的'))
        self.assertIn('腾出地方',a.text);a.transport('stop')
    def test_missed_grip_is_noticed(self):
        a=self.a;a.world.slip=1.;self.plan(goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN),*[step(to(R),HOLD,to(G,'on_top'),OPEN)]*4)
        a.direct('把红色杯子放到绿色杯子上面');self.run_until(lambda:a.world.slips);a.world.slip=0.;self.run_until(lambda:not a.active);self.assertEqual(a.world.on(R),G);self.clean()
    def test_does_not_trust_a_place_nobody_saw_empty(self):
        # The green cup stays behind unnoticed, and the next move is meant for its place.
        a=self.a;w=a.world;w.cups[G][:2]=500,0;w.cups[R][:2]=500,130;w.cups[B][:2]=650,-150;p=w.cups[G][:2].copy();free=dict(x=400,y=-90);a.crew.eyes.lag=LATE;grab=w.fingers
        def fingers(v):
            if v<80 and np.linalg.norm(w.tip[:2]-w.cups[G][:2])<15 and not w.slips:w.slips=1;w.width=v;return
            grab(v)
        w.fingers=fingers
        self.plan(goal((G,'桌面',free),(R,'桌面',dict(of=G,dx=0,dy=0))),step(to(G),HOLD,put('目标位置'),OPEN,to(R),HOLD,put('目标位置'),OPEN),*[step(to(G),HOLD,put('目标位置'),OPEN),step(to(R),HOLD,put('目标位置'),OPEN),step(put('空位'),OPEN)]*3)
        a.direct('把绿色杯子挪开，红色杯子放到它的位置');self.run_until(lambda:not a.active);self.assertEqual(w.slips,1);self.clean();self.assertLess(np.linalg.norm(w.cups[R][:2]-p),12)
    def test_layouts(self):
        a=self.a
        for mode in ('摞着','散开','散开','散开'):
            a.lay(mode);p=[c for c in a.world.cups.values()];self.assertEqual(len(p),3);self.assertTrue(all(np.all(c[:2]>[250,-240]) and np.all(c[:2]<[710,230]) for c in p))
            self.assertEqual(sum(a.world.on(n)!='桌面' for n in a.world.cups),2 if mode=='摞着' else 0)
    def test_routes(self):
        a=self.a
        for kind,text in (('mission','打开虚拟桌面'),('field:preview','开启真机控制'),('vision','相机看到了什么')):self.assertFalse(a.handle_route(kind,text))
        self.assertTrue(a.handle_route('vision','桌上有什么'));self.assertTrue(a.handle_route('motion:fast','加速'));self.assertEqual(a.arm.rate,3.)
        a.handle_route('motion:slow','减速');self.assertEqual(a.arm.rate,1.5);a.close();self.assertFalse(a.handle_route('mission','把红杯子拿走'));self.assertFalse(a.reads('张开夹爪'))
    def test_fingers(self):
        w=Table({R:(420,0)});r=Runner(w);w.tip=np.array([420.,0.,140.]);done=[]
        def go(n=400):
            for _ in range(n):r.tick(.04)
        r.run('x',[['close']],lambda e,d:done.append((e,d)));go();self.assertEqual(w.held,R);self.assertFalse(w.crushed);self.assertEqual(done[-1][0],'DONE')
        r.run('x',[['to',420,0,300],['open']],lambda e,d:done.append((e,d)));go();self.assertIsNone(w.held);self.assertEqual(w.width,80.)
    def test_real_pace(self):
        """The real pace uses the joint limit of the real arm and costs a pause before every move."""
        import live_drive
        a=self.a;w=a.world;self.assertTrue(a.reads('按真机速度走'));a.handle_route('mission','按真机速度走') or a.handle('按真机速度走');self.assertTrue(a.arm.real)
        r=a.arm;z=w.tip.copy();r.run('x',[['to',z[0],z[1],z[2]+60-100.],['to',z[0]+100,z[1],z[2]+60-100.]]);t=0.;fast=0.;still=0.
        while r.busy and t<60:
            b=w.tip.copy();r.tick(.04);a.solve();t+=.04;v=np.linalg.norm(w.tip-b)/.04;fast=max(fast,v)
            if v<.01 and np.linalg.norm(w.tip-z)>1:still+=.04
        self.assertLess(fast,40);self.assertGreater(t,7);self.assertLess(t,16);self.assertLess(still,.45)
        a.next_speed();self.assertFalse(a.arm.real);self.assertEqual(a.arm.rate,.5);self.assertFalse(a.paced('真机速度是多少'))
    def test_real_photos(self):
        """Cups stand where the real detector saw them on saved photos, everything after that is invented."""
        a=self.a;self.assertTrue(a.reads('用真实画面摆'));self.assertFalse(a.reads('真实画面怎么用'));self.u.multi.proc=None;a.direct('用真实画面摆')
        w=a.world;self.assertEqual(set(w.cups),{R,G,B});self.assertLess(np.linalg.norm(w.cups[R][:2]-[419,-52]),3);self.assertLess(np.linalg.norm(w.cups[B][:2]-[491,191]),3)
        self.assertIn('真实照片',self.said());self.assertEqual(set(a.scene.shots),{0,2});a.crew.agent.brain=self.brain;self.stack();self.assertEqual(w.on(R),G);self.clean()
        a.transport('reset');self.run_until(lambda:a.scene is None,90)
    def live_cameras(self,seen):
        a=self.a;import real_scene
        d=__import__('json').loads((real_scene.FOLDER/'cups.json').read_text(encoding='utf8'));sent=[]
        s=NS(epoch=7,stage='',channels=(0,2),review=__import__('dual_view').Review(),stop=Mock());s.handle=lambda *k,**kw:(sent.append(k),setattr(s,'stage','loading'))
        self.u.field=NS(opened=False);self.u.multi=NS(proc=object(),stopping=False,shared=False,sight=s);a.real_scene();self.assertEqual(sent,[('group_track',((0,2),'杯子'))])
        for k in range(120):
            if a.glance is None:break
            self.clock+=.15;r=d['rows'][k%6]
            if seen:a.glance.packet(r['camera'],r,self.clock)
            a.tick(self.clock)
        self.assertIsNone(a.glance);s.stop.assert_called_once();return a
    def test_live_cameras(self):a=self.live_cameras(True);self.assertTrue(a.scene.live);self.assertEqual(len(a.world.cups),3);self.assertIn('按实时画面',self.said())
    def test_live_cameras_see_nothing(self):a=self.live_cameras(False);self.assertFalse(a.scene.live);self.assertIn('没认全',self.said())
    def test_cameras_are_never_opened(self):
        m=Mock();m.proc=None;self.u.multi=m;self.a.real_scene();self.assertEqual(m.mock_calls,[]);self.assertIsNotNone(self.a.scene)

if __name__=='__main__':unittest.main()
