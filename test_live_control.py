"""Executor service. split/check run anywhere. The mock chain runs on robot-pc only."""
import json,math,os,subprocess,sys,threading,time,unittest
import numpy as np
from pathlib import Path
try:import fcntl
except ImportError:
    sys.modules['fcntl']=type(sys)('fcntl')
import live_control as live

LOW,HIGH=(.24,-.25,.16),(.72,.24,.51)
class Pure(unittest.TestCase):
    def test_march_reaches_and_respects_limits(self):
        import numpy as np,live_drive as d
        for pts,caps in (([[0,0,0],[100,0,0]],[60]),([[0,0,0],[80,0,0],[80,0,-60]],[60,15]),([[0,0,0],[.4,0,0]],[60])):
            m=d.March(pts,caps);out=np.array(pts[0],float);last=out;n=0
            while m.s<m.length:
                p=m.step(out,30,.025);v=np.linalg.norm(p-last)/.025;k=m.k;last=p;out=p;n+=1
                self.assertLessEqual(v,min(30,caps[k])*1.12+2.5);self.assertLess(n,2000)
            np.testing.assert_allclose(p,pts[-1],atol=1e-6)
    def test_march_waits_for_the_arm(self):
        import live_drive as d
        m=d.March([[0,0,0],[200,0,0]],[60])
        for _ in range(400):p=m.step([0,0,0],40,.025)
        self.assertLess(p[0],18)
    def test_open_hand_a_hair_above_the_model(self):
        """2026-12-28: 80.0017 mm, and every path of the real arm was refused."""
        import live_drive as d
        for w,want in ((.08000169694,.08),(.08084,.08),(.0799,.0799),(.09,.09)):
            s=dict(q_rad=[0],hand=dict(width=w,is_grasped=False));self.assertEqual(d.nominal(s)['hand']['width'],want);self.assertEqual(s['hand']['width'],w)
    def test_runs_stop_at_corners(self):
        import live_drive as d
        self.assertEqual(d.runs([0,0,0],[[50,0,0],[100,5,0],[100,80,0],[100,80,-50]]),[(0,1),(2,2),(3,3)])
    def test_speed_matches_measured_joints(self):
        import live_drive as d
        # Real FR3 log: 10 mm/s toward +X near x=619 needed 0.048 rad/s.
        q=[-.1046,.3372,.1175,-1.5978,-.0787,1.9131,.8218]
        for u in ([1,0,0],[0,1,0],[0,0,-1]):
            v=d.allowed(q,u);self.assertGreater(v,8);self.assertLessEqual(v,60)
    def test_far_and_high_is_planned_slowly(self):
        """float32 noise of the robot eats the joint budget there. Planning faster made the bridge crawl at 2 percent."""
        import live_drive as d
        near=[-.23,-.36,.12,-2.01,0.,1.64,.67];far=[-.13,.52,.12,-.95,-.1,1.42,.8]
        self.assertGreater(d.allowed(near,[0,0,-1]),18);self.assertLess(d.allowed(far,[-1,0,0]),d.allowed(near,[-1,0,0])*.6)
        for q in (near,far):
            for u in np.eye(3):self.assertLessEqual(np.abs(np.linalg.pinv(d.jacobian(q),rcond=1e-3)[:,:3]@u).max()*d.allowed(q,u)/1000,d.JOINT+1e-9)
    def test_corners_are_rounded(self):
        import live_drive as d
        p=[[0,0,100],[100,0,100],[100,0,0]];g,c,who=d.bend([0,0,0],p,[60,60,15])
        self.assertEqual(d.runs([0,0,0],g),[(0,len(g)-1)]);np.testing.assert_allclose(g[-1],p[-1]);self.assertEqual(sorted(set(who)),[0,1,2])
        self.assertEqual(len(g),len(c));self.assertEqual(c[-1],15)
        for v in g:self.assertLess(min(np.linalg.norm(np.cross(np.subtract(b,a),v-a))/100 for a,b in zip([[0,0,0]]+p,p)),d.BEND)
        g,c,who=d.bend([0,0,0],[[50,0,0],[100,5,0]],[60,60]);self.assertEqual(who,[0,1])          # nearly straight, left alone
        g,c,who=d.bend([0,0,0],[[50,0,0],[0,0,0]],[60,60]);self.assertEqual(who,[0,1])            # there and back
    def test_one_reading_per_move(self):
        import live_drive as d
        idle=dict(pose7=[.5,0,.3,0,1,0,0],q_rad=[0.]*7,dq_rad_s=[0.]*7,hand=dict(width=.08,max_width=.08,is_grasped=False))
        reads=[]
        class Refused(Exception):pass
        class C:
            matrix_pose7=staticmethod(lambda m:m)
            @staticmethod
            def at_start(a,p,q,h):assert a['pose7']==p
        C.Refused=Refused
        class R:
            control=C;read_at=-9.;sample=idle
            class site:check_read=staticmethod(lambda r:reads.append('check') if not r.get('after_motion') else 1/0)
            class arm:
                now=idle
                @classmethod
                def sample(cls):reads.append('read');return cls.now
        r=R();self.assertIs(d.reading(r),idle);self.assertEqual(reads.count('read'),1);d.reading(r);self.assertEqual(reads.count('read'),1)
        row=dict(robot=dict(O_T_EE=[.6,0,.3,0,1,0,0],q=[.1]*7,dq=[0.]*7,current_errors=[],cartesian_contact=[0]*6,cartesian_collision=[0]*6),gripper=dict(width=.079,max_width=.08,is_grasped=False))
        e=d.ended(C,row,idle);self.assertTrue(e['after_motion']);self.assertIsNone(e['modes']);self.assertFalse(e['errors'] or e['contact'] or e['collision'])
        r.sample=e;r.read_at=time.monotonic();R.arm.now=dict(idle,pose7=e['pose7'],q_rad=e['q_rad'],hand=e['hand'])
        d.reading(r);self.assertEqual(reads.count('read'),2)             # an idle arm is read again before it moves
        r.sample=e;R.arm.now=dict(R.arm.now,pose7=[.62,0,.3,0,1,0,0])
        with self.assertRaises(Refused):d.reading(r)
        self.assertTrue(d.ended(C,dict(row,robot=dict(row['robot'],cartesian_contact=[0,0,1])),idle)['contact'])
    def test_program_bounds(self):
        ok=[['open'],['to',500,0,300],['grip',50],['grip',0],['close'],['home']]
        self.assertEqual(live.check_steps(ok,LOW,HIGH),ok)
        for bad in ([],[['to',500,0,100]],[['to',500,0]],[['to',500,0,float('nan')]],[['spin']],[['grip']],[['grip',81]],[['grip',-1]],[['grip',True]],[['grip',float('nan')]],'x',[['to',True,0,300]]):
            with self.assertRaises(ValueError):live.check_steps(bad,LOW,HIGH)
    def test_pose16(self):
        import numpy as np
        m=np.array(live.pose16([.5,.1,.3,0,1,0,0])).reshape(4,4,order='F')
        np.testing.assert_allclose(m,[[-1,0,0,.5],[0,1,0,.1],[0,0,-1,.3],[0,0,0,1]])
        q=np.array([.1,.7,-.2,.4]);q/=np.linalg.norm(q);m=np.array(live.pose16([0,0,0,*q])).reshape(4,4,order='F')[:3,:3]
        np.testing.assert_allclose(m@m.T,np.eye(3),atol=1e-12);self.assertAlmostEqual(np.linalg.det(m),1)
        self.assertAlmostEqual((m[2,1]-m[1,2])/(4*q[3]),q[0])
    def test_clock_rises(self):
        c=live.Clock();a=c.stamp(dict(hand=dict(t_ms=5)));b=c.stamp(dict(hand=dict(t_ms=5)));d=c.stamp(dict(hand=dict(t_ms=3)))
        self.assertLess(a['t_ms'],b['t_ms'])
        self.assertEqual(a['hand']['t_ms'],b['hand']['t_ms']);self.assertLess(b['hand']['t_ms'],d['hand']['t_ms'])

