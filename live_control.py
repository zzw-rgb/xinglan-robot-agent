"""FR3 feedback and motion for RUA, on robot-pc. One process owns the robot connection.

stdin, one JSON per line:
  {"op":"enable"}  {"op":"disable"}  {"op":"beat"}
  {"op":"run","id":..,"label":..,"steps":[..],"repeat":1,"seconds":0}
  {"op":"pause"}  {"op":"resume"}  {"op":"stop"}
steps, mm in robot_base:
  ["to",x,y,z] or ["to",x,y,z,max mm/s]  ["open"]  ["close"]  ["home"]  ["grip", mm]
stdout: J{feedback}  L{control event}  !{reason}

OPEN, CLOSE and HOME go through Physical-Skydive's own execute(). Consecutive waypoints
run as one continuous session of the same bridge, see live_drive.py. Workspace, mass,
path and native limits apply to both. A refused action is never retried.
"""
import fcntl,json,math,os,queue,re,select,signal,subprocess,sys,tempfile,threading,time
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=Path.home()/'桌面'/'Physical-Skydive'
SITE=ROOT/'configs/fr3_site.json'
HEART=.8          # seconds without the console before motion stops
NEAR=1.2          # mm, waypoint reached
FAST=60.          # mm/s ceiling, the joint limit is usually lower
WIDE=80.          # mm, finger limit of the offline FR3 model
IDLE=25.          # s, an open program without new steps ends by itself
KINDS={'open':'OPEN','close':'CLOSE','home':'HOME'}

def check_steps(steps,low,high):
    """Whole program against the site box before anything moves."""
    if not isinstance(steps,list) or not 1<=len(steps)<=600:raise ValueError('动作步数需在 1 到 600 之间')
    out=[]
    for s in steps:
        if isinstance(s,list) and len(s)==1 and s[0] in KINDS:out.append(s);continue
        if isinstance(s,list) and len(s)==2 and s[0]=='grip':
            if type(s[1]) not in (int,float) or not 0<=s[1]<=WIDE:raise ValueError('夹爪开度需在 0 到 80 mm 之间')
            out.append(s);continue
        if (not isinstance(s,list) or len(s) not in (4,5) or s[0]!='to' or len(s)==5 and not (type(s[4]) in (int,float) and 3<=s[4]<=60) or
                not all(type(v) in (int,float) and math.isfinite(v) for v in s[1:4])):
            raise ValueError('动作格式无效')
        for k,v,a,b in zip('XYZ',s[1:4],low,high):
            if not a*1000<=v<=b*1000:
                raise ValueError(f'目标 {k} {v:.0f} mm 超出工作范围 {a*1000:.0f} 到 {b*1000:.0f} mm')
        out.append(s)
    return out

class Out:
    """The control loop must never wait for SSH. Telemetry is dropped first."""
    def __init__(self,stream=None):
        self.q=queue.Queue();self.dead=threading.Event()
        self.stream=stream or sys.stdout.buffer
        self.t=threading.Thread(target=self.pump,daemon=True);self.t.start()
    def pump(self):
        while True:
            row=self.q.get()
            if row is None:return
            try:self.stream.write(row);self.stream.flush()
            except (OSError,ValueError):self.dead.set();return
    def put(self,tag,data):
        if tag=='J' and self.q.qsize()>40:return
        body=data if isinstance(data,str) else json.dumps(data,ensure_ascii=False,allow_nan=False)
        self.q.put((tag+body+'\n').encode())
    def end(self):
        self.q.put(None);self.t.join(2)

class Clock:
    """One rising time base for reader and controller packets."""
    def __init__(self):self.last=0;self.hand=(None,0)
    def stamp(self,v):
        now=max(self.last+1,int(time.monotonic()*1000));self.last=now
        h=v.get('hand')
        if isinstance(h,dict):
            if h.get('t_ms')!=self.hand[0]:self.hand=(h.get('t_ms'),now)
            h['t_ms']=self.hand[1]
        v['t_ms']=now;v['observed_at']=time.monotonic()
        return v

