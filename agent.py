"""星澜 at work: a wish in words -> an end state -> tool calls -> what the cameras say now -> until it holds.

The model decides, tools.py computes and refuses, the program compares the scene with the wished
end state. There is no recipe for any task here. Qt-free, the owner calls tick() and passes events.
"""
import json,re
import numpy as np
from tools import Refuse,TABLE,HAND

TURNS=18      # model decisions per task
CLEAR=2.2     # s at most to let the cameras confirm what the next move relies on
PEEK=1.6      # s for camera 02 to look at what the fingers are about to go around, at most
LINE=2.6      # s to compare the carried object with the one below, at most
SETTLE=4.     # s to wait for the cameras after something was put down

RULES="""你是星澜，控制着一台真实的机械臂 FR3。你没有任何现成技能，只能用下面几个基本工具，自己拆解任务、看结果、修正。
单位 mm。X 右为正（左边 100 就是 dx=-100），Y 前为正，Z 上为正。位置都指夹爪指尖，桌面 Z={table}。夹爪朝下，两指沿 Y 方向开合，不能旋转。
工具：
move_to(name, at) 走到某个物体处，坐标和高度由工具计算。at 取 above：到它正上方；body：张开夹爪并下到它身上可以夹的高度；on_top：让手里物体的底部正好落在它的顶面。
move_place(place) 把手里的物体移到桌面某处，底部正好落到桌面，还没松开。place 写“目标位置”就是目标状态里手里这个物体该在的地方，写“空位”是程序挑的空地，用来腾地方和中转，坐标都由程序填；只有别的地方才写 {{"x":,"y":}}。手里没有物体时只是移到那里的上方。要放到别的物体上用 on_top，不用这个。
nudge(dx, dy, dz) 从现在的位置直线挪一点。
grip(mode) hold 按测到的宽度轻轻夹住指尖处的物体，open 松开，也可以给一个毫米数。松开前先用 on_top 或 move_place 把物体放到底。
look(name, english) 现场列表里没有要找的物体时，按名称去找，english 是它的英文名。
工具会自己抬高、绕开途中物体、再垂直下降。state.objects 是相机持续更新的现场，on 表示它在谁上面。
杯子是倒扣的，上小下大，可以套在另一个杯子上。被套住的杯子要先拿走上面的才能夹。手里一次只能拿一个。state.free_spot 是现在可用的桌面空位，目标位置被占时先用它中转。桌面上两个物体中心至少相距 80。
程序会按现场核对目标，全部达成时自动结束，你不用宣布完成。某一步没达到预期时，后面的动作会自动取消，等你重新决定。被拒绝时按原因里的数修正，不要重复同一个动作。
输出单行紧凑 JSON：next 用几个字写这一批要达成什么，actions 是接下来依次执行的动作，plan 是这些动作做完之后还剩的步骤，completed 已完成条数。"""

AIM="""把用户对桌面物体的要求改写成最终状态，不写过程。
say 用一句中文复述你理解的结果，把涉及的每个物体都说到。叠放时按从下到上的顺序说全。
targets 逐个列出 say 里提到、需要满足条件的物体，每个只写一次，不能漏掉中间的。on 是它最后直接放在谁上面：桌面、另一个物体，或“手里”（只要求抓起来、拿着时）。摞起来时，每个物体的 on 是紧挨着它下面的那一个，最底下的写桌面。
place 是它最后在桌面的位置，两种写法：{{"of":物体,"dx":,"dy":}} 是离某物体的距离，后面 10 厘米就是 dx=0, dy=-100，只有要占用该物体任务开始时的位置时 dx dy 才都写 0，of 写它自己表示从它原处挪动这么多；{{"x":,"y":}} 是坐标。没有要求位置、放在别的物体上或拿在手里时为 null。只是要放到桌上、位置不限时，用 free_spot 的坐标。
单位 mm，X 右为正（左边 100 是 dx=-100），Y 前为正（后面 100 是 dy=-100）。工作范围 X {x0} 到 {x1}，Y {y0} 到 {y1}。排成一排时直接给每个物体写坐标，间隔至少 100。两个物体的目标不能互相矛盾，也不能同时互相以对方现在的位置为准。
missing 列出要求里提到、但现场没有的物体，name 是中文名，english 是英文名。都在现场时为空列表。
要求不是摆放、抓取物体，或者你做不到（比如要转动手腕、倒水），targets 写空列表，say 直接说明原因。"""

