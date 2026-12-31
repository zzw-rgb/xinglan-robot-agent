"""仿真预演 with the same 星澜: same loop, same tools, same model. Only the arm, the cameras and the cups are invented.

What works here has been decided by the code that drives the real arm. Nothing in this file can reach one.
"""
import itertools,math,random,re,time
import real_scene
import numpy as np
from autonomous import Mission
from agent import Agent
from fake_table import Table,Eyes,TABLE,rounded
from live_drive import allowed
from field_agent import Crew,Hand,BRAIN,CUPS,wants
from field_session import FieldSession,WORK
from live_plan import chain,LOW,HIGH
from scene_plan import TIP,inverse,position
from twin import HOME,chain as links

R,G,B='红色杯子','绿色杯子','蓝色杯子'
LAG=.25      # s, the invented cameras are a little faster than the real ones
CRUISE=230.  # mm/s in the simulator
SOFT=60.     # mm/s for the last part of a descent
READY=1.3    # s before the real arm starts to move: one reading, the path check, the controller
STILL=.3     # s until it stands still after a stretch
FINGERS=30.  # mm/s of the real fingers
SHARED=8.    # mm both invented cameras are off together. The real value is not known, more than about 12 is too much for the fingers
LOOK=14.     # s to wait for the live cameras
REST=np.array([440.,0.,470.])

