import os,sys,math,random
import numpy as np
from PyQt5.QtCore import Qt,QPointF,QRectF,QByteArray
from PyQt5.QtGui import (QLinearGradient,QRadialGradient,QBrush,QColor,QPen,QPainter,QPainterPath,QFont,QImage,QPolygonF,QPixmap)
from PyQt5.QtSvg import QSvgRenderer
from functools import lru_cache
from math import sin,cos,pi
from twin import BASE
C='#68f4e2'; BLUE='#86baff';TXT='#f2f7ff'; MUT='#a5b8d0';DIM='#778da9';LINE='#243449';BG='#060b14';PANEL='#0d1727'
FONT='Microsoft YaHei UI' if sys.platform=='win32' else 'Noto Sans CJK SC'
MONO='Consolas' if sys.platform=='win32' else 'Liberation Mono'
def color(c,a=255):
    cc=QColor(c);cc.setAlpha(int(min(255,max(0,a))));return cc
def pen(c,w=1):return QPen(QColor(c),w,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin)
def box(p,x,y,w,h,fill,edge=None,r=12):
    p.setPen(pen(edge) if edge else Qt.NoPen);p.setBrush(QBrush(QColor(fill)) if isinstance(fill,str) else QBrush(fill));p.drawRoundedRect(QRectF(x,y,w,h),r,r)
def line(p,x,y,xx,yy,c=LINE,w=1):
    p.setPen(pen(c,w));p.drawLine(QPointF(x,y),QPointF(xx,yy))
def dot(p,x,y,r,c):
    p.setPen(Qt.NoPen);p.setBrush(QBrush(c if not isinstance(c,str) else QColor(c)));p.drawEllipse(QPointF(x,y),r,r)
def halo(p,x,y,r,c,a):
    g=QRadialGradient(x,y,r);g.setColorAt(0,color(c,a));g.setColorAt(1,color(c,0));dot(p,x,y,r,g)
def grad(x,y,xx,yy,*cs):
    g=QLinearGradient(x,y,xx,yy)
    for i,c in enumerate(cs):g.setColorAt(i/(len(cs)-1),QColor(c))
    return g
@lru_cache(None)
def font(sz,bold=False,mono=False):
    f=QFont(MONO if mono else FONT);f.setPixelSize(sz);f.setWeight(65 if bold else 50)
    f.setStyleStrategy(QFont.PreferAntialias)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f
def label(p,x,y,s,sz=15,c=TXT,b=False,mono=False,w=450,align=Qt.AlignLeft):
    p.setPen(QColor(c));p.setFont(font(sz,b,mono));p.drawText(QRectF(x,y-18,w,36),align|Qt.AlignVCenter,str(s))
def mid(p,x,y,s,sz=15,c=TXT,b=False,mono=False,w=190):label(p,x-w/2,y,s,sz,c,b,mono,w,Qt.AlignHCenter)
def mark(p,x,y,size):
    p.save();p.translate(x,y);p.scale(size/40,size/40)
    for x1,y1,x2,y2,c in [(3,31,16,8,C),(13,31,26,8,'#70dcff'),(24,22,30,32,'#889bff')]:
        line(p,x1,y1,x2,y2,c,6)
    dot(p,34,15,3,C);p.restore()
def iconfile():
    img=QImage(256,256,QImage.Format_ARGB32);img.fill(0);p=QPainter(img);p.setRenderHint(p.Antialiasing)
    box(p,3,3,250,250,grad(10,10,230,230,'#18354b','#071122'),'#375970',57)
    halo(p,119,139,120,'#049dbe',61);mark(p,34,29,198);p.end();img.save(str(BASE/'assets/rua.png'))
