"""Connects 星澜's loop to the real arm, the two fixed cameras and the local model. Lives on the Qt thread."""
import re,time
import numpy as np
from PyQt5.QtCore import QObject,pyqtSignal
from agent import Agent
from brain_link import Brain
from candidate import options,tint
from qwen import SSH,FLAGS
from scene_plan import TIP,obstacles
from tools import Tools
from wrist import Wrist

BRAIN=SSH+['python3 -u "$HOME/xinglan-robot-agent/brain.py"']
CUPS=('杯子','杯子')       # name shown, name given to the detector
PATIENCE=2.2    # s one word may find nothing in a camera before the next one is tried
VERBS='抓|拿|夹|放|摞|叠|堆|套|排成|排好|摆|对调|交换|互换|调换|换到|挪|移到|移走|移开|拆开|分开|推|收拾|整理|归位'
THINGS='杯|笔|方块|积木|盒|瓶|球|胶带|东西|物体|桌面|桌子|[红绿蓝黄橙黑白紫]色?的|它|这个|那个'
OTHER='[?？]|吗|什么|怎么|如何|为什么|哪|几个|是否|能不能|不要|别|禁止|如果|假如|上空|悬停|绕|围绕|环绕|锁定|记住|位置记忆|相机|机位|画面|识别|跟踪|仿真|预演|录像|视频|步骤|介绍|夹爪(?:开|到|张)'

def wants(text):
    """Plainly a wish about things on the table. Everything unclear is left to the model."""
    return bool(re.search(VERBS,text) and re.search(THINGS,text) and not re.search(OTHER,text))

def variants(word):
    """Other words for the same thing. The detector is picky: on saved photos of the table 'cup', 'paper cup' and
    'tumbler' found nothing in camera 01, while 'plastic cup', 'colored cup' and 'small cup' found all three."""
    head='cup' if word=='杯子' else re.sub('^(?:plastic|colored|small) ','',word)
    out=[word]+[k+' '+head for k in ('plastic','colored','small')]
    return list(dict.fromkeys(w for w in out if word!='杯子' or w!='plastic cup'))      # 杯子 already is sent as plastic cup

class Hand:
    """The arm as the loop sees it. One open program takes the steps of many decisions."""
    def __init__(self,field):
        self.f=field;self.cb=None;self.todo=[];self.goal=0;self.sent=0;self.after=None;self.trouble=lambda msg:None;self.halted=lambda d:None;self.mine=False
    @property
    def live(self):return self.f.live
    def do(self,steps,cb):
        self.cb=cb;self.todo=steps
        self.f.planned=np.array([self.f.tcp()]+[s[1:4] for s in steps if s[0]=='to'])
        if self.mine and self.live.busy and self.live.more(steps):self.sent+=len(steps)
        elif self.live.busy:return      # the last program is closing, closed() starts the next one
        else:self.launch()
    def launch(self):
        self.sent=len(self.todo);self.mine=self.live.run('星澜自主执行',self.todo,self.closed,event=self.event)
        if not self.mine:
            self.cb=None;self.trouble('控制通道还没准备好')
    def event(self,e,d):
        if self.cb is None:return
        if e=='REJECTED':self.sent=d['index'];cb,self.cb=self.cb,None;cb(False,d)
        elif d['index']>=self.sent:cb,self.cb=self.cb,None;cb(True,d)
    def closed(self,e,d):
        self.mine=False;after,self.after=self.after,None
        if after:self.cb=None;self.halted(d);after();return
        if e=='DONE':
            if self.cb:self.launch()     # it ended by itself just before these steps arrived
            return
        self.cb=None
        self.trouble({'STOPPED':d.get('reason') or '机械臂停下了'}.get(e,(d.get('reason') or '控制中断').rstrip('。')));self.halted(d)
    def stop(self,then):
        self.cb=None
        if self.mine and self.live.busy:self.after=then;self.live.stop()
        else:then()
    def end(self):
        if self.mine:self.live.finish()