def obj(**k):return dict(type='object',properties=k,required=list(k),additionalProperties=False)
NUM=dict(type='number')
def tool(kind,/,**k):return obj(tool=dict(const=kind),**k)
def places(names,past=0):
    n=dict(enum=names);return dict(anyOf=[obj(of=n,dx=NUM,dy=NUM),obj(x=NUM,y=NUM)]+([obj(of=n,before=dict(enum=list(range(1,past+1))))] if past else []))
def goal_schema(names,past=0):
    return obj(say=dict(type='string',maxLength=90),
               missing=dict(type='array',maxItems=2,items=obj(name=dict(type='string',maxLength=12),english=dict(type='string',pattern='^[a-z][a-z ]{1,30}$'))),
               targets=dict(type='array',maxItems=max(1,min(8,len(names))),items=obj(object=dict(enum=names),on=dict(enum=[TABLE,HAND,*names]),
                                                                                      place=dict(anyOf=[places(names,past),dict(type='null')]))))
def step_schema(names):
    n=dict(enum=names)
    acts=[tool('move_to',name=n,at=dict(enum=['above','body','on_top'])),tool('move_place',place=dict(anyOf=[dict(enum=['目标位置','空位']),obj(x=NUM,y=NUM)])),
          tool('nudge',dx=NUM,dy=NUM,dz=NUM),tool('grip',mode=dict(anyOf=[dict(enum=['hold','open']),NUM])),
          tool('look',name=dict(type='string',maxLength=12),english=dict(type='string',pattern='^[a-z][a-z ]{1,30}$'))]
    return obj(next=dict(type='string',maxLength=24),actions=dict(type='array',minItems=1,maxItems=6,items=dict(anyOf=acts)),
               plan=dict(type='array',maxItems=9,items=dict(type='string',maxLength=40)),completed=dict(type='integer'))

def ready_actions(text):
    """Complete action objects inside a reply that is still being written."""
    i=text.find('"actions"');i=text.find('[',i) if i>=0 else -1
    if i<0:return []
    out=[];d=json.JSONDecoder();i+=1
    while True:
        while i<len(text) and text[i] in ' ,\n':i+=1
        if i>=len(text) or text[i]!='{':return out
        try:a,i=d.raw_decode(text,i)
        except ValueError:return out
        out.append(a)

def contradiction(goal):
    """Reason why an end state cannot exist, else ''."""
    seen={}
    for g in goal:
        if g['object'] in seen:return g['object']+'写了两次'
        seen[g['object']]=g
        if g['on']==g['object']:return g['object']+'不能放在自己上面'
    for g in goal:
        at=g['on'];n=0
        while at in seen and n<9:at=seen[at]['on'];n+=1
        if n>=9:return '物体互相放在对方上面'
        p=g.get('place') or {};o=(seen.get(p.get('of'),{}).get('place') or {})
        if p.get('of') not in (None,g['object']) and o.get('of')==g['object'] and any((p['dx'],p['dy'],o['dx'],o['dy'])) :
            return '两个物体互相以对方的位置为准'
    for a in goal:
        for b in goal:
            if a is not b and a['on']==b['on'] not in (TABLE,HAND):return f'{a["object"]}和{b["object"]}不能同时放在{a["on"]}上，要一个叠一个'
    if sum(g['on']==HAND for g in goal)>1:return '手里一次只能拿一个'
    return ''

def show(a):
    """A tool call as people read it."""
    t=a.get('tool')
    if t=='move_to':return a['name']+{'above':'上方','body':'杯身' if '杯' in a['name'] else '身上','on_top':'顶上'}[a['at']]
    if t=='move_place':return a['place'] if isinstance(a['place'],str) else f'桌面 ({a["place"]["x"]:.0f}, {a["place"]["y"]:.0f})'
    if t=='grip':return {'hold':'夹住','open':'松开'}.get(a['mode'],f'夹爪 {a["mode"]} mm')
    if t=='nudge':return f'挪 {a["dx"]:.0f}, {a["dy"]:.0f}, {a["dz"]:.0f}'
    return '找'+a.get('name','')