paths={
'setting':'M4 7h3m5 0h8M4 17h9m5 0h2 M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0 M18 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
'history':'M3 4v6h6 M3 10a9 9 0 1 1 1.6 7 M12 7v6l4 2',
'cube':'M12 2L2.8 7v10l9.2 5 9.2-5V7Z M3 7l9 5 9-5M12 12v10',
'mic':'M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0Z M5 11v1a7 7 0 0 0 14 0v-1M12 19v3',
'send':'M3 11L21 3l-8 18-2-8-8-2Z M11 13L21 3',
'cam':'M4 7h3l2-3h6l2 3h3q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V9q0-2 2-2 M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
'body':'M12 3a3 3 0 1 1 0 6 3 3 0 1 1 0-6M6 21v-6q0-4 6-4t6 4v6',
'full':'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
'reset':'M3 12h4m10 0h4M12 3v4m0 10v4M19 12a7 7 0 1 1-14 0 7 7 0 1 1 14 0',
'rotate':'M5 6Q-1 11 4 15Q13 21 21 14M18 11l3 3-1 4 M9 7l5-3 5 3v5l-5 3-5-3Z',
'arrow':'M6 10l6 6 6-6','right':'M9 6l6 6-6 6','plus':'M5 12h14M12 5v14','minus':'M5 12h14',
'plug':'M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0Z M12 18v4',
'shield':'M12 2l8 3v6q0 6-8 11-8-5-8-11V5Z M8 12l3 3 5-6',
'wave':'M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4',
'swap':'M4 8h16l-4-4m4 12H4l4 4',
'chat':'M5 4h14q2 0 2 2v10q0 2-2 2h-8l-6 4v-4q-2 0-2-2V6q0-2 2-2 M7 9h10M7 13h6',
'stop':'M6 6h12v12H6z','pic':'M3 4h18v16H3zM3 16l6-6 5 5 3-3 4 4M14 8h1',
'eye':'M2 12Q12-3 22 12Q12 27 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
'activity':'M2 12h5l3-8 4 16 3-8h5','cross':'M6 6l12 12M18 6L6 18',
'key':'M14 10a5 5 0 1 0-4 4L18 22l3-3-2-2 1-1-2-2-1 1Z',
}
@lru_cache(None)
def ico(k,c):
    return QSvgRenderer(QByteArray(f'<svg viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path d="{paths[k]}" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>'.encode()))
def icon(p,k,x,y,c=MUT,s=19):ico(k,c).render(p,QRectF(x-s/2,y-s/2,s,s))
def clip(p,x,y,w,h,r):
    a=QPainterPath();a.addRoundedRect(QRectF(x,y,w,h),r,r);p.setClipPath(a,Qt.IntersectClip)
def photo(p,img,x,y,w,h,crop=True):
    if img.isNull():return
    f=(max if crop else min)(w/img.width(),h/img.height())
    rw,rh=f*img.width(),f*img.height()
    p.save();p.setClipRect(QRectF(x,y,w,h),Qt.IntersectClip);p.drawImage(QRectF(x+(w-rw)/2,y+(h-rh)/2,rw,rh),img);p.restore()

# Procedural voice core. Screen-space knots rotate and breathe with the input level.
u=np.linspace(0,2*pi,110);v=np.linspace(0,2*pi,51)[:,None]
def surface(p,x,y,w,h,t=0,accent=C):
    """Shared luminous top edge and a layered, low-contrast navy surface."""
    p.save();clip(p,x,y,w,h,17)
    box(p,x,y,w,h,grad(x,y,x+w,y+h,'#112740','#0a1628','#101d35'),None,0)
    halo(p,x+w*.19,y-126,355,accent,45)
    halo(p,x+w*.95,y+h,310,'#525beb',25)
    for i in range(2):
        arc=QPainterPath(QPointF(x+w*.24,y-25))
        arc.cubicTo(x+w*.53,y+108+i*9,x+w*.74,y-72,x+w+80,y+148+i*16)
        p.setPen(pen(color('#76bcff',23-i*7),1));p.setBrush(Qt.NoBrush);p.drawPath(arc)
    p.restore()
    box(p,x,y,w,h,Qt.transparent,'#29435f',17)
    peak=x+(.34+.19*sin(t*.41))*w
    box(p,x+20,y,w-40,1.5,grad(peak-w*.31,y,peak+w*.31,y,color(accent,0),color(accent,185),color(accent,0)),None,0)

