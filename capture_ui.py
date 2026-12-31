"""Explicit local acquisition for the diagnostics panel. Never starts the motion interface."""
import time
from pathlib import Path
from PyQt5.QtCore import QStandardPaths,QUrl
from PyQt5.QtGui import QDesktopServices
from calibration_capture import Batch,COUNT,Reject,save
from art import *

class Capture:
    def __init__(self,w):
        self.w=w
        self.active=False
        self.visible=False
        self.path=None
        self.status='等待启动'
        self.count=0
        self.result={}
        self.failed=False
    def show(self):
        self.visible=True
    def back(self):
        if self.active:self.cancel()
        self.visible=False
    def open_report(self):
        if self.path and not QDesktopServices.openUrl(QUrl.fromLocalFile(str((self.path/'report.html').resolve()))):
            self.w.s.say('请从采集目录打开 report.html。')
    def busy(self):
        w=self.w;u=w.u;s=u.sky
        return (u.stopping or u.recorder.active or
                s.flow.active or s.mission.opened or s.playing or s.paused or s.proposal or s.syncPending or
                u.field.active or (w.job and w.job[0]!='space_check'))
    def start(self):
        w=self.w;u=w.u;m=w.m
        if not self.visible or self.active or u.page!='robot':return
        if not (u.field.audit_visible if u.field.opened else w.audit_visible and u.mode=='SPACE'):return
        if self.busy() or not w.enabled or not m.proc or m.stopping or m.shared:
            w.s.say('当前有其他任务或相机未就绪，未开始采集。');return
        root=QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        if not root:w.s.say('找不到文档目录，未开始采集。');return
        self.root=Path(root)/'RUA'/'calibration'
        self.owned=u.proc is None
        if self.owned:u.connectDevice(jointsOnly=True)
        if not u.proc or not u.jointsOnly:
            w.s.say('FR3 反馈不可用，未开始采集。');return
        self.reader=u.proc
        self.camera=m.proc
        self.batch=Batch(w.s.review.cal)
        self.result={}
        self.count=0
        self.path=None
        self.active=True
        self.failed=False
        self.status='等待 FR3 空闲反馈和三路画面'
        self.deadline=time.monotonic()+30
        self.next_at=0.
    def cancel(self,reason='已取消，本批未保存'):
        if not self.active:return
        self.active=False
        w=self.w;u=w.u
        if w.m.proc is self.camera and not w.m.stopping:self.camera.write(b'a')
        self.batch=None
        if self.owned and u.proc is self.reader and not u.stopping and u.field.reader is not self.reader:
            u.connectDevice()
        self.camera=self.reader=None
        self.failed=not self.path
        self.status=reason
        if not w.m.quitting:w.s.say(reason)
    def receive(self,method,*args):
        try:method(*args)
        except Reject as e:self.cancel(str(e)+'，本批未保存')
        except Exception as e:
            self.w.u.log('采集数据异常 · '+type(e).__name__)
            self.cancel('采样数据无效，本批未保存')
    def frame(self,i,p):
        if self.active:self.receive(self.batch.frame,i,p)
    def state(self,s):
        if self.active:self.receive(self.batch.state,s)
    def tick(self,now):
        if not self.active:return
        w=self.w;u=w.u;m=w.m
        here=u.field.audit_visible if u.field.opened else u.mode=='SPACE' and w.audit_visible
        if u.page!='robot' or not here or not w.enabled:self.back();return
        if self.reader is not u.proc or m.proc is not self.camera or m.stopping or self.busy():
            self.cancel((u.readerError or '连接或任务状态发生变化')+'，本批未保存');return
        b=self.batch
        if now>=self.deadline:
            self.cancel('采集超时，'+self.status+'，本批未保存');return
        if b.states and now-u.ts.get('J',0)>.8:self.cancel('FR3 反馈中断，本批未保存');return
        if len(b.states)<4:return
        if b.key:
            missing='、'.join(f'0{i+1}' for i in range(3) if i not in b.pending)
            self.status='等待机位 '+missing if missing else '正在匹配关节反馈'
            if now-self.issued>5:self.cancel(self.status+'超时，本批未保存');return
            try:paired=b.pair()
            except Reject as e:self.cancel(str(e)+'，本批未保存');return
            if not paired:return
            self.count=len(b.rows)
            self.result=b.last.copy()
            self.next_at=now+.5
            self.status='核对下一组静态读数'
            if self.count==COUNT:
                try:self.path=save(b,self.root,w.audit.snapshot())
                except Exception as e:
                    u.log('采集保存失败 · '+type(e).__name__)
                    self.cancel('未能保存完整批次，请检查磁盘和目录权限');return
                self.cancel('已保存 3 组静态样本，含三路画面和 FR3 反馈。仅供标定分析。')
            return
        if now<self.next_at:return
        missing=[f'0{i+1}' for i in range(3) if m.get(i,'C') is None]
        if missing:self.status='等待机位 '+'、'.join(missing);return
        if not b.rows and w.job and now<self.deadline-22:
            self.status='等待双视角桌面诊断';return
        self.issued=now
        self.camera.write(b.request())

