"""Screen-accessible sandbox. Computes joint targets locally, has no motion backend."""
import time,json
from PyQt5.QtWidgets import QPushButton,QDoubleSpinBox,QAbstractSpinBox,QLineEdit
from art import *
from twin import chain,HOME,LIMITS,mat
from qwen import QwenTalk,skyIntent,skyRoute
from divecontrol import DiveControl
from aurora import sparks
import preview_plan as planner
from taskflow import TaskFlow
AXES=['X','Y','Z','Rx','Ry','Rz','夹爪']
bounds=[(-2500.,2500.)]*3+[(-180.,180.)]*3+[(0.,80.)]
def tip(q):return chain(q)[8]@mat(z=.1034)
def solve(seed,values,initial=None):
    q=np.asarray(seed if initial is None else initial,dtype=float).copy();pose=tip(seed)
    pos=pose[:3,3]+np.array(values[:3])/1000
    a,b,c=np.radians(values[3:6])
    rx=mat(a=a)[:3,:3];rz=mat(b=c)[:3,:3]
    ry=np.array([[cos(b),0,sin(b)],[0,1,0],[-sin(b),0,cos(b)]])
    goal=rz@ry@rx@pose[:3,:3]
    def err(q):
        now=tip(q);dr=goal@now[:3,:3].T
        return np.r_[pos-now[:3,3],.16*np.array([dr[2,1]-dr[1,2],dr[0,2]-dr[2,0],dr[1,0]-dr[0,1]])]
    for it in range(50):
        e=err(q)
        if np.linalg.norm(e)<.00015 and np.trace(goal@tip(q)[:3,:3].T)>2.99999:return q
        jac=np.column_stack([(e-err(q+d))/1e-5 for d in np.eye(7)*1e-5])
        step=jac.T@np.linalg.solve(jac@jac.T+.00018*np.eye(6),e)
        lo,hi=np.array(LIMITS).T
        q=np.clip(q+np.clip(step,-.08,.08),lo,hi)
    raise ValueError('unreachable')
