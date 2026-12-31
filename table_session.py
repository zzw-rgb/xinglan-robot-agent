"""A separate simulation session. No transport to a physical arm."""
import json,re,time,threading
import table_agent as agent
from queue import SimpleQueue
from PyQt5.QtCore import QProcess
from PyQt5.QtWidgets import QInputDialog
import numpy as np
from table_plan import State,compile_all,free
from table_words import simple,actions,dispatch,describe,Clarify,Unparsed,normalize,RECORD,BLOCK
from mission_intent import route

class Layout:
    def __init__(self):self.samples=[];self.stamps=None;self.hint='等待固定视角'
    def collect(self,s,now):
        from candidate import match,tint
        raw=s.selector.raw;w=s.space
        reason,_=w.world.quality(s.m.checks)
        if reason or len(raw)!=2:
            self.samples=[];self.hint=reason or '等待 01、03 的深度';return
        a,b=raw[0],raw[2];stamps=(a[1],b[1])
        if (min(a[0],b[0])<now-.85 or abs(a[1]-b[1])>440 or
            any(abs(t-w.world.frames[i].stamp)>950 for i,t in zip((0,2),stamps))):
            self.samples=[];self.hint='等待同步画面';return
        if self.stamps:
            if any(t<=p for t,p in zip(stamps,self.stamps)):return
            if any(t-p>900 for t,p in zip(stamps,self.stamps)):self.samples=[]
        self.stamps=stamps
        found={}
        for x,y in match(a[2],b[2]):
            c=tint(x[0])
            if not c or c!=tint(y[0]):continue
            pt=(x[1]+y[1])/2
            if c in found or not free(found,c,pt[:2]) or not 35<pt[2]<345:
                self.samples=[];self.hint=c+'杯不唯一或超出虚拟桌面';return
            found[c]=pt[:2]
        if len(found)!=3:self.samples=[];self.hint='缺少'+'、'.join(c+'杯' for c in '红绿蓝' if c not in found);return
        self.samples.append([found[k] for k in '红绿蓝']);self.samples=self.samples[-5:]
        self.hint=f'红绿蓝三杯 · 稳定采样 {len(self.samples)}/5'
        if len(self.samples)<5:return
        center=np.median(self.samples,0)
        if np.linalg.norm(np.asarray(self.samples)-center,axis=2).max()>18:self.hint='布局仍在变化';return
        cups={c:tuple(map(float,p)) for c,p in zip('红绿蓝',center)}
        if all(free(cups,k,v) for k,v in cups.items()):return cups

