"""RUA side of real FR3 control. Shares the feedback connection with live_control.py."""
import itertools,json,time
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QMessageBox
from live_plan import LOW,HIGH
import numpy as np

class LiveArm:
    """One confirmation enables motion. The heartbeat ends with this window."""
    def __init__(self,ui):
        self.u=ui;self.ids=itertools.count(1)
        self.timer=QTimer(ui);self.timer.setInterval(100);self.timer.timeout.connect(self.beat)
        self.clear()
        self.low,self.high=LOW.copy(),HIGH.copy()
        self.done=None;self.event=None
    def clear(self):
        self.on=False;self.asked=0.;self.job=None;self.paused=False
        self.index=self.total=0;self.text='';self.started=0.;self.last=None;self.last_at=0.
    @property
    def busy(self):return self.job is not None
    def confirm(self):
        return QMessageBox.question(self.u,'开启星澜真机控制',
            '确认现场安全：人已离开机械臂活动范围，急停按钮就在手边。\n\n'
            '开启后，星澜听到指令会直接驱动 FR3，不再逐步确认。\n说“停”或按 Esc 立即停止。',
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes
    def send(self,**d):
        p=self.u.proc
        if p is None or self.u.stopping:return False
        p.write(json.dumps(d,ensure_ascii=False).encode()+b'\n');return True
    def beat(self):
        if not self.send(op='beat'):self.lost()
    def enable(self):
        if self.on or self.asked:return
        if self.send(op='enable'):self.asked=time.monotonic();self.timer.start()
    def disable(self):
        if self.on or self.asked:self.send(op='disable')
        self.timer.stop();self.lost()
    def lost(self):
        """Connection gone. The executor stops by itself when the heartbeat ends."""
        job=self.job;done=self.done;last=self.last
        self.timer.stop();self.clear();self.done=self.event=None
        if job and done:done('LOST',dict(last or {},reason='控制连接已断开，机械臂应已停住，请看现场'))
    def run(self,label,steps,done=None,repeat=1,seconds=0,event=None):
        """With event the program stays open: add steps with more(), end it with finish()."""
        if not self.on or self.busy:return False
        n=next(self.ids)
        if not self.send(op='run',id=n,label=label,steps=steps,repeat=repeat,seconds=seconds,**(dict(open=True) if event else {})):return False
        self.job=n;self.done=done;self.event=event;self.index=0;self.total=len(steps);self.text='读取起点';self.paused=False
        self.started=time.monotonic()
        return True
    def more(self,steps):
        if not self.busy or not self.event:return False
        self.total+=len(steps);return self.send(op='more',id=self.job,steps=steps)
    def finish(self):
        return self.busy and self.send(op='finish',id=self.job)
    def stop(self):
        if not self.busy:return False
        self.send(op='stop');self.text='正在停止';return True
    def pause(self):
        if self.busy and not self.paused:self.send(op='pause');self.paused=True;return True
        return False
    def resume(self):
        if self.busy and self.paused:self.send(op='resume');self.paused=False;return True
        return False
    def handle(self,d):
        e=d.get('event')
        if e=='READY':
            self.low,self.high=np.array(d['low'],float),np.array(d['high'],float)
            self.on=True;self.asked=0.;return
        if e=='OFF':return
        if e=='REFUSED' and self.asked:
            self.timer.stop();self.clear()
            self.u.field.refused(str(d.get('reason','')));return
        if d.get('id')!=self.job or self.job is None:return
        if e=='STEP':self.index,self.total,self.text=d['index'],d['total'],d['text']
        elif e=='PAUSED':self.text='已暂停'
        elif e in ('REACHED','REJECTED'):
            self.last=d;self.last_at=time.monotonic()
            if self.event:self.event(e,d)
        elif e in ('DONE','STOPPED','FAILED','REFUSED'):
            done=self.done;self.last=d;self.last_at=time.monotonic()
            self.job=None;self.done=self.event=None;self.paused=False;self.text=''
            if done:done(e,d)
    def status(self):
        return dict(enabled=self.on,executing=self.busy,paused=self.paused,step=f'{self.index}/{self.total}' if self.busy else None,
                    detail=self.text or None,last_result=self.last,speed_mm_s='自动，约 15 到 40，接近物体时 15',rotation=False,
                    workspace_mm=dict(low=self.low.tolist(),high=self.high.tolist()))