class Sandbox:
    def __init__(self,ui):
        self.ui=ui;self.flow=TaskFlow(self);self.controls=[];self.fields=[];self.source='参考姿态';self.seed=np.array(HOME)
        self.syncPending=None;self.proposal=self.job=self.track=None;self.bot=None;self.key=None;self.frame=None
        self.pose=planner.ZERO.copy();self.started=False;self.paused=False;self.rate=1.
        self.q=self.seed.copy();self.width=68.;self.playing=False;self.info='等待仿真指令。'
        def add(w,name,x,y,width,h):
            w.setAccessibleName(name);w.setObjectName(name);w.hide()
            self.controls.append((w,x,y,width,h))
            return w
        def button(txt,name,x,y,w,h,fn,bright=False):
            b=add(QPushButton(txt,ui),name,x,y,w,h)
            b.setStyleSheet('QPushButton{color:#c8deef;background:#162b40;border:1px solid #354d64;border-radius:8px;font-weight:bold} QPushButton:hover,QPushButton:focus{background:#22506a;border:1px solid #58e9db}' if not bright else 'QPushButton{color:#062331;background:#65e9d8;border-radius:8px;font-weight:bold} QPushButton:hover{background:#abfff1}')
            b.setCursor(Qt.PointingHandCursor);b.clicked.connect(lambda _=False:fn())
            return b
        for i,name in enumerate(AXES):
            y=246+i*57
            field=add(QDoubleSpinBox(ui),name+(' 开度' if i==6 else ' 位移' if i<3 else ' 旋转'),204,y,136,39)
            field.setRange(*bounds[i]);field.setDecimals(1);field.setSingleStep(5 if i<3 or i==6 else 1)
            field.setButtonSymbols(QAbstractSpinBox.NoButtons);field.setAlignment(Qt.AlignCenter)
            field.setStyleSheet('QDoubleSpinBox{background:#091522;border:1px solid #30495e;color:#eefffe;border-radius:7px;font-weight:bold} QDoubleSpinBox:focus{border:1px solid #71ead8}')
            if i==6:field.setValue(68)
            field.valueChanged.connect(self.changed)
            button('−',name+' 减小',155,y,40,39,field.stepDown)
            button('+',name+' 增大',349,y,40,39,field.stepUp)
            self.fields.append(field)
        # This preference applies only to playback in the digital twin.
        self.autoPreview=ui.prefs.value('simulation/directPlayback',True,type=bool) if hasattr(ui,'prefs') else True
        button('任务记录','查看星澜任务记录',172,125,98,40,self.flow.show_history)
        self.autoButton=button(self.modeText(),'仿真执行方式',677,125,266,40,self.toggleAuto)
        self.autoButton.setCheckable(True)
        self.autoButton.setChecked(self.autoPreview)
        self.autoButton.setToolTip('切换直接预演和先确认。按 Esc 停止仿真，保持当前偏好。')
        self.autoButton.setStyleSheet('QPushButton{background:#102c3a;border:1px solid #45818c;color:#7cf0e4;border-radius:9px;font-weight:bold} QPushButton:hover{border:1px solid #90fff0} QPushButton:checked{background:#623d1c;border:1px solid #ffc362;color:#ffdf9c}')
        self.recordButton=button('开始录制','开始录制',280,125,153,40,ui.recorder.toggle)
        self.folderButton=button('录像目录','录像目录',445,125,104,40,ui.recorder.openFolder)
        self.folderButton.setToolTip(str(ui.recorder.folder))
        from autonomous import Mission
        from table_session import Table
        from rehearsal import Rehearsal
        self.cameraMission=Mission(self);self.table=Table(self);self.practice=Rehearsal(self)
        self.mission=self.practice
        button('自主任务','打开视觉自主任务',561,125,102,40,lambda:self.mission.open(),True)
        self.deviceButton=button('连接真机','连接真机',52,660,113,42,lambda:ui.connectDevice(True))
        self.deviceButton.setToolTip('连接 FR3 并转到机械臂页，保留已有相机。')
        self.syncButton=button('对齐真机','读取真机七轴角度，复制到仿真',174,660,89,42,self.sync)
        self.syncButton.setToolTip('使用最近一次断开 FR3 时保存的七轴快照，限 30 秒内。')
        button('复位','重置预演目标',272,660,72,42,self.reset)
        self.playButton=button('预演动作','预演动作',353,660,120,42,self.play,True)
        button('合拢','仿真夹爪合拢',485,660,72,42,lambda:self.fields[6].setValue(0))
        button('张开','仿真夹爪张开',566,660,72,42,lambda:self.fields[6].setValue(80))
        self.haltButton=button('停止预演','停止预演',647,660,124,42,self.stopPreview)
        self.handButton=button('控制真机 ↗','转到机械臂页开启真机控制',788,660,155,42,lambda:ui.controls.run(('live',)))
        self.handButton.setToolTip('结束仿真，转到机械臂页。确认一次后星澜直接控制 FR3。')
        self.handButton.setStyleSheet('QPushButton{background:#432b1d;color:#ffcb8b;border:1px solid #ba8146;border-radius:8px;font-weight:bold} QPushButton:hover{background:#663e21} QPushButton:disabled{color:#937a69}')
        button('减速 ½','仿真速度减半',201,742,93,36,lambda:planner.speed(self,.5))
        self.pauseButton=button('暂停','暂停或继续预演',303,742,92,36,lambda:planner.resume(self) if self.paused else planner.pause(self))
        button('加速 2×','仿真速度加倍',404,742,92,36,lambda:planner.speed(self,2.))
        self.text=add(QLineEdit(ui),'千跃仿真指令',54,788,680,49)
        self.text.setPlaceholderText('说出控制台操作或预演目标，例如“切到深度相机界面”')
        self.text.setStyleSheet('background:#091522;color:#e5f5ff;border:1px solid #324960;border-radius:9px;padding:8px')
        self.text.setMaxLength(350);self.text.returnPressed.connect(self.propose)
        self.generate=button('星澜执行','星澜执行',748,788,195,49,self.propose,True)
        self.control=DiveControl(self);self.recordState()
    def workspace(self,table=True):
        """True: fixed planner on a virtual table. False: real cameras. 'practice': 星澜 herself with a simulated arm."""
        desired=self.practice if table=='practice' else self.table if table else self.cameraMission
        if desired is not self.mission:
            if self.mission.active:
                self.ui.multi.sight.say('请先停止本次任务，再切换场景。');return False
            if self.mission.opened:self.mission.close()
            self.mission=desired
        return desired.open()
    def stopPreview(self,keep=False):
        if not keep:self.flow.cancel()
        self.ui.waiting=None;self.syncPending=None;self.job=None
        if self.proposal:self.proposal.reject()
        if self.bot:self.bot.cut()
        if type(self.ui.bot)==QwenTalk:
            if keep:self.ui.bot.cut()
            else:self.ui.bot.interrupt()
        self.control.cancel()
        if self.playing:planner.advance(self)
        self.playing=self.paused=False;self.track=None
        planner.fields(self,self.pose)
        self.info='已停在当前位置。'
    def modeText(self):
        return '仅仿真  ·  直接预演' if self.autoPreview else '仅仿真  ·  先确认'
    def toggleAuto(self):
        self.setAuto(not self.autoPreview)
    def setAuto(self,enabled,remember=True):
        enabled=bool(enabled)
        self.autoButton.setChecked(enabled)
        if remember and hasattr(self.ui,'prefs'):
            self.ui.prefs.setValue('simulation/directPlayback',enabled)
            self.ui.prefs.sync()
        if enabled==self.autoPreview:return
        if self.flow.active:self.flow.cancel('自动预演模式已切换，原任务已取消。')
        self.stopPreview(keep=True)
        self.autoPreview=enabled
        self.autoButton.setText(self.modeText())
        self.info='仿真指令将直接执行，按 Esc 停止。' if enabled else '仿真指令将在确认后执行。'
        self.ui.msgs.append(('仿真预演',self.info))
        if type(self.ui.bot)==QwenTalk:self.ui.bot.state=self.ui.summary()
        self.ui.update()
    def deviceState(self):
        u=self.ui
        busy=self.flow.active
        self.handButton.setEnabled(not busy)
        self.playButton.setEnabled(not busy)
        self.haltButton.setText('取消任务' if busy else '停止预演')
        self.recordButton.setEnabled(not busy and not (u.recorder.sinks and not u.recorder.active))
        self.pauseButton.setEnabled(self.paused or self.playing)
        self.pauseButton.setText('继续' if self.paused else '暂停')
        name='断开真机' if u.proc else '连接真机'
        if self.deviceButton.text()!=name:
            self.deviceButton.setText(name);self.deviceButton.setAccessibleName(name)
        self.deviceButton.setEnabled(not busy and not u.stopping)
        self.checkSync()
        self.syncButton.setEnabled(not busy and not self.syncPending and not u.stopping)
        self.syncButton.setText('读取中…' if self.syncPending else '对齐真机')
    def recordState(self):
        r=self.ui.recorder;b=self.recordButton
        saving=bool(r.sinks and not r.active)
        name='保存中…' if saving else '停止录制' if r.active else '开始录制'
        b.setEnabled(not saving);b.setAccessibleName(name);b.setObjectName(name)
        b.setText(('■  ' if r.active else '●  ')+name)
        b.setToolTip('录制 RUA 和开始时选中的在线机位，最多三路。录制期间保持原组合。无声。')
        bg='#9a3044' if r.active else '#402331'
        b.setStyleSheet('QPushButton{color:#ffd4d8;font-size:'+str(max(11,round(15*self.ui.scale)))+'px;background:'+bg+';border:1px solid #d75468;border-radius:8px;font-weight:bold;padding:2px} QPushButton:hover{background:#953044}')
        b.skin=b.styleSheet()
    def replay(self):
        import sys
        from PyQt5.QtCore import QProcess
        if not (BASE/'assets/cup/run.json').exists():
            self.ui.notify('未找到预演数据。');return
        args=[] if getattr(sys,'frozen',False) else [str(BASE/'console.py')]
        if not QProcess.startDetached(sys.executable,args+['--cup'],str(BASE)):
            self.ui.notify('无法打开绿杯回放。')
    def layout(self):
        u=self.ui
        for w,x,y,a,b in self.controls:
            w.setGeometry(round(u.ox+x*u.scale),round(u.oy+y*u.scale),round(a*u.scale),round(b*u.scale))
            size=max(11,round(15*u.scale))
            w.setFont(font(size,True))
            if isinstance(w,QPushButton):
                if not hasattr(w,'skin'):w.skin=w.styleSheet()
                w.setStyleSheet(w.skin+' QPushButton{padding:1px;font-size:'+str(size)+'px}')
            if isinstance(w,QLineEdit):w.setStyleSheet('background:#091522;color:#e5f5ff;border:1px solid #324960;border-radius:9px;padding:2px 9px;font-size:'+str(size)+'px')
            w.setVisible(u.page=='sky' and not self.mission.opened)
    def changed(self,*_):
        self.flow.cancel('已切换到手动编辑。')
        self.syncPending=self.job=self.track=None
        if self.proposal:self.proposal.reject()
        self.paused=self.playing=False;self.info='目标已修改，等待预演。'
    def reset(self,keep=False):
        self.stopPreview(keep)
        self.q=self.seed.copy();self.started=True
        planner.fields(self,planner.ZERO.copy())
        self.info='已返回本次仿真起点。'
    def receivePlan(self,raw,text):
        try:obj=json.loads(raw)
        except (TypeError,ValueError,RecursionError):obj={}
        if obj=={'tool':'sync'}:
            from task_spec import options
            try:allowed=options(text)['sync']
            except ValueError:allowed=False
            if allowed and not self.flow.active:self.sync()
            else:planner.report(self,'没有更改姿态。需要对齐时，可以单独说“同步真机姿态”。')
            return
        self.flow.submit(raw,text)
    def sync(self,after=None,task=False):
        u=self.ui
        snap=getattr(u,'lastSnapshot',None)
        if u.proc or not snap or time.monotonic()-snap[0]>30:
            msg='没有近期快照。请进入真机模式，收到反馈后说“对齐真机”，系统会断开连接再导入姿态。'
            if task:self.flow.cancel(msg)
            else:planner.report(self,msg)
            return
        self.seed=snap[1].copy();self.source='离线快照  '+snap[2]
        self.reset(keep=task);self.info='仿真起点已使用 '+snap[2]+' 的七轴快照。'
        if task:self.flow.note(self.info);self.flow.prepare()
        elif after:planner.offer(self,after)
        else:planner.report(self,self.info)
    def checkSync(self):
        if self.syncPending is None:return
        flow=getattr(self,'flow',None)
        task=flow and flow.phase=='等待只读姿态'
        u=self.ui;deadline,after=self.syncPending
        if u.page!='sky':self.syncPending=None;return
        if not u.fresh('J'):
            if u.proc and not u.stopping and time.monotonic()<deadline:return
            self.syncPending=None
            if task:flow.cancel('没有收到实时关节反馈，未使用旧姿态。');return
            planner.report(self,'没收到新的真机姿态，保留上次仿真位置。你仍可以直接预演。','未收到关节反馈，当前仿真可用。')
            return
        self.syncPending=None
        snapshot=np.array(u.q,dtype=float).copy()
        if snapshot.shape!=(7,) or not np.isfinite(snapshot).all():
            if task:flow.cancel('七轴反馈不完整，未执行。');return
            planner.report(self,'七轴反馈不完整，已保留仿真位置。');return
        self.seed=snapshot;self.source='实测快照  '+time.strftime('%H:%M:%S')
        if task:self.reset(keep=True)
        else:self.reset()
        msg='已经同步好了。仿真机械臂的七个关节已和真机对齐。'
        self.info='已对齐真机，设为仿真起点。'
        u.log(self.source+'  ·  已对齐七轴')
        if type(u.bot)==QwenTalk:u.bot.state=u.summary()
        if task:
            flow.note(msg);u.msgs.append(('仿真预演',msg));flow.prepare()
        elif after:
            u.msgs.append(('星澜',msg));planner.offer(self,after)
        else:planner.report(self,msg,self.info)
    def play(self):
        if self.flow.active:return
        if self.job is not None or self.proposal or self.syncPending:return
        if self.paused:planner.resume(self);return
        if self.playing:return
        if self.track is not None:
            planner.begin(self,self.track);return
        vals=[f.value() for f in self.fields]
        planner.offer(self,json.dumps(dict(tool='preview',seconds=1.7,points=[vals])),manual=True)
    def propose(self):
        u=self.ui;text=self.text.text().strip();u.stopBrief();u.waiting=None
        if not text:self.text.setFocus();return
        if self.control.proc or self.proposal:return
        if skyRoute(text):
            self.text.clear();u.msgs.append(('我',text));u.routeSky(text);return
        if not u.probe.data.get('vlm'):
            u.waitForEngine('sky',text);return
        if u.provider=='千跃':
            if not u.bot:u.startBot(False)
            bot=u.bot
        else:
            if not self.bot:
                self.bot=QwenTalk('你是星澜。',False);self.bot.planner=True
                self.bot.event.connect(self.result);self.bot.start()
            bot=self.bot
        if not bot:return
        self.text.clear();u.msgs.append(('我',text));self.job=None
        self.info='千跃正在理解指令…';u.nodAt=u.clock
        self.flow.editing(text)
        u.askQwen(bot,text)
    def result(self,k,v):
        if k in ('views','unhandled'):self.ui.acknowledge(self.bot,k,v)
        elif k=='navigate':
            serial,page=json.loads(v)
            if self.bot.serial==serial and self.ui.page=='sky':self.ui.controls.run((page,))
        elif k=='plan':
            serial,raw,source=json.loads(v)
            if self.bot.serial==serial and self.ui.page=='sky':self.receivePlan(raw,source)
        elif k in ('err','answer'):
            self.info='请查看右侧回复。';self.ui.msgs.append(('千跃',v))
    def paint(self,p,t):
        if self.mission.opened:
            if self.mission.view:self.mission.view.paint(p,t)
            return
        surface(p,28,104,944,762,t if self.ui.effects else 0,'#bfa2ff')
        label(p,54,145,'仿真预演',25,TXT,True)
        online=self.ui.fresh('J')
        state='真机在线' if online else ('正在断开' if self.ui.stopping else '等待真机反馈') if self.ui.proc else '真机未连接'
        line(p,54,178,942,178)
        label(p,55,210,'01    仿真目标',17,TXT,True);label(p,197,211,('真机 XYZ  '+'  '.join('%.1f'%(v*1000) for v in self.ui.raw['O_T_EE'][12:15])+' mm') if online else '基座坐标系  ·  相对起点',12,C if online else MUT)
        for i,k in enumerate(AXES):
            y=266+i*57
            label(p,58,y,k,18,C if i<3 else BLUE if i<6 else '#c2a9ff',True,i<6)
            label(p,95,y,['左右','前后','升降','绕 X','绕 Y','绕 Z',''][i] if i>=3 else '位移',12,MUT)
            label(p,402,y,'mm' if i<3 or i==6 else '°',15,MUT,True,True)
        box(p,467,197,476,441,grad(467,197,848,670,'#10253d','#09121f'),LINE,12)
        p.save();clip(p,468,198,474,439,12)
        box(p,468,197,475,440,grad(0,197,0,637,color(PANEL,220),color(PANEL,0),color(PANEL,50),PANEL,PANEL),None,0)
        orbit(p,708,399,169,t if self.ui.effects else 0)
        if self.ui.effects:sparks(p,t,480,232,446,293,28)
        p.restore()
        label(p,491,225,'02    数字孪生',16,TXT,True)
        label(p,640,225,self.source,14,BLUE,False,False,275,Qt.AlignRight)
        p.save();clip(p,469,249,472,315,8)
        halo(p,718,434,224,'#174d85',95)
        if self.ui.studio:
            key=(tuple(self.q),self.width)
            if self.key!=key:
                self.frame,self.b,_,scale=self.ui.studio.render(self.q,672,448,-1.22,.27,.91,self.width);self.key=key;self.scale3d=scale/1.5
            platform(p,481+self.b[0]/1.5,254+self.b[1]/1.5,t,110)
            p.drawImage(QRectF(481,254,448,448/1.5),self.frame)
            self.ui.multi.sight.overlay(p,(481+self.b[0]/1.5,254+self.b[1]/1.5),self.scale3d,-1.22,.27,True)
        else:mid(p,706,405,'三维渲染不可用',15,MUT)
        p.restore()
        planner.progress(self,p)
        xyz=tip(self.q)[:3,3]*1000
        label(p,492,575,'TCP   '+ '   '.join(f'{x:.1f}' for x in xyz)+'  mm',15,C,True,True)
        label(p,492,609,'夹爪 %.1f mm   ·   '%self.width+self.info,13,TXT,False,False,436)
        r=self.ui.recorder
        cams=r.cams if r.active else r.source()
        lost=any(self.ui.multi.get(i,'C') is None for i in cams)
        src=('控制台 + 相机 '+' / '.join('%02d'%(i+1) for i in cams)) if cams else '仅控制台  ·  实拍请先打开「深度相机」'
        label(p,54,718,('正在录制  ·  ' if r.active else '录制来源  ·  ')+src+('  ·  信号中断' if lost else '')+'  ·  MP4 无声',12,'#ff997c' if lost else MUT)
        label(p,600,718,'逐点检查可达性     /     仅仿真，未检查碰撞',12,MUT,False,False,341,Qt.AlignRight)
        line(p,53,729,944,729)
        label(p,54,759,'03    星澜任务',16,TXT,True)
        if self.flow.active:
            box(p,517,742,426,36,'#103143',None,10)
            label(p,532,759,self.flow.line(),14,C,True,False,396)
        else:label(p,508,759,state+'   /   '+('直接预演，Esc 停止' if self.autoPreview else '确认后播放，可随时暂停'),13,'#ffce8e' if self.autoPreview else MUT,False,False,434,Qt.AlignRight)