def orb(p,x,y,t,amp=0,variant=0):
    p.save();p.translate(x,y)
    halo(p,-37,-5,153,'#197dff',64);halo(p,45,-3,115,'#18ddc3',42)
    for i in range(2):
        r=110+i*8;p.setBrush(Qt.NoBrush);p.setPen(pen('#20364c',1))
        p.drawArc(QRectF(-r,-r,2*r,2*r),int((t*(20-36*i)+38*i)*16),115*16)
        p.drawArc(QRectF(-r,-r,2*r,2*r),int((t*(20-36*i)+38*i+180)*16),115*16)
    for j in range(60):
        a=j*pi/30
        dot(p,113*cos(a),113*sin(a),1.45 if j%5==0 else .7,'#477089' if j%5==0 else '#27435e')
    p.setCompositionMode(p.CompositionMode_Plus)
    a=u+.22*sin(t*.67)+v*.3
    rr=64+18*np.cos(v)+11*np.sin(3*a+t*.9+v)+7*np.cos(2*a-t*.71)+amp*12*np.sin(a*5+v+t*4)
    xx=rr*np.cos(a); yy=rr*np.sin(a)*.89+16*np.cos(a*2+t+v*.8)+7*np.sin(v+t)
    g=grad(-85,-43,83,45,*[('#936afa','#3d9cff','#26ffe4'),('#138ce1','#4bceff','#93fff8'),('#ec4580','#ff905b','#f9ce67'),('#9168f2','#9b9fff','#6ac2d2')][variant])
    for j in range(len(v)):
        poly=QPolygonF([QPointF(x,y) for x,y in zip(xx[j],yy[j])])
        p.setOpacity(.16+.22*(.5+.5*sin(t*.85+j*.2)))
        p.setPen(QPen(QBrush(g),1.18));p.drawPolyline(poly)
    p.setOpacity(.9);halo(p,0,0,46,'#267db9',85)
    for j in range(-5,6):
        h=3+(1-abs(j)/6)*(7+6*sin(t*2.8+j*1.1)+18*amp)
        line(p,j*5,-h,j*5,h,'#b2fff6',2.3)
    p.restore()
def iris(p,x,y,r,t,tone=C):
    p.save();p.translate(x,y);p.scale(r/100,r/100)
    halo(p,0,0,166,tone,45);halo(p,0,0,86,'#205599',115)
    for rr in (98,83,59):
        p.setPen(pen(color(tone,90),1.3))
        p.setBrush(Qt.NoBrush);p.drawEllipse(QPointF(),rr,rr)
    for j in range(48):
        a=j*pi/24;inner=87 if j%4==0 else 90
        line(p,inner*cos(a),inner*sin(a),94*cos(a),94*sin(a),color(tone,158 if j%4==0 else 73),1.9)
    for i in range(8):
        p.rotate(45)
        q=QPainterPath(QPointF(0,-76))
        q.lineTo(39,-27);q.lineTo(16,-40);q.lineTo(-37,-52);q.closeSubpath()
        p.fillPath(q,grad(-28,-64,21,-29,color(tone,100),color('#3456ad',40)))
    for rr,a in ((100,t*22),(61,-t*25)):
        p.setPen(pen(color(tone,184),2.6))
        p.drawArc(QRectF(-rr,-rr,rr*2,rr*2),int(a*16),945)
    p.restore()

def orbit(p,x,y,r,t):
    p.save();p.translate(x,y)
    halo(p,0,0,r*1.41,'#197fd7',67)
    for k,(tilt,ratio,hue) in enumerate(((-27,.54,'#51aaff'),(28,.47,'#6b8cff'),(-8,.80,'#40d6df'))):
        p.save();p.rotate(tilt)
        p.setBrush(Qt.NoBrush);p.setPen(pen(color(hue,64),1))
        p.drawEllipse(QRectF(-r,-r*ratio,2*r,2*r*ratio))
        a=t*(.31 if k%2 else -.37)+k*2
        for j in range(22):
            b=a+j*.015
            dot(p,r*cos(b),r*ratio*sin(b),1.7-j*.05,color(hue,172-j*7))
        halo(p,r*cos(a),r*ratio*sin(a),14,hue,176)
        dot(p,r*cos(a),r*ratio*sin(a),2,TXT)
        p.restore()
    p.restore()

def platform(p,x,y,t,r=188):
    p.save();p.translate(x,y);p.scale(r/188,r/188*.34)
    halo(p,0,0,275,'#0b85ae',85);halo(p,0,0,145,C,100)
    for radius,col,w in [(229,'#224354',1.4),(182,'#2d6473',2),(156,'#1a6274',1),(118,'#77f8ed',2),(110,'#218383',2),(101,'#1e5260',2)]:
        p.setBrush(Qt.NoBrush);p.setPen(pen(col,w));p.drawEllipse(QPointF(),radius,radius)
    for j in range(120):
        a=pi*j/60
        line(p,165*cos(a),165*sin(a),(176 if j%5==0 else 169)*cos(a),(176 if j%5==0 else 169)*sin(a),'#66cecf' if j%5==0 else '#2e6576',1.8)
    for r,offset,span,speed,c in [(204,0,68,22,C),(204,170,36,22,C),(132,70,86,-19,'#2cafd5'),(132,242,35,-19,'#71faff')]:
        p.setPen(pen(c,3));p.drawArc(QRectF(-r,-r,r*2,r*2),int(16*(offset+t*speed)),span*16)
    p.restore()

