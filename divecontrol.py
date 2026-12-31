"""A scoped QwenDive client. Only Qt button faces and their geometry leave this process."""
import json
from PyQt5.QtCore import QBuffer,QIODevice,QProcess,QTimer,Qt
from PyQt5.QtGui import QImage,QPainter,QColor
from qwen import SSH,skyIntent

def packet(buttons,intent):
    # Render only the four available controls. Do not include chat, photos or desktop.
    img=QImage(680,248,QImage.Format_RGB32)
    img.fill(QColor('#101b2a'))
    p=QPainter(img);p.setRenderHint(QPainter.SmoothPixmapTransform)
    tree=[];rects={}
    for i,b in enumerate(buttons):
        name=b.accessibleName()
        x=40+340*(i%2);y=30+124*(i//2)
        p.drawPixmap(x,y,260,64,b.grab())
        rects[name]=(x,y,260,64)
        tree.append(dict(id=i+1,t='Button',n=name,x=round((x+130)*1000/680),y=round((y+32)*1000/248)))
    p.end()
    buf=QBuffer();buf.open(QIODevice.WriteOnly);img.save(buf,'JPEG',92)
    window=dict(screen_w=680,screen_h=248,foreground_title='RUA SkyDive',uia=tree)
    return json.dumps(dict(intent=intent,jpeg=bytes(buf.data().toBase64()).decode(),window=window)).encode(),rects

def checked(result,rect):
    step=result['step']
    if step['addressed'] is not True or step['sensitive'] is not False:raise ValueError()
    action,=step['actions']
    if action['act']!='click':raise ValueError()
    x,y=action['x'],action['y']
    if any(type(v) not in (int,float) for v in (x,y)):raise ValueError()
    l,t,w,h=rect
    if not (l<=x*.68<l+w and t<=y*.248<t+h):raise ValueError()
    return x,y

class DiveControl:
    def __init__(self,sky):
        self.sky=sky;self.ui=sky.ui;self.proc=None;self.history=[]
        self.timeout=QTimer(self.ui);self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.cancel)
    def cancel(self):
        if self.proc:
            self.proc.kill();self.proc.waitForFinished(1200)
    def run(self,text):
        name=skyIntent(text)
        u,s=self.ui,self.sky
        if not name or u.page!='sky':return
        if name=='预演动作' and s.track is None and [f.value() for f in s.fields]==[0]*6+[68]:
            msg='暂无可播放的轨迹。直接描述你想演示的动作。'
            u.msgs.append(('星澜',msg));u.notify(msg);return
        if self.proc:u.notify('千跃正在处理上一条指令。');return
        if not u.probe.data.get('vlm'):u.notify('请先在千跃中枢启动模型。');return
        buttons=[s.recordButton,s.playButton,s.haltButton,s.folderButton]
        button=next((b for b in buttons if b.accessibleName()==name and b.isEnabled()),None)
        if not button:u.notify('当前状态无需执行「'+name+'」。');return
        payload,rects=packet(buttons,name)
        state=(u.recorder.startTime,tuple(f.value() for f in s.fields),tuple(s.seed))
        pr=self.proc=QProcess(u)
        s.generate.setEnabled(False);s.generate.setText('千跃定位中…')
        def started():
            pr.write(payload);pr.closeWriteChannel()
        def finished(*args):
            if self.proc is not pr:return
            self.timeout.stop();self.proc=None;pr.deleteLater()
            s.generate.setEnabled(True);s.generate.setText('星澜执行')
            try:
                data=json.loads(bytes(pr.readAllStandardOutput()).splitlines()[-1])
                if pr.exitCode()!=0 or pr.exitStatus()!=QProcess.NormalExit:raise ValueError()
                x,y=checked(data,rects[name])
            except Exception:
                u.notify('千跃未能确认唯一按钮，没有执行。可手动点击。');return
            if (u.page!='sky' or not button.isVisible() or not button.isEnabled()
                    or button.accessibleName()!=name or state!=(u.recorder.startTime,tuple(f.value() for f in s.fields),tuple(s.seed))):
                u.notify('页面或目标已变化，已取消本次点击。');return
            line=f'千跃点击「{name}」  ({x}, {y})  ·  {data["ms"]} ms'
            self.history.append(line);u.log(line);u.msgs.append(('千跃',line))
            button.click()
        pr.started.connect(started);pr.finished.connect(finished)
        pr.errorOccurred.connect(lambda e:finished() if e==QProcess.FailedToStart else None)
        self.timeout.start(25000)
        pr.start(SSH[0],SSH[1:]+['cd "$HOME/xinglan-robot-agent" && exec gateway/bin/python ui_plan.py'])