class Reader:
    """The existing read-only libfranka reader, restarted when its session ends."""
    def __init__(self,out,clock):
        self.out=out;self.clock=clock;self.p=None;self.fails=0;self.next=0.;self.ever=False
        self.buf=b'';self.detail=b'';self.got=False;self.at=0.
    def start(self):
        self.p=subprocess.Popen(['/bin/bash',str(HERE/'read35.sh')],stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,bufsize=0)
        self.buf=self.detail=b'';self.got=False;self.at=time.monotonic()
    def stop(self):
        p=self.p;self.p=None
        if not p:return
        if p.poll() is None:
            p.terminate()
            try:p.wait(9)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        p.stdout.close()
    def pump(self):
        """Returns a reason when feedback cannot be obtained."""
        from feedback_only import failure
        if self.p is None:
            if time.monotonic()>=self.next:self.start()
            return
        chunk=os.read(self.p.stdout.fileno(),16384)
        if not chunk:
            got=self.got;self.stop()
            if got:self.fails=0;self.next=time.monotonic()+.3;return
            self.fails+=1;self.next=time.monotonic()+1
            return failure(self.detail+self.buf) if self.fails>=(3 if self.ever else 1) else None
        self.buf+=chunk
        while b'\n' in self.buf:
            line,self.buf=self.buf.split(b'\n',1)
            if line.startswith(b'{'):
                self.got=self.ever=True;self.fails=0
                self.out.put('J',self.clock.stamp(json.loads(line)))
            elif not self.got:self.detail=(self.detail+line+b'\n')[-4096:]
        self.buf=self.buf[-65536:]
    def fileno(self):return self.p.stdout.fileno()
    def late(self):return bool(self.p) and not self.got and time.monotonic()-self.at>16

class MockReader:
    """Feedback from the synthetic arm. No docker and no FCI."""
    def __init__(self,out,clock,arm):
        self.out=out;self.clock=clock;self.arm=arm;self.p=None;self.at=0.
    def stop(self):pass
    def late(self):return False
    def pump(self):
        if time.monotonic()-self.at<.1:return
        self.at=time.monotonic()
        s=self.arm.sample();x=s['pose7']
        self.out.put('J',self.clock.stamp(dict(q=s['q_rad'],dq=[0.]*7,
            O_T_EE=[1,0,0,0,0,-1,0,0,0,0,-1,0,*x[:3],1],mode='Idle',error=0,force_base=[0.]*6,
            contact=False,collision=False,hand=hand(s['hand'],int(self.at*1000)))))

def hand(h,t):
    return dict(width_mm=h['width']*1000,max_mm=h['max_width']*1000,grasped=bool(h['is_grasped']),t_ms=t,age_ms=0)

def pose16(p):
    """x y z qx qy qz qw to a column-major 4x4."""
    x,y,z,a,b,c,w=p
    return [1-2*(b*b+c*c),2*(a*b+c*w),2*(a*c-b*w),0,2*(a*b-c*w),1-2*(a*a+c*c),2*(b*c+a*w),0,
            2*(a*c+b*w),2*(b*c-a*w),1-2*(a*a+b*b),0,x,y,z,1]

class Stopped(Exception):pass
class Rejected(RuntimeError):
    """Nothing is wrong with the arm. The step was refused or ended short of its goal."""

def drifting(Base):
    """Mock only. Tilts measured poses by 1.5e-4 rad like the real arm at rest."""
    class Drift(Base):
        def receive(self,*a,**k):
            row=super().receive(*a,**k)
            if 'robot' in row:
                t=list(row['robot']['O_T_EE'])
                for c in (0,4,8):t[c+1],t[c+2]=t[c+1]-1.5e-4*t[c+2],t[c+2]+1.5e-4*t[c+1]
                row=dict(row,robot=dict(row['robot'],O_T_EE=t))
            return row
    return Drift

