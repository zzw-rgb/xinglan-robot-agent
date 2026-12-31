"""Local, silent scene layers for RUA. No camera, audio, model or device I/O."""
from art import *
from PyQt5.QtGui import QFontMetricsF
import struct

@lru_cache(None)
def display(sz,weight=65):
    f=QFont('Segoe UI' if sys.platform=='win32' else 'DejaVu Sans')
    f.setWeight(weight);f.setPixelSize(sz);f.setLetterSpacing(QFont.AbsoluteSpacing,-sz*.036)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f

def title(p,x,y,text,size=24,c=TXT,weight=65):
    p.setFont(display(size,weight));p.setPen(QColor(c))
    p.drawText(QPointF(x,y),text)

class Loop:
    """Pre-indexed JPEG frames keep the player independent of installed video codecs."""
    def __init__(self,key):
        self.still=QImage(str(BASE/('assets/'+key+('.png' if key=='stella' else '.jpg'))))
        self.img=None;self.index=-1;self.offsets=[]
        self.file=None
        try:
            self.file=open(BASE/('assets/'+key+'.rua'),'rb')
            magic,self.fps,count=struct.unpack('<4sII',self.file.read(12))
            if magic!=b'RUA1' or not 0<count<=600 or not 0<self.fps<=30:raise ValueError()
            pos=12+4*count
            for size in struct.unpack('<%dI'%count,self.file.read(4*count)):
                if size>4000000:raise ValueError()
                self.offsets.append((pos,size));pos+=size
            if pos!=os.fstat(self.file.fileno()).st_size:raise ValueError()
        except (OSError,ValueError,struct.error):self.offsets=[]
    def at(self,t,moving):
        if not moving or not self.offsets:return self.still
        n=int(t*self.fps)%len(self.offsets)
        if self.index!=n:
            try:
                start,size=self.offsets[n]
                self.file.seek(start)
                frame=QImage.fromData(self.file.read(size),'JPEG')
                if frame.isNull():raise ValueError()
                self.index=n;self.img=frame
            except (OSError,ValueError):
                self.offsets=[];return self.still
        return self.img

@lru_cache(None)
def layer(key):return Loop(key)
def motion(ui):
    return ui.effects and not ui.isMinimized() and not ui.recorder.active

def horizon(ui,p,x,y,w,h,t,alpha=1):
    p.save();p.setOpacity(alpha)
    photo(p,layer('aurora').at(t,motion(ui)),x,y,w,h)
    p.restore()

def shine(p,x,y,w,h,r=12):
    box(p,x,y,w,h,Qt.transparent,LINE,r)
    line(p,x+r,y+.5,x+w-r,y+.5,color('#b9e9ff',19))

def badge(p,x,y,w,s,c=C):
    box(p,x,y,w,29,color('#071321',198),color(c,86),14)
    halo(p,x+14,y+14,9,c,98);dot(p,x+14,y+14,3.4,c)
    label(p,x+26,y+14,s,13,c,True)

def sparks(p,t,x,y,w,h,n=46):
    p.save()
    for i in range(n):
        u=(i*.61803399+.011*sin(t*.29+i))%1
        v=(i*.41421356-t*(.009+.003*(i%5)))%1
        a=sin(v*pi)*(.5+.5*sin(t*.68+1.7*i))
        dot(p,x+w*u,y+h*v,.7+(i%4)*.26,color('#acfaff' if i%3 else '#cdb9ff',145*a))
    p.restore()

def soundline(p,x,y,t,level,active,variant=0):
    ink=[C,'#86c8ff','#ffc285','#bcacff'][variant]
    for k in range(39):
        j=k-19
        scale=(1-abs(j)/20)**.75
        v=sin(j*.5-t*3.1)+.6*sin(j*.29+t*2.9)+.6*sin(j*1.53+t*1.9)
        amp=(1.4+abs(v)*(3+3.6*active+18*min(1,level)))*scale
        line(p,x+j*4.8,y-amp,x+j*4.8,y+amp,color(ink,110+145*scale),2.25)

def footer(ui,p):
    line(p,29,881,1470+ui.extra,881)
    data=ui.probe.data
    entries=[(40,'FR3',ui.fresh('J'),'未连接'),(170,'彩色画面',ui.multi.get(0,'C') is not None,'未开启'),
            (333,'深度图',ui.multi.get(0,'D') is not None,'未开启'),(475,'麦克风',ui.bot and ui.bot.speech and ui.bot.ready,'关闭'),
            (616,'网关',data.get('gateway'),'离线'),(731,'推理服务',data.get('vlm'),'未就绪')]
    for x,name,ok,idle in entries:
        dot(p,x,904,3.7,C if ok else DIM)
        label(p,x+12,904,name,14,'#c2d3e8',True)
        off=22+len(name)*14
        label(p,x+off,904,('开启' if name=='麦克风' else '在线') if ok else idle,13,C if ok else MUT)
    hot=ui.button('logs',884,884,108,39,lambda:ui.history(True),'查看设备日志与自检')
    icon(p,'activity',897,904,C if hot else MUT,16);label(p,914,904,'设备日志',14,TXT if hot else MUT)
    if ui.extra>235:label(p,1140,904,'首字 '+str(ui.latency or '—')+' ms     语音识别 '+str(ui.asr or '—')+' ms',13,MUT)
    hot=ui.button('effects',1012,884,122,39,ui.toggleEffects,'切换背景动效。录制期间自动使用静态背景。')
    icon(p,'eye',1032,904,C if ui.effects else DIM,18)
    label(p,1050,904,'动效暂停' if ui.recorder.active and ui.effects else '动效开启' if ui.effects else '动效关闭',14,TXT if hot else MUT)
    label(p,1140+ui.extra,904,'OpenRUA   /   ROS 2     ·     XINGLAN',13,DIM,True,True,330,Qt.AlignRight)

