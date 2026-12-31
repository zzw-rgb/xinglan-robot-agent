"""Xinglan, local character animation and a resizable conversation surface."""
from aurora import *
from PyQt5.QtWidgets import QWidget,QTextBrowser,QApplication
from PyQt5.QtGui import QTextOption
from PyQt5.QtCore import QTimer
import html,json,time,re
from presence import presence

@lru_cache(None)
def art(name):return QImage(str(BASE/'assets'/name))
try:anchors=json.loads((BASE/'assets/mouth.json').read_text())
except Exception:anchors=[]

def lips(p,corners,amount,shape):
    if amount<.055:return
    x,y,u,v=corners
    p.save();p.translate((x+u)/2,(y+v)/2+1.4)
    p.rotate(math.degrees(math.atan2(v-y,u-x)))
    w=(u-x)*(.37+.09*shape)
    h=amount*(20-6*shape)
    path=QPainterPath(QPointF(-w,0))
    path.cubicTo(-.37*w,-.14*h,.5*w,-.22*h,w,0)
    path.cubicTo(.52*w,1.19*h,-.46*w,1.28*h,-w,0)
    p.setBrush(QBrush(grad(0,0,0,h,'#391f2b','#7d3640')));p.setPen(pen('#542f39',1.25));p.drawPath(path)
    p.setClipPath(path,Qt.IntersectClip)
    p.setPen(Qt.NoPen);p.setBrush(QColor('#ca7479'))
    p.drawEllipse(QRectF(-w*.67,h*.6,w*1.25,h*.66))
    if h>4:
        p.setBrush(QColor('#f2ded9'));p.drawEllipse(QRectF(-w*.91,-4,w*1.82,4+min(3,h*.21)))
    p.restore()

def face(ui,p,x,y,w,h,t):
    p.save();clip(p,x,y,w,h,17)
    box(p,x,y,w,h,'#0a1829',None,0)
    me=presence(ui);me.tick()
    speaking=ui.talkLevel>.015
    name,im,index,old,part=me.picture(speaking)
    if im is None or im.isNull():im=art('stella.png')
    iw=min(w,max(h*1.55,420));near=me.zoom*(1.03 if motion(ui) else 1.);iw*=near;ih=iw*.75
    left=x+(w-iw)/2-5*me.pan[0];top=y+(h-ih)*.36-3*me.pan[1]
    box(p,x,y,w,h,'#091524',None,0)
    p.drawImage(QRectF(left,top,iw,ih),im)
    if part>0:p.save();p.setOpacity(part);p.drawImage(QRectF(left,top,iw,ih),old);p.restore()
    if speaking:
        corners=anchors[index] if motion(ui) and 0<=index<len(anchors) else [342,263,410,260]
        p.save();p.translate(left,top);p.scale(iw/720,ih/540)
        lips(p,corners,ui.talkLevel,ui.talkShape)
        p.restore()
    for edge,sgn in [(left,1),(left+iw,-1)]:
        box(p,min(edge,edge+sgn*75),y,75,h,grad(edge,0,edge+sgn*75,0,'#091524',color(PANEL,0)),None,0)
    box(p,x,y,w,h,grad(x,0,x+w,0,color('#081524',165),color(PANEL,0),color('#081524',151)),None,0)
    box(p,x,y,w,78,grad(0,y,0,y+78,color('#060f21',207),color(PANEL,0)),None,0)
    box(p,x,y+h-96,w,96,grad(0,y+h-96,0,y+h,color(PANEL,0),color(PANEL,137),PANEL),None,0)
    if ui.effects:sparks(p,t,x,y,w,h,58)
    v=me.pulse()
    if v>.02:
        halo(p,x+w*.5,y+h*1.02,w*.52,me.light,70*v);halo(p,x+w*.5,y-h*.1,w*.36,me.light,46*v)
        box(p,x+1,y+1,w-2,h-2,Qt.transparent,color(me.light,130*v),16)
    p.restore()

