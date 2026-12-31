"""Real control session against a fake executor connection. No hardware."""
import json,time,unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
import numpy as np
from PyQt5.QtCore import QCoreApplication,QObject
from field_session import FieldSession
from live_link import LiveArm
from mission_intent import field_command,parse
from qwen import skyRoute
from real_signals import Signals
from scene_plan import position
from twin import HOME
APP=QCoreApplication.instance() or QCoreApplication([])

def cup(x,y,toward,table=90.,height=80.):
    """Half of a tapered cup, as one camera sees it."""
    a=np.linspace(-1.3,1.3,15)+toward;z=np.linspace(4,height,16);A,Z=np.meshgrid(a,z);r=23+.15*(height-Z)
    side=np.stack([x+r*np.cos(A),y+r*np.sin(A),table+Z],-1).reshape(-1,3)
    g=np.mgrid[-18:19:6,-18:19:6].reshape(2,-1).T
    return np.vstack([side,np.column_stack([g+[x,y],np.full(len(g),table+height)])])

class UI(QObject):pass
class Line:
    def __init__(self):self.rows=[]
    def write(self,b):self.rows.append(json.loads(b))
    def ops(self):return [r['op'] for r in self.rows if r['op']!='beat']

class FieldTests(unittest.TestCase):
    def setUp(self):
        self.sight=v=NS(epoch=4,stage='',space=NS(job=None,enabled=False,capture=NS(active=False)),say=Mock(),stop=Mock())
        v.m=m=NS(proc=Mock(),sight=v,stopping=False,shared=False,heat='ready',visible=lambda:(0,2),checks={})
        self.u=u=UI();self.line=Line()
        xyz=position(np.array(HOME))/1000
        u.__dict__.update(studio=True,proc=self.line,page='robot',jointsOnly=True,fresh=lambda k:True,ts={'J':0.},
            raw={'error':0,'O_T_EE':[1,0,0,0,0,1,0,0,0,0,1,0,*xyz,1]},q=list(HOME),stopping=False,controls=Mock(),multi=m,log=Mock(),
            recorder=NS(active=False),archive=Mock(),connectDevice=Mock(),update=Mock(),capturing=False,bot=None,provider='千跃',
            partial='',waiting=None,real=NS(sensor=Signals(),journal=[]))
        self.s=s=NS(ui=u,mission=NS(active=False),q=np.array(HOME)+.1,flow=NS(active=False,history=[]),playing=False,paused=False,
            proposal=None,syncPending=None,control=NS(proc=None),layout=Mock(),width=68,autoPreview=False)
        v.say=u.controls.say
        u.sky=s;u.fr3=LiveArm(u);u.fr3.confirm=Mock(return_value=True)
        self.a=u.field=FieldSession(s);self.old=s.mission
        def track(op,args,embedded):
            v.channels,v.name=args;v.stage='loading';v.epoch+=1;v.selector=NS(intent='')
        v.handle=track;v.space.end=Mock()
    def tearDown(self):self.u.fr3.timer.stop()
    def on(self):
        self.a.activate()
        self.u.fr3.handle(dict(event='READY',low=[240,-250,160],high=[720,240,510]));self.a.poll_reader()
        self.assertTrue(self.a.opened)
    def said(self):return self.u.controls.say.call_args[0][0]
    def send(self,t):return self.a.direct(t) or self.a.handle_route(skyRoute(t),t)
    def reply(self,event,**k):
        self.u.fr3.handle(dict(event=event,id=self.u.fr3.job,**dict(dict(xyz=[500.,0.,350.],width_mm=80.,grasped=False),**k)))
    def test_one_confirmation(self):
        self.u.fr3.confirm.return_value=False;self.a.activate()
        self.assertEqual(self.line.rows,[]);self.assertFalse(self.a.opened)
        self.u.fr3.confirm.return_value=True;self.on()
        self.send('张开夹爪');self.reply('DONE');self.send('向上5厘米')
        self.assertEqual(self.line.ops(),['enable','run','run']);self.assertEqual(self.u.fr3.confirm.call_count,2)
    def test_nothing_before_enable(self):
        for t in ('张开夹爪','向上5厘米','我要抓红色杯子','用真机抓红杯'):
            self.assertTrue(self.send(t),t);self.assertIn('开启真机控制',self.said())
        self.assertEqual(self.line.rows,[])
    def test_refused_enable(self):
        self.a.activate();self.u.fr3.handle(dict(event='REFUSED',reason='现场配置缺失'));self.a.poll_reader()
        self.assertFalse(self.a.opened or self.u.fr3.on);self.assertIn('现场配置缺失',self.said());self.assertEqual(self.line.ops()[0],'enable')
        self.assertEqual(self.line.ops().count('enable'),1)
    def test_move_and_receipt(self):
        self.on();z=self.a.tcp()[2];self.send('向上2厘米')
        run=self.line.rows[-1];self.assertAlmostEqual(run['steps'][0][3],z+20,places=1)
        self.assertEqual(self.a.phase,'真机执行');self.assertTrue(self.a.status()['hardware_write_enabled'])
        self.reply('DONE',xyz=[500.1,0,370.2]);self.assertEqual(self.a.phase,'已完成');self.assertIn('370.2',self.said())
        self.assertFalse(self.s.flow.last['simulation_only'])
        self.send('向上2厘米');self.assertAlmostEqual(self.line.rows[-1]['steps'][0][3],390.2,places=1)
    def test_out_of_range(self):
        self.on();self.send('向下60厘米');self.assertIn('工作范围',self.said());self.assertEqual(self.line.ops(),['enable'])
    def test_failure_is_reported(self):
        self.on();self.send('向上2厘米');self.reply('FAILED',reason='轨迹已停但末端未到目标，可能接触物体')
        self.assertIn('没有完成',self.said());self.assertEqual(self.a.phase,'已停止');self.assertEqual(self.line.ops(),['enable','run'])
    def test_stop_pause_and_replace(self):
        self.on();self.send('向上2厘米');self.send('暂停');self.assertEqual(self.line.ops()[-1],'pause')
        self.send('继续');self.assertEqual(self.line.ops()[-1],'resume')
        self.send('张开夹爪');self.assertEqual(self.line.ops()[-1],'stop')
        self.reply('STOPPED');self.assertEqual(self.line.rows[-1]['steps'],[['open']])
        self.send('停');self.reply('STOPPED');self.assertFalse(self.a.active);self.assertTrue(self.a.opened)
    def test_model_plan(self):
        self.on();self.a.receive('{"tool":"preview","mode":"circle","diameter":60}','画一个直径6厘米的圆')
        self.assertGreater(len(self.line.rows[-1]['steps']),10);self.reply('DONE')
        self.a.receive('{"tool":"preview","points":[[0,0,10,0,0,30]]}','转30度');self.assertIn('不能旋转',self.said())
        self.a.receive('{"tool":"preview","points":[[20,0,0]]}','让真机移动20毫米再回到起点');self.assertEqual(len(self.line.rows[-1]['steps']),2)
    def test_feedback_gap(self):
        self.on();self.u.fresh=lambda k:False;self.a.poll_reader();self.assertTrue(self.a.opened)
        self.a.seen-=20;self.a.poll_reader();self.assertFalse(self.a.opened);self.assertEqual(self.line.ops()[-1],'disable')
    def test_close_while_moving(self):
        self.on();self.send('向上2厘米');self.send('结束授权')
        self.assertEqual(self.line.ops()[-1],'disable');self.assertFalse(self.a.opened or self.a.active or self.u.fr3.on)
        self.assertIs(self.s.mission,self.old)
    def test_other_connection(self):
        self.on();self.u.proc=Line();self.a.poll_reader();self.assertFalse(self.a.opened)
    def test_routes(self):
        for t in ('用真机抓红杯','让FR3拿起蓝色杯子'):
            self.assertEqual(skyRoute(t),'field:preview');self.assertTrue(parse(field_command(t)).grasp)
        for t in ('不要用真机抓红杯','怎么让真机抓红杯','FR3 抓取成功了吗'):self.assertFalse(field_command(t))
    def test_depth_reference(self):
        self.on();self.send('我要抓红色杯子')
        self.sight.observations=lambda i:[] if i==2 else [{}];self.sight.m.checks={0:'场景变化',2:'场景变化'}
        self.assertFalse(self.a.check_reference(1));self.assertTrue(self.a.check_reference(4))
        self.assertEqual(self.line.ops(),['enable'])
    def test_cup_end_to_end(self):
        from spatial import Memory
        self.on();self.send('我要抓红色杯子');self.assertEqual(self.a.phase,'定位目标')
        pts={0:cup(500,0,0),2:cup(500,0,np.pi/2)};seen={0:np.array([522.,0,130]),2:np.array([500.,22,130])}
        w=self.sight.space;w.world=NS(frames={i:NS(plane=np.array([0.,0.,90.]),points=pts[i]) for i in (0,2)})
        w.pair=(pts,seen);w.reason='';w.memory=Memory();now=time.monotonic()
        self.sight.selector.since=None;self.sight.live=lambda:False
        for i in range(5):w.memory.push('red cup',(100*i,100*i),w.pair[1]);self.a.tick(now)
        end=now+8
        while self.a.phase=='计算路径' and time.monotonic()<end:time.sleep(.02);self.a.tick(time.monotonic())
        self.assertEqual(self.a.phase,'真机执行',self.a.info)
        steps=self.line.rows[-1]['steps'];self.assertEqual((steps[0],steps[-2][0]),(['open'],'grip'))
        self.assertAlmostEqual(steps[-2][1],45,delta=2.5)   # the drawn cup is 54 mm wide there
        self.assertAlmostEqual(steps[-3][3],204,delta=4);self.assertEqual(steps[-3][4],15)
        self.assertLess(np.hypot(steps[-3][1]-500,steps[-3][2]),4)   # axis, not the visible sides
        self.lifted(steps);self.see([500,0],220);self.assertIn('已夹住',self.said())
        self.send('放下');s=self.line.rows[-1]['steps'];i=s.index(['open']);self.assertAlmostEqual(s[i-1][3],steps[-3][3]+1,places=1)
        self.assertGreater(s[-1][3],s[i-1][3]+70)
    def lifted(self,steps):
        self.sight.review=NS(views={});self.reply('DONE',xyz=steps[-1][1:4],width_mm=steps[-2][1])
        self.assertEqual(self.a.phase,'核对结果');self.assertNotIn('已夹住',self.said())
    def see(self,xy,z,n=4,cams=(0,2),after=.5):
        """Fresh clouds of the tracked cup, then one tick each."""
        t=self.a.lift['at']
        for k in range(n):
            for i in cams:self.sight.review.views[i]=(t+after+.2*k,1000+200*k,np.array([[*xy,z]]*60,float))
            if self.a.phase=='核对结果':self.a.tick(t+after+.2*k)
    def grasped(self):
        self.on();a=self.a;a.goal=parse('抓红色杯子');a.text='抓红色杯子';a.guard=2;a.goal_z=239.;a.grip_mm=45.
        a.path=NS(scene=NS(centers=np.array([[520.,0,130],[500.,20,130]])))
        a.execute('抓取',[['open'],['to',500,0,355],['to',500,0,239],['grip',45],['to',500,0,355]],visual=True)
    TOP=[0,500,0,355]
    def test_cup_left_on_table_is_retried_once(self):
        self.grasped();ask=self.a.request;self.a.request=Mock(side_effect=ask)
        self.lifted([['grip',45],self.TOP]);self.see([500,0],131)
        self.a.request.assert_called_once_with('抓红色杯子',attempt=1);self.assertIsNone(self.a.held_z)
        self.assertEqual((self.a.phase,self.a.attempt),('定位目标',1))
        self.a.finish('x');self.grasped2();self.see([500,0],131);self.assertIn('两次',self.said());self.assertEqual(self.a.request.call_count,1)
    def grasped2(self):
        a=self.a;a.goal=parse('抓红色杯子');a.path=NS(scene=NS(centers=np.array([[520.,0,130],[500.,20,130]])));a.guard=2;a.goal_z=239.
        a.execute('抓取',[['grip',39],['to',500,0,355]],visual=True);self.lifted([['grip',39],self.TOP])
    def test_cup_not_seen_is_not_success_and_never_opens(self):
        self.grasped();self.lifted([['grip',45],self.TOP]);n=len(self.line.rows)
        self.a.tick(self.a.lift['at']+2);self.assertEqual(self.a.phase,'核对结果')
        self.a.tick(self.a.lift['at']+6);self.assertIn('看不清',self.said());self.assertIsNotNone(self.a.held_z)
        self.assertFalse(any(r['op']=='run' for r in self.line.rows[n:]))
        self.send('抓红色杯子');self.assertIn('已经有物体',self.said())
    def test_cameras_disagree(self):
        self.grasped();self.lifted([['grip',45],self.TOP]);t=self.a.lift['at'];v=self.sight.review.views
        for k in range(30):
            if self.a.phase!='核对结果':break
            for i,z in ((0,245),(2,131)):v[i]=(t+.5+.2*k,1000+200*k,np.array([[500.,0,z]]*60))
            self.a.tick(t+.5+.2*k)
        self.assertIn('看不清',self.said())
    def test_one_camera_is_enough_after_a_moment(self):
        self.grasped();self.lifted([['grip',45],self.TOP]);self.see([500,0],245,n=8,cams=(2,));self.assertEqual(self.a.phase,'核对结果')
        self.see([500,0],245,n=4,cams=(2,),after=2.2);self.assertIn('已夹住',self.said())
    def test_old_frames_are_ignored(self):
        self.grasped();self.lifted([['grip',45],self.TOP]);self.see([500,0],131,n=6,after=-1);self.assertEqual(self.a.phase,'核对结果')
    def test_holding_survives_moves_and_blocks_home(self):
        self.grasped();self.lifted([['grip',45],self.TOP]);self.see([500,0],245)
        self.send('向上2厘米');self.reply('DONE',xyz=[500,0,375],width_mm=45.);self.assertIsNotNone(self.a.held_z)
        n=len(self.line.rows);self.send('回家');self.assertIn('放下',self.said());self.assertEqual(len(self.line.rows),n)
        self.send('放下');self.assertIn(['open'],self.line.rows[-1]['steps']);self.reply('DONE',width_mm=80.);self.assertIsNone(self.a.held_z)
        self.send('回家');self.assertEqual(self.line.rows[-1]['steps'],[['home']])
    def test_stop_on_the_way_up_still_holds(self):
        self.grasped();self.u.fr3.handle(dict(event='STEP',id=self.u.fr3.job,index=5,total=5,text=''));self.send('停')
        self.reply('STOPPED',width_mm=45.);self.assertEqual(self.a.held_z,239)
        self.a.held_z=None;self.grasped2_stop()
    def grasped2_stop(self):
        a=self.a;a.goal=parse('抓红色杯子');a.path=NS(scene=NS(centers=np.zeros((2,3))));a.guard=2
        a.execute('抓取',[['open']],visual=True);self.u.fr3.handle(dict(event='STEP',id=self.u.fr3.job,index=2,total=5,text=''))
        self.reply('STOPPED',width_mm=80.);self.assertIsNone(a.held_z)
    def test_width_command(self):
        self.on();self.send('夹爪开到50毫米');self.assertEqual(self.line.rows[-1]['steps'],[['grip',50.]]);self.reply('DONE',width_mm=50.)
        n=len(self.line.rows);self.send('夹爪开到90毫米');self.assertIn('0 到 80',self.said());self.assertEqual(len(self.line.rows),n)
    def hidden(self):
        self.on();self.u.raw['O_T_EE'][12:15]=[.65,-.02,.33]
        self.send('我要抓红色杯子');self.sight.selector.since=None;self.sight.live=lambda:False;self.sight.space.__dict__.update(pair=None,reason='等待',memory=NS(current=None))
        self.sight.observations=lambda i:[] if i==0 else [1]
        self.a.tick(self.a.begin+1);self.assertEqual(self.a.phase,'定位目标')
        self.a.tick(self.a.begin+4);self.assertEqual(self.a.phase,'真机执行')
        s=self.line.rows[-1]['steps'];self.assertEqual(s[0][1:3],[650,-20]);self.assertGreater(s[0][3],430);self.assertGreater(s[-1][3],480);self.assertIn('01',self.said())
    def test_steps_aside_once_when_hidden(self):
        self.hidden();n=len(self.line.rows);self.reply('DONE')
        self.assertEqual(self.a.phase,'定位目标');self.assertTrue(self.a.cleared)
        self.sight.selector.since=None;self.assertFalse(self.a.blocked(self.a.begin+4));self.assertEqual(len(self.line.rows),n)
    def test_stop_while_stepping_aside_ends_task(self):
        self.hidden();self.send('停');self.assertEqual(self.line.rows[-1]['op'],'stop')
        self.reply('STOPPED');self.assertNotEqual(self.a.phase,'定位目标');self.assertFalse(self.u.fr3.busy)
    def test_failed_step_aside_ends_task(self):
        self.hidden();self.reply('FAILED',reason='x');self.assertNotEqual(self.a.phase,'定位目标')
    def test_empty_grasp_not_success(self):
        self.on();self.a.goal=parse('抓红色杯子');self.a.path=NS(scene=NS(centers=np.zeros((2,3))));self.a.text='x'
        self.a.execute('抓取',[['close']],visual=True);self.reply('FAILED',width_mm=0.4,reason='夹爪未完成')
        self.assertIn('没有夹住',self.said())
if __name__=='__main__':unittest.main()
