"""Login surface. Constructed before Console, device services or model clients."""
from PyQt5.QtWidgets import QApplication,QDialog,QLineEdit,QPushButton
from PyQt5.QtCore import QProcess,QTimer
from PyQt5.QtGui import QIcon
from art import *
from aurora import layer,sparks
import time

def auth_program():
    if sys.platform=='win32':
        return 'ssh.exe',['-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
              '-o','ClearAllForwardings=yes','-o','ForwardAgent=no','-o','ConnectTimeout=6',
              'robot-pc','exec /usr/bin/python3 -I -B "$HOME/xinglan-robot-agent/rua_gate.py"']
    return '/usr/bin/python3',['-I','-B',str(BASE/'rua_gate.py')]

class Login(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('RUA    /    星澜 · 登录')
        self.setWindowIcon(QIcon(str(BASE/'assets/rua.png')))
        self.setWindowFlags(Qt.Dialog|Qt.WindowCloseButtonHint|Qt.WindowMinimizeButtonHint)
        self.ok=False;self.proc=None;self.message='';self.t0=time.monotonic();self.at=0
        self.actor=QImage(str(BASE/'assets/full.png'))
        self.secret=QLineEdit(self);self.secret.setEchoMode(QLineEdit.Password)
        self.secret.setMaxLength(128);self.secret.setPlaceholderText('请输入控制台密码')
        self.secret.setAccessibleName('控制台密码')
        self.secret.setInputMethodHints(Qt.ImhHiddenText|Qt.ImhSensitiveData|Qt.ImhNoPredictiveText)
        self.secret.setStyleSheet('QLineEdit{background:#091628;border:1px solid #354c69;border-radius:11px;color:#e8f5ff;padding:0px 18px;font-size:16px;letter-spacing:1px} QLineEdit:focus{border:1px solid #54dacf}')
        self.submit=QPushButton('登录工作台     →',self)
        self.submit.setAutoDefault(False)
        self.submit.setStyleSheet('QPushButton{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #61f4db,stop:1 #79cdff);color:#052034;border:none;border-radius:11px;font-weight:bold;font-size:17px;padding:0} QPushButton:hover{background:#91faec} QPushButton:disabled{background:#213950;color:#a1c2d9}')
        self.submit.clicked.connect(self.start);self.secret.returnPressed.connect(self.start)
        screen=QApplication.primaryScreen().availableGeometry()
        self.scale=min(1.3,screen.width()*.91/1080,screen.height()*.86/620)
        self.setFixedSize(round(1080*self.scale),round(620*self.scale))
        for w,y in [(self.secret,293),(self.submit,388)]:
            w.setGeometry(*(round(i*self.scale) for i in (656,y,345,54)))
        self.move(screen.center()-self.rect().center())
        self.timer=QTimer(self);self.timer.timeout.connect(self.update);self.timer.start(50)
        self.timeout=QTimer(self);self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.expire)
        self.secret.setFocus()
    def start(self):
        if self.proc or self.ok:return
        value=self.secret.text().encode('utf-8')
        if not value:self.message='请先输入密码。';self.secret.setFocus();return
        self.secret.clear();self.secret.setEnabled(False);self.submit.setEnabled(False)
        self.message='';self.submit.setText('正在验证身份…')
        p=self.proc=QProcess(self)
        def send():
            if self.proc is p:p.write(value+b'\n');p.closeWriteChannel()
        p.started.connect(send)
        p.errorOccurred.connect(lambda err:self.finish(p,-1) if err==QProcess.FailedToStart else None)
        p.finished.connect(lambda code,status:self.finish(p,code if status==QProcess.NormalExit else -1))
        self.timeout.start(10500);p.start(*auth_program())
    def expire(self):
        if self.proc:self.proc.kill()
    def finish(self,p,code):
        if p is not self.proc:return
        self.timeout.stop();self.proc=None
        data=bytes(p.readAllStandardOutput()).strip()
        p.deleteLater()
        if code==0 and data==b'OK':
            self.ok=True;self.at=time.monotonic()
            self.submit.setText('验证通过   ✓');QTimer.singleShot(560,self.accept);return
        if data==b'NO' and code==1:self.message='密码不正确，请重新输入。'
        elif data.startswith(b'WAIT ') and data[5:].isdigit() and len(data)<=9:
            self.message='尝试次数过多，请在 '+data[5:].decode()+' 秒后重试。'
        else:self.message='验证服务不可用，请检查 robot-pc 连接。'
        self.secret.setEnabled(True);self.secret.setFocus()
        self.submit.setEnabled(True);self.submit.setText('登录工作台     →')
    def reject(self):
        self.ok=False
        p=self.proc;self.proc=None
        if p:p.kill();p.waitForFinished(1000)
        self.secret.clear();super().reject()
    def paintEvent(self,e):
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.scale(self.scale,self.scale)
        now=time.monotonic();t=now-self.t0
        p.fillRect(QRectF(0,0,1080,620),QColor('#07111f'))
        p.save();clip(p,0,0,650,620,0)
        photo(p,layer('aurora').at(t,True),-434,0,1105,620)
        halo(p,298,269,324,'#3969e8',98)
        for j in range(3):
            a=t*.24+j*2.09
            halo(p,303+231*cos(a),292+200*sin(a),136,('#348bdc','#6d56fb','#13c3cd')[j],85)
        p.save();p.translate(305,265);p.rotate(-12)
        for i in range(3):
            r=211+21*i
            p.setBrush(Qt.NoBrush);p.setPen(pen(color('#81d4ff',76-i*16),1))
            p.drawEllipse(QPointF(0,0),r,r)
            a=t*(.32 if i%2 else -.25)+i*2
            p.setPen(pen(color(C,166),1.5));p.drawArc(QRectF(-r,-r,2*r,2*r),int(a*916.73),306)
            halo(p,r*cos(a),-r*sin(a),15,C,136);dot(p,r*cos(a),-r*sin(a),2,TXT)
        p.restore()
        if not self.actor.isNull():
            w=714;h=w*self.actor.height()/self.actor.width()
            p.drawImage(QRectF(346-w*.531,94+3*sin(t*1.2),w,h),self.actor)
        box(p,0,375,650,245,grad(0,375,0,620,color('#040d1e',0),'#07111f'),None,0)
        sparks(p,t,4,30,610,552,95)
        p.restore()
        box(p,465,0,615,620,grad(465,0,614,0,color('#07111f',0),'#07111f'),None,0)
        halo(p,839,17,430,'#225785',38)
        halo(p,1050,580,350,'#464be3',43)
        p.setPen(pen(color(C,100),1))
        p.setBrush(Qt.NoBrush)
        for j in range(25):
            theta=t*.28+j*math.pi/12.5
            r=266+4*sin(t+j*.9)
            if cos(theta)<.6:line(p,305+r*cos(theta),265+r*sin(theta),305+(r+5)*cos(theta),265+(r+5)*sin(theta),color(BLUE,125),1.4)
        mark(p,42,32,35);label(p,88,49,'RUA',25,TXT,True)
        label(p,48,485,'X I N G L A N    /    0 1',13,C,True,True)
        label(p,45,533,'星澜',40,TXT,True);label(p,151,540,'机器人智能工作台',16,'#b6cde3')
        line(p,49,581,538,581,color(BLUE,60))
        line(p,49,581,149+25*sin(t),581,C,2)
        label(p,657,96,'R U A    /    F R 3    ·    X I N G L A N',14,C,True,True)
        label(p,654,163,'欢迎回来',37,TXT,True)
        label(p,657,211,'登录星澜，进入机器人工作台。',16,MUT)
        label(p,657,267,'访问密码',15,TXT,True)
        if self.message:label(p,657,367,self.message,13,'#ffb68f',w=355)
        dot(p,662,510,3.4,C if self.ok else BLUE)
        label(p,675,510,'ROBOT PC    /    '+'共享身份验证',14,MUT)
        label(p,657,569,'RUA   4.3',12,DIM,True,True)
        label(p,845,569,'WINDOWS' if sys.platform=='win32' else 'LINUX',12,DIM,True,True,154,Qt.AlignRight)
        if self.ok:halo(p,302,220,550,'#73fdff',int(102*min(1,(now-self.at)*2)))
        p.end()

def authenticate():
    gate=Login()
    success=gate.exec_()==QDialog.Accepted and gate.ok
    gate.timer.stop();gate.deleteLater()
    return success