def aside(u,p,x,y,w,hero):
    """Her state, what she says when touched, and what she offers to do next."""
    me=presence(u);n=len(me.word)*13+30
    box(p,x+178,y+hero-46,n,24,color('#071321',198),color(me.light,110),12);halo(p,x+190,y+hero-34,9,me.light,130);dot(p,x+190,y+hero-34,3.2,me.light);label(p,x+200,y+hero-34,me.word,12,me.light,True)
    left=me.until-u.clock
    if left>0 and me.remark:
        m=QFontMetricsF(font(14));rows=['']
        for ch in me.remark:
            if m.width(rows[-1]+ch)>118 and ch not in '，。、？”':rows.append('')
            rows[-1]+=ch
        ww=max(m.width(r) for r in rows)+26;hh=20*len(rows)+14;bx=x+w-ww-20;by=y+66
        p.save();p.setOpacity(min(1.,left*2.5));box(p,bx,by,ww,hh,color('#0b1d33',232),color(me.light,150),13)
        path=QPainterPath(QPointF(bx+1,by+hh*.42));path.lineTo(bx-9,by+hh*.55);path.lineTo(bx+1,by+hh*.68);path.closeSubpath();p.setPen(Qt.NoPen);p.setBrush(color('#0b1d33',232));p.drawPath(path)
        for j,r in enumerate(rows):label(p,bx+13,by+17+20*j,r,14,TXT)
        p.restore()
    s=me.suggestion()
    if s:
        ww=36+15*len(s);hot=u.button('xlOffer',x+w-ww-20,y+hero-82,ww,30,me.take,me.hint())
        box(p,x+w-ww-20,y+hero-82,ww,30,'#17525c' if hot else color('#0d2c3c',230),color(C,200 if hot else 120),15);mid(p,x+w-ww/2-20,y+hero-67,s+' ›',14,TXT if hot else C,True)