class Table:
    def __init__(self,s):
        self.context_start=0;self.expected=None;self.s=s;self.u=s.ui;self.opened=False;self.view=None
        self.state=State();self.source='示例布局';self.previous=[];self.steps=[]
        self.phase='待命';self.elapsed=0.;self.index=0;self.speed=1.;self.single=False
        self.results=SimpleQueue();self.token=threading.Event();self.proc=None
        self.text='';self.recording=None;self.record=False;self.replay=False
        self.info='选择下方任务，或直接告诉星澜要怎么摆放。'
        self.log=[];self.pending=None;self.lastPlan=None;self.method='本地规划';self.cost=0.
        self.reset_view()
    @property
    def sight(self):return self.u.multi.sight
    @property
    def active(self):return self.phase in ('导入中','理解中','规划中','待确认','播放中','已暂停')
    @property
    def width(self):return self.state.width
    @property
    def duration(self):return sum(s.duration for s in self.steps)
    @property
    def current(self):return self.steps[self.index] if self.steps and self.index<len(self.steps) else None
    @property
    def played(self):return sum(x.duration for x in self.steps[:self.index])+self.elapsed
    def reset_view(self):self.az=-.62;self.el=.53;self.zoom=1.
    def status(self):
        return dict(simulation_only=True,workspace='虚拟桌面',source=self.source,active=self.active,stage=self.phase,
                    layout=describe(self.state),goal=self.text,step=self.index,total=len(self.steps),
                    result=self.progress(),auto_preview=self.s.autoPreview,selected=self.state.focus)
    def progress(self):
        if self.phase=='导入中':return self.importer.hint
        if self.current and self.phase in ('播放中','已暂停'):
            return f'{self.index+1} / {len(self.steps)}   {self.current.op.title()}   ·   {self.stage}'
        return self.info
    def say(self,msg):
        self.sight.say(msg)
    def note(self,msg):
        self.info=msg;self.log.append(time.strftime('%H:%M:%S')+'   '+msg);self.u.log('虚拟桌面 · '+msg)
    def open(self):
        if self.u.proc:self.u.enterSimulation(self.open);return False
        if self.opened:return True
        s=self.s
        if not self.u.studio:self.say('三维渲染不可用。');return False
        if s.playing or s.paused or s.job or s.proposal or s.flow.active or s.syncPending or s.control.proc:
            self.say('请先停止当前手动预演或任务。');return False
        self.u.pageTo('sky');self.opened=True;s.layout()
        if self.view is None:
            from table_view import TableView
            self.view=TableView(self)
        return True
    def close(self):
        if self.active:self.abort()
        self.pending=None;self.opened=False;self.s.layout()
    def prompt(self):
        if self.phase=='播放中':self.toggle()
        text,ok=QInputDialog.getText(self.u,'仿真预演 · 虚拟桌面','描述目标布局或连续动作',text=self.text or '把三个杯子按蓝红绿从左到右排成一排')
        if ok and text.strip():self.issue(text)
    def issue(self,text):
        self.u.msgs.append(('我',text));self.handle(text)
    def set_auto(self):
        self.s.setAuto(not self.s.autoPreview)
        if self.phase=='待确认' and self.s.autoPreview:self.play()
    def toggle(self):
        if self.phase=='播放中':
            self.phase='已暂停';self.note('已暂停，可以继续，也可以修改任务。')
        elif self.phase in ('待确认','已暂停'):self.play()
        elif not self.active:self.prompt()
    def transport(self,op):
        if op in ('stop','exit','reset'):
            self.pending=None
            if self.active:self.abort()
            if op=='exit':self.s.setAuto(False)
            if op=='reset':self.handle('重置桌面')
        elif op=='pause' and self.phase=='播放中':self.toggle()
        elif op=='resume':self.play()
        elif op.endswith(('slow','fast')):
            self.speed=min(3.,max(.5,self.speed*(.5 if op.endswith('slow') else 2)))
            if op.startswith('resume'):self.play()
    def save(self):self.previous=(self.previous+[(self.state.copy(),self.source)])[-20:]
    def restore(self,state,source):
        self.context_start=len(self.u.msgs);self.state=state;self.source=source;self.steps=[];self.index=0;self.elapsed=0.;self.text=''
        self.phase='待命';self.lastPlan=None;self.pending=None
    def handle(self,text,agent_request=False):
        cmd=dispatch(text);legacy=route(text);s=simple(text)
        if legacy=='exit':self.close();return
        if not self.open():return
        if cmd=='import':self.scan();return
        if cmd=='layout':self.say(describe(self.state));return
        if cmd in ('on','off'):
            if self.s.autoPreview!=(cmd=='on'):self.set_auto()
            return
        if cmd in ('reset','undo'):
            if self.active:self.abort()
            if cmd=='undo':
                if not self.previous:self.say('还没有可撤销的步骤。');return
                self.restore(*self.previous.pop());self.info='已撤销上一步。'
            else:
                self.save();self.restore(State(),'示例布局');self.info='已恢复示例布局。'
            self.say(self.info);return
        if cmd=='replay':
            if self.active:self.say('请先停止当前预演。');return
            if not self.lastPlan:self.say('请先完成一项任务。');return
            self.resume_state=self.state.copy();self.replay=True;self.record=False
            self.steps,self.text,self.cost,self.method=self.lastPlan;self.state=self.steps[0].start.copy()
            self.index=0;self.elapsed=0.;self.phase='待确认';self.play();return
        if cmd=='step':self.play(True);return
        if legacy=='play':self.play();return
        if legacy=='open' or cmd=='table':self.say('已进入虚拟桌面。可以说“交换红杯和蓝杯”。');return
        if legacy=='retry':
            if not self.text:self.say('请先描述任务。');return
            text=self.text
        elif legacy=='choice' or re.fullmatch('[红绿蓝]色?的?[杯子]*',s):
            if self.pending and time.monotonic()<self.pending[0]:
                word=re.search('[红蓝绿]|左边|右边|中间',s)
                if not word:self.say('请说颜色。');return
                raw=self.pending[1];self.pending=None
                text=re.sub('(?:这个|那个|它|杯子|杯)',word[0]+'杯',raw,count=1)
            elif not s.startswith(('改成','换成')):text='锁定'+s
        elif legacy=='unclear':self.say('没有听清动作，请再说一次颜色和动作。');return
        elif legacy=='lock' and self.active:self.say('已有任务，请先暂停或说“改成…”指定新目标。');return
        elif not (agent_request or cmd=='run' or legacy in ('goal','lock')):
            self.say('可以说“按蓝红绿排序”，或切换到相机定位。');return
        if len(text)>220 or re.search(BLOCK+'|不执行|不准|勿动|不要|暂时不|不想|禁止|切勿|物理|实机|硬件|示范一下怎么|并非|没让',simple(text)):self.say('未执行。虚拟桌面只接受明确的仿真动作。');return
        if self.active and self.phase in ('导入中','理解中','规划中'):
            self.abort(False)
        if self.replay:self.abort(False)
        if self.phase=='播放中':self.toggle()
        if s.startswith(('改成','换成','改到','改为')):
            tail=s[2:]
            if not self.active or not self.current:self.say('目前没有可修改的步骤。');return
            if re.fullmatch('[红绿蓝]色?的?(杯子?)?',tail):
                if self.index or len(self.steps)>1:
                    self.say('请完整说明要修改的剩余动作，已完成的步骤会保留。');return
                text=re.sub('[红蓝绿]',tail[0],self.text,1)
            elif re.fullmatch('(?:放到|放在|移到)?[左右中](边|间|区)?',tail):text='把'+self.current.op.cup+'杯放到'+re.sub('^放到|^放在|^移到','',tail)
            else:text=tail
        if s.startswith('追加') and self.current:
            text='追加'+s[2:]
        self.request(text,agent_request)
    def request(self,text,chat=False):
        append=text.startswith('追加') and self.current is not None and self.active
        state=self.current.start.copy() if self.active and self.current else self.state.copy()
        initial=self.steps[-1].end.copy() if append else state.copy()
        self.prefix=[x.op for x in self.steps[self.index:]] if append else []
        self.task=text;self.seed=state;self.initial=initial;self.chat=chat
        self.refs=self.references(text)
        if re.fullmatch('(?:抓取|抓|拿起|拿|夹取|夹起|抓起)(?:一个|一只|个)?杯子?',simple(text)):
            self.pending=(time.monotonic()+45,text);self.say('拿哪一只？请说颜色或位置。');return
        if re.search('它们|他们|她们|这两|那两|这俩|那俩',text) and not re.search('[红绿蓝三3]|全部|所有',text) and len(self.refs)<2:
            self.say('你指哪几只杯子？请说一下颜色。');return
        if self.active:self.abort(False)
        self.pending=None;self.expected=None
        self.text=(self.text+'，' if append else '')+text;self.log=[];self.begin=time.perf_counter()
        self.record=bool(re.search(RECORD,text));self.index=0;self.elapsed=0.;self.steps=[];self.replay=False
        self.attempt=0;self.reply=''
        if self.u.provider=='千跃' and self.u.probe.data.get('vlm'):
            self.ask();return
        self.local_plan()
    def references(self,text):
        turns=[s for role,s in self.u.msgs[self.context_start:] if role=='我']
        if turns and turns[-1]==text:turns.pop()
        for t in reversed(turns[-4:]):
            if re.search('真机|重置|切换到|导入桌面|清空|撤销',t):break
            names=list(dict.fromkeys(re.findall('[红绿蓝]',t)))
            if names:return names
        return []
    def local_plan(self):
        self.method='本地规划'
        t=self.task
        if len(self.refs)==2:t=re.sub('它们|他们|她们|这两只|那两只','杯和'.join(self.refs)+'杯',t)
        try:ops=actions(t,self.initial)
        except Clarify as e:
            self.pending=(time.monotonic()+45,self.task);self.fail(str(e));return
        except ValueError as e:self.fail('千问未连接，本地规划未能完成。'+str(e));return
        self.compile(ops,self.initial)
    def fail(self,msg):
        self.phase='计划未通过';self.note(msg);self.say(msg);self.archive(False)
    def revise(self,why):
        if self.attempt==1 and self.u.provider=='千跃':
            self.note('复核未通过，千问正在重新规划 · '+why);self.ask(why)
        else:self.fail(why)
    def compile(self,ops,goal):
        if not ops and not self.prefix:
            self.phase='已完成';self.state.focus=goal.focus
            self.info=f'虚拟桌面已选中{goal.focus}杯。' if goal.focus and re.search('选|锁定',self.task) else '当前布局已经满足目标。'
            self.say(self.info);return
        ops=self.prefix+ops
        self.phase='规划中';self.started_plan=time.perf_counter()
        self.note(f'检查 {len(ops)} 步动作、关节范围与搬运间隙')
        token=self.token=threading.Event()
        state=self.seed;expected=self.expected=goal if self.attempt else None
        def solve():
            try:
                result=compile_all(state,ops,token.is_set)
                if expected:agent.verify(result[-1].end,expected)
            except InterruptedError:return
            except ValueError as exc:result=str(exc)
            except Exception as exc:result='计算异常 · '+type(exc).__name__
            self.results.put((token,result))
        threading.Thread(target=solve,daemon=True).start()
    def ask(self,why=''):
        from qwen import SSH,BRIDGE
        self.attempt+=1;self.method='千问规划' if not why else '千问重规划'
        try:payload=agent.grounded(self.initial,self.refs,self.source,self.task)
        except ValueError as e:self.fail(str(e));return
        anchors=re.findall('([红蓝绿])(?:色)?(?:的)?(?:杯子?)?(?:来)?(?:当底|做底|作底|为底|垫底|打底|不动|保持原位)',self.task)
        if anchors:payload['固定参照物_不得为它们指定目的地']=anchors
        if why:payload.update(上次未通过的目标=self.reply[:900],复核原因=why)
        data=[dict(role='system',content=agent.PROMPT),dict(role='user',content=json.dumps(payload,ensure_ascii=False))]
        self.phase='理解中';self.deadline=time.monotonic()+12
        self.info=self.method+' · 正在根据当前布局推理目标关系'
        p=self.proc=QProcess(self.u)
        def start():
            p.write(json.dumps(data).encode()+b'\n');p.closeWriteChannel()
        def done(*args):
            if self.proc is not p:return
            self.proc=None;p.deleteLater()
            try:
                self.reply=''.join(json.loads(x[6:])['choices'][0]['delta'].get('content') or '' for x in bytes(p.readAllStandardOutput()).splitlines() if x.startswith(b'data: {'))
                if not self.reply and self.attempt==1:self.attempt=0;self.local_plan();return
                doc=agent.decode(self.reply)
                if doc=={'pass':True} and self.chat:
                    self.phase='待命';self.info='等待任务'
                    if self.u.bot:self.u.askQwen(self.u.bot,self.task,True)
                    return
                if 'ask' in doc or 'reason' in doc:
                    if 'ask' in doc:self.pending=(time.monotonic()+45,self.task)
                    self.phase='待命';self.info=str(next(iter(doc.values())))[:130];self.say(self.info);return
                if anchors and isinstance(doc.get('goals'),list):
                    for group in doc['goals']:
                        if isinstance(group,dict):
                            layout=group.get('layout',group)
                            if isinstance(layout,dict):
                                for c in anchors:layout.pop(c,None)
                    doc['goals']=[g for g in doc['goals'] if g and g!={'layout':{}}]
                ops,goal=agent.solve(self.initial,doc,payload['场景']['zones'])
                for c in anchors:
                    agent.require(not any(op.cup==c and op.kind!='hover' for op in ops),c+'杯必须保持原位。')
                agent.validate_intent(payload['本轮指令'],self.refs,self.initial,goal,doc)
            except (TypeError,ValueError,KeyError,IndexError,RecursionError,OverflowError) as e:
                self.revise(str(e) if type(e)==ValueError else '千问返回的目标格式无效。');return
            self.compile(ops,goal)
        p.started.connect(start);p.finished.connect(done)
        p.errorOccurred.connect(lambda e:done() if e==QProcess.FailedToStart else None)
        p.start(SSH[0],SSH[1:]+[BRIDGE+'chat'])
    def scan(self):
        s=self.sight;m=s.m;w=s.space
        if self.active or s.stage or w.job or m.stopping or m.shared or self.u.recorder.active:
            self.say('请先结束跟踪、录制或当前任务再导入。');return
        self.own_camera=not m.proc;self.own_space=not w.enabled
        s.handle('group_track',((0,1,2) if 1 in m.visible() else (0,2),'塑料杯'),embedded=True)
        if not s.stage or not m.proc:self.say('未能打开相机，已保留虚拟布局。');return
        if self.own_space:m.proc.write(b'P');w.enabled=True
        self.phase='导入中';self.importer=Layout();self.epoch=s.epoch;self.deadline=time.monotonic()+30
    def end_scan(self):
        s=self.sight;m=s.m
        if self.epoch==s.epoch:s.stop()
        if self.own_space and s.space.enabled:
            if m.proc:m.proc.write(b'p')
            s.space.end()
        if self.own_camera and m.proc and not self.u.recorder.active:m.close()
    def play(self,single=False):
        if self.phase not in ('待确认','已暂停'):
            self.say('请先生成路径，或暂停后单步执行。');return
        if self.record and self.phase=='待确认' and not self.u.recorder.active:
            self.u.recorder.start()
            if not self.u.recorder.active:self.say('录制未启动，预演仍在等待。');return
            self.recording=self.u.recorder.startTime
        self.single=single;self.phase='播放中';self.last=time.monotonic();self.stage='准备'
    def end_record(self):
        if self.recording is not None:
            rec=self.u.recorder
            if rec.active and rec.startTime==self.recording:rec.stop()
            self.recording=None
    def archive(self,ok):
        f=self.s.flow
        f.last=dict(id=time.strftime('T%H%M%S'),goal=self.text,complete=ok,simulation_only=True,
            result=self.info,files=[],results=self.log.copy(),revision=0)
        f.history.insert(0,f.last);del f.history[20:];self.u.archive.write(self.u)
    def abort(self,notify=True):
        self.token.set();self.end_record()
        if self.proc:
            p=self.proc;self.proc=None;p.kill();p.deleteLater()
        if self.phase=='导入中':self.end_scan()
        if self.replay:self.state=self.resume_state;self.replay=False
        elif self.current and self.phase in ('播放中','已暂停','待确认'):self.state=self.current.start.copy()
        self.phase='已停止';self.steps=[];self.elapsed=0.;self.index=0;self.pending=None
        self.note('已停止，保留已完成的步骤。')
        if notify:self.say(self.info)
    def tick(self,now):
        if self.phase=='导入中':
            s=self.sight
            if self.epoch!=s.epoch or not s.stage or now>self.deadline:
                hint=self.importer.hint;self.abort(False);self.say('未导入，'+hint+'。原布局保留。');return
            layout=self.importer.collect(s,now)
            if layout:
                self.end_scan();self.save();self.restore(State(cups=layout),'相机快照 '+time.strftime('%H:%M'))
                self.info='已导入三杯的近似平面位置。后续仅操作虚拟副本。';self.say(self.info)
        elif self.phase=='理解中' and now>self.deadline:
            self.abort(False);self.say('千问响应超时，未执行。')
        elif self.phase=='规划中':
            if time.perf_counter()-self.started_plan>12:self.abort(False);self.say('规划超时。');return
            while not self.results.empty():
                token,result=self.results.get()
                if token is not self.token:continue
                if isinstance(result,str):
                    self.revise(result);return
                self.steps=result;self.phase='待确认';self.stage='准备'
                self.cost=time.perf_counter()-self.begin
                self.note(f'{self.method} {self.cost:.2f} 秒 · {len(result)} 步 · 全部通过仿真检查')
                if self.s.autoPreview:self.play()
                else:self.say(f'虚拟桌面已规划 {len(result)} 步，预计 {self.duration/self.speed:.1f} 秒。说“确认预演”即可开始。')
                return
        elif self.phase=='播放中':
            step=self.current
            self.elapsed=min(step.duration,self.elapsed+min(.12,max(0.,now-self.last))*self.speed);self.last=now
            self.state,self.stage=step.sample(self.elapsed)
            if self.elapsed<step.duration:return
            if not self.replay:
                self.previous=(self.previous+[(step.start.copy(),self.source)])[-20:]
                self.note(f'{self.index+1}   {step.op.title()} · 模型路径最大偏差 {step.error:.2f} mm')
            self.index+=1;self.elapsed=0.
            if not self.current:
                self.end_record();self.phase='已完成'
                if self.replay:
                    self.replay=False;self.state=self.resume_state;self.info='回放结束，当前布局未改变。';return
                if self.expected:
                    try:agent.verify(self.state,self.expected)
                    except ValueError as e:self.fail(str(e));return
                self.lastPlan=(self.steps,self.text,self.cost,self.method)
                self.note(f'{self.method} · 仿真完成 {len(self.steps)} 步，已复核落点。')
                self.say(self.info+describe(self.state));self.archive(True)
            elif self.single:self.phase='已暂停';self.stage='等待下一步'
            else:self.stage='准备'