@unittest.skipUnless(sys.platform!='win32' and live.SITE.is_file(),'needs Physical-Skydive on robot-pc')
class Chain(unittest.TestCase):
    """Native bridge in mock mode. No IP, token, docker or FCI."""
    def setUp(self):
        self.p=subprocess.Popen([sys.executable,'-u',str(live.HERE/'live_control.py'),'--mock'],stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,cwd=live.HERE)
        self.rows=[];self.poses=[];self.beating=True
        def read():
            for line in self.p.stdout:
                if line[:1]==b'L':self.rows.append(json.loads(line[1:]))
                elif line[:1]==b'J':self.poses.append(json.loads(line[1:]))
        threading.Thread(target=read,daemon=True).start()
        def beat():
            while self.p.poll() is None:
                if self.beating:self.send(op='beat')
                time.sleep(.1)
        threading.Thread(target=beat,daemon=True).start()
    def tearDown(self):
        self.p.stdin.close();self.p.wait(15);self.p.stdout.close()
    def send(self,**d):
        try:self.p.stdin.write(json.dumps(d).encode()+b'\n');self.p.stdin.flush()
        except (OSError,ValueError):pass
    def until(self,*events,t=60):
        end=time.monotonic()+t
        while time.monotonic()<end:
            for r in self.rows:
                if r['event'] in events:return r
            time.sleep(.03)
        self.fail(f'{events} not seen: {self.rows}')
    def test_needs_enable(self):
        self.send(op='run',id=1,steps=[['open']])
        self.assertIn('未开启',self.until('REFUSED')['reason'])
    def test_pick(self):
        self.send(op='enable');self.until('READY',t=20)
        self.send(op='run',id=2,label='抓取',steps=[['open'],['to',520,30,330],['to',520,30,300],['close'],['to',520,30,330]])
        r=self.until('DONE','FAILED');time.sleep(.6)
        self.assertEqual(r['event'],'DONE',r)
        self.assertLess(math.dist(r['xyz'],[520,30,330]),1.3)
        self.assertGreater(len(self.poses),2)
        t=[p['t_ms'] for p in self.poses];self.assertEqual(t,sorted(set(t)))
    def test_bounds_and_busy(self):
        self.send(op='enable');self.until('READY',t=20)
        self.send(op='run',id=3,steps=[['to',500,0,340],['to',500,0,60]])
        self.assertIn('Z',self.until('REFUSED')['reason'])
        self.assertFalse(any(r['event']=='STARTED' for r in self.rows))
    def test_stop(self):
        self.send(op='enable');self.until('READY',t=20)
        self.send(op='run',id=4,steps=[['to',600,0,350]],repeat=1);self.until('STEP');time.sleep(1.8)
        t=time.monotonic();self.send(op='stop');r=self.until('STOPPED','DONE','FAILED',t=8)
        self.assertEqual(r['event'],'STOPPED',r);self.assertGreater(r['xyz'][0],503);self.assertLess(r['xyz'][0],595);self.assertLess(time.monotonic()-t,2)
    def test_lost_console(self):
        self.send(op='enable');self.until('READY',t=20)
        self.send(op='run',id=5,steps=[['to',600,0,350]]);self.until('STEP');time.sleep(1.8)
        self.beating=False
        self.assertEqual(self.until('STOPPED','DONE','FAILED',t=8)['event'],'STOPPED')
    def test_pause(self):
        self.send(op='enable');self.until('READY',t=20)
        self.send(op='run',id=6,steps=[['to',540,0,350]]);self.until('STEP');time.sleep(1.3)
        self.send(op='pause');r=self.until('PAUSED',t=8);self.assertLess(r['xyz'][0],539)
        self.send(op='resume');r=self.until('DONE','FAILED');self.assertEqual(r['event'],'DONE',r)
        self.assertLess(abs(r['xyz'][0]-540),1.3)

