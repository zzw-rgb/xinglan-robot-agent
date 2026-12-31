"""Real FR3 control session. One confirmation, then spoken goals run on the arm."""
import re,time
import numpy as np
from autonomous import Mission
from mission_intent import field_command,route
from scene_plan import TIP
from live_plan import chain,fault,compile_plan,compile_route,ensure,to,fmt

NAMES={'open':'张开夹爪','close':'合拢夹爪','home':'回到 Home'}
CLEAR_OF=110.             # mm, higher than a cup with another one on it
TILT=12.                 # degrees the hand may lean
ASIDE=(440.,-45.,495.)   # mm, both fixed cameras see the whole tabletop from here
TIGHTER=6.    # mm, second try after the cup stayed on the table
LOOK=5.       # s to see whether the cup came up with the hand
WORK='自主执行'
GRACE=12.     # s without packets while the reader hands over to the controller and back

class FieldSession(Mission):
    linked=True

    def __init__(self,sky):
        super().__init__(sky)
        self.reader=None
        self.previous=None
        self.owned_epoch=None
        self.started_camera=None
        self.started_depth=False
        self.start_q=None
        self.pending_until=0.
        self.changed_since=None
        self.show_views=False
        self.audit_visible=False
        self.seen=0.
        self.queue=None
        self.held_z=None
        self.goal_z=None
        self.guard=0
        self.trail=[];self.planned=None
        self.halt='';self.cleared=False;self.resume=None
        self.grip_mm=0.;self.attempt=0;self.lift=None;self.crew=None
    @property
    def live(self):return self.u.fr3
    @property
    def active(self):return self.phase in ('真机执行','核对结果',WORK) or super().active
    @property
    def width(self):
        h=self.u.real.sensor.hand or {}
        value=h.get('width_mm') or (self.live.last or {}).get('width_mm')
        return min(80.,float(value)) if value is not None else 68.
    @property
    def start_width(self):return self.width
    @property
    def box(self):return self.live.low,self.live.high
    @property
    def eyes(self):return getattr(self.sight,'eyes',None)
    def camera_moved(self,moved):
        """True when a camera was found moved, False when its new place is known."""
        c=self.crew
        if moved:
            if c and c.active and c.agent.phase!='看现场':self.live.stop();c.agent.stop('相机被挪动了，我先停下，等对好位置再说“接着做”。')
        elif c and (not c.active or c.agent.phase=='看现场'):
            from tools import Board
            c.tools.board=Board()
    def crooked(self):
        """Text when the hand is not upright. The arm only shifts it, it cannot turn it back."""
        z=np.array((self.u.raw or {}).get('O_T_EE',[0]*16)[8:11],float);n=np.linalg.norm(z)
        if n<.9 or z[2]>0:return ''
        a=np.degrees(np.arccos(np.clip(-z[2]/n,-1,1)))
        return f'手爪现在歪了 {a:.0f} 度，这样抓不准。程序只会平移，不会转手腕，请先用手引导把手爪扶到竖直朝下，再说一次。' if a>TILT else ''
    def tcp(self):
        """Newest measured TCP, mm. The end-of-move reading can be newer than the stream."""
        last=self.live.last
        if last and 'xyz' in last and self.live.last_at>self.u.ts.get('J',0):return np.array(last['xyz'],float)
        return np.array(self.u.raw['O_T_EE'][12:15],float)*1000
    def show_audit(self):
        if not self.opened:return
        m=self.sight.m
        if m.stopping or m.shared:
            self.sight.say('固定机位原始深度暂不可用。');return
        if not m.proc:
            m.switch()
            if not m.proc:self.sight.say('相机未启动。');return
            self.started_camera=m.proc
        if not self.space.enabled:
            self.started_depth=True
            self.space.enabled=True;self.space.reason='等待固定相机';m.proc.write(b'P')
        self.audit_visible=True
        self.sight.say(self.space.audit.describe() if self.space.audit.snapshot()['gap_mm'] is not None else '正在采集两路深度，诊断值将在左侧刷新。')

    def activate(self):
        """The visible button or an explicit request. The person confirms once in the dialog."""
        u=self.u;s=self.s
        if self.opened or self.reader is not None:return
        if u.page=='sky' or not u.studio or u.stopping or s.mission.active or s.flow.active or s.playing or s.paused or s.proposal or s.syncPending or s.control.proc or self.space.job or u.capturing:
            u.controls.say('请先结束当前操作并回到机械臂页，再开启真机控制。');return
        if not self.live.confirm():return
        if u.proc and not u.jointsOnly:
            u.controls.say('当前连接与相机共用，请先断开 FR3，再开启真机控制。');return
        if not u.proc:u.connectDevice(True)
        if not u.proc:return
        self.reader=u.proc
        self.pending_until=time.monotonic()+30
        u.controls.say('正在开启真机控制。')
        self.poll_reader()

    def usable(self):
        u=self.u
        if self.reader is None or u.proc is not self.reader or u.page=='sky' or not u.jointsOnly or u.stopping:return False
        if not u.raw or np.shape(u.q)!=(7,) or not np.isfinite(u.q).all():return False
        if self.live.busy:return True
        if u.raw.get('error'):return False
        return bool(u.fresh('J') or self.opened and time.monotonic()-self.seen<GRACE)

    def poll_reader(self):
        if self.reader is None:return
        u=self.u;s=self.s;now=time.monotonic()
        if u.proc is not self.reader or u.stopping or u.page=='sky':
            self.close('FR3 连接或工作区已切换');return
        if u.fresh('J') or self.live.busy:self.seen=now
        if not self.usable():
            if self.opened or now>=self.pending_until or (u.raw and u.raw.get('error')):
                self.close(fault(u.raw) if u.raw and u.raw.get('error') else 'FR3 读数中断或超时')
            return
        if not self.live.on:
            if self.opened or now>=self.pending_until:self.close('真机控制已断开')
            elif not self.live.asked:self.live.enable()
            return
        if self.opened:return
        from live_art import LiveView
        self.previous=s.mission
        s.mission=self
        self.opened=True
        self.phase='待命';self.path=None;self.text='';self.goal=None;self.pending=None
        self.changed_since=None;self.show_views=False;self.queue=None;self.held_z=None
        self.trail=[];self.planned=None;self.halt=''
        self.q=np.array(u.q,dtype=float);self.start_q=None;self.speed=1.;self.auto=True
        self.source='FR3 实时姿态'
        self.info='说出要做的动作，例如“抓红色杯子”'
        self.view=LiveView(self)
        from field_agent import Crew
        self.crew=Crew(self)
        if self.eyes:self.eyes.on_change=self.camera_moved
        if self.online:self.crew.brain.open()
        s.layout()
        u.controls.say('真机控制已开启。直接说动作就会执行，例如“抓红色杯子”“向上 5 厘米”“张开夹爪”。说“停”或按 Esc 停止。')

    def refused(self,reason):
        self.close('真机控制没有开启：'+reason)

    def open(self):
        return self.opened and self.usable()

    def close(self,reason='真机控制已关闭'):
        if self.reader is None:return
        self.reader=None;self.queue=None
        u=self.u;s=self.s
        if self.crew:self.crew.close();self.crew=None
        moving=self.live.busy
        self.live.done=None
        self.live.disable()
        self.audit_visible=False
        if self.active:self.finish('控制已关闭，机械臂正在停住。' if moving else '控制已关闭，任务取消。')
        self.cancel.set();self.kill()
        self.opened=False;self.pending=None
        if s.mission is self:s.mission=self.previous
        self.previous=None
        if self.owned_epoch==self.sight.epoch and self.sight.stage:self.sight.stop()
        self.owned_epoch=None
        m=self.sight.m
        if self.started_depth and self.space.enabled and not self.space.job:
            if m.proc and not m.stopping:m.proc.write(b'p')
            self.space.end()
        if self.started_camera is not None and self.started_camera is m.proc and not u.recorder.active:m.close()
        self.started_camera=None;self.started_depth=False
        self.path=None;self.goal=None;self.start_q=None;self.view=None;self.planned=None;self.trail=[]
        self.phase='待命';self.text='';self.hold=0.;self.revisions=0;self.elapsed=0.
        s.layout()
        u.controls.say(reason.rstrip('。')+'。')

    def status(self):
        return dict(super().status(),workspace='真机控制',simulation_only=False,hardware_write_enabled=self.live.on,
                    observation='FR3 七轴 + 01/03 固定视角',holding=self.held_z is not None)

    def progress(self):
        if self.phase=='核对结果':return '看杯子有没有跟着抬起来'
        if self.phase==WORK:return ('已暂停 · ' if self.live.paused else '')+self.info
        if self.phase=='真机执行':
            a=self.live
            return ('已暂停 · ' if a.paused else '')+(f'{a.index} / {a.total}    {a.text}' if a.index else a.text)
        return super().progress()

    # 星澜 decides
    @property
    def online(self):return bool(getattr(getattr(self.u,'probe',None),'data',{}).get('vlm'))
    def work(self,text):
        """A wish about things on the table. No recipe behind it, see agent.py."""
        if not self.open():return
        self.quiet()
        if self.crew.active:self.crew.begin(text);return
        why=self.crooked()
        if why:self.u.controls.say(why);return
        if not self.online:
            # Without the model only one plainly named cup can still be picked up.
            if route(text)=='goal':self.handle(text)
            else:self.u.controls.say('千问没有上线，这件事我现在想不了。只能先做“抓红色杯子”这样的单步。')
            return
        self.then(lambda:self.crew.begin(text))
    def agenda(self):
        a=self.crew and self.crew.agent
        return dict(task=a.text,result_wanted=a.wish,progress=self.progress(),left=a.left) if a and a.active else None
    def working(self,text):
        self.phase=WORK;self.text=text;self.goal=None;self.path=None;self.begin=time.monotonic();self.log=[];self.halt=''
        self.trail=[self.tcp()];self.planned=None;self.audit_visible=False;self.show_views=False
        if '录' in text and not self.u.recorder.active:
            self.u.recorder.start()
            if self.u.recorder.active:self.recording=self.u.recorder.startTime
    def keep_hold(self):
        """What the loop holds is also what 放下 and Home need to know."""
        h=self.crew and self.crew.tools.hand;self.held_z=h['z']+60. if h else None
        if h:self.grip_mm=h['width']
    def worked(self,ok,msg):
        took=time.monotonic()-self.begin
        if ok and took>3:msg=msg.rstrip('。')+f'，用了 {took:.0f} 秒。'
        self.keep_hold();self.record('完成' if ok else '停止',msg);self.finish(msg,ok)

    # Real execution
    def cups(self):
        """(name, middle of the lower edge, height, only assumed) of everything 星澜 believes is there."""
        if not self.crew:return []
        o=self.crew.tools;h=o.hand;out=[]
        for n,t in list(o.board.things.items()):
            top=t.top
            if h and h['name']==n:out.append((n,np.array([*(self.tcp()[:2]),self.tcp()[2]-TIP-h['below']]),max(20.,t.height),False));continue
            low=o.board.base(t);out.append((n,np.array([*t.xy,low]),float(np.clip(top-low,20,300)),t.guess))
        return out
    def then(self,fn):
        """A new instruction replaces the running one, after the arm has stopped."""
        if self.crew and (self.crew.active or self.crew.arm.mine):
            self.crew.leave(lambda:(self.keep_hold(),self.phase==WORK and self.finish('先停下这件事。'),self.opened and fn()))
        elif self.live.busy:self.queue=fn;self.live.stop()
        else:
            if self.phase=='核对结果':self.finish(self.goal.name+'已抬起，还没看清有没有夹住。')
            elif self.active:self.finish('已取消上一条任务。')
            fn()
    def perform(self,op,*more):
        if not self.open():return
        kind=op[0];ops=[o[0] for o in (op,*more)]
        if self.held_z is not None and 'home' in ops and 'open' not in ops:
            self.u.controls.say('手里还有杯子，请先说“放下”，再回家。');return
        try:
            if more:
                at=self.tcp();steps=[];names=[]
                for o in (op,*more):
                    if o[0]=='by':at=at+np.array(o[1:]);steps.append(to(at));names.append(fmt(o[1:]))
                    elif o[0]=='grip':steps.append(self.width_step(o[1]));names.append(f'夹爪到 {o[1]:g} mm')
                    else:steps.append([o[0]]);names.append(NAMES[o[0]])
                self.execute(' → '.join(names),ensure(steps,*self.box));return
            if kind in ('open','close','home'):
                self.execute(NAMES[kind],[[kind]])
            elif kind=='grip':self.execute(f'夹爪到 {op[1]:g} mm',[self.width_step(op[1])])
            elif kind=='by':
                self.execute(fmt(op[1:]),ensure([to(self.tcp()+np.array(op[1:]))],*self.box))
            elif self.held_z is None:
                self.u.controls.say('没有本次抓取的高度记录。请先说下降多少，再说“张开夹爪”。')
            else:
                x,y,z=self.tcp()
                self.execute('放下物体',ensure([*([to((x,y,self.held_z+30))] if z>self.held_z+35 else []),[*to((x,y,self.held_z+1)),15.],['open'],to((x,y,max(z,self.held_z+80)))],*self.box))
        except ValueError as exc:self.u.controls.say('没有执行。'+str(exc))
    def width_step(self,mm):
        if not 0<=mm<=80:raise ValueError('夹爪开度需在 0 到 80 毫米之间。')
        return ['grip',mm]
    def offered(self,text):
        """A short yes to the last question 星澜 asked."""
        a=self.crew and self.crew.agent
        return a.offer if a and not a.active and a.offer and re.fullmatch('(?:星澜)?[，, ]*(?:好|好的|好啊|可以|行|嗯|对|是|是的|要|没问题|挪吧|挪开吧|你挪吧|先挪开)[吧呀啊的。！!]*',text.strip()) else ''
    def follow(self,text):
        """Words that only make sense together with what was done before."""
        a=self.crew and self.crew.agent
        if not a or a.active or not a.past or self.held_z is not None and not self.crew.tools.hand:return False
        return bool(re.search('放回去|放回原|摆回|恢复原|还原|复原|变回|接着做|继续做|做完它?$|再来一次|再来一遍|再做一[次遍]|重新做|刚才那',text) and not re.search('[?？]|吗|什么|怎么|为什么|不要|别',text))
    def direct(self,text):
        """Plain motion words. True when the text was a real-robot command."""
        if self.opened and (self.offered(text) or self.follow(text)):self.work(self.offered(text) or text);return True
        ops=chain(text)
        if not ops:
            from field_agent import wants
            if self.opened and wants(text) and field_command(text)=='':self.work(text);return True
            return False
        if not self.opened:
            if not self.u.proc or self.u.page=='sky':return False
            self.hint();return True
        self.quiet();self.then(lambda:self.perform(*ops));return True
    def reads(self,text):
        from field_agent import wants
        return bool(self.u.proc and self.u.page!='sky' and (chain(text) or self.opened and (wants(text) or self.offered(text) or self.follow(text))))
    def quiet(self):
        u=self.u
        if u.bot and u.provider=='千跃':u.bot.cut()
        u.partial='';u.waiting=None
    def hint(self):
        self.u.controls.say('正在开启真机控制，请稍等。' if self.reader is not None else '还没开启真机控制。请在「机械臂」页点「开启真机控制」，确认一次后就能直接说动作。')
    def receive(self,raw,source):
        """Model plan for the real arm."""
        from task_spec import options
        if raw.replace(' ','')=='{"tool":"agent"}':self.work(source);return
        def begin():
            if not self.open():return
            try:
                if raw.replace(' ','')=='{"tool":"sync"}':
                    self.u.controls.say('当前已经直接控制真机，数字孪生会实时跟随。');return
                flags=options(source,real_arm=True)
                p=compile_plan(raw,self.tcp(),self.width,*self.box)
                if flags['back'] and p['repeat']==1:p['steps'].append(to(self.tcp()))
            except (ValueError,TypeError,KeyError,AttributeError,RecursionError) as exc:
                self.u.controls.say('没有执行。'+(str(exc) or '动作数据无效，请换一种说法。'));return
            if flags['record'] and not self.u.recorder.active:
                self.u.recorder.start()
                if self.u.recorder.active:self.recording=self.u.recorder.startTime
            self.execute(p['label'],p['steps'],p['repeat'],p['seconds'])
        self.then(begin)
    def execute(self,label,steps,repeat=1,seconds=0,visual=False):
        start=self.tcp()
        if not self.live.run(label,steps,self.finished,repeat,seconds):
            self.u.controls.say('没有执行，控制通道还没准备好。');return
        if not visual:self.goal=None;self.path=None;self.text=label;self.show_views=False
        self.phase='真机执行';self.begin=time.monotonic();self.halt='';self.trail=[start]
        self.planned=np.array([start]+[s[1:4] for s in steps if s[0]=='to'])
        self.note('真机执行 · '+label)
        self.u.controls.say(label+'，开始执行。')
    def finished(self,event,d):
        """Receipt from the executor. Success is only reported from its reading."""
        at=''
        if 'xyz' in d:at='末端 X {:.1f}、Y {:.1f}、Z {:.1f} 毫米，夹爪 {:.1f} 毫米'.format(*d['xyz'],d['width_mm'])
        grasp=self.goal is not None and self.goal.grasp and self.path is not None
        if event=='DONE':
            if grasp:self.holding(d)
            elif not d.get('grasped') and d.get('width_mm',99)>self.grip_mm+3:self.held_z=None
            if grasp and self.queue is None:
                self.halt='';self.begin=time.monotonic();self.phase='核对结果'
                self.lift=dict(at=self.begin,rise=d['xyz'][2]-self.goal_z,tcp=np.array(d['xyz'][:2]),text=at,seen={0:[],2:[]})
                self.note('已抬起，正在看有没有夹住');return
            msg=(self.goal.name+'已抬起。' if grasp else '完成。')+at+'。'
        elif event=='STOPPED':msg=(self.halt or '已停止')+'。'+(at+'。' if at else '')
        else:
            reason=(d.get('reason') or '执行端没有返回结果').rstrip('。')
            if grasp and d.get('width_mm',99)<15 and not d.get('grasped'):reason='夹爪合拢后没有夹住物体'
            msg='没有完成，'+reason+'。'+(at+'。' if at else '')
        # Stopped or failed on the way up: the cup is still between the fingers.
        if event!='DONE' and grasp and self.live.index>=self.guard+2 and abs(d.get('width_mm',99)-self.grip_mm)<3:self.holding(d)
        self.halt=''
        self.record({'DONE':'完成','STOPPED':'停止'}.get(event,'失败'),msg)
        self.finish(msg,event=='DONE')
        fn=self.queue;self.queue=None
        # Look again only when stepping aside really finished, never after a stop.
        if fn is None and event=='DONE':fn=self.resume
        self.resume=None
        if fn and self.opened:fn()

    def record(self,state,msg):
        real=self.u.real
        real.journal=(real.journal+[(time.strftime('%H:%M:%S'),state,(self.text+'  '+msg)[:60])])[-3:]
    def holding(self,d):
        self.held_z=self.goal_z;self.grip_mm=float(d.get('width_mm') or self.grip_mm)

    def check_lift(self,now):
        """The hand reads the same width with or without a cup, so look at where the cup went."""
        k=self.lift;before=self.path.scene.centers;views=self.sight.review.views
        for j,i in enumerate((0,2)):
            v=views.get(i);rows=k['seen'][i]
            # The last frame on the way up may be older than the arrival time says.
            if not v or v[0]<k['at']+.4 or rows and rows[-1][0]==v[1]:continue
            c=np.median(v[2],axis=0);up=(c[2]-before[j][2])/max(40.,k['rise'])
            if up>.6 and np.linalg.norm(c[:2]-k['tcp'])<90:state='held'
            elif up<.3:state='left'
            else:state=''
            rows.append((v[1],state))
        last=[{s for _,s in rows[-3:]} if len(rows)>=3 else {''} for rows in k['seen'].values()]
        said={next(iter(s)) for s in last if len(s)==1}-{''}
        if len(said)==1 and (all(len(s)==1 and s!={''} for s in last) or now-k['at']>2.5):result=said.pop()
        elif now-k['at']>LOOK:result=''
        else:return
        name=self.goal.name;text=self.text;self.lift=None
        if result=='held':
            msg=f'{name}已夹住并提起。{k["text"]}。';self.record('完成',msg);self.finish(msg,True);return
        if not result:
            msg=f'{name}已抬起，但画面看不清有没有夹住，请看一下现场。{k["text"]}。';self.record('待确认',msg);self.finish(msg,True);return
        self.held_z=None
        if self.attempt:
            msg=f'{name}还在原处，两次都没有夹起来。';self.record('失败',msg);self.finish(msg);return
        msg=f'{name}没有夹起来，我夹窄一点再试一次。';self.record('重试',msg);self.finish(msg)
        self.request(text,attempt=1)

    def request(self,text,again=False,attempt=0):
        if not self.open():
            self.close('没有实时反馈');return
        text=field_command(text) or text
        why=self.crooked()
        if why:self.u.controls.say(why);return
        def begin():
            self.audit_visible=False;self.planned=None;self.trail=[];self.cleared=again;self.attempt=attempt
            m=self.sight.m
            had_camera=m.proc is not None
            Mission.request(self,text)
            if not had_camera and m.proc:self.started_camera=m.proc
            if self.active and self.text==text:self.start_q=np.array(self.u.q,dtype=float)
        self.then(begin)

    def capture(self):
        if not self.open():
            self.close('没有实时反馈');return
        if self.goal.grasp and (self.held_z is not None or self.u.real.sensor.hand and self.u.real.sensor.hand['grasped']):
            self.finish('夹爪里已经有物体。先说“放下”或“张开夹爪”。');return
        m=self.sight.m;before=m.proc
        old_epoch=self.sight.epoch
        depth=self.space.enabled
        super().capture()
        if before is None and m.proc:self.started_camera=m.proc
        if not depth and self.space.enabled:self.started_depth=True
        if old_epoch!=self.sight.epoch:self.owned_epoch=self.sight.epoch
        if self.active:
            self.source='实测起点 · 双视角定位'
            self.changed_since=None;self.show_views=True
            self.u.controls.say('正在用 01 和 03 定位'+self.goal.name+'，定位好就动。')

    def observation(self,i):
        items=self.sight.observations(i)
        if items is None:return '等待识别'
        if not items:return '暂未检出'
        return f'{len(items)} 个候选'

    def blocked(self,now):
        """The arm itself hides the target from a fixed camera. Step aside once and look again."""
        if (self.phase!='定位目标' or self.cleared or not self.sight.stage or self.epoch!=self.sight.epoch
                or self.space.pair or now-self.begin<3.5 or self.sight.selector.since):return False
        seen=[self.sight.observations(i) for i in (0,2)]
        if any(v is None for v in seen) or all(seen):return False
        at=self.tcp();low,high=self.box
        aside=np.array([ASIDE[0],ASIDE[1],min(ASIDE[2],high[2]-10)])
        if np.linalg.norm(at-aside)<90:return False
        text=self.text;self.cleared=True
        # Straight up only until clear of what the fingers may be around. High and far out the arm crawls.
        up=np.r_[at[:2],min(max(at[2],aside[2]),at[2]+CLEAR_OF)]
        steps=ensure([to(up),to(aside)],low,high)
        self.cancel.set()
        self.execute('机械臂挡住了 '+'、'.join(f'0{i+1}' for i,v in zip((0,2),seen) if not v)+'，先让开再找',steps)
        n=self.attempt
        self.resume=(lambda:self.request(text,True,n)) if self.live.busy else None
        return True

    def check_reference(self,now):
        m=self.sight.m
        changed=tuple(i for i in (0,2) if m.checks.get(i)=='场景变化')
        if not changed:
            self.changed_since=None;return False
        if self.changed_since is None:self.changed_since=now
        # Wait for multiple frames, not the full SAM timeout, when the
        # table itself moved in the depth reference and no 3-D point is usable.
        elapsed=now-self.changed_since
        if elapsed<2.5 or (elapsed<5 and any(self.sight.observations(i) is None for i in (0,2))):return False
        self.show_views=True
        who='、'.join(f'0{i+1}' for i in changed)
        if self.eyes and self.eyes.why:self.finish('机位 '+who+' 的位置对不上：'+self.eyes.why+'。');return True
        self.finish('机位 '+who+' 看到的桌面与标定时不一致，算不出物体的真实坐标。'+
                    '，'.join(f'0{i+1} '+self.observation(i) for i in (0,2))+
                    '。请检查相机或桌子是否被挪动。')
        return True

    def ready(self,path):
        self.show_views=False;self.index=0;self.elapsed=0.
        g=self.goal
        try:steps,z=compile_route(path,g.grasp,*self.box,TIGHTER*self.attempt)
        except ValueError as exc:self.finish('没有执行。'+str(exc));return
        self.path=path;self.goal_z=z
        at=next((i for i,s in enumerate(steps) if s[0]=='grip'),len(steps))
        self.guard=at-1;self.grip_mm=steps[at][1] if at<len(steps) else 0.
        self.note(f'{path.path} · 定位和规划 {time.monotonic()-self.begin:.2f} 秒')
        if g.record and not self.u.recorder.active:
            self.u.recorder.start()
            if self.u.recorder.active:self.recording=self.u.recorder.startTime
        what='抓取'+g.name if g.grasp else g.name+f'上方 {g.height:g} 毫米'+('环绕' if g.radius else '悬停')
        self.execute(what,steps,visual=True)

    def tick(self,now):
        if not self.opened:return
        if not self.usable():self.close('FR3 反馈失效');return
        if self.phase in ('真机执行',WORK):
            self.q=np.array(self.u.q,dtype=float)
            if self.u.raw:
                p=np.array(self.u.raw['O_T_EE'][12:15],float)*1000
                if not self.trail or np.linalg.norm(p-self.trail[-1])>1.5:self.trail=(self.trail+[p])[-3000:]
            if self.phase==WORK:self.crew.tick(now);return
            w=self.space
            if self.path is not None and not self.halt and self.live.index<=self.guard and w.enabled and not w.reason and w.pair and w.memory.current is not None:
                if np.max(np.linalg.norm(self.path.scene.centers-w.memory.current,axis=1))>45:
                    self.halt='目标位置变了，已停下，请再说一次';self.live.stop()
            return
        if self.phase=='核对结果':
            self.q=np.array(self.u.q,dtype=float);self.check_lift(now);return
        if self.active and self.start_q is not None and np.max(np.abs(np.asarray(self.u.q)-self.start_q))>.03:
            self.finish('机械臂在规划期间被移动，请再说一次。');return
        if self.phase=='定位目标' and self.sight.stage and self.epoch==self.sight.epoch and self.check_reference(now):return
        if self.blocked(now):return
        if self.active:super().tick(now)
        else:self.q=np.array(self.u.q,dtype=float)

    def toggle(self):
        if self.phase in ('真机执行',WORK):self.transport('resume' if self.live.paused else 'pause')
        elif not self.active:self.prompt()
    def prompt(self):
        from PyQt5.QtWidgets import QInputDialog
        text,ok=QInputDialog.getText(self.u,'真机动作','说明要做什么',text='抓红色杯子')
        if ok and text.strip() and self.opened:self.u.input.setText(text.strip());self.u.send()
    def transport(self,op):
        say=self.u.controls.say
        if op in ('stop','exit'):
            self.queue=self.resume=None
            if self.crew and self.crew.active:
                h=self.crew.tools.hand;self.live.stop();self.crew.agent.stop('已停止。'+(h['name']+'还在夹爪里。' if h else ''))
            elif self.live.stop():say('正在停止。')
            elif self.active:self.finish('已停止。'+(self.goal.name+'可能还在夹爪里。' if self.phase=='核对结果' else ''))
            else:say('机械臂当前没有动作。')
        elif op=='pause':say('已暂停，说“继续”接着做。' if self.live.pause() else '机械臂当前没有动作。')
        elif op=='resume':say('继续执行。' if self.live.resume() else '没有暂停中的动作。')
        elif op=='reset':self.then(lambda:self.perform(('home',)))
        else:say('真机已经按底层关节限速自动跑到最快，大约每秒 15 到 40 毫米，接近杯子时会放慢。目前不能再调。')

    def handle_route(self,kind,text):
        if kind=='field:exit':
            if self.reader is not None:self.close()
            else:self.u.controls.say('真机控制没有开启。')
            return True
        if not self.opened:
            if kind=='field:preview' or (self.u.proc and self.u.page!='sky' and kind=='mission' and route(text) in ('goal','lock') and '仿真' not in text):
                self.hint();return True
            return False
        if kind=='vision':
            from vision_intent import intent
            command=intent(text)
            if command not in (('space_check',''),('space_capture','')):return False
            self.show_audit()
            if self.audit_visible and not self.space.capture.active:
                self.space.capture.visible=command[0]=='space_capture'
        elif kind=='task':self.u.controls.say(self.phase+' · '+self.progress()+'。')
        elif kind in ('field:preview','mission'):
            cmd=field_command(text) or text
            if route(cmd) in ('goal','lock','choice','unclear','retry') and not re.search('抓|拿|夹|放|摞|叠|套|挪',cmd):self.handle(cmd)
            else:self.work(cmd)
        elif kind.startswith('motion:'):self.transport(kind.split(':',1)[1])
        elif kind=='button':
            r=self.u.recorder
            if '录' not in text:self.transport('stop')
            elif bool(re_stop(text))==r.active:r.toggle()
            else:self.u.controls.say('正在录制。' if r.active else '当前没有录制。')
        elif kind=='sync':self.u.controls.say('当前已经直接控制真机，数字孪生会实时跟随。')
        else:return False
        return True

def re_stop(text):return '停' in text or '结束' in text