class Crew(QObject):
    """Everything 星澜 needs while real control is on."""
    call=pyqtSignal(object,tuple)
    def __init__(self,field):
        super().__init__();self.f=field
        self.call.connect(lambda fn,a:fn(*a))
        self.brain=Brain(BRAIN,lambda fn,*a:self.call.emit(fn,a),FLAGS)
        self.arm=Hand(field);self.arm.trouble=self.trouble;self.arm.halted=self.halted
        self.tools=Tools(*field.box);self.noun=CUPS;self.wanted=[];self.words={};self.first={};self.tried={};self.hits={};self.found=set();self.until=0.;self.blind=0.;self.boxed=0.;self.begun=0.;self.epoch=None;self.wrist=Wrist();self.asking=False
        self.agent=Agent(self.tools,self.brain,self.arm,lambda s:field.u.controls.say(s),field.note,self.search,field.worked,field.working)
    @property
    def active(self):return self.agent.active
    def begin(self,text):
        """Text starts a task, or changes the one that is running."""
        now=time.monotonic()
        if self.active:self.agent.hear(text,now);return
        why=self.look()
        if why:self.f.u.controls.say(why);return
        t=self.tools
        if t.hand and self.f.held_z is None:t.hand=None       # released by hand control meanwhile
        t.low,t.high=(np.asarray(v,float) for v in self.f.box);t.width=self.f.width;t.moved(self.f.tcp()-[0,0,TIP],now)
        t.near=1 not in getattr(self.f.sight.m,'errors',{1});t.blank=0;t.fixes=[];self.blind=self.begun=now;self.agent.start(text,now)
    def look(self,noun=None):
        """Point the detector at one kind of thing. Returns a problem in words, or ''."""
        f=self.f;s=f.sight;m=s.m;w=f.space
        if m.stopping or m.shared:return '固定相机原始深度不可用。'
        if not m.proc:
            m.switch()
            if not m.proc:return '无法启动相机。'
            f.started_camera=m.proc
        if not w.enabled:m.proc.write(b'P');w.enabled=True;w.reason='等待固定相机';f.started_depth=True
        noun=noun or CUPS;noun=(noun[0],self.words.get(noun[0],noun[1]))
        if noun==self.noun and s.stage and s.epoch==self.epoch and {0,2}.issubset(s.channels):return ''
        ids=m.visible() if {0,2}.issubset(m.visible()) else (0,2)
        s.handle('group_track',(ids,noun[1]),embedded=True)
        if not s.stage or not {0,2}.issubset(s.channels):return '固定视角识别没有启动。'
        self.noun=noun;self.epoch=f.owned_epoch=s.epoch;self.asking=False;self.hits={};return ''
    def other_word(self,now):
        """The next word for what one of the cameras does not find. After the last one it stays with the best."""
        if self.agent.phase not in ('看现场','找东西') or len(self.hits)<2 or min(n for n,_,_ in self.hits.values())<3 or now-max(t for _,_,t in self.hits.values())<PATIENCE:return
        shown,word=self.noun;score=min(k for _,k,_ in self.hits.values())
        if score:self.found.add(shown);return
        if shown in self.found:return
        tried=self.tried.setdefault(shown,{});tried[word]=sum(k>0 for _,k,_ in self.hits.values())
        left=[w for w in variants(self.first.setdefault(shown,word)) if w not in tried]
        self.words[shown]=left[0] if left else max(tried,key=tried.get)
        if not left:self.found.add(shown)
        if self.words[shown]!=word:
            if left and self.f.note:self.f.note('换个说法再找'+shown)
            until=self.until;self.look((shown,self.words[shown]));self.until=until and max(until,now+PATIENCE+1.5);self.blind=now
    def search(self,name,english):
        base=re.sub('^(?:[红绿蓝黄橙黑白紫粉灰]色?的?)','',name) or name
        self.wanted.append((base,re.sub('^(?:red|green|blue|yellow|orange|black|white|purple|pink|gr[ae]y) ','',english)))
    def packet(self,camera,data,now):
        """One detector result from a fixed camera."""
        if self.f.sight.epoch!=self.epoch or self.f.eyes and not self.f.eyes.ready:return
        rows=options(self.f.sight.review,camera,data,'',now);shown=self.noun[0]
        if shown!=CUPS[0]:     # a looser word may well name a cup. What stands there is known already
            known=[t.xy for n,t in self.tools.board.things.items() if not n.endswith(shown) and t.pos is not None]
            rows=[r for r in rows if not any(np.linalg.norm(r[1][:2]-xy)<30 for xy in known)]
        near=[mid for _,mid,_,_ in rows if np.all(mid[:2]>=self.tools.low[:2]-20) and np.all(mid[:2]<=self.tools.high[:2]+20)]
        n,k,t=self.hits.get(camera,(0,0,now));self.hits[camera]=(n+1,k+bool(near),t)
        self.blind=now;self.tools.see(camera,now,self.noun[0],[(tint(o),v[2]) for o,_,_,v in rows])
    @property
    def peeking(self):return self.agent.lining=='02' and self.tools.peek is not None
    def ask_wrist(self):
        """Camera 02 joins the detector only while it is needed, so 01 and 03 keep their pace."""
        want=self.active and self.peeking;s=self.f.sight
        if want==self.asking or not s.stage or s.epoch!=self.epoch or not s.m.proc:return
        self.asking=want;s.send(s.request,(1,) if want else ())
    def close_up(self,data,now):
        """One detector result from camera 02 while the hand stands above something."""
        p=self.tools.peek;raw=self.f.u.raw or {}
        if not p or 'O_T_EE' not in raw:return
        R=np.array(raw['O_T_EE'],float).reshape(4,4).T[:3,:3];tcp=self.f.tcp();out=[]
        for o in data['objects']:
            x,y,w,h=o['box']
            if not o.get('cloud') or x<2 or y<2 or x+w>637 or y+h>477:continue
            out.append((tint(o),self.wrist.spot(self.wrist.base(o['cloud'],R,tcp),p['round'])))
        self.tools.closer(now-data['age_ms']/1000,out)
    def table(self,now):
        """Table height and unknown obstacles, only while the arm is not reaching into the picture."""
        frames=getattr(self.f.space.world,'frames',{});b=self.tools.board
        if not {0,2}.issubset(frames) or now-self.boxed<1 or self.tools.hand:return
        if b.plates is not None and self.tools.tip[2]<330:return
        self.boxed=now;p=np.array([frames[i].plane for i in (0,2)]);b.flat(p,obstacles(np.vstack([frames[i].points for i in (0,2)]),p))
    def tick(self,now):
        if not self.active:self.ask_wrist();return
        self.tools.moved(self.f.tcp()-[0,0,TIP],now)
        e=self.f.eyes
        if e and not e.ready:
            # Positions mean nothing before the cameras know where they stand. Usually over before the detector is up.
            if self.agent.phase!='看现场':self.f.live.stop();self.agent.stop('相机的位置要重新对，我先停下。');return
            if e.lost and e.tries>1 or now-self.begun>30:self.agent.stop('这次没有动：'+(e.why or '机械臂或画面一直在动，没法核对相机位置')+'。');return
            self.agent.since=self.blind=now;return
        self.table(now)
        if self.tools.board.plates is None:
            if now-self.agent.since>40:self.agent.stop('没有收到固定相机的深度，这次没有动。')
            return
        s=self.f.sight
        if self.wanted and now>self.until:self.look(self.wanted.pop(0));self.until=now+6;self.blind=now
        elif self.noun[0]!=CUPS[0] and now>self.until:self.look();self.blind=now
        elif not s.stage or s.epoch!=self.epoch or s.stage=='result' and now-self.blind>5:
            self.agent.stop('相机识别中断了，已经停下，请看一下 01 和 03。');return
        else:self.other_word(now)
        self.agent.tick(now);self.ask_wrist()
    def trouble(self,msg):
        if self.active:self.agent.stop('没有做完，'+msg+'。')
    def halted(self,d):
        """Stopped while the fingers moved: find out from the width what they hold."""
        a,self.agent.halted=self.agent.halted,None
        if a and a['tool']=='grip' and 'width_mm' in d:self.tools.done(a,d,time.monotonic());self.f.keep_hold()
    def leave(self,then=lambda:None):
        """Hand over to something else once the arm stands still."""
        self.agent.leave(then)
    def close(self):
        self.agent.phase='';self.arm.cb=None;self.arm.after=None;self.brain.close()