@unittest.skipUnless(sys.platform!='win32' and live.SITE.is_file(),'needs Physical-Skydive on robot-pc')
class Grip(Chain):
    """Real libfranka client against a hand on localhost. The arm is the native mock."""
    def setUp(self):
        import fake_hand
        self.hand=fake_hand.Hand();self.addCleanup(self.hand.close);super().setUp()
        self.send(op='enable');self.until('READY',t=20)
    def end(self,t=30):
        r=self.until('DONE','FAILED','STOPPED',t=t);time.sleep(.2);return r
    def test_stops_at_width_between_moves(self):
        self.send(op='run',id=20,steps=[['to',520,30,330],['grip',50],['to',520,30,345],['grip',80]])
        r=self.end(60);self.assertEqual(r['event'],'DONE',r);self.assertEqual(self.hand.moves,[.05,.08])
        self.assertAlmostEqual(r['width_mm'],80,delta=.2);self.assertLess(math.dist(r['xyz'],[520,30,345]),1.3)
        w=[p['hand']['width_mm'] for p in self.poses];self.assertAlmostEqual(min(w),50,delta=.2)
        t=[p['t_ms'] for p in self.poses];self.assertEqual(t,sorted(set(t)))
    def test_firm_object(self):
        self.hand.block=.054
        self.send(op='run',id=21,steps=[['grip',50]]);r=self.end()
        self.assertEqual(r['event'],'DONE',r);self.assertAlmostEqual(r['width_mm'],54,delta=.2)
    def moving(self,i):
        self.send(op='run',id=i,steps=[['grip',20]]);end=time.monotonic()+15
        while self.hand.width>.07 and time.monotonic()<end:time.sleep(.005)
        self.assertLess(self.hand.width,.07);return self.hand.width*1000
    def test_stop(self):
        w=self.moving(22);self.send(op='stop');r=self.end()
        self.assertEqual(r['event'],'STOPPED',r);self.assertGreater(self.hand.stops,0);self.assertGreater(self.hand.width*1000,w-4)
    def test_lost_console(self):
        self.moving(23);self.beating=False;r=self.end()
        self.assertEqual(r['event'],'STOPPED',r);self.assertGreater(self.hand.width,.035)
    def test_pause(self):
        w=self.moving(24);self.send(op='pause');self.until('PAUSED',t=8);self.assertGreater(self.hand.width*1000,w-4)
        self.send(op='resume');r=self.end();self.assertEqual(r['event'],'DONE',r);self.assertAlmostEqual(self.hand.width*1000,20,delta=.2)
    def test_hand_offline(self):
        self.hand.close();self.send(op='run',id=25,steps=[['grip',50]]);r=self.end()
        self.assertEqual(r['event'],'FAILED',r);self.assertIn('夹爪',r['reason'])
