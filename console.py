import re,os,sys,json,datetime,time,base64,subprocess,shutil
from pathlib import Path
from PyQt5.QtCore import Qt,QTimer,QProcess,QSettings,QLockFile,QStandardPaths
from PyQt5.QtGui import QIcon,QCursor
from PyQt5.QtWidgets import (QApplication,QWidget,QLineEdit,QDialog,QVBoxLayout,QLabel,QComboBox,
    QPushButton,QPlainTextEdit,QHBoxLayout,QFileDialog,QMenu,QToolTip,QMessageBox,QTextBrowser)
from art import *
from twin import Studio,HOME,LIMITS,chain
from voice import Talk,WINDOWS
from qwen import QwenTalk,Probe,EDGE,MIC_EDGE,FLAGS
from dive_art import dashboard
from companion import ChatPane,Opening,conversation
from aurora import footer,horizon,title
from access import setup,start_model
from compatible import CompatibleTalk
from real_ui import Desk
from real_signals import question
from multi import Multi
from skydive import Sandbox
import preview_plan as planner
from recording import Recorder
from qwen import skyRoute,skyIntent
from rua_control import Control
from rua_actions import commands
from speech_brief import VOICES,warmup,prepare
PERSONAS={
'星澜':('探索者','偏好观察细节，主动提出一个可验证的猜想。','你叫星澜，是沉稳友好的男性机器人研究助手。首句直接说最重要的结论和必要限制，其余细节分段写清楚。','cedar'),
}
STYLE="""QDialog,QMenu,QToolTip,QMessageBox{background:#101b2a;color:#e8f4fc} QLabel{color:#c4d4e6;font-size:14px}
QPushButton,QComboBox,QPlainTextEdit,QTextBrowser,QDialog QLineEdit,QComboBox QAbstractItemView{background:#172638;border:1px solid #2b4056;border-radius:8px;color:#e3f2ff;padding:10px;font-size:15px;selection-background-color:#205468}
QPushButton:hover,QMenu::item:selected{background:#204258;color:#74fbe0} QMenu::item{padding:10px 20px;font-size:15px}
QToolTip{padding:7px;border:1px solid #325066} QPushButton#ok{color:#061421;background:#55e5d3;font-weight:bold}
QScrollBar:vertical{background:#101926;width:8px} QScrollBar::handle:vertical{background:#335369;border-radius:4px}"""
LIVE='exec "$HOME/miniconda3/envs/franka/bin/python" -B -u "$HOME/xinglan-robot-agent/live_control.py"'

class DialogTitle(QWidget):
    def __init__(self,u,title):
        super().__init__();self.u=u;self.title=title;self.setFixedHeight(40)
        self.setAccessibleName(title)
        self.tick=QTimer(self);self.tick.timeout.connect(self.update)
    def showEvent(self,e):
        if self.u.effects:self.tick.start(70)
    def hideEvent(self,e):self.tick.stop()
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHints(p.Antialiasing|p.TextAntialiasing)
        mark(p,1,5,29);label(p,42,18,self.title,22,TXT,True)
        t=self.u.clock if self.u.effects else 0
        w=self.width()
        if w>405:
            halo(p,w-105,20,92,'#28beec',35)
            for j in range(13):
                s=QPainterPath(QPointF(w-207,20))
                s.cubicTo(w-126,19+38*sin(j*.21+t),w-74,19+35*cos(j*.26+t),w-4,20)
                p.setPen(pen(color(C if j<7 else BLUE,145-j*4),1));p.setBrush(Qt.NoBrush);p.drawPath(s)
        p.end()

