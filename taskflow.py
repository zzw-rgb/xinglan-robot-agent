"""Qt-owned task state. No robot commands. Only live-to-twin snapshots, never the reverse."""
import json, time, math, uuid
import numpy as np
import preview_plan as motion
from task_spec import parse, revising, expand_step

def sample(track,elapsed):
    period=track.times[-1]
    phase=elapsed%period
    if elapsed and phase<1e-7:phase=period
    i=max(0,min(len(track.path)-2,int(np.searchsorted(track.times,phase,side='right'))-1))
    a=(phase-track.times[i])/(track.times[i+1]-track.times[i])
    def at(rows):return rows[i]*(1-a)+rows[i+1]*a
    return at(track.path),at(track.qs)

def compile_tracks(seed,q,start,items,home):
    """Preflight all legs, including a return to the original task pose. Yield to Qt."""
    from skydive import tip
    output=[]
    for i,step in enumerate(items+([None] if home is not None else [])):
        returning=step is None
        polygon=step if not returning and step.get('mode')=='polygon' else None
        if polygon:step=expand_step(step)
        if returning:
            if np.allclose(start,home,rtol=0,atol=.0001):break
            step=dict(tool='preview',points=[home.tolist()],seconds=1.6)
        args=motion.request(json.dumps(step),start,tip(q)[:3,3]*1000,absolute=returning)
        if not math.isfinite(args[2]) and (i+1<len(items) or home is not None):
            raise ValueError('连续运动后还有步骤，请为连续运动指定时长。')
        track=yield from motion.build(seed,q,*args)
        if track.boundary and i+1<len(items):
            raise ValueError('持续移动会到达边界，无法按计划继续。')
        if returning:track.label='返回任务起点'
        elif polygon:
            n=polygon['vertices'];jump=polygon.get('skip',1)
            shape=f'正{n}边形' if jump in (1,n-1) else f'{n}角星'
            track.label=f"{polygon.get('plane','XY')} {shape}  Ø{polygon.get('diameter',80):g} mm"
        elif step.get('mode','path')=='path' and len(step['points'])==1:
            delta=track.path[-1]-start
            axes=np.flatnonzero(abs(delta)>.0001)
            if len(axes)==1:
                j=axes[0]
                if j==6:track.label=f'夹爪至 {track.path[-1,6]:g} mm'
                elif j<3:track.label=('XYZ'[j]+f' {delta[j]:+g} mm')
                else:track.label=('R'+'xyz'[j-3]+f' {delta[j]:+g}°')
        if home is not None and i==len(items)-1 and len(step.get('points',[]))==1 and np.allclose(track.path[-1],home) and not np.allclose(start,home):
            track.label='返回任务起点'
        end=sample(track,track.total) if math.isfinite(track.total) else None
        output.append((track,end))
        if end is not None:start,q=end
    return output