for name in ('test_needs_enable','test_pick','test_bounds_and_busy'):setattr(Grip,name,None)

@unittest.skipUnless(sys.platform!='win32' and live.SITE.is_file(),'needs Physical-Skydive on robot-pc')
class Open(Chain):
    """A program that takes more steps while it runs."""
    def setUp(self):
        import fake_hand
        self.hand=fake_hand.Hand();self.addCleanup(self.hand.close);super().setUp()
        self.send(op='enable');self.until('READY',t=20)
    def count(self,event,n,t=30):
        end=time.monotonic()+t
        while time.monotonic()<end:
            r=[r for r in self.rows if r['event']==event]
            if len(r)>=n:return r[n-1]
            self.assertFalse([r for r in self.rows if r['event'] in ('FAILED','STOPPED')],self.rows);time.sleep(.02)
        self.fail(f'{event} {n} not seen: {self.rows}')
    def test_steps_arrive_while_running(self):
        self.send(op='run',id=30,open=True,steps=[['to',520,20,340]]);self.until('STEP')
        self.send(op='more',id=30,steps=[['grip',50]])
        self.assertLess(math.dist(self.count('REACHED',1)['xyz'],[520,20,340]),1.3)
        r=self.count('REACHED',2);self.assertAlmostEqual(r['width_mm'],50,delta=.3);self.assertEqual(r['index'],2)
        time.sleep(.6);self.assertFalse(any(r['event']=='DONE' for r in self.rows))
        self.send(op='more',id=30,steps=[['to',500,0,350]]);self.send(op='finish',id=30)
        r=self.until('DONE');self.assertLess(math.dist(r['xyz'],[500,0,350]),1.3)
        self.assertEqual([r['index'] for r in self.rows if r['event']=='REACHED'],[1,2,3])
    def test_refused_step_keeps_the_program(self):
        self.send(op='run',id=31,open=True,steps=[['grip',70]]);self.count('REACHED',1);self.hand.close();time.sleep(.1)
        self.send(op='more',id=31,steps=[['home'],['to',510,0,350]])
        r=self.count('REJECTED',1);self.assertAlmostEqual(r['xyz'][0],500,delta=.5)     # the queued move did not run
        self.send(op='more',id=31,steps=[['to',900,0,350]]);self.assertIn('X',self.count('REJECTED',2)['reason'])
        self.send(op='more',id=31,steps=[['to',507,0,350]]);self.assertAlmostEqual(self.count('REACHED',2)['xyz'][0],507,delta=1.3)
        self.send(op='finish',id=31);self.until('DONE')
    def test_stop_while_waiting(self):
        self.send(op='run',id=32,open=True,steps=[['to',505,0,350]]);self.count('REACHED',1)
        self.send(op='stop');self.assertEqual(self.until('STOPPED','DONE',t=5)['event'],'STOPPED')