class Robot:
    def __init__(self,out,clock,mock=False):
        os.chdir(ROOT);sys.path.insert(0,str(ROOT))
        if str(HERE) not in sys.path:sys.path.append(str(HERE))
        from safety.fr3_site import Site,Refused
        from execution import fr3_control as control
        self.Site,self.Refused,self.control=Site,Refused,control
        self.site=Site.read(SITE);self.mock=mock
        self.out=out;self.clock=clock;self.shown=0.
        self.hold=None;self.sample=None;self.read_at=-9.;self.zero=None;self.shape=None;self.here=HERE
        self.hand_command=[str(HERE/'rua_hand')]
        if mock:
            sys.path.insert(0,str(ROOT/'tests'))
            import field_mock
            Base=field_mock.Bridge
            if os.environ.get('RUA_MOCK_DRIFT'):Base=drifting(Base)
            field_mock.Bridge=Base if os.environ.get('RUA_MOCK_RAW') else self.tap(Base)
            s=self.site
            start=json.loads(os.environ.get('RUA_MOCK_START','{}'))
            self.arm=field_mock.NativeMock(q_rad=start.get('q',[-.1,-1.,.05,-2.36,.05,1.75,.7]),
                pose7=[*start.get('xyz',[.5,0.,.35]),0.,1.,0.,0.],
                configured_mass_kg=s.mass,configured_com_flange_m=list(s.com),
                hand=dict(width=.080947,max_width=.080984,is_grasped=False))
            self.execute=self.arm.execute;self.token=None
            self.folder=Path(tempfile.mkdtemp(prefix='rua_live_'))
        else:
            from hardware.desktop_arm import DesktopArm
            # Same fixed token the operator window fills in. The console asks once before enabling.
            source=(ROOT/'dashboard/field_loop.py').read_text(encoding='utf8')
            self.token=re.search(r"^FIELD_TOKEN\s*=\s*'([^']+)'",source,re.M)[1]
            control.Bridge=self.tap(control.Bridge)
            self.arm=DesktopArm(8767);self.execute=control.execute
            self.folder=ROOT/'logs'/('rua_live_'+time.strftime('%Y%m%dT%H%M%S'))
            self.folder.mkdir(mode=0o700)
    def tap(self,Base):
        """Same bridge. Copies measured rows to the console so the twin follows the arm."""
        robot=self
        class Tap(Base):
            lock=None
            def receive(self,*a,**k):
                row=super().receive(*a,**k)
                if row.get('kind')!='finished':
                    if self.lock is None and row.get('ready'):self.lock=list(row['target_pose7'][3:])
                    robot.show(row)
                return row
            def send(self,target,*,enable,stop,grip=0,axes=0):
                # The controller only accepts the orientation it locked at activation (1e-5).
                # drive() does this for MOVE, but OPEN and CLOSE carry the measured one,
                # which drifts about 1.5e-4 and is always refused on the real arm.
                if enable and not self.home and self.lock:target=[*target[:3],*self.lock]
                return super().send(target,enable=enable,stop=stop,grip=grip,axes=axes)
            # Gear 1 of the same bridge, 120 mm/s across and 60 down before its joint governor.
            # The stock wrapper only writes gear 0 (10 mm/s), or 2 for HOME.
            gear=0
            def _state(self,row):
                want=self.gear if row.get('sequence') else 0
                if self.gear and row.get('speed_gear')==want:row=dict(row,speed_gear=0)
                super()._state(row)
            def drive(self,target,axes):
                """send() for a moving arm, same checks, in this bridge's gear."""
                try:
                    if (self.home or not self._proc or self._stopping or self._terminal or self._reader_error
                            or self._proc.poll() is not None or not self.last or not self.last['ready']):
                        raise RuntimeError('bridge unavailable or not ready')
                    pose=[*target[:3],*self.lock]
                    if (not all(math.isfinite(x) for x in pose) or
                            any(not lo<=x<=hi for lo,x,hi in zip(self._lo,pose,self._hi))):
                        raise ValueError('invalid or out-of-workspace target')
                    stamp=time.monotonic_ns()
                    if not 0<=stamp-self._host_ns<=100_000_000:raise RuntimeError('stale robot state')
                    self.seq+=1;self._sent[self.seq]=stamp
                    values=' '.join(format(float(x),'.17g') for x in pose)
                    data=f'C {self.seq} {stamp} 1 0 {values} 0 {self.gear} {int(axes)}\n'.encode('ascii')
                    if os.write(self._proc.stdin.fileno(),data)!=len(data):raise RuntimeError('incomplete command')
                    return self.seq
                except BaseException:
                    self._eof();raise
        return Tap
    def show(self,row):
        now=time.monotonic()
        if now-self.shown<.1:return
        self.shown=now;r=row['robot']
        if self.mock:
            # The synthetic bridge restarts at its own origin for every action.
            t=list(r['O_T_EE']);self.zero=self.zero or t[12:15]
            if self.shape is not None and hasattr(self.shape,'origin'):t[12:15]=[v/1000 for v in self.shape.back([v*1000 for v in t[12:15]])]
            else:t[12:15]=[a+b-c for a,b,c in zip(self.sample['pose7'],t[12:15],self.zero)]
            r=dict(r,O_T_EE=t,q=self.sample['q_rad'])
        self.out.put('J',self.clock.stamp(dict(q=r['q'],dq=r['dq'],O_T_EE=r['O_T_EE'],
            mode=r.get('robot_mode','Move'),error=int(bool(r.get('current_errors'))),errors=r.get('current_errors') or [],
            force_base=r.get('O_F_ext_hat_K'),
            contact=any(r.get('cartesian_contact') or ()),collision=any(r.get('cartesian_collision') or ()),
            hand=hand(row['gripper'],row['gripper_received_ns']//10**6))))
    def show_hand(self,sample,h):
        """Hand width while the arm stands still between motion sessions."""
        now=time.monotonic()
        self.out.put('J',self.clock.stamp(dict(q=sample['q_rad'],dq=[0.]*7,O_T_EE=pose16(sample['pose7']),
            mode='Idle',error=0,errors=[],force_base=None,contact=False,collision=False,hand=hand(h,int(now*1000)))))
    def read(self):
        self.sample=self.arm.sample()
        for k,v,a,b in zip('XYZ',self.sample.get('pose7') or (),self.site.low,self.site.high):
            if not a<=v<=b:
                raise self.Refused(f'末端现在 {k} {v*1000:.0f} mm，不在工作范围 {a*1000:.0f} 到 {b*1000:.0f} mm 内，请先手动拖回来')
        self.site.check_read(self.sample);self.read_at=time.monotonic()
    def keep(self,r):
        if r.get('sample'):self.sample=r['sample'];self.read_at=time.monotonic()
        return r
    @property
    def xyz(self):return [v*1000 for v in self.sample['pose7'][:3]]
    @property
    def width(self):return self.sample['hand']['width']*1000
    def act(self,action,alive):
        hold=self.control.Hold(self.site,time.monotonic());hold.beat(None)
        self.hold=hold;self.zero=None
        try:
            if not alive():hold.abort.set()
            if isinstance(action,list):
                from live_hand import grip
                r=grip(self,float(action[1]),hold,alive)
            else:
                if self.sample.get('after_motion'):
                    from live_drive import reading
                    reading(self)
                r=self.execute(self.arm,action,self.sample,hold,self.token,self.folder)
        finally:self.hold=None
        return self.keep(r)

    def path(self,goals,caps,alive,progress,smooth=False):
        from live_drive import execute_path
        hold=self.control.Hold(self.site,time.monotonic());hold.beat(None)
        self.hold=hold;self.zero=None
        try:
            if not alive():hold.abort.set()
            r=execute_path(self,goals,caps,hold,alive,progress,smooth)
        finally:self.hold=None
        return self.keep(r)

class Program:
    def __init__(self,engine,d,steps):
        self.e=engine;self.id=d['id'];self.label=str(d.get('label',''))[:80];self.steps=steps
        self.repeat=int(d.get('repeat',1));self.seconds=float(d.get('seconds',0))
        self.stop=threading.Event();self.paused=threading.Event()
        # An open program takes more steps while it runs and reports after each stretch.
        self.open=bool(d.get('open'));self.fed=threading.Event()
        self.thread=threading.Thread(target=self.main,daemon=True)
    def alive(self):return not (self.stop.is_set() or self.paused.is_set())
    def tell(self,event,**k):self.e.out.put('L',dict(event=event,id=self.id,**k))
    def wait(self):
        """Blocks while paused. The unfinished waypoint is recomputed from a new reading."""
        if self.stop.is_set():raise Stopped()
        if not self.paused.is_set():return
        self.tell('PAUSED',xyz=self.e.robot.xyz)
        while self.paused.is_set():
            if self.stop.wait(.05):raise Stopped()
        self.tell('RESUMED');self.e.robot.read()
    def act(self,action):
        """True when completed. False when interrupted by pause."""
        r=self.e.robot
        try:result=r.act(action,self.alive)
        except r.Refused as exc:
            if not self.alive():self.wait();return False
            raise Rejected(exc.user_message) from exc
        if result['status']=='COMPLETED':return True
        if result['status']=='FAILED':raise RuntimeError(result.get('reason') or '控制器未确认完成')
        if not self.alive():self.wait();return False
        raise RuntimeError(result.get('reason') or '控制器未确认完成')
    def travel(self,first,steps,lap):
        """Consecutive waypoints in one session. Returns after the last one."""
        r=self.e.robot;n=len(self.steps);k=0
        while k<len(steps):
            self.wait()
            xyz=r.xyz
            while k<len(steps) and math.dist(steps[k][1:4],xyz)<NEAR:k+=1
            if k==len(steps):return
            todo=steps[k:];base=k
            def show(i):self.tell('STEP',index=first+base+i+1,total=n,lap=lap,text='X {:.0f}  Y {:.0f}  Z {:.0f} mm'.format(*todo[i][1:4]))
            show(0)
            try:result=r.path([[v/1000 for v in s[1:4]] for s in todo],[s[4] if len(s)==5 else FAST for s in todo],self.alive,show,self.open)
            except r.Refused as exc:
                if not self.alive():self.wait();continue
                raise Rejected(exc.user_message) from exc
            if result['status']=='COMPLETED':return
            if result['status']=='CANCELLED' and not self.alive():k+=result.get('index',0);self.wait();continue
            if result['status']=='BLOCKED':raise Rejected(result['reason'])
            raise RuntimeError(result.get('reason') or '控制器未确认完成')
    def reached(self,event,i,**k):
        r=self.e.robot
        self.tell(event,index=i,xyz=[round(v,2) for v in r.xyz],width_mm=round(r.width,2),
                  grasped=bool(r.sample['hand']['is_grasped']),**k)
    def serve(self,begin):
        """Open program. Runs what has arrived, reports, and waits for the next steps."""
        r=self.e.robot;i=0;since=time.monotonic()
        while True:
            self.fed.clear();n=len(self.steps)
            if i>=n:
                if not self.open:return
                if self.stop.is_set():raise Stopped()
                if time.monotonic()-since>IDLE:return
                self.fed.wait(.05);continue
            s=self.steps[i];end=i
            try:
                self.wait()
                if s[0]=='to':
                    while end+1<n and self.steps[end+1][0]=='to' and end-i<59:end+=1
                    self.travel(i,self.steps[i:end+1],1)
                else:self.hand(s,i,1)
                i=end+1;self.reached('REACHED',i)
            except Rejected as exc:
                # Steps queued behind a refused one were planned for a different position.
                r.read();i=len(self.steps);self.reached('REJECTED',i,reason=str(exc)[:200])
            since=time.monotonic()
    def hand(self,s,i,lap):
        r=self.e.robot
        text=f'夹爪到 {s[1]:g} mm' if s[0]=='grip' else {'open':'张开夹爪','close':'合拢夹爪','home':'回到 Home'}.get(s[0])
        self.tell('STEP',index=i+1,total=len(self.steps),lap=lap,text=text)
        if s[0]=='open' and not r.sample['hand']['is_grasped'] and 77<r.width<=WIDE:return
        # rua_hand opens in about a second, the bridge's own OPEN took 4.5 s.
        if self.open and s[0]=='open':s=['grip',WIDE-1]
        while not self.act(s if s[0]=='grip' else KINDS[s[0]]):pass
    def main(self):
        r=self.e.robot;begin=time.monotonic();n=len(self.steps)
        try:
            self.e.reader.stop();r.read()
            if r.width>WIDE and any(s[0]=='home' for s in self.steps):
                # Home runs in the project's own code, whose hand model ends at 80 mm. OPEN stops a hair above that.
                self.tell('STEP',index=0,total=n,text='夹爪收到 79 mm')
                while not self.act(['grip',WIDE-1]):pass
            if self.open:self.serve(begin);self.finish('DONE',begin);return
            lap=0
            while True:
                i=-1
                while i+1<n:
                    i+=1;s=self.steps[i];self.wait()
                    if s[0]=='to':
                        end=i
                        while end+1<n and self.steps[end+1][0]=='to' and end-i<59:end+=1
                        self.travel(i,self.steps[i:end+1],lap+1);i=end
                        if self.seconds and time.monotonic()-begin>=self.seconds:break
                        continue
                    self.hand(s,i,lap+1)
                    if self.seconds and time.monotonic()-begin>=self.seconds:break
                lap+=1
                if self.seconds and time.monotonic()-begin>=self.seconds or self.repeat and lap>=self.repeat:break
            self.finish('DONE',begin)
        except Stopped:self.finish('STOPPED',begin)
        except r.Refused as exc:self.finish('FAILED',begin,exc.user_message)
        except RuntimeError as exc:self.finish('FAILED',begin,str(exc)[:200])
        except Exception as exc:self.finish('FAILED',begin,'控制链路异常 '+type(exc).__name__)
    def finish(self,event,begin,reason=''):
        r=self.e.robot;s=r.sample
        data=dict(reason=reason,seconds=round(time.monotonic()-begin,1))
        try:data.update(xyz=[round(v,2) for v in r.xyz],width_mm=round(r.width,2),grasped=bool(s['hand']['is_grasped']))
        except (KeyError,TypeError):pass
        self.e.program=None
        self.tell(event,**data)

class Engine:
    def __init__(self,mock=False,out=None):
        self.out=out or Out();self.clock=Clock();self.mock=mock
        self.robot=Robot(self.out,self.clock,True) if mock else None
        self.reader=MockReader(self.out,self.clock,self.robot.arm) if mock else Reader(self.out,self.clock)
        self.enabled=False;self.program=None;self.beat=0.;self.closed=False
        threading.Thread(target=self.pulse,daemon=True).start()
    def pulse(self):
        """Keeps one action alive only while the console is alive."""
        while not self.closed:
            p=self.program
            if p and time.monotonic()-self.beat>HEART:p.stop.set()
            hold=self.robot.hold if self.robot else None
            if hold and p:
                if p.alive():hold.beat(None)
                else:hold.abort.set()
            time.sleep(.025)
    def refuse(self,d,reason):self.out.put('L',dict(event='REFUSED',id=d.get('id'),reason=reason))
    def handle(self,d):
        self.beat=time.monotonic();op=d.get('op');p=self.program
        if op=='beat':return
        if op=='enable':
            try:
                if self.robot is None:self.robot=Robot(self.out,self.clock)
            except Exception as exc:
                self.refuse(d,getattr(exc,'user_message','真机执行环境加载失败 '+type(exc).__name__));return
            self.enabled=True;s=self.robot.site
            self.out.put('L',dict(event='READY',low=[v*1000 for v in s.low],high=[v*1000 for v in s.high],
                                  actions=list(s.allowed),mock=self.mock))
        elif op=='disable':
            self.enabled=False
            if p:p.stop.set()
            self.out.put('L',dict(event='OFF'))
        elif op=='stop':
            if p:p.stop.set()
        elif op=='pause':
            if p:p.paused.set()
        elif op=='resume':
            if p:p.paused.clear()
        elif op=='more':
            if not p or p.id!=d.get('id') or not p.open:self.refuse(d,'这条任务已经结束');return
            try:steps=check_steps(d.get('steps'),self.robot.site.low,self.robot.site.high)
            except (ValueError,TypeError) as exc:p.reached('REJECTED',len(p.steps),reason=str(exc)[:200]);return
            p.steps.extend(steps);p.fed.set()
        elif op=='finish':
            if p and p.id==d.get('id'):p.open=False;p.fed.set()
        elif op=='run':
            if not self.enabled:self.refuse(d,'真机控制未开启');return
            if p:self.refuse(d,'上一条动作还在执行');return
            try:
                s=self.robot.site
                steps=check_steps(d.get('steps'),s.low,s.high)
                p=Program(self,d,steps)
                if not 0<=p.repeat<=1000 or not 0<=p.seconds<=86400:raise ValueError('循环参数无效')
            except (ValueError,TypeError,KeyError) as exc:self.refuse(d,str(exc)[:200]);return
            self.program=p
            self.out.put('L',dict(event='STARTED',id=p.id,total=len(steps),label=p.label))
            p.thread.start()
    def serve(self,fd=0):
        buf=b''
        try:
            while not self.out.dead.is_set():
                busy=self.program is not None
                reader=self.reader.p if not busy else None
                wait=[fd]+([reader.stdout] if reader else [])
                try:ready,_,_=select.select(wait,[],[],.1)
                except ValueError:continue
                if fd in ready:
                    chunk=os.read(fd,65536)
                    if not chunk:break
                    buf+=chunk
                    if len(buf)>1<<20:break
                    while b'\n' in buf:
                        line,buf=buf.split(b'\n',1)
                        try:d=json.loads(line)
                        except ValueError:continue
                        if isinstance(d,dict):self.handle(d)
                if self.program is not None:continue
                if self.reader.p is None or reader and reader.stdout in ready:
                    reason=self.reader.pump()
                    if reason:self.out.put('!',reason);break
                elif self.reader.late():self.out.put('!','等待 FR3 反馈超时。');break
        finally:
            p=self.program
            if p:p.stop.set();p.thread.join(12)
            self.closed=True;self.reader.stop();self.out.end()

def main():
    os.umask(0o077)
    def end(*_):raise SystemExit()
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):signal.signal(sig,end)
    if '--mock' in sys.argv:Engine(True).serve();return
    lock=open(HERE/'.capture.lock','a+')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        print('!已有控制台正在使用 FR3，未建立第二个连接。',flush=True);return
    Engine().serve()

if __name__=='__main__':main()