def draw_capture(w,p,button):
    a=w.capture
    amber='#ffc078'
    label(p,51,143,'标定采集',23,TXT,True)
    label(p,179,143,'RGB-D   /   FR3',14,C,True,True,w=157)
    if not a.active:
        from analysis_ui import show_analysis
        button('Analysis',355 if a.path else 505,'空间分析 ↗',lambda:show_analysis(w.u,a.path.parent if a.path else None))
    if a.path:button('Report',505,'查看报告 ↗',a.open_report)
    if a.active:button('Stop',655,'取消采集',a.cancel)
    else:button('Start',655,'再采一批' if a.path else '开始采集',a.start)
    button('Return',805,'返回诊断',a.back)
    for i,name in enumerate(('固定视角','腕部视角','固定视角')):
        x=49+305*i
        img=w.m.get(i,'C')
        box(p,x,189,291,330,'#0c1729','#2c425e',13)
        dot(p,x+21,215,4,C if img is not None else MUT)
        label(p,x+36,215,f'0{i+1}    {name}',16,TXT,True)
        label(p,x+168,215,'实时画面' if img is not None else '等待画面',13,C if img is not None else MUT,w=105,align=Qt.AlignRight)
        box(p,x+13,242,264,198,'#111e32',None,4)
        if img is not None:photo(p,img,x+13,242,264,198,False)
        item=a.result.get(i)
        for j,(title,value) in enumerate([('有效深度',f"{item['valid_pct']:.1f} %" if item else '—'),
                                          ('反馈时间差',f"{item['offset_ms']:+.1f} ms" if item else '—')]):
            label(p,x+19,465+30*j,title,14,MUT)
            label(p,x+137,465+30*j,value,15,C if item else MUT,True,True,133,Qt.AlignRight)
    box(p,49,540,901,153,'#102139','#284865',12)
    label(p,74,572,'静态采样     /     单姿态',18,TXT,True)
    label(p,761,572,f'{a.count:02}   /   03  组',18,C,True,True,162,Qt.AlignRight)
    for i in range(3):
        box(p,74+i*287,603,278,7,C if i<a.count else BLUE if i==a.count and a.active else '#263e58',None,3)
    label(p,74,650,a.status,16,amber if a.failed else C,True,w=839)
    label(p,53,734,'保持机械臂静止。开始后将读取 FR3，并在本机文档目录保存三路彩色图、深度图和关节反馈。',15,TXT,w=890)
    label(p,53,777,'画面按主机接收时间匹配。上方指标来自本批最近一组，实时预览会继续更新。',14,MUT,w=890)
    label(p,53,821,'文档  /  RUA  /  calibration     ·     仅供分析，不更新外参或指尖 TCP，不发送运动指令。',14,amber,True,w=890)