class Runner:
    """Takes the same calls as LiveArm and moves the invented arm smoothly on every tick."""
    def __init__(self,table):
        self.t=table;self.ids=itertools.count(1);self.low,self.high=LOW.copy(),HIGH.copy();self.on=True;self.asked=0.;self.rate=1.;self.real=False;self.joints=lambda:None;self.clear()
    def clear(self):
        self.job=None;self.steps=[];self.i=0;self.open=self.paused=self.halting=False;self.done=self.event=None
        self.index=self.total=0;self.text='';self.last=getattr(self,'last',None);self.last_at=getattr(self,'last_at',0.);self.v=0.;self.begun=0.;self.grip=None;self.way=[];self.rest=0.
    @property
    def busy(self):return self.job is not None
    def run(self,label,steps,done=None,repeat=1,seconds=0,event=None):
        if self.busy:return False
        steps=[list(s) for s in steps]*(max(1,min(40,int(repeat))) if repeat else 40)
        self.clear();self.job=next(self.ids);self.steps=steps;self.total=len(steps);self.done=done;self.event=event;self.open=event is not None;self.text='准备';self.begun=time.monotonic();return True
    def more(self,steps):
        if not self.busy or not self.open:return False
        self.steps+=[list(s) for s in steps];self.total+=len(steps);return True
    def finish(self):self.open=False;return self.busy
    def stop(self):
        if not self.busy:return False
        self.halting=True;self.text='正在停止';return True
    def pause(self):
        if self.busy and not self.paused:self.paused=True;return True
        return False
    def resume(self):
        if self.busy and self.paused:self.paused=False;return True
        return False
    def status(self):
        return dict(enabled=True,tcp_mm=(self.t.tip+[0,0,TIP]).round(1).tolist(),where='仿真预演里的模拟机械臂，不是真机',executing=self.busy,paused=self.paused,step=f'{self.index}/{self.total}' if self.busy else None,
                    detail=self.text or None,last_result=self.last,rotation=False,workspace_mm=dict(low=self.low.tolist(),high=self.high.tolist()))
    def end(self,event,reason=''):
        if self.grip is not None:w=self.t.width;self.t.width=self.grip;self.t.fingers(w)     # stopped while the fingers moved
        d=dict(self.t.report(),reason=reason,seconds=round(time.monotonic()-self.begun,1));self.last=d;self.last_at=time.monotonic();done=self.done;self.clear()
        if done:done(event,d)
    def tick(self,dt):
        if not self.busy:return
        if self.halting:self.end('STOPPED');return
        if self.paused:self.v=0.;return
        dt=min(dt,.12)*self.rate
        while dt>1e-4 and self.busy:
            if self.rest>0:
                k=min(dt,self.rest);self.rest-=k;dt-=k;continue
            if self.i>=len(self.steps):
                if not self.open:self.end('DONE')
                return
            s=self.steps[self.i];self.index=self.i+1
            if s[0]=='home':self.steps[self.i:self.i+1]=[['open'],['to',*self.t.tip[:2],REST[2]],['to',*REST]] if not self.t.held else [['to',*REST]];self.total=len(self.steps);continue
            if s[0]=='to':
                goal=np.array(s[1:4],float)-[0,0,TIP]
                if np.any(goal+[0,0,TIP]<self.low-.1) or np.any(goal+[0,0,TIP]>self.high+.1):
                    if self.open:self.i=len(self.steps);self.last=dict(self.t.report(),reason='超出工作范围',index=self.i);self.event('REJECTED',self.last);return
                    self.end('FAILED','超出工作范围');return
                if not self.way:
                    j=self.i
                    while j<len(self.steps) and self.steps[j][0]=='to' and np.all(np.array(self.steps[j][1:4],float)>=self.low-.1) and np.all(np.array(self.steps[j][1:4],float)<=self.high+.1):j+=1
                    self.way=[(np.array(w[1:4])-[0,0,TIP],w[4] if len(w)>4 else 0.,self.i+k) for w,k in rounded(self.t.tip,self.steps[self.i:j])];self.v=0.
                    if self.real:self.rest=READY;continue
                goal,slow,self.i=self.way[0];self.index=self.i+1;self.text='慢慢靠近' if slow else '移动'
                dt=self.travel(goal,slow,dt)
                if dt is None:return
                self.way.pop(0)
                if self.way:continue
                if self.real:self.rest=STILL
            else:
                w=80. if s[0]=='open' else self.squeeze() if s[0]=='close' else float(s[1]);self.text='张开夹爪' if w>self.t.width else '合拢夹爪'
                # The fingers glide. What they do to a cup is decided once they have arrived.
                if self.grip is None:self.grip=self.t.width
                speed=FINGERS if self.real else 90.;gap=w-self.t.width;step=speed*dt
                if abs(gap)>step:self.t.width+=math.copysign(step,gap);return
                self.t.width,self.grip=self.grip,None;self.t.fingers(w);dt-=abs(gap)/speed
                if self.real:self.rest=.3
            self.i+=1
            if self.i==len(self.steps) and self.open:
                self.last=dict(self.t.report(),index=self.i);self.last_at=time.monotonic();self.event('REACHED',self.last)
    def squeeze(self):
        """A plain 合拢 stops on what is between the fingers, like the force limit of the real hand."""
        t=self.t;x,y,z=t.tip
        if t.held:return t.width
        return next((2*t.radius(n,z)-8 for n,c in t.cups.items() if math.dist(c[:2],(x,y))<20 and c[2]+4<z<t.top(n)-4),0.)
    def travel(self,goal,slow,dt):
        """Accelerates, slows down before a stop or a slow part. Returns the time left over, or None when still on the way.
        At the real pace the joint limit of the real arm decides, see live_drive.allowed()."""
        t=self.t;d=goal-t.tip;r=float(np.linalg.norm(d))
        if r<.05:return dt
        top,ramp=(slow or 60.,45.) if self.real else (SOFT if slow else CRUISE,700.);q=self.joints()
        if self.real and q is not None:top=min(top,allowed(q,d/r))
        room=r;last=goal;most=top**2
        for p,v,_ in self.way[1:]:
            if v and not slow:break
            room+=float(np.linalg.norm(p-last));last=p
        else:most=0.
        if most:most=(15. if self.real else SOFT)**2
        self.v=max(3. if self.real else 12.,min(self.v+(ramp if self.real else 900.)*dt,top,math.sqrt(most+2*ramp*room)));far=self.v*dt
        if far<r:t.move(t.tip+d*far/r);return None
        t.move(goal);return dt-r/self.v

