"""星澜 on the control page: spoken words in, executor lines out. The arm, cameras and model are invented."""
import base64,json,time,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import numpy as np
from dual_view import Review,SERIALS
from fake_table import Table
from field_agent import Crew,wants
from field_session import WORK
from test_agent_loop import B,G,HOLD,OPEN,R,Script,goal,put,step,to
import test_field_session as base
from qwen import proposal_json,skyRoute
from vision_ui import Sight

class Executor:
    """live_control in a few lines, moving the invented arm. Reads what the console sends."""
    def __init__(self,line,arm,table):self.l=line;self.a=arm;self.t=table;self.read=0;self.p=None;self.refuse=''
    def tell(self,event,**k):self.a.handle(dict(event=event,id=self.p['id'],**self.t.report(),**k))
    def tick(self):
        while self.read<len(self.l.rows):
            d=self.l.rows[self.read];self.read+=1;o=d['op']
            if o=='run':self.p=dict(d,i=0,steps=list(d['steps']))
            elif self.p is None:continue
            elif o=='more' and d['id']==self.p['id']:self.p['steps']+=d['steps']
            elif o=='finish':self.p['open']=False
            elif o=='stop':self.tell('STOPPED',reason='');self.p=None
        p=self.p
        if not p:return
        if p['i']<len(p['steps']):
            s=p['steps'][p['i']];self.tell('STEP',index=p['i']+1,total=len(p['steps']),text='')
            if self.refuse:why,self.refuse=self.refuse,'';p['i']=len(p['steps']);self.tell('REJECTED',index=p['i'],reason=why);return
            self.t.run(s);p['i']+=1
            if p.get('open'):self.tell('REACHED',index=p['i'])
        elif not p.get('open'):self.tell('DONE',seconds=1.,reason='');self.p=None