for name in ('test_needs_enable','test_pick','test_bounds_and_busy','test_stop','test_lost_console','test_pause'):setattr(Open,name,None)

@unittest.skipUnless(sys.platform!='win32' and live.SITE.is_file(),'needs Physical-Skydive on robot-pc')
class Live(unittest.TestCase):
    """The code path of the real arm: readings, path check, rounded corners, fingers. The bridge is the
    native one in mock mode without an address, the hand is on localhost, the readings are invented."""
    def setUp(self):
        import fake_hand
        self.hand=fake_hand.Hand();self.addCleanup(self.hand.close);here=os.getcwd();self.addCleanup(os.chdir,here)
        out=live.Out(open(os.devnull,'wb'));self.r=r=live.Robot(out,live.Clock(),True);self.reads=0;t=self
        import field_mock
        first=dict(r.arm.sample(),pose7=[.5,0.,.35,0.,1.,0.,0.],q_rad=[0.000689, -0.158677, -0.000659, -2.192451, -0.000117, 2.03376, 0.785488]);first['hand']=dict(first['hand'],width=.08);Base=field_mock.Bridge;c=r.control
        class Arm:
            shift=0.
            def sample(self):
                t.reads+=1;k=r.sample or first
                now=dict(first,**{n:k[n] for n in ('pose7','q_rad','hand')});now['pose7']=[now['pose7'][0]+self.shift,*now['pose7'][1:]];return now
        def bridge(folder,*,home=False,ip=None,gf220=None,confirmation=None):
            self.assertEqual((ip,confirmation),('127.0.0.1','test'));b=Base(folder,ip=None);self.assertEqual(b.mode,'mock');self.made.append(b);return b
        # The mock bridge moves the end but reports joints that never move. A real arm reports matching ones.
        import live_drive as d
        ended=d.ended;self.addCleanup(setattr,d,'ended',ended)
        def matching(*a):
            e=ended(*a);q=np.array(first['q_rad'],float);goal=np.array(e['pose7'][:3])
            for k in range(200,0,-1):q=q+np.linalg.pinv(d.jacobian(q),rcond=1e-3)[:,:3]@((goal-d.reach(q))/max(1,k-20))
            return dict(e,q_rad=q.tolist())
        d.ended=matching
        self.made=[];old=c.Bridge,c.endpoint;self.addCleanup(lambda:(setattr(c,'Bridge',old[0]),setattr(c,'endpoint',old[1])))
        c.Bridge=bridge;c.endpoint=lambda:'127.0.0.1';r.arm=Arm();r.mock=False;r.token='test';r.sample=None
        self.on=True;stop=threading.Event();self.addCleanup(stop.set)
        def beat():
            while not stop.wait(.02):
                if r.hold and self.on:r.hold.beat(None)
        threading.Thread(target=beat,daemon=True).start()
    def go(self,*steps):
        shown=[];res=self.r.path([[v/1000 for v in s[1:4]] for s in steps],[s[4] if len(s)>4 else 60. for s in steps],lambda:True,shown.append,True);return res,shown
    def test_move_grip_move(self):
        r=self.r;r.read();self.assertEqual(self.reads,1)
        a,shown=self.go(['to',500,0,390],['to',540,40,390],['to',540,40,350],['to',540,40,340,15]);self.assertEqual(a['status'],'COMPLETED',a);self.assertEqual(self.reads,1)
        self.assertEqual(sorted(set(shown)),[0,1,2,3]);self.assertEqual(shown,sorted(shown));self.assertEqual(a['index'],3)
        self.assertLess(math.dist(r.xyz,[540,40,340]),1.3);self.assertTrue(r.sample['after_motion'])
        # No standstill at the corners.
        rows=[json.loads(l) for l in (self.made[0].directory/'trace_1khz.jsonl').read_text().splitlines()];p=np.array([d['output_column_major'][12:15] for d in rows])*1000
        v=np.linalg.norm(p[50:]-p[:-50],axis=1)/.05;k=int(np.argmax(np.linalg.norm(p-[500,0,382],axis=1)<3));i=np.flatnonzero(v>8);self.assertGreater(k,100);self.assertGreater(v[k:i[-1]].min(),8)
        sent=np.unique([d['submitted_ns'] for d in rows if d['submitted_ns']]);self.assertLess(np.median(np.diff(sent))/1e6,26)
        g=r.act(['grip',50.],lambda:True);self.assertEqual(g['status'],'COMPLETED',g);self.assertEqual(self.reads,1);self.assertAlmostEqual(r.width,50,delta=.3)
        b,_=self.go(['to',540,40,380],['to',500,0,380]);self.assertEqual(b['status'],'COMPLETED',b);self.assertEqual(self.reads,2)       # one, right before moving
        self.assertAlmostEqual(r.width,80,delta=1.5)                   # what this bridge reports about its own invented hand
    def test_somebody_moved_the_arm(self):
        r=self.r;r.read();self.go(['to',500,0,380]);r.arm.shift=.02
        with self.assertRaises(r.Refused):self.go(['to',500,0,350])
        self.assertEqual(len(self.made),1)
    def test_console_gone(self):
        r=self.r;r.read();threading.Timer(1.5,lambda:setattr(self,'on',False)).start()
        a,_=self.go(['to',500,0,460]);self.assertEqual(a['status'],'CANCELLED',a);self.assertLess(r.xyz[2],440)

@unittest.skipUnless(sys.platform!='win32' and live.SITE.is_file(),'needs Physical-Skydive on robot-pc')
class Drift(Chain):
    """Same chain with the resting drift seen on the real arm."""
    def setUp(self):
        os.environ['RUA_MOCK_DRIFT']='1';self.addCleanup(os.environ.pop,'RUA_MOCK_DRIFT',None);super().setUp()
    def test_raw_orientation_is_refused(self):
        self.p.stdin.close();self.p.wait(15);self.p.stdout.close()
        os.environ['RUA_MOCK_RAW']='1';self.addCleanup(os.environ.pop,'RUA_MOCK_RAW',None);super().setUp()
        self.send(op='enable');self.until('READY',t=20)
        self.send(op='run',id=9,steps=[['close']])
        self.assertIn('锁定姿态',self.until('FAILED','DONE').get('reason',''))

if __name__=='__main__':unittest.main()
