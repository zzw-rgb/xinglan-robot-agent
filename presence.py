"""How 星澜 carries herself: what she is doing right now, what she says when touched, and what she offers afterwards.

Only reads the state of the console. The one thing it can start is a sentence in 仿真预演; for the real arm it only fills the input box.
"""
from math import sin
import time
from aurora import layer,motion

# state: word, light, how close she comes, seconds it lasts after its cause is gone
LOOKS=dict(idle=('在这儿','#64f3dc',1.,0),listen=('在听','#6ecaff',1.07,0),think=('在想','#b48cff',1.035,0),work=('在干活','#50e0ff',1.02,0),
           done=('做好了','#7dffc0',1.06,7),fail=('停下了','#ff8f86',1.03,9),talk=('在说话','#64f3dc',1.045,0))
FADE=.35        # s to blend from one clip into the next
SHOWN=6.        # s a remark stays
OFFERED=25.     # s a suggestion stays

def workplace(ui):
    """The page with an arm that is open, the real one first."""
    for a in (getattr(ui,'field',None),getattr(getattr(ui,'sky',None),'practice',None)):
        if a is not None and getattr(a,'opened',False):return a
    return None

class Presence:
    def __init__(self,ui):
        self.ui=ui;self.state='idle';self.since=0.;self.zoom=1.;self.pan=[0.,0.];self.glow=0.;self.clip=None;self.old=None;self.cut=-9.;self.drawn=None
        self.phase='';self.after=None;self.remark='';self.until=0.;self.busy=False;self.offer='';self.offer_until=0.;self.touches=0;self.last=-99.;self.place=None;self.seen=0
    def cause(self,now):
        u=self.ui;a=workplace(u);g=a.crew.agent if a is not None and getattr(a,'crew',None) else None;phase=getattr(a,'phase','') if a is not None else ''
        if a is not self.place:self.place=a;self.phase=phase;self.after=None;self.offer=''
        if phase!=self.phase:
            was=self.phase;self.phase=phase
            if phase in ('已完成','已停止') and was not in ('','待命','已完成','已停止'):
                self.after=('done' if phase=='已完成' else 'fail',now);self.suggest(a,g,now)
            elif phase not in ('待命','已完成','已停止'):self.after=None;self.offer=''
        if u.talkLevel>.04:return 'talk'
        if a is not None and a.active:
            if g is not None and g.active and (g.phase=='定目标' or g.job is not None and g.acting is None):return 'think'
            return 'work'
        if getattr(u,'partial',''):return 'think'
        if self.after and now-self.after[1]<LOOKS[self.after[0]][3]:return self.after[0]
        bot=getattr(u,'bot',None)
        if bot and bot.speech and getattr(u,'level',0)>.06:return 'listen'
        return 'idle'
    def suggest(self,a,g,now):
        """One thing that makes sense next. Nothing is done until the person asks for it."""
        self.offer=''
        if g is None or not g.past:return
        if self.after[0]=='done' and g.goal:self.offer='放回去'
        elif self.after[0]=='fail' and not g.offer and g.goal and not a.crew.tools.hand:self.offer='再来一次'
        self.offer_until=now+OFFERED
    def take(self):
        """The suggestion was clicked."""
        a=workplace(self.ui);s,self.offer=self.offer,''
        if a is None or not s:return
        if a.linked:self.ui.input.setText(s);self.ui.input.setFocus()
        else:a.say(s)
    def suggestion(self):return self.offer if self.offer and self.ui.clock<self.offer_until and self.place is not None and not self.place.active else ''
    def hint(self):return '填到输入框，按回车执行' if self.place is not None and self.place.linked else '马上在仿真里做'
    def touch(self):
        """She was clicked: a nod and a line about what is really going on."""
        u=self.ui;now=u.clock;self.touches=self.touches+1 if now-self.last<12 else 0;self.last=now
        if self.state in ('idle','done'):u.nodAt=now
        self.remark=self.line();self.until=now+SHOWN
    def line(self):
        u=self.ui;a=workplace(u);g=a.crew.agent if a is not None and getattr(a,'crew',None) else None;hand=a.crew.tools.hand if g is not None else None;k=self.touches
        if a is not None and a.active:
            if self.state=='think':return '等一下，我正在想怎么做。'
            left=[w['object'] for w in g.goal if w['object'] not in a.crew.tools.met] if g is not None and g.active else []
            rows=['我在忙，要停就说“停”。']+(['还差'+'、'.join(left[:3])+'。'] if left else [])+(['手里拿着'+hand['name']+'。'] if hand else [])
            return rows[(k+1)%len(rows)]
        if hand:return hand['name']+'还在我手里，说“放下”就行。'
        if self.after and self.after[0]=='fail' and u.clock-self.after[1]<60:return '刚才没做成，原因写在对话里了。'
        if not getattr(u.probe,'data',{}).get('vlm') and u.provider=='千跃':return '千问还没上线，现在只能做单步动作。'
        if a is not None:
            cups=[r[0] for r in a.cups()]
            rows=(['我看到'+'、'.join(cups[:3])+'。'] if cups else ['桌上的东西我还没看清。'])+['说你想要的结果，步骤我来想。']+([f'上次是“{g.past[-1]["要求"][:14]}”。'] if g is not None and g.past else [])
        else:rows=['我在。想让我做什么？','去仿真预演试试，碰坏了也没事。','机械臂、相机、桌上的东西都可以问我。']
        return rows[k%len(rows)]
    def tick(self):
        """Once per picture."""
        u=self.ui;now=u.clock
        if now==self.seen:return
        dt=min(.1,max(0.,now-self.seen));self.seen=now;s=self.cause(now)
        if s!=self.state:self.state=s;self.since=now
        busy=s in ('think','work')
        if busy!=self.busy:self.busy=busy;self.until=0.       # what she said no longer fits
        alive=motion(u);k=1-pow(.04,dt) if alive else 1.;look=LOOKS[self.state]
        self.zoom+=((look[2] if alive else 1.)-self.zoom)*k;self.glow+=((0. if self.state=='idle' else 1.)-self.glow)*k
        x,y=getattr(u,'look',(0.,0.)) if alive else (0.,0.)
        self.pan[0]+=(x-self.pan[0])*k;self.pan[1]+=(y-self.pan[1])*k
    @property
    def word(self):return LOOKS[self.state][0]
    @property
    def light(self):return LOOKS[self.state][1]
    def pulse(self):
        t=self.ui.clock
        return self.glow*(.75+.25*sin(t*(5. if self.state in ('think','listen') else 2.4))) if motion(self.ui) else self.glow
    def picture(self,speaking):
        """(clip name, image, frame number, image to blend over it, its strength). Own clips xl-<state>.rua are used when they exist."""
        u=self.ui;now=u.clock;alive=motion(u);name='stella';start=0.
        if alive and not speaking:
            if 0<now-u.nodAt<4.95 and layer('nod').offsets:name='nod';start=u.nodAt
            elif self.state!='idle' and layer('xl-'+self.state).offsets:
                own=layer('xl-'+self.state)       # done and fail are one gesture, played once. The others go round
                if self.state not in ('done','fail') or now-self.since<len(own.offsets)/own.fps:name='xl-'+self.state;start=self.since
        clip=layer(name);im=clip.at(now-start,alive)
        if name!=self.clip:self.old=self.drawn;self.cut=now;self.clip=name
        part=1-(now-self.cut)/FADE if alive and self.old is not None else 0.
        if part<=0:self.old=None;part=0.
        self.drawn=im;return name,im,clip.index,self.old,part

def presence(ui):
    if getattr(ui,'xinglan',None) is None:ui.xinglan=Presence(ui)
    return ui.xinglan