class Agent:
    """brain.ask(messages, schema, on_text, on_end, max) -> id, brain.cancel(id).
    arm.do(steps, cb) with cb(ok, report), arm.stop(cb), arm.end(). say(text) speaks, note(text) shows."""
    def __init__(self,tools,brain,arm,say,note=lambda t:None,search=lambda name,english:None,ended=lambda ok,msg:None,began=lambda text:None):
        self.tools=tools;self.brain=brain;self.arm=arm;self.say=say;self.note=note;self.search=search;self.ended=ended;self.began=began
        self.phase='';self.text='';self.goal=[];self.wish='';self.missing=[];self.later=[];self.past=[];self.offer='';self.now=0.;self.reset()
        self.times=dict(first=[],full=[]);self.halted=None
    def reset(self):
        self.peeked=None;self.before=[];self.trace=[]           # [words, True / False / None while running]
        self.job=None;self.hist=[];self.plan=[];self.completed=0;self.turn=0;self.batch='';self.queue=[];self.wait=0.;self.toward=None;self.lining=False;self.seen=0;self.raw=''
        self.acting=self.aimed=self.after=None;self.written=True;self.cut=False;self.left=[];self.since=0.;self.fails=0;self.tries=0;self.sleep=0.;self.token=object()
    @property
    def active(self):return bool(self.phase)
    # Requests
    def start(self,text,now,keep=False):
        if self.job is not None:self.brain.cancel(self.job)
        self.reset();self.text=text;self.offer='';self.now=self.since=now;self.goal=self.tools.goal=[];self.wish='';self.phase='看现场'
        self.keep=keep;self.looked=self.doubted=False;self.began(text);self.note('正在看桌上有什么')
    def hear(self,text,now):
        """The person says something while a task runs."""
        s=re.sub(r'^(?:星澜|千跃)?[，, ]*','',text.strip())
        m=re.match(r'(?:等(?:一下|会儿)?再?|然后再?|接着再?|之后再?|做完(?:后|以后|了)?再?|最后再?)[，, ]*(.+)',s)
        if m:self.later.append(m[1]);self.say('好，这件事做完接着做。');return
        old=self.text;self.interrupt(lambda:self.start(f'{old}。做到一半用户改口：{s}',self.now,True));self.say('好，改过来。')
    def interrupt(self,then):
        """Drop everything planned. The arm stops first when it is moving."""
        if self.job is not None:self.brain.cancel(self.job);self.job=None
        self.queue=[];self.wait=0.;self.lining=False;self.written=True;self.phase='停下'
        if self.acting is not None and self.acting['tool']=='grip':self.after=then;return      # under a second, and then it is known what is held
        moving=self.acting is not None;self.token=object();self.acting=None
        self.arm.stop(then) if moving else then()
    def leave(self,then):
        """Something else takes over the arm."""
        if self.job is not None:self.brain.cancel(self.job);self.job=None
        self.halted=self.acting;self.token=object();self.queue=[];self.wait=0.;self.lining=False;self.acting=None;self.written=True;self.later=[];self.phase='停下'
        def gone():self.phase='';then()
        self.arm.stop(gone)
    def stop(self,msg='已停止。'):
        if not self.active:return
        if self.job is not None:self.brain.cancel(self.job)
        self.later=[];self.halted=self.acting;self.token=object();self.finish(False,msg)
    def finish(self,ok,msg):
        if self.text:self.past=(self.past+[dict(要求=self.text,结果='做到了' if ok else '没做完',开始前=self.before)])[-3:]
        self.job=None;self.queue=[];self.wait=0.;self.acting=None;self.phase='';self.token=object();self.arm.end();self.ended(ok,msg)
        if ok and self.later:self.start(self.later.pop(0),self.now)
    # The clock
    def tick(self,now):
        self.now=now
        if not self.active:return
        t=self.tools;b=t.board
        if self.phase=='看现场':
            quiet=b.things and not b.new and now-self.since>.6
            if quiet or b.things and now-self.since>6:
                if not self.keep or not t.start:t.begin();self.before=[{k:o[k] for k in ('name','x','y','on')} for o in t.state()['objects']]
                self.keep=False;self.aim();return
            if now-self.since>40:self.finish(False,'没有看清桌上的东西，这次没有动。请检查 01 和 03 的画面。')
            return
        if self.phase=='找东西':
            names=[m['name'] for m in self.missing];found=[n for n in names if any(n in k or k in n for k in t.names)]
            if len(found)==len(names):t.begin();self.aim()
            elif now-self.since>12:self.finish(False,'没有看到'+'、'.join(n for n in names if n not in found)+'，这次没有动。')
            return
        lost=t.slipped()
        if self.wait and (self.now>=self.wait or not self.unsure()) and not lost:self.step()
        if lost and self.phase in ('动手','想','核对'):
            self.hist.append(lost);self.note(lost.split('：')[0]);self.interrupt(self.think);return
        if self.acting is not None and self.aimed:
            o=b.things.get(self.aimed[0])
            if o is not None and not o.guess and np.linalg.norm(o.xy-self.aimed[1])>30:
                self.hist.append(f'{o.name}在途中被挪动了，已停下，按新位置重新来');self.note(o.name+'被挪动了')
                self.interrupt(self.think);return
        if self.phase=='核对':self.settle()
        elif self.phase=='再想' and now>=self.sleep:self.think()
    # Wish -> end state
    def aim(self,extra=''):
        t=self.tools;self.phase='定目标';self.note('正在想最后要变成什么样');lo,hi=t.low,t.high;token=self.token
        system=AIM.format(x0=round(lo[0]),x1=round(hi[0]),y0=round(lo[1]),y1=round(hi[1]))
        user=f'要求：{self.text}\n现场：{json.dumps(t.state(),ensure_ascii=False)}\n任务开始时的位置：{json.dumps({k:[round(float(c)) for c in v] for k,v in t.start.items()},ensure_ascii=False)}'+(f'\n之前做过的事，由早到晚：{json.dumps([dict(序号=i,要求=q["要求"],结果=q["结果"],开始前={o["name"]:"在"+o["on"]+("" if o["on"]==TABLE else "上") for o in q["开始前"]}) for i,q in enumerate(self.past,1)],ensure_ascii=False)}\n要求里说“放回去”“恢复”“再来一次”“刚才”时才用到它。place 可以写 {{"of":物体,"before":序号}}，表示那件事开始前该物体所在的位置，坐标由程序填，不要自己写坐标。放回去就是每个动过的物体 of 写自己；全部恢复原样用序号 1。当时叠在别的物体上的，on 写那个物体。' if self.past else '')+extra
        parts=[]
        def end(error):
            if token is not self.token:return
            self.job=None
            try:
                if error:raise ValueError(error)
                d=json.loads(''.join(parts));self.wish=d['say'].strip().rstrip('。');goal=self.recall([dict(g,place=g['place'] if g['on']==TABLE else None) for g in d['targets']])
            except (ValueError,KeyError,TypeError):
                self.again(lambda:self.aim(extra),'千问没有回应，这次没有动。');return
            if d['missing'] and not self.looked:
                self.looked=True;self.missing=d['missing'];self.since=self.now;self.phase='找东西'
                self.note('在找'+'、'.join(m['name'] for m in self.missing))
                for m in self.missing:self.search(m['name'],m['english'])
                return
            why=contradiction(goal) or t.crowded(goal)
            # Doubts are raised once. The model may insist.
            if not why and goal and not self.doubted:
                out=[n for n in t.names if n not in [g['object'] for g in goal]]
                used=json.dumps(goal,ensure_ascii=False)+''.join(g['on'] for g in goal);idle=[n for n in t.names if n[:1] in '红绿蓝' and n[:1] in self.text and n not in used and '用户改口' not in self.text]
                own=[g['object'] for g in goal if (g.get('place') or {}).get('of')==g['object'] and (g['place']['dx'] or g['place']['dy']) and any(n[:1] in '红绿蓝' and n[:1] in self.text for n in t.names if n!=g['object'])]
                if out and re.search('都|全部|所有|每个|[两三四五六]个|分开|拆',self.text):doubt='没有写'+'、'.join(out)+'。要求涉及它时必须补上，确实无关就保持原样'
                elif idle:doubt='要求里提到了'+'、'.join(idle)+'，但 targets 里完全没有用到。它如果是参照物，place 的 of 要写它；确实无关就保持原样'
                elif own:doubt='、'.join(own)+'的位置写成了相对它自己的偏移，而要求里还提到了别的物体。要放到另一个物体原来的位置，of 直接写那个物体，dx 和 dy 都写 0，不要自己算差值；确实是让它自己挪一段就保持原样'
                elif not t.left(goal):doubt='按这个 targets 现场已经全部满足，一步都不用动。用户要求的是改变，请检查位置是不是写成了物体现在的位置；确实已经满足就保持原样'
                else:doubt=''
                if doubt:self.doubted=True;self.aim(f'\n你上次写的 targets：{json.dumps(goal,ensure_ascii=False)}。疑问：{doubt}。');return
            if why and self.tries<3:
                self.tries+=1;self.aim(f'\n你上次写的 targets 有问题：{why}。上次的内容：{json.dumps(goal,ensure_ascii=False)}');return
            m=re.search('被(.+?)占着，而',why)
            if m:
                self.finish(False,f'{self.wish}，但是那个位置被{m[1]}占着。要我先把{m[1]}挪开吗？');self.offer=f'{self.text}。可以先把{m[1]}挪到旁边的空位，腾出地方。';return
            if why or not goal:self.finish(False,(self.wish or '这个要求我现在做不到')+('' if not why else '，但是'+why)+'。这次没有动。');return
            self.goal=t.goal=goal;self.tries=0;self.left=t.left(goal)
            if not self.left:self.finish(True,'现在已经是这样了：'+self.wish+'。');return
            self.say(self.wish+'。');self.think()
        self.job=self.brain.ask([dict(role='system',content=system),dict(role='user',content=user)],goal_schema(t.names,len(self.past)),parts.append,end,420)
    def recall(self,goal):
        """Places from an earlier task become numbers here, the model never copies them."""
        for g in goal:
            p=g['place']
            if p and 'before' in p:
                o={o['name']:o for o in self.past[p['before']-1]['开始前']}[p['of']]
                g['place']=dict(x=float(o['x']),y=float(o['y']))
                if p['of']==g['object'] and o['on']!=TABLE and o['on'] in self.tools.names:g.update(on=o['on'],place=None)
        return goal
    def again(self,fn,msg):
        self.tries+=1
        if self.tries>3:self.finish(False,msg);return
        fn()
    # Scene -> next few actions
    def think(self):
        t=self.tools
        if self.turn>=TURNS or self.fails>=5:
            self.finish(False,'试了几次还没做到，先停在这里。还差：'+'；'.join(self.left or ['无法确认'])+'。');return
        self.turn+=1;self.phase='想';self.raw='';self.seen=0;self.queue=[];self.written=False;self.cut=False;self.acting=None;token=self.token=object()
        self.left=t.left(self.goal);begun=self.clock()
        ledger=json.dumps(dict(plan=self.plan,completed=self.completed),ensure_ascii=False) if self.plan else '无'
        user=(f'目标：{self.text}\n目标状态：{self.wish}\n剩余步骤：{ledger}\n最近动作和结果：\n'+('\n'.join(self.hist[-12:]) or '无')
              +'\n还差（程序按现场核对）：\n'+('\n'.join(self.left) or '全部达成，只需松开手里的物体')
              +(f'\n目标位置都被占着，要先把其中一个物体放到“空位”腾地方' if t.stuck else '')
              +('\n已经到位，不要再动：'+'、'.join(t.met) if t.met else '')+'\nstate：'+json.dumps(t.state(),ensure_ascii=False))
        def text(piece):
            if token is not self.token:return
            self.raw+=piece;acts=ready_actions(self.raw)
            if len(acts)>self.seen:
                if not self.seen:
                    self.times['first'].append(self.clock()-begun)
                    m=re.search(r'"next"\s*:\s*"([^"]*)"',self.raw);self.batch=m[1] if m else '';self.phase='动手';self.note(self.batch)
                if not self.cut:self.queue+=acts[self.seen:]
                self.seen=len(acts);self.step()
        def end(error):
            if token is not self.token:return
            self.job=None;self.written=True;self.times['full'].append(self.clock()-begun)
            try:d=json.loads(self.raw);self.plan=d['plan'];self.completed=d['completed']
            except (ValueError,KeyError,TypeError):
                if not self.seen:self.phase='再想';self.sleep=self.now+.5;self.fails+=1;return
            self.step()
        self.job=self.brain.ask([dict(role='system',content=RULES.format(table=round(t.board.table()))),dict(role='user',content=user)],step_schema(t.names),text,end,700)
    @staticmethod
    def clock():
        import time
        return time.monotonic()
    def step(self):
        """Runs the next queued action once the arm is free."""
        if self.acting is not None:return
        if not self.queue:
            if self.written:self.phase='核对';self.since=self.now
            return
        t=self.tools;h=t.hand
        if self.wait and self.now<self.wait and self.unsure():return
        waited=self.wait and self.toward is not None;looked=self.lining=='02';self.wait=0.;self.toward=None;self.lining=False
        if looked:self.saw(t.unseen_below())
        a=self.queue.pop(0);token=self.token
        try:
            steps=t.plan(a)
            if h and not h['sure'] and not h.get('up') and steps and a['tool'] in ('move_place','move_to') and np.linalg.norm(np.array(steps[-1][1:3])-h['xy'])<115:
                # Coming down beside the place it came from would hit the object if it was never lifted.
                h['up']=True;self.queue.insert(0,a);self.raise_first();return
            over=t.hover(a) if steps and h else []
            if over:
                # Stop above it and let the cameras compare the two, then come down.
                self.queue.insert(0,a);self.compare(over);return
            if steps and a['tool'] in ('move_to','move_place') and not waited and t.unclear(a,steps[-1][1:3]):
                self.queue.insert(0,a);self.toward=(a,steps[-1][1:3]);self.wait=self.now+CLEAR;return
            down=t.look_down(a,steps) if steps and not h and self.peeked is not a else []
            if down:
                # Once per action, whatever comes of it.
                self.peeked=a;self.queue.insert(0,a);self.compare(down,a['name']);return
        except (Refuse,KeyError,TypeError,ValueError) as exc:
            why=str(exc) if isinstance(exc,Refuse) else '拒绝：参数无效'
            self.result(a,why,False);return
        if a['tool']=='look':
            self.search(a['name'],a['english']);self.result(a,'正在找，下一次 state 里会更新',False);return
        if not steps:self.result(a,'到位' if a['tool']!='grip' else '夹爪已经张开',True);return
        o=self.tools.board.things.get(a.get('name')) if a.get('at') in ('body','on_top') else None
        self.aimed=(o.name,o.xy.copy()) if o is not None else None
        self.acting=a;self.note(show(a));self.trace.append([show(a),None])
        def done(ok,report):
            if token is not self.token:return
            self.acting=None
            if ok:text,good=self.tools.done(a,report,self.now)
            else:
                if 'xyz' in report:self.tools.moved([report['xyz'][0],report['xyz'][1],report['xyz'][2]-60.],self.now);self.tools.width=float(report['width_mm'])
                text,good='拒绝：控制器没有执行，'+(report.get('reason') or '原因未知'),False
            if self.after:
                fn,self.after=self.after,None;self.token=object();fn();return
            self.result(a,text,good)
        self.arm.do(steps,done)
    def unsure(self):
        t=self.tools
        if self.lining:return not (t.looked() if self.lining=='02' else t.compare())
        return t.unclear(*self.toward) if self.toward else t.doubtful()
    def saw(self,missed):
        t=self.tools
        if missed:self.note('02 没看清，按 01 和 03 的位置抓')
        elif t.fixes:
            name,d,used=t.fixes[-1];self.note(f'02 近看{name}，修正 {np.linalg.norm(d[:2]):.0f} 毫米' if used else f'02 和 01、03 差了 {np.linalg.norm(d):.0f} 毫米，这次不用 02')
    def compare(self,steps,name=''):
        """To the place above, then a look at what hangs in the hand and what stands below. With a name nothing hangs
        there yet and camera 02 looks at that object."""
        t=self.tools;token=self.token;self.aimed=None;self.note('02 近看一眼' if name else '对准一下')
        def done(ok,report):
            if token is not self.token:return
            self.acting=None
            if 'xyz' in report:t.moved([report['xyz'][0],report['xyz'][1],report['xyz'][2]-60.],self.now)
            if self.after:
                fn,self.after=self.after,None;self.token=object();fn();return
            if ok and name:
                if 'width_mm' in report:t.width=float(report['width_mm'])
                if name in t.names:t.stare(name,self.now);self.lining='02';self.wait=self.now+PEEK
            elif ok:self.lining=True;self.wait=self.now+LINE
            self.step()
        self.acting=dict(tool='compare');self.arm.do(steps,done)
    def raise_first(self):
        """Straight up, then let the cameras tell whether the object came along."""
        t=self.tools;token=self.token;self.aimed=None
        def done(ok,report):
            if token is not self.token:return
            self.acting=None;t.moved([report['xyz'][0],report['xyz'][1],report['xyz'][2]-60.],self.now)
            if self.after:
                fn,self.after=self.after,None;self.token=object();fn();return
            if ok:self.wait=self.now+1.8
            self.step()
        self.acting=dict(tool='raise');self.arm.do([['to',*(round(float(v),2) for v in (*t.tip[:2],min(t.high[2]-1.,t.hand['z']+80+60)))]],done)
    def result(self,a,text,good):
        self.hist.append(a['tool']+json.dumps({k:v for k,v in a.items() if k!='tool'},ensure_ascii=False)+'→'+text)
        if self.trace and self.trace[-1][1] is None:self.trace[-1][1]=good
        else:self.trace.append([show(a),good])
        if good:self.fails=0
        else:
            self.fails+=1;self.queue=[];self.cut=True;self.note(text.split('。')[0])
            if self.job is not None and self.seen:
                self.brain.cancel(self.job);self.job=None;self.written=True;self.token=object()
        self.step()
    def settle(self):
        """After a batch: compare the scene with the wish, wait for the cameras only when it matters."""
        t=self.tools;self.left=t.left(self.goal);h=t.hand
        carrying=h and any(g['object']==h['name'] and g['on']==HAND for g in self.goal)
        waiting=self.now-self.since<SETTLE
        if self.left and carrying and len(self.left)==1 and '相机确认' in self.left[0]:
            if h.get('left') and waiting:return
            if h.get('left'):self.finish(True,f'{h["name"]}已经夹着抬起来了，但相机没看清，请看一下现场。');return
            self.lift();return
        if self.left or h and not carrying:self.think();return
        away=t.retreat() if not h else []
        if away:
            token=self.token;self.phase='收手'
            def done(ok,report):
                if token is not self.token:return
                if ok:t.moved([report['xyz'][0],report['xyz'][1],report['xyz'][2]-60.],self.now)
                self.acting=None;self.phase='核对';self.since=self.now
                if not ok:self.finish(True,self.wish+'，已经做好，但手没能抬开。')
            self.acting=dict(tool='retreat');self.arm.do(away,done);return
        blind=t.unseen(self.goal,self.now)
        if blind and waiting:return
        self.finish(True,self.wish+('，做好了，'+'、'.join(blind)+'被挡住没看清，请看一下。' if blind else '，做好了。'))
    def lift(self):
        """A held object is only sure once the cameras saw it leave the table."""
        t=self.tools;h=t.hand;token=self.token;self.phase='收手'
        z=min(t.high[2]-61.,h['z']+100);steps=[['to',round(float(t.tip[0]),2),round(float(t.tip[1]),2),round(float(z+60),2)]]
        def done(ok,report):
            if token is not self.token:return
            self.acting=None
            if ok:t.moved([report['xyz'][0],report['xyz'][1],report['xyz'][2]-60.],self.now)
            if not h.get('left'):h['left']=self.now
            self.phase='核对';self.since=self.now
        self.acting=dict(tool='lift');self.arm.do(steps,done)