class TaskFlow:
    def __init__(self,sky):
        self.s=sky
        self.u=sky.ui
        self.phase=''
        self.last={}
        self.history=[]
        self.panel=None
        self.owned=None
        self.tracks=[]
        self.trace=[]
        self.index=0
        self.revision=0

    @property
    def active(self):return bool(self.phase)

    def status(self):
        if not self.active:return self.last
        return dict(id=self.id,revision=self.revision,goal=self.goal,stage=self.phase,
                    step=self.index+1,total=len(self.tracks) or len(self.items),
                    current=self.items[self.index] if self.index<len(self.items) else 'return',
                    results=self.trace[-4:],simulation_only=True)

    def line(self):
        if not self.active:return ''
        if self.phase in ('预演中','已暂停'):
            track=self.tracks[self.index][0]
            return f'{self.phase}   {self.index+1} / {len(self.tracks)}    ·    {track.label}'
        return self.phase+'    ·    仅仿真'

    def note(self,text):
        self.trace.append(time.strftime('%H:%M:%S')+'   '+text)
        self.u.log(f'任务 {self.id}.{self.revision}   '+text)

    def editing(self,text):
        if self.phase=='预演中' and revising(text):
            motion.pause(self.s)
            self.phase='已暂停'
            self.s.info='修改中，旧轨迹已暂停。'

    def submit(self,raw,text):
        s=self.s
        try:
            items,flags=parse(raw,text)
        except (ValueError,TypeError,OverflowError,RecursionError) as exc:
            self.u.msgs.append(('星澜',str(exc) if type(exc)==ValueError and str(exc) else '无效的仿真计划，未播放。'))
            return
        if s.proposal or s.control.proc:
            self.u.notify('请先结束当前操作。');return
        if self.active and self.phase=='保存录像':
            self.u.notify('上一段录像正在保存，请稍后再提交。');return
        if self.active:
            if self.phase not in ('已暂停','预演中') or flags['sync'] or flags['record']:
                self.u.msgs.append(('星澜','请先取消当前任务，再提交新的同步或录制任务。'));return
            if len(items+self.items[self.index+1:])>12:
                self.u.notify('修改后超过 12 步，请拆分任务。');return
            if s.playing:motion.pause(s)
            self.revision+=1
            self.note('已修改当前动作，保留起点与剩余步骤。')
            self.items=items+self.items[self.index+1:]  # keep remaining stages
            self.flags['back']|=flags['back']
            self.goal=(self.goal+' → '+text)[-450:]
        else:
            if flags['record'] and self.u.recorder.sinks:
                self.u.msgs.append(('星澜','已有录像正在录制或保存。为保留它，这次任务未启动。'));return
            s.stopPreview(keep=True)
            self.goal=text[:450]
            self.id=uuid.uuid4().hex[:6]
            self.trace=[]
            self.flags=flags
            self.items=items
            self.revision=1
            self.note('开始仿真任务')
            self.home=None
            self.paths=[]
            self.owned=None
        self.index=0
        self.tracks=[]
        s.track=None;s.paused=s.playing=False
        if self.flags['sync'] and self.home is None:
            self.phase='等待只读姿态'
            s.sync(task=True)
        else:self.prepare()

    def prepare(self):
        s=self.s
        if self.home is None:
            if not s.started and self.u.fresh('J'):
                s.seed=np.array(self.u.q,dtype=float).copy()
                s.q=s.seed.copy();s.source='实测快照  '+time.strftime('%H:%M:%S')
            self.home=s.pose.copy()
        s.started=True
        self.phase='校验整条路径'
        self.limit=time.monotonic()+25
        s.info='正在计算各段轨迹…'
        self.gen=compile_tracks(s.seed.copy(),s.q.copy(),s.pose.copy(),self.items,self.home if self.flags['back'] else None)

    def checked(self):
        s=self.s
        seq=[]
        if self.flags['record']:seq.append('录制' if not self.owned else '继续录制')
        seq.extend(t.label for t,_ in self.tracks)
        if self.flags['back'] and seq[-1]!='返回任务起点':seq.append('核对起点')
        if self.flags['record']:seq.append('保存录像')
        self.outline=' → '.join(seq)
        self.note(self.outline)
        self.u.msgs.append(('仿真预演','任务计划  ·  '+self.outline))
        self.phase='等待确认'
        if s.autoPreview:self.approve()
        else:
            path=np.array([s.pose]+[end[0] if end else t.path[-1] for t,end in self.tracks])
            motion.confirm(s,self.tracks[0][0],path,flow=self)

    def approve(self):
        if self.phase!='等待确认':return
        r=self.u.recorder
        if self.flags['record'] and not self.owned:
            if r.sinks:self.finish('录像设备正在使用，未播放。',False);return
            r.start()
            if not r.active:self.finish('未能开始录像，未播放。',False);return
            self.owned=tuple(r.sinks)
            self.phase='等待录像首帧'
            self.limit=time.monotonic()+8
        else:self.begin()

    def begin(self):
        self.phase='预演中'
        self.note(f'执行第 {self.index+1} 步 · '+self.tracks[self.index][0].label)
        motion.begin(self.s,self.tracks[self.index][0])

    def complete_step(self):
        from skydive import tip
        s=self.s
        track,end=self.tracks[self.index]
        if track is not s.track or end is None or not np.allclose(end[0],s.pose,atol=.001,rtol=0):
            self.finish('终点与计划不符，后续动作已取消。',False);return
        actual=tip(s.q)[:3,3]*1000
        delta=np.linalg.norm(actual-tip(s.seed)[:3,3]*1000-end[0][:3])
        if not np.isfinite(delta) or delta>.5 or not np.allclose(s.q,end[1],atol=.0001,rtol=0):
            self.finish('仿真末端与预期不符，请检查轨迹。',False);return
        self.note(f'第 {self.index+1} 步结束，仿真末端偏差 {delta:.2f} mm。')
        if track.boundary:self.finish('已到仿真可达边界，未继续移动。',False);return
        if self.index+1<len(self.tracks):
            self.index+=1;self.begin();return
        self.finish('已回到任务起点。' if self.flags['back'] else '已核对仿真终点。',True)

    def tick(self):
        if not self.active:return
        s=self.s;r=self.u.recorder
        if self.phase=='保存录像':
            if any(x.thread.is_alive() for x in self.owned):
                if time.monotonic()>self.limit:self.publish('录像保存超时，请检查目录。',False)
                return
            try:ok=all(not x.error and x.frames and x.path.is_file() and x.path.stat().st_size>0 for x in self.owned)
            except OSError:ok=False
            if ok:self.paths=[x.path.name for x in self.owned]
            self.publish(('录像已保存。' if not self.record_hint else self.record_hint+'已保存可用片段。') if ok else '录像未完整保存。',ok and not self.record_hint)
            return
        if self.owned and (not r.active or tuple(r.sinks)!=self.owned or any(x.error for x in self.owned)):
            self.finish('录像中断，已停止预演。',False);return
        if self.phase=='等待录像首帧':
            if all(x.frames for x in self.owned):
                self.note('已收到录像首帧。');self.begin()
            elif time.monotonic()>self.limit:self.finish('录像首帧超时，未播放。',False)
        elif self.phase=='校验整条路径':
            if time.monotonic()>self.limit:self.finish('轨迹过长，校验超时。请减少路径点。',False);return
            deadline=time.monotonic()+.012
            try:
                while time.monotonic()<deadline:next(self.gen)
            except StopIteration as done:
                self.tracks=done.value
                self.checked()
            except motion.NoMotion:self.finish('有一步与当前位置相同，未播放。',False)
            except (motion.Unreachable,ValueError,KeyError,TypeError,AttributeError,ArithmeticError,IndexError) as exc:
                msg=str(exc) if isinstance(exc,(motion.Unreachable,ValueError)) and str(exc) else '轨迹参数无效，请检查坐标和时长。'
                self.finish(msg,False)
        elif self.phase in ('已暂停','预演中'):
            if s.paused:self.phase='已暂停'
            elif s.playing:self.phase='预演中'
            else:self.complete_step()

    def cancel(self,reason='任务已取消。'):
        if self.active and self.phase!='保存录像':self.finish(reason,False)

    def finish(self,msg,success):
        s=self.s
        self.success=success
        self.result=msg
        self.phase='保存录像' if self.owned else ''
        s.playing=s.paused=False;s.track=None;s.syncPending=None
        if s.proposal:s.proposal.reject()
        if self.owned:
            r=self.u.recorder
            self.record_hint=getattr(r,'hint','')
            self.limit=time.monotonic()+20
            if tuple(r.sinks)==self.owned and r.active:r.stop()
        else:self.publish('',True)

    def publish(self,video,saved):
        self.phase=''
        self.owned=None
        ok=self.success and saved
        text=('仿真任务完成。' if ok else '任务未全部完成。')+self.result+video
        self.note(text)
        self.last=dict(id=self.id,goal=self.goal,revision=self.revision,complete=ok,
                       simulation_only=True,result=text,files=self.paths,results=self.trace[-5:])
        self.history.insert(0,dict(self.last,results=list(self.trace)))
        del self.history[20:]
        if hasattr(self.u,'archive'):self.u.archive.write(self.u)
        self.s.info=self.result
        self.gen=None;self.tracks=[]
        self.u.msgs.append(('星澜',text+('  '+ '  '.join(self.paths) if self.paths else '')))
        self.u.notify(text)

    def show_history(self):
        from PyQt5.QtWidgets import QPlainTextEdit,QPushButton,QHBoxLayout
        from PyQt5.QtCore import QTimer,Qt
        if self.panel:
            self.panel.raise_();self.panel.activateWindow();return
        d,v=self.u.dialog('星澜任务记录')
        d.setAttribute(Qt.WA_DeleteOnClose);d.resize(670,530)
        self.panel=d
        d.finished.connect(lambda *_:setattr(self,'panel',None))
        view=QPlainTextEdit(d);view.setReadOnly(True)
        view.setStyleSheet('background:#0b1727;border:1px solid #254358;border-radius:10px;padding:12px;color:#d6e7ff;font-size:15px')
        v.addWidget(view)
        def update():
            rows=[]
            if self.active:rows.append((self.id,self.line(),self.goal,self.trace,[]))
            for r in self.history:
                rows.append((r['id'],('仿真' if r.get('simulation_only',True) else '真机')+('完成' if r['complete'] else '没做完'),r['goal'],r['results'],r['files']))
            lines=['最近 20 项']
            for key,state,goal,events,files in rows:
                lines.extend(['',f'●  {state}    ·    {key}',goal,'',*events,*files,''])
            if not rows:lines.append('\n还没有任务。试试让星澜先抬高 20 毫米，再画一个圆。')
            content='\n'.join(lines)
            if content!=view.toPlainText():
                y=view.verticalScrollBar().value();view.setPlainText(content);view.verticalScrollBar().setValue(y)
        timer=QTimer(d);timer.timeout.connect(update);timer.start(300);update()
        row=QHBoxLayout();v.addLayout(row)
        folder=QPushButton('录像目录');row.addWidget(folder);folder.clicked.connect(self.u.recorder.openFolder)
        close=QPushButton('关闭');row.addWidget(close);close.clicked.connect(d.close)
        d.show()