class Crewed(unittest.TestCase):
    said=base.FieldTests.said;send=base.FieldTests.send;on=base.FieldTests.on
    def setUp(self):
        base.FieldTests.setUp(self);u=self.u;u.probe=NS(data=dict(vlm=True));self.clock=time.monotonic();self.table=Table({R:(420,-50),G:(600,-20),B:(490,150)},3)
        u.raw['O_T_EE'][12:15]=[.45,0,.46]
        p=patch('field_agent.Brain');p.start().return_value.open=Mock();self.addCleanup(p.stop)
        for m in ('field_agent','agent','field_session'):
            q=patch(m+'.time' if m!='agent' else 'agent.Agent.clock',NS(monotonic=lambda:self.clock,strftime=time.strftime) if m!='agent' else staticmethod(lambda:self.clock));q.start();self.addCleanup(q.stop)
        v=self.sight;v.review=Review();v.space.world=NS(frames={i:NS(plane=np.array([0,0,95.]),points=np.zeros((1,3))) for i in (0,2)});v.space.reason='';v.space.audit=None
        self.on();self.brain=self.a.crew.agent.brain=Script();self.ex=Executor(self.line,u.fr3,self.table);self.cam=0;self.live=True
    def tearDown(self):self.u.fr3.timer.stop();self.a.crew and self.a.crew.close()
    def packet(self,i):
        meta=self.sight.review.cal[SERIALS[i]];T=np.array(meta['T_base_color_approx']);K=np.array(meta['camera_K']);objects=[]
        for c,cloud in self.table.clouds(i):
            objects.append(dict(score=.9,valid=90,cloud=((cloud-T[:3,3]*1000)@T[:3,:3]).tolist(),colors=[float(c==x) for x in '红蓝绿'],box=[0,0,1,1]))
        return dict(stage='result',epoch=self.sight.epoch,camera=i,stamp=self.clock*1000,K=[K[0,0],K[1,1],K[0,2],K[1,2]],objects=objects)
    def tick(self):
        self.clock+=.05;self.ex.tick();self.brain.tick()
        self.u.raw['O_T_EE'][12:15]=((self.table.tip+[0,0,60])/1000).tolist()
        if self.live and self.a.crew and self.clock-self.cam>.15:
            self.cam=self.clock;self.sight.stage='result'
            for i in (0,2):self.a.crew.packet(i,self.packet(i) if self.a.crew.noun[0]=='杯子' else dict(self.packet(i),objects=[]),self.clock)
        self.a.tick(self.clock)
    def run_until(self,f,n=4000):
        for _ in range(n):
            if f():return
            self.tick()
        self.fail((self.a.phase,self.a.info,self.a.crew.agent.hist))
    def idle(self):return self.a.phase!=WORK
    def plan(self,*r):self.brain.replies=list(r)
    def test_said_then_done(self):
        self.plan(goal((R,G,None),say='红色放到绿色上'),step(to(R),HOLD,to(G,'on_top'),OPEN));self.assertTrue(self.send('把红色杯子放到绿色杯子上面'))
        self.assertEqual(self.a.phase,WORK);self.assertTrue(self.a.active);self.assertEqual(self.a.agenda()['task'],'把红色杯子放到绿色杯子上面')
        self.run_until(self.idle);self.assertEqual(self.table.on(R),G);self.assertEqual(self.a.phase,'已完成');self.assertIn('做好了',self.said())
        self.assertEqual((self.table.hits,self.table.falls,self.table.crushed),([],[],[]));self.assertIsNone(self.a.held_z)
        self.assertEqual(self.line.ops().count('run'),1)       # one open program for all decisions
        self.run_until(lambda:not self.u.fr3.busy);self.assertEqual(self.line.ops()[-1],'finish');self.assertIsNone(self.a.agenda())
    def test_waits_until_the_cameras_know_where_they_stand(self):
        self.sight.eyes=e=NS(ready=False,lost=False,tries=0,why='')
        self.plan(goal((R,G,None),say='红色放到绿色上'),step(to(R),HOLD,to(G,'on_top'),OPEN));self.send('把红色杯子放到绿色杯子上面')
        for _ in range(200):self.tick()
        self.assertEqual((self.a.crew.agent.phase,self.a.crew.tools.board.things),('看现场',{}));self.assertNotIn('run',self.line.ops())
        e.ready=True;self.run_until(self.idle);self.assertEqual(self.table.on(R),G)
    def test_camera_that_cannot_be_placed_is_named(self):
        self.sight.eyes=NS(ready=False,lost=True,tries=2,why='03 画面里没有认出桌面');self.plan(goal((R,G,None)));self.send('把红色杯子放到绿色杯子上面');self.tick()
        self.assertTrue(self.idle());self.assertIn('没有认出桌面',self.said());self.assertNotIn('run',self.line.ops())
    def test_camera_moved_under_a_task_stops_it(self):
        self.sight.eyes=e=NS(ready=True,lost=False,tries=0,why='')
        self.plan(goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN));self.send('把红色杯子放到绿色杯子上面');self.run_until(lambda:'run' in self.line.ops())
        e.ready=False;self.a.camera_moved(True);self.run_until(self.idle,60);self.assertIn('相机被挪动',self.said());self.assertIn('stop',self.line.ops())
        old=self.a.crew.tools.board;e.ready=True;self.a.camera_moved(False);self.assertIsNot(self.a.crew.tools.board,old)
    def test_leaning_hand_is_refused(self):
        self.u.raw['O_T_EE'][8:11]=[.451,-.25,-.857];self.send('把红色杯子放到绿色杯子上面');self.assertIn('歪了 31 度',self.said());self.assertTrue(self.idle())
        self.send('向上2厘米');self.assertIn('run',self.line.ops())
        self.u.raw['O_T_EE'][8:11]=[-.02,-.035,-.999];self.assertEqual(self.a.crooked(),'')
    def test_stack_ends_confirmed_by_the_cameras(self):
        self.plan(goal((B,G,None),(R,B,None)),step(to(B),HOLD,to(G,'on_top'),OPEN,to(R),HOLD,to(B,'on_top'),OPEN));self.send('把红的蓝的摞到绿的上');self.run_until(self.idle)
        self.assertEqual((self.table.on(B),self.table.on(R)),(G,B));self.assertNotIn('没看清',self.said())
    def test_stop_words(self):
        self.plan(goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN));self.send('把红色杯子放到绿色杯子上面');self.run_until(lambda:self.table.held==R and self.a.crew.tools.hand)
        self.assertTrue(self.send('停'));self.assertEqual(self.line.ops().count('stop'),1);self.assertIn('还在夹爪里',self.said());self.run_until(lambda:not self.u.fr3.busy)
        self.assertIsNotNone(self.a.held_z);self.assertEqual(self.a.phase,'已停止')
        self.send('回家');self.assertIn('放下',self.said());self.send('放下');self.assertEqual(self.a.phase,'真机执行')
        self.run_until(lambda:not self.u.fr3.busy);self.assertIsNone(self.table.held);self.assertFalse(self.table.falls)
    def test_plain_motion_takes_over(self):
        self.plan(goal((R,G,None)),step(to(R),HOLD));self.send('把红色杯子放到绿色杯子上面');self.run_until(lambda:self.u.fr3.busy)
        self.send('向上2厘米');self.run_until(lambda:self.a.phase=='已完成');self.assertFalse(self.a.crew.active);self.assertIn('完成',self.said());self.assertEqual(self.line.ops().count('run'),2)
    def test_change_of_mind_through_the_model(self):
        self.plan(goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN),goal((R,B,None)),step(to(B,'on_top'),OPEN));self.send('把红色杯子放到绿色杯子上面')
        self.run_until(lambda:self.table.held==R);self.a.receive('{"tool":"agent"}','不对，是蓝色的');self.run_until(self.idle);self.assertEqual(self.table.on(R),B)
    def test_refused_by_the_controller(self):
        self.plan(goal((R,G,None)),step(to(R),HOLD),step(to(R),HOLD,to(G,'on_top'),OPEN));self.ex.refuse='途中角度超限';self.send('把红色杯子放到绿色杯子上面')
        self.run_until(self.idle);self.assertIn('途中角度超限',self.brain.asked[2]);self.assertEqual(self.table.on(R),G)
    def test_failure_ends_the_task(self):
        self.plan(goal((R,G,None)),step(to(R),HOLD));self.send('把红色杯子放到绿色杯子上面');self.run_until(lambda:self.u.fr3.busy)
        self.ex.p=None;self.u.fr3.handle(dict(event='FAILED',id=self.u.fr3.job,reason='接触力超限',**self.table.report()));self.assertIn('接触力超限',self.said());self.assertEqual(self.a.phase,'已停止')
        n=len(self.line.rows);[self.tick() for _ in range(40)];self.assertEqual(len(self.line.rows),n)
    def test_cameras_gone_stops(self):
        self.plan(goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN));self.send('把红色杯子放到绿色杯子上面');self.run_until(lambda:self.u.fr3.busy)
        self.sight.stage='';self.tick();self.assertIn('相机',self.said());self.assertEqual(self.a.phase,'已停止')
    def test_close_while_working(self):
        self.plan(goal((R,G,None)),step(to(R),HOLD));self.send('把红色杯子放到绿色杯子上面');self.run_until(lambda:self.u.fr3.busy)
        self.a.close();self.assertFalse(self.a.opened);self.assertIsNone(self.a.crew);self.assertEqual(self.line.ops()[-1],'disable')
    def test_program_that_ended_by_itself_is_reopened(self):
        self.plan(goal((R,G,None)),step(to(R)),step(HOLD,to(G,'on_top'),OPEN));self.send('把红色杯子放到绿色杯子上面');self.run_until(lambda:len(self.brain.asked)==2 and self.a.crew.arm.cb is None and self.a.crew.agent.hist)
        self.ex.p['open']=False;self.ex.tick();self.run_until(self.idle);self.assertEqual(self.table.on(R),G);self.assertGreaterEqual(self.line.ops().count('run'),2)
    def test_looks_for_something_else(self):
        self.plan(goal(missing=[dict(name='笔',english='pen')]));names=[];old=self.sight.handle
        self.sight.handle=lambda op,args,embedded:(names.append(args[1]),old(op,args,embedded));self.send('把笔拿起来');self.run_until(self.idle)
        self.assertEqual(names[:1],['杯子']);self.assertIn('pen',names);self.assertIn('没有看到笔',self.said())
    def words(self,answer):
        """The detector finds something only for some words. Returns the words tried."""
        names=[];old=self.sight.handle;self.sight.handle=lambda op,args,embedded:(names.append(args[1]),old(op,args,embedded));whole=self.packet
        def packet(i):d=whole(i);return dict(d,objects=d['objects'] if answer(names[-1],i) else [])
        self.packet=packet;return names
    def test_next_word_when_one_camera_is_blind(self):
        names=self.words(lambda w,i:i==2 or w=='colored cup');self.plan(goal((R,G,None)),step(to(R),HOLD,to(G,'on_top'),OPEN));self.send('把红色杯子放到绿色杯子上面');self.run_until(self.idle)
        self.assertEqual(names,['杯子','colored cup']);self.assertEqual(self.table.on(R),G)
    def test_words_come_to_an_end(self):
        names=self.words(lambda w,i:False);self.plan();self.send('把红色杯子放到绿色杯子上面');self.run_until(self.idle)
        self.assertEqual(names[:3],['杯子','colored cup','small cup']);self.assertLess(len(names),5);self.assertIn('没有看清',self.said())
    def test_a_cup_is_not_a_pen(self):
        """'small pen' may match a cup. What stands there is known already."""
        self.packet_for=None;whole=self.packet;self.plan(goal(missing=[dict(name='笔',english='pen')]))
        old=self.a.crew;self.send('把笔拿起来');c=self.a.crew;self.run_until(lambda:c.noun[0]=='笔')
        for _ in range(6):
            for i in (0,2):c.packet(i,whole(i),self.clock)
        self.assertFalse([n for n in list(c.tools.board.things)+list(c.tools.board.new) if n.endswith('笔')])
    def test_without_the_model(self):
        self.u.probe.data['vlm']=False;self.send('把红色杯子和蓝色杯子对调');self.assertIn('千问没有上线',self.said());self.assertEqual(self.line.ops(),['enable'])
        self.send('抓红色杯子');self.assertEqual(self.a.phase,'定位目标')
    def test_hover_keeps_its_own_way(self):
        self.send('停在红色杯子上方10厘米');self.assertEqual(self.a.phase,'定位目标')
    def test_which_words_are_wishes(self):
        for t in ('把三个杯子摞起来，红色在最底下','把红杯子挪到蓝杯子后面10厘米的地方','把摞着的杯子拆开','把笔拿起来','收拾一下桌子','抓红色杯子'):self.assertTrue(wants(t),t)
        for t in ('张开夹爪','红色杯子在哪','你能抓杯子吗','停在红色杯子上方','不要放下杯子','记住红色杯子的位置','你好','向左移动3厘米','把仿真里的杯子摞起来'):self.assertFalse(wants(t),t)
        self.assertEqual(proposal_json('{"tool": "agent"}'),'{"tool":"agent"}')

if __name__=='__main__':unittest.main()