class Console(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('RUA 4.3    /    星澜 XINGLAN     ·     真机控制  /  仿真预演')
        self.afterRelease=None;self.lastSnapshot=None
        self.setWindowIcon(QIcon(str(BASE/'assets/rua.png')))
        self.prefs=QSettings('XingLan','RUA')
        self.waiting=None;self.retryModelAt=0;self.voice_id=self.prefs.value('qwenSpeaker',4,type=int)
        if self.voice_id not in VOICES:self.voice_id=4
        self.automatic=self.prefs.value('readAloud',False,type=bool)
        self.readChoice=self.prefs.contains('readAloud')
        self.provider=self.prefs.value('provider','千跃')
        self.external=None;self.shareState=False;self.customVision=False
        self.page='dive' if WINDOWS else 'robot'
        self.personas=PERSONAS;self.partial='';self.latency=0;self.asr=0;self.desktop=None
        self.probe=Probe(self)
        self.person='星澜'
        self.effects=self.prefs.value('ambient',True,type=bool);self.fold=False;self.nodAt=-20
        self.talkLevel=0.;self.talkShape=0.;self.scale=1.;self.extra=0;self.chatW=482;self.tall=0
        self.ox=self.oy=0;self.extraY=0;self.splash=None
        self.prefetched=False
        self.speaker=QwenTalk('',False);self.speaker.voice_id=self.voice_id;self.speakerBusy=False;self.speaker.event.connect(self.spoken)
        if self.person not in PERSONAS:self.person='星澜'
        self.key=os.getenv('OPENAI_API_KEY','').strip()
        self.model=self.prefs.value('model','gpt-realtime')
        self.voice=self.prefs.value('voice','auto')
        self.memo=self.prefs.value('memo','')
        self.logs=[];self.msgs=[];self.status='';self.until=0;self.t0=time.monotonic()
        self.clock=0;self.buttons=[];self.hover='';self.press='';self.drag=None
        self.q=HOME.copy();self.raw=None;self.im=None;self.cache=None;self.reset()
        self.sample=QImage(str(BASE/'assets/last.jpg'))
        self.jointsOnly=False;self.cam={};self.dist=0;self.ts={};self.proc=None;self.buf=b'';self.stopping=False;self.started=0
        self.mode='3D';self.small='RGB';self.expanded=False;self.readerError=''
        self.bot=None;self.level=0;self.attached=None;self.voiceStatus='';self.lastEvent=0
        self.setMouseTracking(True);self.setMinimumSize(1050,670)
        self.input=QLineEdit(self);self.input.setPlaceholderText('问星澜，或输入“控制台指令”…')
        self.input.setMaxLength(2000)
        self.input.setStyleSheet("background:transparent;border:none;color:#eefaff;selection-background-color:#195962")
        self.busyCheck=None
        self.input.returnPressed.connect(self.send)
        self.controls=Control(self)
        self.check0='';self.attachedName='';self.multi=Multi(self);self.recorder=Recorder(self);self.sky=Sandbox(self)
        from field_session import FieldSession
        from live_link import LiveArm
        self.fr3=LiveArm(self)
        self.field=FieldSession(self.sky)
        self.real=Desk(self)
        from scene_archive import Archive
        self.archive=Archive(self.prefs)
        self.multi.sight.space.memory.refs.update(self.archive.refs)
        self.sky.flow.history.extend(self.archive.tasks)
        self.welcome();self.transcript=ChatPane(self)
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(40)
        desk=QApplication.primaryScreen().availableGeometry()
        ww=min(1840,int(desk.width()*.94),int(desk.height()*.90*1500/930));self.resize(ww,int(ww*930/1500))
        self.move(desk.center()-self.rect().center())
        try:self.studio=Studio()
        except Exception as exc:self.studio=None;self.log('三维渲染不可用 · '+type(exc).__name__);self.mode='RGB'
        self.log('控制台就绪 · 真机反馈待连接')
        self.preheatVoice=self.prefs.value('preheatVoice',True,type=bool)
        if WINDOWS and '--preview' not in sys.argv:
            QTimer.singleShot(350,lambda:warmup(self.voice_id) if self.preheatVoice else None)
    def enterSimulation(self,then=None):
        if self.proc:
            self.afterRelease=then or (lambda:self.sky.workspace('practice'))
            self.controls.pending=None
            if not self.stopping:self.connectDevice()
            self.notify('释放 FR3 连接后自动打开仿真。');return
        (then or (lambda:self.sky.workspace('practice')))()
    @property
    def desk(self):
        """The session that takes spoken moves: the real arm, or the simulated one while its page is open."""
        a=self.sky.practice
        return a if a.opened and self.page=='sky' else self.field
    def pageTo(self,page):
        if page=='sky' and self.field.reader is not None:self.field.close('进入仿真，真机控制已关闭')
        if page=='sky' and self.proc:
            self.enterSimulation();return
        self.afterRelease=None
        if self.sky.mission.opened and self.sky.mission is not self.field:self.sky.mission.close()
        if page!=self.page:self.waiting=None;self.controls.previous=self.page
        if page!='sky':
            self.sky.flow.cancel('已离开工作空间，任务取消。')
            self.sky.syncPending=None
            if self.sky.playing:planner.pause(self.sky)
            self.sky.control.cancel();self.sky.job=None
            if self.sky.bot:self.sky.bot.cut()
            if self.page=='sky' and getattr(self.bot,'planner',False):self.bot.interrupt()
        if page!='sky' and getattr(self.sky,'proposal',None):self.sky.proposal.reject()
        self.page=page;self.drag=None;self.hover='';self.sky.layout();self.update()
    def desktopClient(self):
        if not WINDOWS or not EDGE.exists():self.notify('请在 Windows 端启动千跃桌面助手');return
        if self.desktop and self.desktop.poll() is None:self.notify('千跃已启动，请查看系统托盘');return
        if not self.probe.data.get('gateway'):self.notify('请等待 03 网关连接');return
        msg=QMessageBox.question(self,'千跃桌面助手','打开独立的 Windows 托盘助手，默认关麦、关屏。主动唤醒后会采集语音、桌面与控件信息，并可执行电脑操作。请避免在真机控制窗口使用。\n\n退出 RUA 后，需从系统托盘单独退出千跃。继续启动？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
        if msg==QMessageBox.Yes:
            self.off()
            try:
                self.desktop=subprocess.Popen([str(EDGE),'--desktop'],creationflags=FLAGS,cwd=BASE,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                self.notify('正在启动千跃，请在系统托盘唤醒')
            except OSError:self.notify('千跃启动失败，请检查 QwenEdge 目录')
    def welcome(self):
        if hasattr(self,'sky'):self.sky.table.context_start=0
        self.msgs=[(self.person,'我是星澜。想先试试，点「仿真预演」直接说目标。要动真机，在机械臂页点「开启真机控制」，确认一次后说动作就行。')]
        self.spokenIndex=len(self.msgs)
    def reset(self):
        self.az=-1.22;self.el=.24;self.zoom=1.;self.cache=None
    def log(self,s):
        self.logs.append(datetime.datetime.now().strftime('%H:%M:%S')+'    '+s);self.logs=self.logs[-300:]
    def notify(self,s):
        self.status=s;self.until=time.monotonic()+4.8;self.log(s);self.update()
    def resizeEvent(self,e):
        self.scale=min(self.width()/1500,self.height()/930)
        self.extra=max(0,min(630,self.width()/self.scale-1500))
        self.chatW=482+self.extra;self.tall=max(0,(self.height()/self.scale-930)*.5)
        self.ox=(self.width()-(1500+self.extra)*self.scale)/2;self.oy=self.tall*self.scale
        self.sky.layout();self.transcript.place()
        if self.splash and self.splash.isVisible():self.splash.setGeometry(self.rect())
    def appearance(self,profile=True):
        self.splash=Opening(self,profile)
        self.splash.destroyed.connect(lambda *_:setattr(self,'splash',None))
    def foldFace(self):
        self.fold=not self.fold;self.transcript.place()
    def toggleEffects(self):
        self.effects=not self.effects;self.prefs.setValue('ambient',self.effects)
    def readChat(self):
        d,v=self.dialog('完整对话');d.resize(round(self.width()*.78),round(self.height()*.89))
        pane=ChatPane(self);pane.setParent(d);pane.sync();v.addWidget(pane)
        t=QTimer(d);t.timeout.connect(pane.sync);t.start(150)
        QTimer.singleShot(50,pane.latest);d.exec_();t.stop();d.deleteLater()
    def tick(self):
        now=time.monotonic();self.clock=now-self.t0;self.level*=.93
        self.transcript.sync()
        self.readNew()
        audio=self.speaker if self.speakerBusy else getattr(self.bot,'audio',None)
        stamp,amp,shape=getattr(audio,'lip',(0,0.,0.))
        self.talkLevel+=.72*((amp if now-stamp<.12 else 0.)-self.talkLevel)
        self.talkShape+=.6*(shape-self.talkShape)
        if self.bot and now-self.lastEvent>.32:
            self.lastEvent=now;self.bot.state=self.summary()
            if type(self.bot)==QwenTalk:self.bot.available=bool(self.probe.data.get('vlm'))
        if self.waiting:self.checkEngine()
        if self.page=='sky':
            if self.sky.playing:planner.advance(self.sky)
            self.sky.deviceState()
        self.field.poll_reader()
        self.sky.flow.tick()
        self.multi.sight.tick()
        self.sky.mission.tick(now)
        self.controls.tick()
        if self.isVisible() and not self.isMinimized():self.update()
    def waitForEngine(self,where,text):
        self.waiting=(where,text,time.monotonic()+80,self.page)
        self.notify('正在连接千跃，就绪后会自动发送。修改输入或按 Esc 可取消。')
        self.checkEngine()
    def checkEngine(self):
        where,text,end,page=self.waiting
        field=self.sky.text if where=='sky' else self.input
        if self.page!=page or field.text().strip()!=text or (where=='chat' and self.attached is not None):
            self.waiting=None;return
        now=time.monotonic()
        if now>=end:
            self.waiting=None;self.notify('千跃尚未就绪，输入已保留。可离线对齐、复位或手动预演。');return
        if self.probe.data.get('vlm'):
            self.waiting=None;self.until=0
            if where=='sky':self.sky.propose()
            else:self.send()
        elif self.probe.data.get('total') and now>=self.retryModelAt:
            self.retryModelAt=now+90;start_model(self)
        elif self.probe.data.get('stage')=='03 未连接' and not self.probe.retry.isActive():
            self.probe.start()
    def mainFrame(self,k):
        if self.multi.proc and not self.multi.shared:return self.multi.get(0,k)
        return self.cam.get(k) if self.fresh(k) else None
    def centerDepth(self):
        return self.multi.mm.get(0,0) if self.multi.proc and not self.multi.shared else self.dist
    def fresh(self,k):
        # The executor owns the connection during a move and reads before every step.
        if k=='J' and self.fr3.busy and self.proc is not None and not self.stopping:return bool(self.raw)
        if k in ('C','D') and self.multi.proc and not self.multi.shared:
            return not self.multi.stopping and time.monotonic()-self.multi.ts.get((0,k),0)<1.7
        return self.proc is not None and not self.stopping and time.monotonic()-self.ts.get(k,0)<1.7
    def live(self):return self.fresh('J') if self.jointsOnly else all(self.fresh(k) for k in 'JCD')
    def summary(self):
        out={}
        if self.provider=='千跃':out['real_feedback']=self.real.status()
        if self.provider=='千跃':
            r=self.recorder
            out['vision']=self.multi.sight.summary()
            out['spatial']=self.multi.sight.space.summary()
            out['visual_task']=self.sky.mission.status() if self.field.opened or not self.proc else {'workspace':'真机','simulation_active':False}
            out['live']=dict(self.desk.live.status(),agent=self.desk.agenda())
            out['RUA']=self.controls.state()
            out['camera_views']=self.multi.status()
            sim=self.studio is not None and not self.proc
            out['仿真预演']={'task':self.sky.flow.status(),'page':self.page,'FR3_feedback':self.fresh('J'),
                'recording':r.active,'recorded_cameras':[i+1 for i in r.cams] if r.active else [],
                'simulation_only':{'available':sim,'auto_preview':self.sky.autoPreview and sim,'sync_pending':self.sky.syncPending is not None,'aligned_with_live':False,'origin':self.sky.source,'xyz_mm_rxyz_deg_gripper_mm':np.round(self.sky.pose,2).tolist(),
                'playing':self.sky.playing,'paused':self.sky.paused,'rate':self.sky.rate,'result':self.sky.info}}
        if self.fresh('J'):
            out={**out,'mode':self.raw['mode'],'error':self.raw['error'],'q_deg':np.round(np.degrees(self.q),2).tolist(),'EE_xyz_mm':np.round(np.array(self.raw['O_T_EE'][12:15])*1000,1).tolist()}
        else:out['FR3']='无实时反馈'
        out['D435i_center_mm']=self.centerDepth() if self.fresh('D') else None
        if self.multi.proc:
            out['camera_centers_mm']={str(i+1):self.multi.mm.get(i) or (out['D435i_center_mm'] if i==0 else None) for i in range(3) if self.multi.get(i,'D') is not None}
            out['selected_camera']=self.multi.active+1
        return json.dumps(out,ensure_ascii=False)
    def doctor(self):
        if self.busyCheck:return
        pr=QProcess(self);self.busyCheck=pr
        def done(*_):
            if not self.busyCheck:return
            try:
                d=json.loads(bytes(pr.readAllStandardOutput()).decode())
                s=d['summary']
                for c in d['checks']:self.log(c['id']+'   /   '+c['severity'])
                self.notify(f"OpenRUA  自检完成    {s['ok']} 项通过    {s['warning']} 警告    {s['error']} 错误")
            except Exception:self.notify('自检未返回结果，请检查 robot-pc 连接')
            self.busyCheck=None;pr.deleteLater()
        pr.finished.connect(done)
        pr.errorOccurred.connect(lambda e:done() if e==QProcess.FailedToStart else None)
        self.notify('正在检查 OpenRUA、Docker 与 Codex 配置…')
        if WINDOWS:pr.start('ssh.exe',['-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=6','robot-pc','bash "$HOME/openrua-franka/doctor.sh"'])
        else:pr.start('/bin/bash',[str(Path.home()/'openrua-franka/doctor.sh')])
    @property
    def capturing(self):
        return self.multi.sight.space.capture.active
    def connectDevice(self,jointsOnly=False):
        if self.proc:
            if not self.stopping:
                if self.field.reader is not None:self.field.close('FR3 即将断开')
                if self.fresh('J') and self.raw and not self.raw.get('error'):
                    self.lastSnapshot=(self.ts['J'],np.array(self.q,dtype=float).copy(),time.strftime('%H:%M:%S'))
                self.stopping=True;self.proc.closeWriteChannel();self.notify('正在断开 FR3')
            return
        self.lastSnapshot=None;self.afterRelease=None
        if self.sky.mission.opened:self.sky.mission.close()
        self.sky.stopPreview()
        self.sky.table.context_start=len(self.msgs)
        if self.page=='sky':self.pageTo('robot')
        self.jointsOnly=True
        self.real.sensor.reset()
        self.check0=''
        self.buf=b'';self.ts={};self.raw=None;self.cam={};self.dist=0;self.stopping=False;self.started=time.monotonic();self.readerError=''
        pr=QProcess(self);self.proc=pr
        pr.readyReadStandardOutput.connect(self.read)
        pr.readyReadStandardError.connect(lambda:pr.readAllStandardError())
        pr.finished.connect(lambda *_:self.ended(pr))
        pr.errorOccurred.connect(lambda e:self.ended(pr) if e==QProcess.FailedToStart else None)
        if WINDOWS:
            pr.start('ssh.exe',['-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=6','-o','ServerAliveInterval=5','-o','ServerAliveCountMax=2','robot-pc',LIVE if self.jointsOnly else 'bash "$HOME/xinglan-robot-agent/stream.sh"'])
        elif self.jointsOnly:pr.start('/bin/bash',['-c',LIVE])
        else:pr.start('/bin/bash',[str(BASE/'stream.sh')])
        self.log('请求 FR3 实时反馈，保留现有相机状态' if self.jointsOnly else '请求 FR3 和 D435i 数据')
    def ended(self,pr):
        if self.proc is not pr:return
        if self.field.reader is pr:self.field.close('FR3 连接已结束')
        self.fr3.lost();self.proc=None;pr.deleteLater()
        reason=self.readerError or ('FR3 已断开' if self.stopping else '观测结束，可重新连接' if self.ts else '未收到 FR3 反馈，请检查设备连接和占用情况。')
        self.notify(reason)
        self.controls.ended(pr,reason)
        self.q=HOME.copy();self.raw=None;self.ts={};self.cam={};self.attached=None;self.stopping=False
        if self.mode!='SPACE':self.mode='3D' if self.studio else 'RGB'
        self.small='RGB'
        pending=self.afterRelease;self.afterRelease=None
        if pending:
            pending()
            if self.page=='sky':self.controls.say('FR3 连接已释放，已进入仿真。')
    def read(self):
        if not self.proc:return
        parts=(self.buf+bytes(self.proc.readAllStandardOutput())).split(b'\n');self.buf=parts.pop()
        for data in parts:
            try:
                k=chr(data[0])
                if k=='!':self.readerError=data[1:].decode();continue
                if k=='L':self.fr3.handle(json.loads(data[1:]));continue
                if k=='M':self.dist=int(data[1:]);continue
                if k=='K':self.check0=data[1:].decode();continue
                if k=='J':
                    v=json.loads(data[1:]);q=v['q']
                    if np.shape(q)!=(7,) or not np.isfinite(q).all() or np.shape(v['O_T_EE'])!=(16,) or not np.isfinite(v['O_T_EE']).all():continue
                    if 'mode' not in v or 'error' not in v or 't_ms' not in v:continue
                    if self.raw and v['t_ms']<=self.raw['t_ms']:continue
                    self.q=q;self.raw=v
                    self.real.feed(v)
                    self.multi.sight.space.capture.state(v)
                elif k in ('C','D'):
                    img=QImage.fromData(base64.b64decode(data[1:]))
                    if img.isNull():continue
                    self.cam[k]=img
                else:continue
                first=k not in self.ts;self.ts[k]=time.monotonic()
                if first and k=='J':self.notify('FR3 已连接 · 正在读取七轴姿态。')
                if first:self.log({'J':'FR3 关节及位姿已同步','C':'D435i 彩色流已连接','D':'D435i 深度流已连接'}[k])
            except Exception:continue
    def closeEvent(self,e):
        self.afterRelease=None
        self.multi.sight.space.capture.back()
        if self.field.reader is not None:self.field.close()
        if self.sky.mission.opened:self.sky.mission.close()
        self.sky.flow.cancel('控制台已关闭。')
        self.archive.write(self)
        self.waiting=None;self.sky.syncPending=None;self.sky.job=None
        if self.sky.proposal:self.sky.proposal.reject()
        self.sky.control.cancel();self.recorder.close()
        from speech_brief import shutdown
        shutdown()
        self.probe.close();self.off();self.multi.shutdown()
        if self.sky.bot:self.sky.bot.stop.set();self.sky.bot.cut()
        if self.proc:
            self.stopping=True;self.proc.closeWriteChannel();self.proc.waitForFinished(18000)
        e.accept()
    def autoEnabled(self):
        return self.automatic if self.readChoice else bool(self.bot and self.bot.speech)
    def toggleAutoSpeech(self):
        self.automatic=not self.autoEnabled();self.readChoice=True
        self.prefs.setValue('readAloud',self.automatic)
        self.spokenIndex=len(self.msgs)
        if self.automatic:
            warmup(self.voice_id)
            self.notify('已开启自动播放，新回复将播报重点。')
        else:
            self.stopBrief();self.notify('自动播放已关闭。')
        self.update()
    def readNew(self):
        if self.spokenIndex==len(self.msgs):return
        self.spokenIndex=len(self.msgs)
        if not self.msgs or not self.autoEnabled() or not WINDOWS:return
        if self.provider=='GPT' and self.bot and self.bot.speech:return
        role,text=self.msgs[-1]
        if role not in (self.person,'FR3 · 实时反馈','千跃','仿真预演'):return
        if role=='仿真预演' and (text.startswith(('完全控制','正在读取','正在预演','正在自动播放','正在播放','已完成，','已取消')) or text in ('已暂停，可继续。','已停在当前位置。')):return
        self.playBrief(text,self.voice_id)
    def spoken(self,k,s):
        if k=='listen':self.speechLabel=s
        if k=='warn':self.notify(s)
        if k=='listen' and s=='等待语音' or k=='warn':self.speakerBusy=False
    def stopBrief(self):
        if self.speakerBusy:self.speaker.cut();self.speakerBusy=False
    def audition(self,sid):
        self.stopBrief()
        if self.bot and getattr(self.bot,'speech',False):self.bot.interrupt()
        self.playBrief('星澜试听',sid,True)
    def speakLast(self):
        if self.speakerBusy:self.stopBrief();return
        if not WINDOWS:self.notify('本地男声已安装在 Windows 控制台。');return
        msg=next((txt for a,txt in reversed(self.msgs) if a not in ('我','系统','现场手控','千跃')),None)
        if not msg:self.notify('还没有可以播报的回复。');return
        self.playBrief(msg,self.voice_id)
    def playBrief(self,msg,sid,audition=False):
        import threading
        self.speaker.cut();self.speakerBusy=True;self.speechLabel='正在准备语音…'
        self.speaker.voice_id=sid;self.speaker.audition=audition
        threading.Thread(target=self.speaker.speak,args=(self.speaker.serial,msg),daemon=True).start()
    def off(self):
        self.multi.sight.scene=None
        self.multi.pending_view=None
        self.sky.flow.cancel('会话已断开。')
        self.stopBrief();self.waiting=None;self.sky.syncPending=None;self.sky.job=None
        if self.sky.proposal:self.sky.proposal.reject()
        if self.bot:self.bot.stop.set();self.bot.audio.cut()
        self.bot=None;self.voiceStatus='';self.level=0;self.partial=''
    def startBot(self,speech):
        self.stopBrief()
        if self.bot:self.off();return
        if self.provider=='本地' or self.provider=='GPT' and not self.key:
            self.settings()
            return
        if self.provider=='其他':
            if not self.external:self.settings();return
            if speech:
                if not MIC_EDGE.is_file():self.notify('未找到 RUA 语音组件。');return
                from urllib.parse import urlsplit
                msg='W820NB 麦克风在本机识别，转写文字将发给 '+urlsplit(self.external[0]).hostname+'。开启语音？'
                if QMessageBox.question(self,'其他 API 语音对话',msg,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            self.bot=CompatibleTalk(self,PERSONAS[self.person][2]+self.memo,speech);self.bot.voice_id=self.voice_id;self.bot.managedVoice=True
            self.bot.state=self.summary();self.bot.event.connect(self.onEvent);self.voiceStatus='建立会话…';self.bot.start();return
        if self.provider=='千跃':
            if speech and not MIC_EDGE.is_file():self.notify('这台机器未安装千跃语音组件，可使用文字或在 Windows 端开启语音。');return
            if not self.probe.data.get('vlm') and not speech:
                self.notify('千跃推理尚未就绪，保留输入。可直接说简单动作或使用快捷指令。');return
            if speech:
                note='使用 EDIFIER W820NB，断开时不会切换到 ToDesk。麦克风在本机识别，识别文字和设备反馈送往 03。'
                if not self.probe.data.get('vlm'):note+='\n推理尚未上线，目前只提供本地转写和设备查询。'
                if QMessageBox.question(self,'千跃语音对话',note+'\n开启麦克风？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            self.bot=QwenTalk(PERSONAS[self.person][2]+self.memo,speech);self.bot.planner=True;self.bot.voice_id=self.voice_id;self.bot.managedVoice=True
            if WINDOWS and self.autoEnabled():warmup(self.voice_id)
            self.bot.available=bool(self.probe.data.get('vlm'))
            self.bot.state=self.summary();self.bot.event.connect(self.onEvent);self.voiceStatus='启动千跃…';self.bot.start();return
        if speech:
            msg=QMessageBox.question(self,'开启实时语音','将麦克风音频发送到 OpenAI Realtime API，可能产生费用。\n可按需查询机械臂状态，图像需单独附加。确认开启？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
            if msg!=QMessageBox.Yes:return
        voice=PERSONAS[self.person][3] if self.voice=='auto' else self.voice
        self.bot=Talk(self.key,self.model,voice,PERSONAS[self.person][2]+self.memo,speech)
        self.bot.state=self.summary();self.bot.event.connect(self.onEvent)
        self.voiceStatus='正在连接';self.bot.start()
    def onEvent(self,k,s):
        if self.sender()!=self.bot:return
        if k=='level':self.level=float(s)
        elif k=='ready':
            self.voiceStatus=s;self.log(s)
            if self.bot.speech and self.autoEnabled() and self.provider!='GPT':warmup(self.voice_id)
        elif k=='listen':
            if s=='正在听…':self.stopBrief()
            self.voiceStatus=s
        elif k=='user':
            self.stopBrief();self.waiting=None
            navigation=skyRoute(s,True)=='console'
            if not self.sky.flow.active and not navigation:self.sky.syncPending=None
            if WINDOWS and type(self.bot)==QwenTalk and self.autoEnabled():warmup(self.voice_id)
            if type(self.bot)==QwenTalk and not navigation:self.sky.flow.editing(s)
            self.sky.job=None;self.nodAt=self.clock;self.msgs.append(('我',s))
            if self.sky.proposal and not self.sky.flow.active and not navigation:self.sky.proposal.reject()
        elif k=='sky' and type(self.bot)==QwenTalk and skyRoute(s,True):self.routeSky(s)
        elif k=='ask' and type(self.bot)==QwenTalk:self.askQwen(self.bot,s)
        elif k in ('views','unhandled') and type(self.bot)==QwenTalk:self.acknowledge(self.bot,k,s)
        elif k=='local':self.local(s)
        elif k=='partial':
            self.partial=s
            if not s:self.prefetched=False
            elif WINDOWS and type(self.bot)==QwenTalk and self.autoEnabled() and not self.prefetched and not self.speakerBusy:
                self.prefetched=prepare(s,self.voice_id)
        elif k=='asr':
            try:self.asr=round(float(s))
            except (ValueError,OverflowError):self.asr=0
        elif k=='latency':self.latency=int(s)
        elif k=='navigate' and type(self.bot)==QwenTalk:
            serial,page=json.loads(s)
            if self.bot.serial!=serial:return
            self.partial='';self.voiceStatus='语音已连接' if self.bot.speech else '文字已连接'
            self.controls.run((page,))
        elif k=='plan' and type(self.bot)==QwenTalk:
            serial,raw,source=json.loads(s)
            if self.bot.serial!=serial:return
            if self.desk.opened:
                self.partial='';self.voiceStatus='语音已连接' if self.bot.speech else '文字已连接'
                self.desk.receive(raw,source);return
            if self.proc:
                self.partial='';self.field.hint();return
            if self.sky.mission.active:
                self.multi.sight.say('自主任务进行中，请先停止，或直接说出新的悬停目标。');return
            self.partial='';self.voiceStatus='语音已连接' if self.bot.speech else '文字已连接'
            self.pageTo('sky');self.sky.receivePlan(raw,source)
        elif k=='answer':
            if self.sky.info=='千跃正在理解指令…':self.sky.info='请查看右侧回复。'
            self.partial=''
            self.msgs.append((self.person,s));self.voiceStatus='语音已连接' if self.bot.speech else '文字已连接'
        elif k=='err':
            if self.sky.info=='千跃正在理解指令…':self.sky.info='请求失败，未播放。'
            self.msgs.append(('系统',s));self.notify(s)
        elif k=='warn':self.notify(s)
        elif k=='end':self.off()
    def askQwen(self,bot,text,chat_only=False):
        self.multi.sight.scene=None
        if not chat_only and self.desk.direct(text):return
        table=self.sky.table
        if not chat_only and table.opened and not re.fullmatch(r'(你好|您好|谢谢|早上好|晚上好|星澜|嗨)[！。!， ]*',text) and not table.active and self.provider=='千跃' and len(text)<221:
            from table_words import BLOCK
            if not re.search(BLOCK+'|相机|机位|识别|看见|看到|画面|图片|视频|跟踪|追踪|是否|有没有|在哪',text):
                bot.cut();self.partial='';table.handle(text,agent_request=True);return
        bot.state=self.summary()
        context=None
        if self.provider=='千跃' and self.multi.proc and (self.page=='cams' or getattr(self.multi,'chosen',False)):
            context=self.multi.selected_images()
        bot.request(text,None,context)
    def acknowledge(self,bot,kind,data):
        if kind=='unhandled':
            if int(data)==bot.serial:self.controls.not_executed()
            return
        serial,labels=json.loads(data)
        if serial!=bot.serial:return
        msg=f'千问已接收 {len(labels)} 张图片 · '+'、'.join(labels)
        self.msgs.append(('视觉',msg));self.log(msg)
    def routeSky(self,s):
        if question(s):self.real.show(s);return
        if self.desk.direct(s):return
        if self.real.handle_goal(s):return
        route=skyRoute(s)
        if not route:return
        if self.desk.handle_route(route,s) or self.desk is not self.field and route.startswith('field:') and self.field.handle_route(route,s):
            if type(self.bot)==QwenTalk:self.bot.cut()
            self.partial='';self.waiting=None;return
        self.multi.sight.scene=None
        self.waiting=None
        if route=='console':
            self.controls.run(commands(s));return
        mission=self.sky.mission
        if self.proc and route in ('sync','open'):
            if route=='sync':
                def snapshot():
                    self.pageTo('sky');self.sky.sync()
                self.enterSimulation(snapshot)
            else:self.enterSimulation()
            return
        if self.proc and (route in ('mission','button','cup') or route.startswith('motion:')):
            from table_words import dispatch
            if dispatch(s) in ('table','camera') or re.search('(?:在仿真中|打开仿真|切到仿真|切换到仿真|打开虚拟桌面)',s):
                self.enterSimulation(lambda:self.routeSky(s));return
            if route=='motion:stop':self.afterRelease=None
            self.field.hint();return
        if route=='mission':
            if type(self.bot)==QwenTalk:self.bot.cut()
            from table_words import dispatch
            cmd=dispatch(s);self.partial=''
            if cmd in ('on','off'):
                enabled=cmd=='on'
                if enabled==self.sky.autoPreview:self.notify(self.sky.modeText())
                elif mission.opened:mission.set_auto()
                else:self.sky.setAuto(enabled)
                return
            if cmd=='camera':
                if self.sky.workspace(False):self.multi.sight.say('已切到相机定位，动作仍在仿真中执行。')
                return
            if cmd=='run' and not mission.opened and self.sky.practice.online and self.sky.workspace('practice'):self.sky.practice.handle(s);return
            multi_goal=cmd=='run' and re.search('交换|对调|互换|换位|叠|排成|排序|间距|它们|它俩|这两只|那两只',s)
            if (multi_goal or cmd in ('table','import','layout','undo','replay','reset','step')) and not self.sky.workspace(True):return
            self.sky.mission.handle(s);return
        if mission.opened:
            if route=='task':
                mission.sight.say(mission.progress());return
            if route.startswith('motion:'):
                mission.transport(route.split(':')[1]);return
            if route=='button' and skyIntent(s)=='预演动作':
                mission.handle('确认预演');return
            if route=='sync' and mission.active:
                mission.sight.say('请先停止自主预演再对齐。');return
        if route=='vision':
            from vision_intent import intent
            if type(self.bot)==QwenTalk:self.bot.cut()
            self.partial=''
            self.multi.sight.handle(*intent(s));return
        if route=='journal':self.sky.flow.show_history();return
        if route=='task':
            flow=self.sky.flow
            space=self.multi.sight.space
            if not flow.active and space.job:
                space.s.say(space.progress());return
            msg=flow.line() if flow.active else flow.last.get('result','还没有执行过任务。')
            self.msgs.append(('星澜',msg));return
        if route=='sync' and self.sky.flow.active:
            self.notify('当前有任务，请先取消任务再对齐。');return
        if route=='sync':
            self.pageTo('sky');self.sky.sync();return
        if route.startswith('motion:'):
            op=route.split(':')[1]
            if op=='stop' and self.multi.sight.space.job:
                self.multi.sight.space.abort()
                if not (self.sky.flow.active or self.sky.playing or self.sky.paused or self.sky.autoPreview or self.sky.proposal or self.sky.syncPending):return
            if self.page!='sky' and op=='stop':
                if type(self.bot)==QwenTalk:self.bot.interrupt()
                return
            self.pageTo('sky')
            if op=='pause' and not self.sky.flow.active and not self.sky.playing and not self.sky.paused:
                self.sky.stopPreview();self.notify('已取消等待中的预演。');return
            if op=='pause' and self.sky.flow.active and self.sky.flow.phase not in ('预演中','已暂停','保存录像'):
                self.sky.stopPreview();return
            planner.transport(self.sky,op)
            if op in ('stop','reset') or self.sky.playing or self.sky.paused:
                self.msgs.append(('仿真预演',self.sky.info))
            if type(self.bot)==QwenTalk:self.bot.state=self.summary()
            return
        if route=='status':
            if self.fresh('J'):
                d=json.loads(self.summary())
                msg='FR3 在线。末端 XYZ 为 '+ '、'.join(map(str,d['EE_xyz_mm']))+' 毫米。'
                if '关节' in s or '七轴' in s:msg='FR3 在线。七轴角度为 '+'、'.join(map(str,d['q_deg']))+' 度。'
                if d['error']:msg+='设备报告错误。'
            else:msg='当前没有 FR3 实时反馈，无法确认位姿。请点右上角「连接 FR3」。'
            self.msgs.append(('FR3 · 实时反馈',msg))
            if type(self.bot)==QwenTalk:self.bot.feedbackReply(msg)
            return
        self.pageTo('sky')
        if route=='button':
            if self.sky.flow.active and '录' in s and self.sky.flow.owned:
                if '停' in s or '结束' in s:self.sky.stopPreview()
                else:self.notify('当前任务已在录制。')
                return
            if type(self.bot)==QwenTalk:self.bot.interrupt()
            self.sky.control.run(s);return
        if route=='cup':
            self.sky.replay();msg='绿杯回放使用历史场景，仅作仿真演示。'
        else:msg='仿真台已打开。'+('直接说出动作，校验通过就会播放。' if self.sky.autoPreview else '说出动作，确认一次即可预演。')
        self.msgs.append(('千跃',msg))
        if type(self.bot)==QwenTalk and self.bot.speech:self.bot.feedbackReply(msg)
    def send(self):
        self.stopBrief()
        s=self.input.text().strip()
        self.waiting=None
        if s and self.attached is None and (question(s) or self.real.goal(s)):
            self.input.clear();self.msgs.append(('我',s));self.routeSky(s);return
        if s and self.attached is None and self.desk.reads(s):
            self.input.clear();self.msgs.append(('我',s));self.desk.direct(s);return
        route=skyRoute(s) if s else ''
        if route and (route in ('console','field:exit') or (self.attached is None and (route in ('mission','field:preview') or self.desk.opened or self.provider=='本地' and route=='vision'))):
            self.input.clear();self.msgs.append(('我',s));self.routeSky(s);return
        if s:
            self.nodAt=self.clock;self.sky.job=None
            if not self.sky.flow.active:self.sky.syncPending=None
        if not s and self.attached is None:return
        if not s:s='请描述这张图中的工作台。'
        if WINDOWS and self.provider=='千跃' and self.autoEnabled():warmup(self.voice_id)
        if self.attached is None and (self.provider=='千跃' or skyRoute(s)=='sync') and skyRoute(s):
            self.input.clear();self.msgs.append(('我',s));self.routeSky(s);return
        if self.provider=='千跃' and not self.probe.data.get('vlm'):
            if not self.attached and any(w in s for w in ['状态','位置','末端','关节','深度','坐标','复位视角','重置视角']):
                self.input.clear();self.msgs.append(('我',s));self.local(s);return
            if self.attached is None:self.waitForEngine('chat',s)
            else:self.notify('千跃尚未就绪，已保留图片和文字。')
            return
        if self.provider=='本地' or self.provider=='GPT' and not self.key:
            if self.attached is not None:self.settings();return
            self.input.clear();self.msgs.append(('我',s));self.local(s);return
        if self.provider=='其他' and self.attached and not self.customVision:self.notify('请在「其他 API」确认模型支持附图。');return
        if not self.bot:self.startBot(False)
        if self.bot:
            self.msgs.append(('我',('▧  ' if self.attached else '')+s));self.input.clear()
            if type(self.bot)==QwenTalk:self.sky.flow.editing(s)
            self.bot.state=self.summary()
            if type(self.bot)==QwenTalk and self.attached is None:self.askQwen(self.bot,s)
            else:self.bot.request(('本次所附图像来自 '+self.attachedName+'。' if self.attached else '')+s,self.attached)
            self.attached=None;self.attachedName=''
    def local(self,s):
        if '深度图' in s and self.multi.proc:
            self.pageTo('cams');i=self.multi.active;self.multi.depth[i]=True;r=f'已选择 {i+1} 号深度图。' if self.multi.get(i,'D') is not None else '当前机位暂无画面。'
        elif '深度图' in s:self.pageTo('robot');self.setMode('DEPTH');r='已切换到深度视图。' if self.mode=='DEPTH' else '请先连接 D435i。'
        elif '深度' in s and self.multi.proc:
            r='   '.join(f'{k} 号中心 {v} mm' for k,v in json.loads(self.summary()).get('camera_centers_mm',{}).items() if v) or '暂无有效中心深度。'
        elif '复位视角' in s or '重置视角' in s:self.reset();self.setMode('3D');r='三维视角已复位。'
        elif any(w in s for w in ['状态','位置','末端','关节','深度','坐标']):
            if self.fresh('J'):
                d=json.loads(self.summary());r='末端 XYZ（mm） '+str(d['EE_xyz_mm'])+'，模式 '+d['mode']+'。'
                if '关节' in s:r='J1–J7（°） '+str(d['q_deg'])
                elif '深度' in s:r='中心深度 '+str(d['D435i_center_mm'])+' mm' if d['D435i_center_mm'] else '中心深度不可用。'
            else:r='FR3 尚未连接。点击顶部「连接 FR3」读取数据。'
        else:r='本地模式可查末端位置、关节角和深度。自由对话可在设置中选择千跃或 GPT。'
        self.msgs.append(('本地助手',r))
    def attach(self):
        if self.provider=='其他' and not self.customVision:self.notify('请在「其他 API」允许手动附图。');return
        if self.page=='cams' or (self.multi.proc and (self.page!='robot' or self.provider=='千跃')):self.multi.attach();return
        if self.attached:self.attached=None;self.notify('已移除附图');return
        if not self.fresh('C'):self.notify('请先连接 FR3，或在「深度相机」开启相机');return
        if self.provider=='本地' or self.provider=='GPT' and not self.key:self.settings();return
        from PyQt5.QtCore import QBuffer,QIODevice
        buf=QBuffer();buf.open(QIODevice.WriteOnly);self.mainFrame('C').save(buf,'JPG',88)
        self.attached=base64.b64encode(bytes(buf.data())).decode();self.attachedName='D435i 彩色'
        self.notify('已附上这一帧，发送消息时将交给'+self.provider+'。再次点击可移除。')
    def snap(self):
        k='D' if self.mode=='DEPTH' or self.mode=='3D' and self.small=='DEPTH' else 'C'
        if not self.fresh(k):self.notify('没有可保存的实时画面，请先连接设备');return
        folder=BASE/'captures';folder.mkdir(exist_ok=True)
        path=folder/(datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'_'+k+'.png')
        self.notify('已保存至 captures / '+path.name if self.mainFrame(k).save(str(path)) else '保存失败')
    def dialog(self,name):
        d=QDialog(self);d.setWindowTitle(name);d.resize(545,480)
        v=QVBoxLayout(d);v.setContentsMargins(26,24,26,22);v.setSpacing(12)
        d.setStyleSheet('QDialog{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #102d48,stop:.46 #091525,stop:1 #151c38)}')
        v.addWidget(DialogTitle(self,name))
        return d,v
    def settings(self,tab=None):
        mission=self.sky.mission
        if mission.active:
            if mission.phase in ('播放中','预演中'):mission.transport('pause')
            elif mission.phase not in ('已暂停','待确认'):mission.transport('stop')
        self.sky.stopPreview()
        setup(self,tab=tab)
    def startModel(self):start_model(self)
    def clearKey(self,d):
        self.off();self.key='';self.attached=None;d.reject();self.notify('已清除本次运行的密钥')
    def history(self,logs=False):
        d,v=self.dialog('设备日志' if logs else '本次会话');d.resize(660,570)
        text=QPlainTextEdit();text.setReadOnly(True);text.setPlainText('\n'.join(self.logs) if logs else '\n\n'.join(a+'   ·   '+b for a,b in self.msgs));v.addWidget(text)
        def save():
            path=QFileDialog.getSaveFileName(d,'保存到本机','RUA.txt','Text (*.txt)')[0]
            if path:
                try:Path(path).write_text(text.toPlainText(),encoding='utf8')
                except OSError:QMessageBox.warning(d,'保存失败','无法写入该文件。')
        row=QHBoxLayout();v.addLayout(row)
        b=QPushButton('导出文本');b.clicked.connect(save);row.addWidget(b)
        if logs:
            b=QPushButton('OpenRUA 自检');b.clicked.connect(lambda:(d.accept(),self.doctor()));row.addWidget(b)
        if not logs:
            b=QPushButton('清空会话');b.clicked.connect(lambda:(self.off(),self.welcome(),d.accept()));row.addWidget(b)
        b=QPushButton('关闭');b.clicked.connect(d.reject);row.addWidget(b);d.exec_()
    def setMode(self,k):
        if k in ('DEPTH','RGB') and not self.multi.proc:
            self.multi.switch()
        if k=='DEPTH' and not self.fresh('D') and not self.multi.proc:self.notify('请连接 D435i 以查看对齐深度');return
        if k=='3D' and not self.studio:self.notify('OpenGL 不可用');return
        if k!='3D':self.small=k
        self.mode=k
    def fullscreen(self):self.showNormal() if self.isFullScreen() else self.showFullScreen()
    def posAt(self,e):return QPointF((e.x()-self.ox)/self.scale,(e.y()-self.oy)/self.scale)
    def hit(self,pt):
        for k,r,fn,tip in reversed(self.buttons):
            if r.contains(pt):return k,fn,tip
        return '',None,''
    def mouseMoveEvent(self,e):
        pt=self.posAt(e)
        if self.drag:
            dx=pt.x()-self.drag.x();dy=pt.y()-self.drag.y()
            if self.sky.mission.opened:
                a=self.sky.mission;a.az-=dx*.009;a.el=max(.06,min(1.4,a.el+dy*.008));self.drag=pt;return
            self.az-=dx*.009;self.el=max(-.55,min(1.35,self.el+dy*.008));self.drag=pt
            return
        self.look=(max(-1.,min(1.,(pt.x()-992-self.chatW/2)/600)),max(-1.,min(1.,(pt.y()-240)/500)))
        k,fn,tip=self.hit(pt)
        if k!=self.hover:
            self.hover=k;QToolTip.hideText()
            if tip:QToolTip.showText(e.globalPos(),tip,self)
            self.setCursor(Qt.PointingHandCursor if k else Qt.ArrowCursor)
    def mousePressEvent(self,e):
        if e.button()!=Qt.LeftButton:return
        pt=self.posAt(e);self.press=self.hit(pt)[0]
        if self.sky.mission.opened and not self.press and QRectF(32,178,680,455).contains(pt):
            self.drag=pt;self.setCursor(Qt.ClosedHandCursor);return
        if self.page=='robot' and not self.press and self.mode in ('3D','SPACE') and QRectF(26,105,949,550).contains(pt):
            self.drag=pt;self.setCursor(Qt.ClosedHandCursor)
    def mouseReleaseEvent(self,e):
        if self.drag:self.drag=None;self.setCursor(Qt.ArrowCursor);return
        k,fn,_=self.hit(self.posAt(e))
        if k and k==self.press:fn()
        self.press=''
    def wheelEvent(self,e):
        if self.sky.mission.opened and QRectF(32,178,680,455).contains(self.posAt(e)):
            a=self.sky.mission;a.zoom=max(.6,min(1.8,a.zoom*(1.12 if e.angleDelta().y()>0 else .89)));return
        if self.page=='robot' and self.mode in ('3D','SPACE') and QRectF(26,105,949,550).contains(self.posAt(e)):self.zoom=max(.56,min(1.8,self.zoom*(1.12 if e.angleDelta().y()>0 else .89)))
    def keyPressEvent(self,e):
        if e.key()==Qt.Key_Escape and self.capturing:
            self.multi.sight.space.capture.cancel()
            e.accept();return
        if e.key()==Qt.Key_Escape:
            if self.field.reader is not None:
                if self.fr3.busy or self.field.active:self.field.transport('stop')
                else:self.field.close()
                e.accept();return
            s=self.sky
            if self.afterRelease:
                self.afterRelease=None;self.notify('已取消进入仿真。');e.accept();return
            if s.mission.opened and s.mission.active:
                s.mission.transport('stop');e.accept();return
            if self.waiting or s.syncPending or s.flow.active or s.playing or s.paused or s.job or s.proposal or s.control.proc:
                self.waiting=None;s.stopPreview();self.notify('已停止仿真。');e.accept();return
            if self.page=='sky':
                if type(self.bot)==QwenTalk:self.bot.cut()
                if s.bot:s.bot.cut()
        if e.key()==Qt.Key_F11:self.fullscreen()
        if e.key()==Qt.Key_Escape and self.isFullScreen():self.showNormal()
    def button(self,k,x,y,w,h,fn,tip=''):
        self.buttons.append((k,QRectF(x+getattr(self,'extraX',0),y+self.extraY,w,h),fn,tip));return self.hover==k
    def tool(self,p,k,x,y,fn,tip):
        hot=self.button(k,x-18,y-18,36,36,fn,tip)
        box(p,x-17,y-17,34,34,'#193444' if hot else '#101e2e','#315264' if hot else '#273749',8)
        icon(p,k,x,y,C if hot else '#c1d5e9',18)


    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHints(p.Antialiasing|p.SmoothPixmapTransform|p.TextAntialiasing)
        p.fillRect(self.rect(),QBrush(grad(0,0,self.width(),self.height(),'#08182a','#050c18','#0a1327')))
        p.translate(self.ox,self.oy);p.scale(self.scale,self.scale)
        self.buttons=[];t=self.clock
        p.save();p.translate(0,-self.tall);self.extraY=-self.tall
        halo(p,145,0,316,'#169dcc',37)
        halo(p,1100+self.extra,0,420,'#4b60de',27)
        mark(p,31,21,42);title(p,85,51,'RUA',31)
        label(p,167,42,'4.3  /  XINGLAN',14,'#a8bacd',True,True)
        for x,txt,k,fn in [(321,'千跃中枢','wave',lambda:self.pageTo('dive')),(454,'机械臂','cube',lambda:self.pageTo('robot')),(582,'深度相机','cam',lambda:self.pageTo('cams')),(722,'仿真预演','swap',self.enterSimulation),(856,'模型 / API','key',self.settings)]:
            on=k==dict(dive='wave',robot='cube',cams='cam',sky='swap')[self.page];hot=self.button(k+'nav',x-10,9,119,66,fn)
            if on or hot:
                box(p,x-9,18,119,46,grad(x,18,x+95,64,'#154153','#10233a') if on else '#142c40','#2d6577' if on else '#27445e',13)
            c=C if on or hot else MUT;icon(p,k,x+10,41,c,19);label(p,x+31,41,txt,16,c,on)
            if on:
                box(p,x-4,78,99,3,grad(x-4,78,x+95,78,BLUE,C),None,1)
                halo(p,x+45,79,24,C,55)
        line(p,26,81,1474+self.extra,81)
        p.translate(self.extra,0);self.extraX=self.extra
        if self.recorder.active:
            hot=self.button('stoprec',997,19,179,44,self.recorder.stop,'停止录制并保存 MP4')
            box(p,997,19,179,44,'#622c3b' if hot else '#3b202d','#cc5364',10)
            mid(p,1087,41,'●  '+self.recorder.elapsed+'   停止录制',15,'#ffa3a6',True)
        else:label(p,1012,41,datetime.datetime.now().strftime('%H:%M:%S'),17,MUT,False,True)
        self.tool(p,'setting',1398,41,self.settings,'模型与语音设置');self.tool(p,'full',1454,41,self.fullscreen,'切换全屏  F11')
        b='断开 FR3' if self.proc else '连接 FR3'
        hot=self.button('connect',1203,19,154,44,self.connectDevice,'连接 FR3。相机在「深度相机」页单独开启')
        box(p,1203,19,154,44,'#153f42' if hot else '#102c34','#39867f' if hot else '#205e63',10)
        icon(p,'plug',1235,41,C,20);label(p,1257,41,b,16,C,True)
        if not self.recorder.active:
            icon(p,'shield',1112,41,MUT);label(p,1129,41,'断开中' if self.stopping else '真机控制' if self.fr3.on else '真机' if self.proc else '仿真' if self.page=='sky' else '离线',13,MUT)
        p.restore();self.extraX=self.extraY=0
        if self.page=='dive':dashboard(self,p,t)
        elif self.page=='cams':self.multi.paint(p,t)
        elif self.page=='sky':self.sky.paint(p,t)
        elif self.field.opened:self.field.view.paint(p,t)
        elif self.mode=='REAL':self.real.draw(p,t if self.effects else 0)
        elif self.mode=='SPACE':self.multi.sight.space.paint(p)
        else:self.stage(p,t);self.telemetry(p)
        conversation(self,p,t)
        p.save();p.translate(0,self.tall);self.extraY=self.tall
        footer(self,p);self.extraY=0
        if time.monotonic()<self.until:
            box(p,208,874,632,48,'#132d3c','#376276',10);mid(p,524,898,self.status,15,TXT,False,False,610)
        p.restore();p.end()
    def fieldButton(self,p,x,y,w):
        pending=self.field.reader is not None
        hot=self.button('fieldOff' if pending else 'fieldOn',x,y,w,40,self.field.close if pending else self.field.activate,
            '机械臂停下并关闭控制' if pending else '确认一次现场安全，之后星澜听到指令就直接驱动 FR3')
        box(p,x,y,w,40,grad(x,y,x+w,y,'#8afde6' if hot else '#54e8d4','#76bcff'),None,10)
        mid(p,x+w/2,y+20,'正在开启… 取消' if pending else '开启真机控制',15,'#061829',True)
    def stage(self,p,t):
        p.save();clip(p,28,104,944,564,17)
        box(p,28,104,944,564,grad(0,104,0,668,'#101d2e','#0d1929','#0b1726'),None,17)
        if self.mode=='3D' and self.studio:
            if not self.effects:t=0
            halo(p,538,352,476,'#155481',61)
            halo(p,670,380,260,'#30367e',40)
            orbit(p,559,383,238,t)
            h=490;w=734;left=198;top=151
            key=(tuple(round(a,3) for a in self.q),round(self.az,3),round(self.el,3),round(self.zoom,2))
            if self.cache!=key:
                fac=1.45
                self.im,b,ee,r=self.studio.render(self.q,int(w*fac),int(h*fac),self.az,self.el,self.zoom)
                self.shift=min(72,max(0,458-b[0]/fac-left))
                self.proj=[(i/fac+left+self.shift,j/fac+top) for i,j in (b,ee)];self.radius=r/fac;self.cache=key
            (x,y),(ex,ey)=self.proj
            platform(p,x,y,t,min(162,self.radius*.248,max(90,(x-300)*.78)))
            p.drawImage(QRectF(left+self.shift,top,w,h),self.im)
            self.multi.sight.overlay(p,(x,y),self.radius,self.az,self.el)
            if 110<ex<857 and 187<ey<605:
                halo(p,ex,ey,17,C,80);dot(p,ex,ey,3,C)
                p.setBrush(Qt.NoBrush);p.setPen(pen(color(C,175),1));p.drawEllipse(QPointF(ex,ey),9+sin(t*2),9+sin(t*2))
                d=-1 if ex>750 else 1
                line(p,ex+10*d,ey,ex+31*d,ey+20,'#4ca6ae');line(p,ex+31*d,ey+20,ex+80*d,ey+20,'#4ca6ae')
                mid(p,ex+57*d,ey+8,'TCP',13,C,True,True)
        else:
            k='C' if self.mode=='RGB' else 'D'
            pix=self.mainFrame(k) or QImage()
            box(p,28,104,944,564,'#050b12');photo(p,pix,28,104,944,564,False)
            if not self.fresh(k):
                box(p,28,104,944,564,color('#060b11',129));mid(p,500,385,'相机未连接' if not self.multi.proc else '等待画面',21)
            else:
                line(p,488,386,512,386,C,2);line(p,500,374,500,398,C,2)
                if self.centerDepth():box(p,443,411,114,31,color(BG,209));mid(p,500,426,str(self.centerDepth())+' mm',15,C,False,True)
            box(p,28,104,944,90,grad(0,104,0,194,color(BG,233),color(BG,0)))
        label(p,54,141,'FRANKA  FR3',22,TXT,True)
        st='实时同步' if self.live() else ('释放中' if self.stopping else ('连接中' if time.monotonic()-self.started<12 else '信号不全')) if self.proc else '离线预览'
        c=C if self.live() else '#edbe78' if self.proc else '#98b0cc'
        box(p,223,128,94,26,color('#0c1727',218),color(c,72),13);dot(p,238,141,3,c);label(p,249,141,st,12,c,True)
        box(p,635,121,271,40,'#0a1420','#24394c',10)
        for i,(k,name) in enumerate([('3D','数字孪生'),('RGB','彩色图'),('DEPTH','深度图')]):
            x=639+i*89;on=self.mode==k
            hot=self.button('view'+k,x,123,87,36,lambda k=k:self.setMode(k))
            if on or hot:box(p,x,125,85,32,'#1b414a' if on else '#15293a',None,7)
            mid(p,x+42,141,name,14,C if on else MUT,on)
        self.tool(p,'cam',933,141,self.snap,'保存当前相机画面')
        hot=self.button('realDesk',333,121,156,40,self.real.show,'夹爪、腕部对位与真机执行记录')
        box(p,333,121,156,40,grad(333,121,489,161,'#91fbe9' if hot else C,'#70bcff'),None,10)
        icon(p,'activity',358,141,'#082132',18);mid(p,421,141,'真机反馈',15,'#082132',True)
        hot=self.button('depthAudit',500,121,122,40,lambda:self.multi.sight.handle('space_check'),'只读检查 01 和 03 的深度参考与桌面高度差')
        box(p,500,121,122,40,'#1b4551' if hot else '#13273e','#345475',10)
        mid(p,561,141,'标定诊断',15,BLUE,True)
        if self.mode=='3D':
            hot=self.button('spaceOpen',53,319,159,38,lambda:self.multi.sight.handle('space_open'))
            box(p,53,319,159,38,'#195051' if hot else '#103037','#246063',9)
            mid(p,132,338,'空间工作台  ↗',15,C,True)
            from analysis_ui import show_analysis
            hot=self.button('spatialAnalysis',53,369,159,38,lambda:show_analysis(self),'仅分析本机已有采集文件')
            box(p,53,369,159,38,'#1f455a' if hot else '#12273e','#335875',9)
            mid(p,132,388,'空间分析  ↗',15,BLUE,True)
            label(p,55,198,'末端位置   /   mm',14,MUT,True)
            for j,k in enumerate('XYZ'):
                yy=231+j*31;label(p,56,yy,k,15,[C,BLUE,'#ad98fc'][j],True,True)
                num=self.raw['O_T_EE'][j+12]*1000 if self.fresh('J') else None
                label(p,80,yy,f'{num:8.1f}' if num!=None else '      —',17,TXT,False,True)
            for i,(k,fn,tip) in enumerate([('plus',lambda:setattr(self,'zoom',min(1.8,self.zoom*1.12)),'放大'),('minus',lambda:setattr(self,'zoom',max(.56,self.zoom*.88)),'缩小'),('reset',self.reset,'重置视角')]):self.tool(p,k,933,525+44*i,fn,tip)
            x=53;y=469;w=232;h=171
            p.save();clip(p,x,y,w,h,11);box(p,x,y,w,h,'#081320')
            k='C' if self.small=='RGB' else 'D'
            if self.fresh(k):photo(p,self.mainFrame(k),x,y,w,h-36)
            else:
                iris(p,x+w/2,y+74,31,t,BLUE)
                icon(p,'cam',x+w/2,y+74,BLUE,18)
                mid(p,x+w/2,y+121,'深度相机未连接',13,MUT)
            box(p,x,y,w,44,grad(x,y,x,y+44,color(BG,212),color(BG,0)),None,0)
            label(p,x+13,y+17,'D435i   /   '+self.small,13,TXT,True,True)
            mid(p,x+w-43,y+17,'实时' if self.fresh(k) else '离线',12,TXT)
            label(p,x+14,y+h-18,'中心深度',13,MUT);label(p,x+83,y+h-18,str(self.centerDepth())+' mm' if self.fresh('D') and self.centerDepth() else '—',14,TXT,False,True)
            icon(p,'swap',x+w-23,y+h-18,C,17);p.restore()
            hot=self.button('peek',x,y,w,h-36,lambda:self.setMode(self.small),'放大相机画面')
            self.button('swap',x,y+h-36,w,36,self.swap,'切换彩色 / 深度')
            box(p,x,y,w,h,Qt.transparent,C if hot else '#345068',11)
            h=self.real.status()['telemetry']['hand']
            label(p,731,606,f"实测开度  {h['width_mm']:.2f} mm" if h else '夹爪开度未知',13,C if h else MUT,w=178)
            icon(p,'rotate',737,638,DIM,17);label(p,754,638,'拖动旋转  ·  滚轮缩放',13,MUT)
        p.restore();box(p,28,104,944,564,Qt.transparent,LINE,17)
    def swap(self):
        if not self.fresh('D'):self.notify('没有实时深度流');return
        self.small='DEPTH' if self.small=='RGB' else 'RGB'
    def telemetry(self,p):
        surface(p,28,685,944,181,self.clock if self.effects else 0,BLUE)
        self.fieldButton(p,302,697,206)
        icon(p,'activity',64,719,C,20);label(p,85,719,'关节角度',18,TXT,True)
        label(p,183,720,'/  JOINTS',13,DIM,True,True)
        label(p,521,719,'模式  '+str(self.raw['mode'])+'    ·    当前错误标志  '+str(self.raw['error']) if self.fresh('J') else '未收到实时关节数据',13,MUT,False,False,422,Qt.AlignRight)
        line(p,54,745,945,745)
        for j in range(7):
            x=59+j*129
            box(p,x-9,758,112,88,'#101f32',None,9)
            label(p,x,775,'J0'+str(j+1),14,BLUE,True,True)
            ok=self.fresh('J')
            label(p,x,803,f'{math.degrees(self.q[j]):+.1f}°' if ok else '— —',22,TXT if ok else DIM,True,True)
            box(p,x,831,94,5,'#22354a',None,2)
            if ok:
                a,b=LIMITS[j];z=max(0,min(94,94*(self.q[j]-a)/(b-a)))
                box(p,x,831,z,5,grad(x,831,x+94,831,'#598cf3',C),None,2);dot(p,x+z,833.5,4,C)
            else:
                for i in range(9):line(p,x+5+i*10,831,x+5+i*10,835,'#38536d')
    def hint(self,s):
        self.stopBrief()
        self.msgs.append(('我',s));self.local(s)
    def toggleVoice(self):
        if self.bot and self.bot.speech:
            previous=self.bot;self.off()
            if type(previous)==QwenTalk and self.probe.data.get('vlm'):
                self.startBot(False);self.bot.memory=previous.memory.copy()
            return
        previous=self.bot
        if previous:self.off()
        self.startBot(True)
        if type(previous)==QwenTalk and type(self.bot)==QwenTalk:
            self.bot.memory=previous.memory.copy()
if __name__=='__main__':
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling,True)
    app=QApplication(sys.argv);app.setStyleSheet(STYLE);app.setFont(font(15))
    from login import authenticate
    app.setQuitOnLastWindowClosed(False)
    if not authenticate():sys.exit(0)
    app.setQuitOnLastWindowClosed(True)
    if '--icon' in sys.argv:iconfile();sys.exit()
    if '--voice-check' in sys.argv:
        from speech_brief import synth,shutdown
        import wave
        try:
            pcm=synth('我在，今天想试试什么动作？',QwenTalk('',False))
            with wave.open(sys.argv[-1],'wb') as out:
                out.setparams((1,2,24000,0,'NONE',''));out.writeframes(pcm)
        finally:shutdown()
        sys.exit()
    if '--cup' in sys.argv:
        from cup_demo import CupReplay
        replay=CupReplay();rect=app.primaryScreen().availableGeometry()
        width=int(min(1580,rect.width()*.94,rect.height()*1.56))
        replay.resize(width,round(width*9/16))
        if '--preview' in sys.argv:
            replay.t=18.9;replay.grab().save(sys.argv[-1]);sys.exit()
        replay.show();replay.begin();sys.exit(app.exec_())
    lock=QLockFile(str(Path(QStandardPaths.writableLocation(QStandardPaths.TempLocation))/'xinglan-robot-agent-qt.lock'))
    if '--preview' not in sys.argv and not lock.tryLock(150):
        QMessageBox.information(None,'RUA','控制台已经在运行。');sys.exit()
    ui=Console()
    if '--observe-fr3' in sys.argv and '--preview' not in sys.argv:
        ui.pageTo('robot');QTimer.singleShot(800,lambda:ui.controls.feedback(True) if ui.page=='robot' and not ui.proc else None)
    elif "--skydive" in sys.argv:ui.page="sky"
    elif '--dashboard' in sys.argv:ui.pageTo('dive')
    elif ui.studio and '--mission' in sys.argv:ui.sky.mission.open()
    else:ui.pageTo('robot')
    if '--preview' in sys.argv:
        ui.resize(1500,930);ui.show()
        QTimer.singleShot(2800,lambda: (ui.grab().save(sys.argv[-1]),ui.close(),app.quit()))
    else:
        ui.show()
        if ui.effects and '--no-intro' not in sys.argv:ui.appearance(False)
    sys.exit(app.exec_())