class Practice(Crew):
    """The crew of the real page, looking at invented cups."""
    def __init__(self,field):
        super().__init__(field);self.watch()
        self.tools.board.plates=np.array([[0,0,TABLE],[0,0,TABLE]],float)
    def watch(self):self.eyes=Eyes(self.f.world,self.tools,lag=LAG)
    def look(self,noun=None):return ''
    def search(self,name,english):self.f.note(f'桌上没有{name}')
    def tick(self,now):
        self.tools.moved(self.f.world.tip,now)
        if self.active:self.eyes.tick();self.agent.tick(now)

class Rehearsal(FieldSession):
    """The control page without a robot behind it."""
    linked=False;apart=True
    def __init__(self,sky):
        self.faults=False;self.mode='散开';self.scene=None;self.glance=None;self.from_photo='';self.arm=None;self.world=None;self.q=np.array(HOME,float);self.pose=None
        super().__init__(sky);self.seed=1;self.last=0.;self.lay()
    # A world to play in
    def lay(self,mode=None,real=None):
        """Put the cups somewhere new."""
        if mode:self.mode=mode
        if mode or not real:self.scene=None
        rng=random.Random(self.seed*7919);self.seed+=1
        while True:
            p=[(rng.uniform(360,650),rng.uniform(-170,170)) for _ in range(3)]
            if all(math.dist(a,b)>112 for i,a in enumerate(p) for b in p[:i]):break
        names=rng.sample([R,G,B],3)
        if self.mode=='散开' and self.seed==2:names,p=[R,G,B],[(430,-120),(590,-20),(450,120)]
        c=dict(zip(names,p))
        if self.mode=='摞着':
            for j,n in enumerate(names):c[n]=(*p[0],TABLE+12*j)
        if real:
            c={n:(x,y,TABLE+12*k) for n,(x,y,k) in real.cups().items()};self.scene=real;self.mode='散开'
        w=Table(c,self.seed,.25 if self.faults else 0.).errors(SHARED);w.tip=REST-[0,0,TIP];self.world=w;rate,real=(self.arm.rate,self.arm.real) if self.arm else (1.,False);self.arm=Runner(w);self.arm.rate,self.arm.real=rate,real;self.arm.joints=lambda:self.q
        self.held_z=None;self.trail=[];self.planned=None;self.path=None;self.pose=None;self.solve()
        if self.crew:self.crew.close();self.crew=Practice(self);self.online and self.crew.brain.open()
    def real_scene(self):
        """Cups where they really stand. Live cameras only when the person has switched them on, never by itself."""
        self.quiet();m=getattr(self.u,'multi',None);field=getattr(self.u,'field',None)
        on=bool(m and getattr(m,'proc',None) and not m.stopping and not m.shared and not (field and field.opened))
        if on:
            s=m.sight;s.handle('group_track',((0,2),'杯子'),embedded=True)
            if s.stage and {0,2}.issubset(s.channels):
                self.glance=self.u.glance=real_scene.RealScene(self.arm.low,self.arm.high,s.review);self.glance.epoch=s.epoch;self.glance.live=True;self.asked_at=time.monotonic()
                self.u.controls.say('正在看 01 和 03 的实时画面，认出杯子后照着摆。');return
        self.photo()
    def photo(self,why=''):
        s=real_scene.stored(self.arm.low,self.arm.high);self.place(s,why+f'这是 {int(s.taken[5:7])} 月 {int(s.taken[8:])} 日拍的真实照片，')
    def place(self,s,words):
        n=len(s.cups());self.then(lambda:(self.lay(real=s),setattr(self,'phase','待命'),self.u.controls.say(words+f'认出 {n} 个杯子，已经照着摆好。接下来的动作和画面是模拟的。')))
    def look_done(self,now):
        g=self.glance
        if g is None or not (g.ready and now-self.asked_at>1.5) and now-self.asked_at<LOOK:return
        self.glance=self.u.glance=None;s=self.u.multi.sight
        if s.epoch==g.epoch and s.stage:s.stop()
        if g.ready:self.place(g,'按实时画面，')
        else:self.photo('实时画面里没认全杯子，先用存好的照片。')
    @property
    def live(self):return self.arm
    @property
    def width(self):return float(self.world.width) if self.world else 80.
    def tcp(self):return self.world.tip+[0,0,TIP]
    def usable(self):return self.opened
    def solve(self):
        goal=self.tcp()
        if self.pose is not None and np.linalg.norm(goal-self.pose)<.05:return
        try:
            if self.pose is None:self.q=np.array(HOME,float)
            R0=(links(self.q)[8])[:3,:3] if self.pose is None else self.R
            if self.pose is None:
                R0=np.array([[1.,0,0],[0,-1.,0],[0,0,-1.]]);a=position(self.q);self.R=R0
                for v in np.linspace(a,goal,12):self.q=inverse(self.q,v,R0)
            else:self.q=inverse(self.q,goal,self.R)
            self.pose=goal.copy()
        except ValueError:pass
    # The workspace
    def open(self):
        if self.opened:return True
        from live_art import LiveView
        if self.view is None:self.view=LiveView(self)
        if not Mission.open(self):return False
        self.solve();self.q=np.array(self.q);self.crew=Practice(self);self.online and self.crew.brain.open();self.last=time.monotonic()
        self.source='模拟桌面';self.info='说一个目标，星澜自己拆步骤';return True
    def close(self,reason=''):
        if self.crew:
            if self.crew.active:self.arm.stop();self.crew.agent.stop('已停止，仿真预演关闭。')
            self.crew.close();self.crew=None
        self.arm.clear();self.phase='待命';self.opened=False;self.s.layout()
    def activate(self):pass
    def poll_reader(self):pass
    def record(self,state,msg):pass
    def status(self):
        return dict(simulation_only=True,workspace='仿真预演',active=self.active,stage=self.phase.replace('真机','仿真'),goal=self.text,result=self.progress(),
                    objects=[dict(name=n,on=self.world.on(n),x=round(float(c[0])),y=round(float(c[1]))) for n,c in self.world.cups.items()])
    def tick(self,now):
        if not self.opened:return
        self.look_done(now)
        w=self.world;dt=now-self.last;self.last=now;w.now=now;self.arm.tick(dt);self.solve();p=self.tcp()
        if self.active and (not self.trail or np.linalg.norm(p-self.trail[-1])>1.5):self.trail=(self.trail+[p])[-3000:]
        if self.crew:self.crew.tick(now)
    # Words
    def paced(self,text):
        m=re.search('(?:按|用|换成|切到|调成|开|改成)?(真机|真实|仿真|正常)的?速度',text)
        return m and not re.search('[?？]|多少|多快|怎么|为什么|吗',text) and m[1]
    def pictured(self,text):return bool(re.search('(?:用|按|照着|按照|换成|切到)(?:真实|实时|相机|现场|实拍)的?(?:画面|照片|桌面|摆法|位置|样子)|(?:真实|实时)画面开局',text) and not re.search('[?？]|怎么|为什么|吗',text))
    def reads(self,text):return bool(self.opened and (self.pictured(text) or self.paced(text) or chain(text) or wants(text) or self.offered(text) or self.follow(text) or self.asks(text)))
    def asks(self,text):return bool(re.search('(?:桌上|桌面|桌子上|杯子)(?:上|现在|都)*(?:是|有|有些|有几个)?(?:什么|啥|怎么|几个)(?:情况|样子|样|东西|杯子|摆的)?|杯子(?:都|分别)?在哪',text) and not re.search('相机|画面|真机|真实',text))
    def direct(self,text):
        if self.opened and self.paced(text):self.pace(self.paced(text) in ('真机','真实'));return True
        if self.opened and self.pictured(text):self.real_scene();return True
        if self.opened and self.asks(text):self.quiet();self.u.controls.say(self.layout());return True
        return super().direct(text)
    def work(self,text):
        if not self.online and not (self.crew and self.crew.active):
            self.quiet();self.u.controls.say('千问没有上线，新目标我现在想不了。可以先说“向上 5 厘米”“张开夹爪”这类动作。');return
        super().work(text)
    def handle(self,text):
        from mission_intent import route
        from table_words import dispatch
        kind,cmd=route(text),dispatch(text)
        if kind=='exit':self.close();return
        if not self.open():return
        if cmd=='reset':self.transport('reset')
        elif kind=='open' or cmd in ('on','off','table'):self.u.controls.say('已进入仿真预演。说一个目标，我自己拆步骤，例如“把三个杯子摞起来，绿的垫底”。')
        elif kind=='retry' and self.text:self.work(self.text)
        elif not self.direct(text):self.work(text)
    def hint(self):pass
    def note(self,msg):super().note(msg.replace('真机','仿真'))
    def handle_route(self,kind,text):
        """True when the words were meant for this page."""
        from table_words import dispatch
        if not self.opened or kind.startswith('field:'):return False
        if kind=='mission':
            cmd=dispatch(text)
            if cmd in ('table','camera','import','undo','replay','step'):return False
            if cmd=='layout':self.u.controls.say(self.layout())
            else:self.handle(text)
        elif kind=='task':self.u.controls.say(self.phase.replace('真机','仿真')+' · '+self.progress()+'。')
        elif kind.startswith('motion:'):self.transport(kind.split(':',1)[1])
        elif kind=='vision' and self.asks(text):self.u.controls.say(self.layout())
        elif kind=='sync':self.u.controls.say('这里的机械臂和杯子都是模拟的，不需要对齐真机。')
        elif kind=='button' and '停止预演' in text:self.transport('stop')
        else:return False
        return True
    def layout(self):
        w=self.world;return '仿真桌上'+'，'.join(n+('在夹爪里' if w.held==n else '在桌面 X {:.0f}、Y {:.0f}'.format(*w.cups[n]) if w.on(n)=='桌面' else f'在{w.on(n)}上') for n in w.cups)+'。'
    def set_auto(self):pass
    def pace(self,real):
        """The real arm moves at 10 to 30 mm/s and needs a second before each move. Good to see that before standing next to it."""
        self.arm.real=real;self.arm.rate=1.
        self.u.controls.say('现在按真机的速度走，每次动之前也会等一下。' if real else '回到仿真速度。')
    def next_speed(self):
        a=self.arm
        if a.real:a.real=False;a.rate=.5
        elif a.rate>=3:self.pace(True)
        else:self.transport('fast')
    def transport(self,op):
        if op=='reset':self.then(lambda:(self.lay(),setattr(self,'phase','待命'),self.u.controls.say('换了一个新摆法。')))
        elif op.endswith(('slow','fast')):
            self.arm.real=False;self.arm.rate=min(3.,max(.5,self.arm.rate*(.5 if op.endswith('slow') else 2)));self.u.controls.say(f'仿真速度 {self.arm.rate:g} 倍。')
        else:super().transport(op)
    def prompt(self):
        from PyQt5.QtWidgets import QInputDialog
        text,ok=QInputDialog.getText(self.u,'仿真预演','说一个目标',text=self.text or '把三个杯子摞起来，绿的垫底')
        if ok and text.strip():self.say(text.strip())
    def say(self,text):
        """As if the person had typed it."""
        self.u.msgs.append(('我',text));self.handle(text)
    # What the page shows
    def cups(self):
        w=self.world;return [(n,c.copy(),80.,False) for n,c in w.cups.items()]
    def toggle_faults(self):
        self.faults=not self.faults;self.world.slip=.25 if self.faults else 0.