class ChatPane(QTextBrowser):
    def __init__(self,ui):
        super().__init__(ui);self.ui=ui;self.prev=None;self.lastCount=0
        self.setObjectName('transcript');self.setAccessibleName('可滚动的完整对话')
        self.setOpenLinks(False);self.setOpenExternalLinks(False);self.setUndoRedoEnabled(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setFrameShape(self.NoFrame);self.document().setDocumentMargin(4)
        self.setStyleSheet('QTextBrowser#transcript{background:#0d1727;border:none;color:#edf5ff;selection-background-color:#336490} QScrollBar:vertical{background:transparent;width:6px} QScrollBar::handle:vertical{background:#415978;min-height:26px;border-radius:3px} QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0px}')
        self.flag=False
    def latest(self):
        bar=self.verticalScrollBar();bar.setValue(bar.maximum());self.flag=False
    def sync(self):
        u=self.ui
        key=(len(u.msgs),u.msgs[-1] if u.msgs else None,u.partial,round(u.scale,2))
        if self.prev==key or self.textCursor().hasSelection() and QApplication.mouseButtons():return
        self.prev=key
        bar=self.verticalScrollBar();pos=bar.value()
        follow=bar.maximum()-pos<12 or len(u.msgs)<self.lastCount or (len(u.msgs)>self.lastCount and u.msgs[-1][0]=='我')
        self.lastCount=len(u.msgs)
        px=max(14,round(17*min(1.32,u.scale)))
        rows=[]
        for name,msg in list(u.msgs)+([(u.person,u.partial)] if u.partial else []):
            ink='#87b9ff' if name=='我' else '#ffce90' if name=='系统' else C
            text=html.escape(str(msg).strip(),quote=False)
            text=re.sub(r'\*\*([^*\n]+)\*\*',r'<b>\1</b>',text).replace('\n','<br>')
            rows.append(f'<div style="font-size:{max(12,px-3)}px;color:{ink};font-weight:600;margin-top:6px">{html.escape(name)}</div><p style="margin-top:4px;margin-bottom:13px;color:#e1ebfa;font-size:{px}px;line-height:136%">{text}</p>')
        self.setHtml(''.join(rows))
        if follow:self.latest()
        else:bar.setValue(pos);self.flag=True
    def place(self):
        u=self.ui
        bar=self.verticalScrollBar();follow=bar.maximum()-bar.value()<12
        def geom(w,x,y,a,b):
            w.setGeometry(round(u.ox+x*u.scale),round(u.oy+y*u.scale),round(a*u.scale),round(b*u.scale))
        self.setFont(font(max(13,round(16*u.scale))))
        self.heroH=71 if u.fold else 248 if u.chatW<590 else 272
        self.start=104-u.tall+self.heroH+43
        geom(self,1014,self.start,u.chatW-44,633+u.tall-self.start)
        geom(u.input,1073,718+u.tall,u.chatW-163,45)
        u.input.setFont(font(max(13,round(16*min(u.scale,1.32)))))
        self.sync()
        if follow:self.latest()

def conversation(u,p,t):
    x=992;y=104-u.tall;w=u.chatW;right=x+w;bottom=866+u.tall
    hero=u.transcript.heroH
    box(p,x,y,w,bottom-y,grad(x,y+hero,x+w,bottom,'#0d192c','#0c1c31','#0b1427'),'#2a455f',19)
    if not u.fold:
        face(u,p,x+1,y+1,w-2,hero,t)
        u.button('profile',x+4,y+56,w-8,hero-59,presence(u).touch,'')
        cam=u.multi.current() if u.page=='sky' else None
        if cam is not None:
            px=x+20;py=y+72;ww=min(137,w*.235);hh=ww*.75
            u.button('skycam',px,py,ww,hh,lambda:u.pageTo('cams'),'查看当前深度相机')
            box(p,px-2,py-2,ww+4,hh+4,'#0b1727','#417984',9)
            p.save();clip(p,px,py,ww,hh,8);photo(p,cam,px,py,ww,hh,False);p.restore()
            dot(p,px+10,py+10,3,C)
        soundline(p,right-137,y+hero-32,t if u.effects else 0,max(u.level,u.talkLevel),bool(u.bot and u.bot.speech))
        label(p,x+25,y+hero-35,'星澜',25,TXT,True)
        label(p,x+93,y+hero-32,'XINGLAN',14,'#adcbfc',True,True)
        aside(u,p,x,y,w,hero)
        box(p,x+23,y+hero-9,w-46,1,grad(x+23,y,x+w-23,y,color(C,0),color(C,126),color(BLUE,0)),None,0)
    else:
        icon(p,'wave',x+34,y+32,C,23);label(p,x+54,y+32,'星澜',20,TXT,True)
    provider={'千跃':'千跃','GPT':'GPT','其他':'自定义','本地':'本地'}[u.provider]
    xx=x+112 if u.fold else x+20
    hot=u.button('backend',xx,y+16,107,34,u.settings,'选择对话模型')
    box(p,xx,y+16,106,34,color('#091723',216),'#3e667b' if hot else '#334865',17)
    icon(p,'wave',xx+18,y+33,C,17);mid(p,xx+53,y+33,provider,14,TXT,True)
    icon(p,'arrow',xx+88,y+33,MUT,15)
    for off,key,fn,tip in ([] if u.fold else [(157,'body',u.appearance,'查看星澜全身形象')])+[(113,'history',u.history,'查看或导出本次对话'),(69,'eye',u.foldFace,'显示头像' if u.fold else '收起头像，留出更多阅读空间'),(25,'full',u.readChat,'放大阅读对话')]:
        tag='chat'+key;hot=u.button(tag,right-off-18,y+15,36,36,fn,tip)
        box(p,right-off-17,y+16,34,34,color('#16354a' if hot else '#081527',215),'#2b445b',11)
        icon(p,key,right-off,y+33,TXT if hot else '#c1d4ec',17)
    state=u.voiceStatus or ('千跃已就绪' if u.probe.data.get('vlm') else u.probe.data.get('stage','正在连接服务')) if u.provider=='千跃' else u.voiceStatus or '等待输入'
    if u.speakerBusy:state=getattr(u,'speechLabel','正在准备语音…')
    if u.talkLevel>.04:state='正在播报重点'
    if u.partial:state='正在回复…'
    j=y+hero+18
    dot(p,x+28,j,3.6,C if u.bot or u.provider=='千跃' and u.probe.data.get('vlm') else DIM)
    label(p,x+40,j,state,14,MUT,False,False,w-207)
    if u.speakerBusy:
        u.button('muteSummary',right-152,j-15,130,30,u.speakLast)
        mid(p,right-87,j,'停止播报',14,'#ffb5a7',True)
    elif u.bot and u.bot.speech:
        for pos,k,text,fn in [(right-151,'cancel','打断',u.bot.interrupt),(right-89,'off','断开',u.off)]:
            hot=u.button(k,pos,j-16,61,32,fn)
            mid(p,pos+31,j,text,14,TXT if hot else '#f4b49e',True)
    else:
        hot=u.button('listenBrief',right-142,j-17,120,34,u.speakLast,'在本机播放上一条回复的要点')
        icon(p,'wave',right-106,j,C if hot else BLUE,17)
        label(p,right-89,j,'播报重点',14,C if hot else BLUE,True)
        if u.bot:
            u.button('endChat',right-224,j-16,73,32,u.off)
            mid(p,right-188,j,'断开',14,MUT)
    line(p,x+24,j+18,right-24,j+18)
    bar=u.transcript.verticalScrollBar()
    if u.provider=='千跃' and u.multi.proc and (u.page=='cams' or getattr(u.multi,'chosen',False)) and not u.attached:
        selected=' + '.join(f'0{i+1}' for i in u.multi.visible())
        label(p,x+26,bottom-221,'千问图像输入  ·  '+selected,12,C,True,False,w-173)
    elif bar.maximum()>0:
        label(p,x+26,bottom-221,'滚动查看对话',12,DIM)
    if bar.maximum()>0:
        if bar.maximum()-bar.value()>15:
            u.button('latest',right-139,bottom-232,114,23,u.transcript.latest)
            label(p,right-127,bottom-221,'回到最新消息 ↓',13,C,True)
    q=(w-80)/4
    for i,s in enumerate(('设备状态','末端坐标','查看深度图')):
        left=x+25+(q+10)*i
        hot=u.button('hint'+s,left,bottom-208,q,34,lambda s=s:u.hint(s))
        box(p,left,bottom-208,q,34,'#1a374f' if hot else '#122337','#294361',10)
        mid(p,left+q*.5,bottom-191,s,14,C if hot else '#c7dbf1')
    left=x+25+(q+10)*3;auto=u.autoEnabled()
    native=u.provider=='GPT' and u.bot and u.bot.speech
    if native:
        box(p,left,bottom-208,q,34,'#13243a',LINE,11)
        mid(p,left+q*.5,bottom-191,'GPT 语音',13,MUT)
    else:
        hot=u.button('autovoice',left,bottom-208,q,34,u.toggleAutoSpeech,'新回复自动播报重点，点击切换')
        box(p,left,bottom-208,q,34,'#124441' if auto else '#19334b' if hot else '#112236',C if auto or hot else '#365067',11)
        mid(p,left+q*.5,bottom-191,'自动播放  '+('开' if auto else '关'),13,C if auto else MUT,True)
    yy=740+u.tall
    box(p,1017,yy-30,w-50,61,'#081220','#4b9fab' if u.input.hasFocus() else '#2c425e',14)
    u.button('attach',1022,yy-25,48,51,u.attach,'附加图片后再发送给模型')
    icon(p,'pic',1045,yy,C if u.attached else MUT,22)
    if u.attached:dot(p,1055,yy-10,4,C);label(p,1027,yy-39,u.attachedName,11,C)
    hot=u.button('send',right-80,yy-23,48,46,u.send,'发送消息')
    box(p,right-75,yy-19,39,39,'#245260' if hot else '#173744',None,11);icon(p,'send',right-55,yy,C,20)
    hot=u.button('voice',1017,bottom-79,w-50,56,u.toggleVoice)
    on=u.bot and u.bot.speech
    box(p,1017,bottom-79,w-50,56,'#533038' if on else grad(1019,786,right-22,840,'#acfff6' if hot else '#68f6d9','#6ecaff'),None,14)
    action='开启本地转写' if u.provider=='千跃' and not u.probe.data.get('vlm') else '开启语音对话'
    if u.provider=='其他' and not u.external or u.provider=='本地' or u.provider=='GPT' and not u.key:action='设置对话引擎'
    icon(p,'stop' if on else 'mic',x+w/2-67,bottom-51,'#ff998f' if on else '#06242d',22)
    mid(p,x+w/2+17,bottom-51,'结束语音对话' if on else action,18,'#ffb5a7' if on else '#061e2c',True)


class Opening(QWidget):
    def __init__(self,ui,profile=False):
        super().__init__(ui)
        self.profile=profile;self.ui=ui;self.start=time.monotonic();self.setGeometry(ui.rect())
        self.setFocusPolicy(Qt.StrongFocus);self.show();self.raise_();self.setFocus()
        self.timer=QTimer(self);self.timer.timeout.connect(self.update);self.timer.start(32)
        if not profile:QTimer.singleShot(3600,self.dismiss)
    def dismiss(self):
        if not self.isVisible():return
        self.timer.stop();self.hide();self.ui.setFocus();self.deleteLater()
    def mousePressEvent(self,e):self.dismiss()
    def keyPressEvent(self,e):
        if e.key() in (Qt.Key_Escape,Qt.Key_Return,Qt.Key_Space):self.dismiss()
    def paintEvent(self,e):
        t=time.monotonic()-self.start
        p=QPainter(self);p.setRenderHints(p.Antialiasing|p.SmoothPixmapTransform|p.TextAntialiasing)
        p.fillRect(self.rect(),QColor('#040914'))
        w,h=self.width(),self.height();sc=min(w/1500,h/875)
        p.scale(sc,sc);w/=sc;h/=sc
        t=2.4 if not self.ui.effects else t
        appear=lambda at,dt:max(0,min(1,(t-at)/dt))
        show=appear(.1,.72)
        horizon(self.ui,p,0,0,w,h,t,.9*show)
        sparks(p,t,0,0,w,h,206)
        cx=.69*w;cy=.435*h
        for k in range(3):
            r=(.245+.018*k)*h
            p.setPen(pen(color(C if k%2 else BLUE,show*100),1.45))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(cx-r,cy-r,2*r,2*r),int((t*(22-51*k)+62*k)*16),int(16*79*show))
        halo(p,cx,cy,420,'#77d8ff',100*max(0,1-abs(t-.68)*1.8))
        reveal=appear(.52,.82)
        p.save();p.setOpacity(reveal)
        fh=min(800,h*.90);fw=fh*2/3
        halo(p,cx,h*.51+fh/2-8,100,'#398ad2',61)
        p.drawImage(QRectF(cx-fw*.53,h*.51-fh/2,fw,fh),art('full.png'));p.restore()
        p.save();p.setOpacity(appear(.4,.5));x=w*.095
        mark(p,x,h*.272,50);title(p,x+65,h*.272+40,'RUA',40)
        title(p,x,h*.50,'Xinglan',95)
        label(p,x+4,h*.566,'星 澜    /    智能机器人助手',24,'#d5edff',True)
        label(p,x+4,h*.65,'可以问我设备状态，或让我帮你预演动作。' if self.profile else '正在进入机器人工作台',18,MUT)
        if not self.profile:
            box(p,x+4,h*.69,332,4,'#263952',None,2)
            box(p,x+4,h*.69,max(2,332*appear(.5,2.86)),4,grad(x,0,x+332,0,BLUE,C),None,2)
        p.restore()
        mid(p,w-108,h-52,'返回控制台  ×' if self.profile else '跳过    Esc',16,TXT,True)
        p.end()

