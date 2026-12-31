"""Diagnostic page. Pixels are observations, never a source of authorization."""
from art import *
from depth_audit import VIEWS,model_delta

AMBER='#ffbf80'
def draw_audit(w,p,field=None):
    u=w.u
    report=w.audit.snapshot()
    def button(key,x,text,fn):
        hot=u.button('audit'+key,x,123,134,39,fn)
        box(p,x,123,134,39,'#164047' if hot else '#122936','#28616c',10)
        mid(p,x+67,142,text,14,C,True)
    surface(p,28,104,944,762,u.clock if u.effects else 0,BLUE)
    if w.capture.visible:
        from capture_ui import draw_capture
        draw_capture(w,p,button)
        return
    label(p,52,143,'标定诊断',23,TXT,True)
    button('Capture',184,'标定采集  →',w.capture.show)
    button('Export',505,'保存诊断',w.export_audit)
    button('Refresh',655,'重新采样',w.restart_audit)
    if field:button('Back',805,'返回实景预演',lambda:setattr(field,'audit_visible',False))
    else:button('Back',805,'返回空间工作台',lambda:setattr(w,'audit_visible',False))
    for n,i in enumerate(VIEWS):
        x=49+n*459
        card=report['cameras'][i];data=card['metrics']
        img=w.m.get(i,'C')
        box(p,x,183,441,450,'#0a1424','#233b56',13)
        dot(p,x+21,211,4,C if img is not None else DIM)
        label(p,x+34,211,f'固定机位 0{i+1}',16,TXT,True)
        check=w.m.checks.get(i,'等待复核')
        label(p,x+183,211,card['status'] or check,14,C if not card['status'] and check.startswith('参考差') else AMBER,True,False,237,Qt.AlignRight)
        bx=x+60;by=237
        box(p,bx,by,320,240,'#0e1c30',None,5)
        if img is not None:
            photo(p,img,bx,by,320,240,False)
            zones=((0,0,230,220),(325,242,180,188)) if i==0 else ((245,0,190,150),(355,248,186,177))
            for j,(r,s,ww,hh) in enumerate(zones):
                a=bx+r/2;b=by+s/2
                ink=AMBER if j==0 else C
                box(p,a,b,ww/2,hh/2,color(ink,20),ink,3)
                box(p,a+3,b+3,22,20,'#091722',None,4)
                mid(p,a+14,b+13,'AB'[j],12,ink,True,True)
        else:mid(p,bx+160,by+120,'等待相机画面',15,MUT)
        for xx,text in ((19,'比对区域'),(221,'深度差中位数'),(334,'差值 > 20 mm')):
            label(p,x+xx,503,text,12,MUT)
        for j,(key,title) in enumerate((('upper','A    上方参考区'),('table','B    桌面采样区'))):
            y=537+37*j
            item=data.get(key) if data else None
            label(p,x+19,y,title,14,AMBER if not j else C,True)
            label(p,x+155,y,f"{item['median_mm']:,.1f} mm" if item else '深度不足' if data else '—',15,TXT,True,True,152,Qt.AlignRight)
            label(p,x+310,y,f"{item['over20_pct']:.1f} %" if item else '—',14,TXT,True,True,106,Qt.AlignRight)
        line(p,x+18,593,x+422,593)
        label(p,x+20,612,'同机位桌面拟合高度变化',13,MUT)
        label(p,x+231,612,f"{data['plane_delta_mm']:+.2f} mm" if data else '—',15,TXT,True,True,184,Qt.AlignRight)
    gap=report['gap_mm']
    for x,name,value in ((49,'双视角桌面高度差',f'{gap:.1f} mm' if gap is not None else '等待同步'),(355,'相机到基座外参','仅供观察'),(661,'指尖 TCP','未独立验收')):
        box(p,x,649,288,90,'#122137','#283d58',11)
        label(p,x+20,674,name,14,MUT)
        label(p,x+20,707,value,21,AMBER if x!=49 else TXT,True)
    delta=model_delta(u.raw,u.fresh('J'))
    label(p,53,773,'实时诊断    /    不写入标定，不开放真机动作',16,C,True,w=433)
    label(p,489,773,'末端模型与反馈差    '+(f'{delta:.3f} mm' if delta is not None else '需 FR3 空闲反馈'),14,BLUE,True,False,453,Qt.AlignRight)
    label(p,53,805,'每路取最近 13 帧深度中位数，与存档同位置采样点比对。上方参考区可能包含机械臂或背景。',14,MUT,w=892)
    label(p,53,833,'桌面接近旧基准不能证明外参准确。02 为腕部相机，随手臂移动，不作为固定参照。',14,MUT,w=892)
