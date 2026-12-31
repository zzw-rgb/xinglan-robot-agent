"""Stationary read-only RGB-D batches. No generated transforms, commands or calibration writes."""
import base64, datetime, json, time, uuid, zlib, shutil
from pathlib import Path
import numpy as np
from dual_view import SERIALS
from depth_audit import model_delta
from real_signals import hand_reading

CAMERAS={**SERIALS,1:'000000000002'}
COUNT=3
LIMITS=dict(camera_span_ms=100,feedback_interval_ms=220,nearest_ms=110,
            joint_range_rad=.002,joint_speed_rad_s=.01,min_depth_pct=15)
class Reject(ValueError):pass

def check(condition,detail):
    if not condition:raise Reject(detail)

def vector(v,n):
    a=np.asarray(v,float)
    check(a.shape==(n,) and np.isfinite(a).all(),'反馈或内参格式异常')
    return a

def unpack(i,packet,cal):
    check(packet['serial']==CAMERAS[i],'机位序列号不匹配')
    fx,fy,cx,cy=vector(packet['K'],4)
    check(0<fx<2000 and 0<fy<2000 and 0<cx<640 and 0<cy<480,'彩色内参异常')
    if i in SERIALS:
        k=np.array(cal[CAMERAS[i]]['camera_K'])
        check(np.allclose([fx,fy,cx,cy],k[[0,1,0,1],[0,1,2,2]],rtol=0,atol=.05),'固定机位内参与存档不符')
    vector(packet['coeffs'],5)
    check(0<packet['unit_mm']<100 and isinstance(packet['stamp'],int) and packet['stamp']>0,'深度单位或时钟异常')
    vector([packet[k] for k in ('color_number','depth_number','color_ms','depth_ms')],4)
    n=640*480
    dec=zlib.decompressobj()
    buf=dec.decompress(base64.b64decode(packet['data'],validate=True),5*n+1)
    check(dec.eof and not dec.unused_data and len(buf)==5*n,'图像数据不完整')
    z=np.frombuffer(buf,'<u2',n).reshape(480,640)
    rgb=np.frombuffer(buf,'u1',offset=2*n).reshape(480,640,3)
    pct=round(float(((z>0)&(z<65535)).mean()*100),2)
    check(pct>=LIMITS['min_depth_pct'],f'深度有效率仅 {pct}%')
    check(np.ptp(rgb[::5,::5])>=10,'彩色画面缺少对比度')
    meta={k:v for k,v in packet.items() if k not in ('data','key')}
    meta['valid_pct']=pct
    return meta,z,rgb

class Batch:
    def __init__(self,cal):
        self.cal=cal
        self.rows=[]
        self.states=[]
        self.pending={}
        self.key=''
        self.reason=''
        self.last={}
    def request(self):
        self.pending.clear()
        self.key=uuid.uuid4().hex
        return b'A'+self.key.encode()+b'\n'
    def state(self,s):
        check(s['mode']=='Idle' and s['error']==0,'FR3 不处于无故障空闲状态')
        check(not s.get('contact') and not s.get('collision'),'FR3 报告接触或碰撞')
        q=vector(s['q'],7)
        dq=vector(s['dq'],7)
        mat=vector(s['O_T_EE'],16).reshape(4,4).T
        check(np.allclose(mat[3],[0,0,0,1],atol=1e-6) and
              np.allclose(mat[:3,:3].T@mat[:3,:3],np.eye(3),atol=1e-5) and np.linalg.det(mat[:3,:3])>.999,'末端变换异常')
        check(abs(dq).max()<=LIMITS['joint_speed_rad_s'],'检测到关节运动')
        t=s['observed_at']*1000
        check(np.isfinite(t) and t>0 and isinstance(s['t_ms'],int),'反馈无时间戳')
        if self.states:
            prev=self.states[-1]
            check(0<t-prev['observed_at']*1000<=LIMITS['feedback_interval_ms'] and
                  0<s['t_ms']-prev['t_ms']<=LIMITS['feedback_interval_ms'],'FR3 反馈断续或乱序')
        self.states.append({k:s[k] for k in ('q','dq','mode','error','t_ms','observed_at','O_T_EE')})
        if 'hand' in s:
            self.states[-1].update(hand=hand_reading(s['hand']),contact=s.get('contact'),collision=s.get('collision'))
        check(np.ptp([a['q'] for a in self.states],axis=0).max()<=LIMITS['joint_range_rad'],'关节姿态发生变化')
    def frame(self,i,p):
        if not self.key or p.get('key')!=self.key:return
        check(i in CAMERAS and i not in self.pending,'未知或重复机位')
        try:meta,z,rgb=unpack(i,p,self.cal)
        except Reject as e:raise Reject(f'0{i+1} · {e}') from e
        if i in self.last:
            prev=self.last[i]
            check(all(meta[k]>prev[k] for k in ('stamp','color_number','depth_number')),'画面重复或乱序')
            check(all(meta[k]==prev[k] for k in ('K','unit_mm','coeffs','distortion')),'相机参数发生变化')
        self.pending[i]=(meta,z,rgb)
    def pair(self):
        if len(self.pending)!=3 or len(self.states)<3:return False
        t=np.array([s['observed_at']*1000 for s in self.states])
        stamps=[v[0]['stamp'] for v in self.pending.values()]
        span=max(stamps)-min(stamps)
        check(span<=LIMITS['camera_span_ms'],'三路采样时差过大')
        check(t[0]<=min(stamps),'画面早于本批反馈')
        if t[-1]<max(stamps):return False
        for i,(meta,z,rgb) in self.pending.items():
            j=int(np.argmin(np.abs(t-meta['stamp'])))
            dt=round(float(t[j]-meta['stamp']),3)
            check(abs(dt)<=LIMITS['nearest_ms'],'画面与 FR3 反馈时间不匹配')
            meta.update(state_index=j,offset_ms=dt,ee_model_delta_mm=model_delta(self.states[j],True))
            self.last[i]=meta
        self.rows.append((span,self.pending.copy()))
        self.key=''
        self.pending.clear()
        return True

def save(batch,root,diagnostic):
    from PyQt5.QtGui import QImage
    check(len(batch.rows)==COUNT,'采集尚未完成')
    now=datetime.datetime.now().astimezone()
    name=now.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    target=Path(root)/name
    tmp=target.with_name('.'+name+'.writing')
    tmp.mkdir(mode=0o700,parents=True)
    try:
        records=[]
        for j,(span,views) in enumerate(batch.rows,1):
            row=dict(span_ms=span,views={})
            for i in range(3):
                meta,z,rgb=views[i]
                stem=f'frame{j}-cam0{i+1}'
                np.savez(tmp/(stem+'.npz'),rgb=rgb,depth_z16=z)
                img=QImage(rgb.data,640,480,1920,QImage.Format_RGB888)
                if not img.scaledToWidth(400).save(str(tmp/(stem+'.jpg')),'JPG',88):raise OSError('preview')
                row['views'][f'0{i+1}']=dict(meta,file=stem+'.npz',preview=stem+'.jpg')
            records.append(row)
        data=dict(schema='rua.stationary.v1',created=now.isoformat(),valid_for_motion=False,tcp_verified=False,
                  poses=1,limits=LIMITS,frames=records,feedback=batch.states,diagnostic_snapshot=diagnostic,
                  clock='robot-pc monotonic host receipt, stamp ms, observed_at s, offset_ms = feedback minus frame',
                  layout='640x480 RGB8 and color-aligned depth_z16 * unit_mm. K = fx fy cx cy. q rad, dq rad/s, O_T_EE column major m')
        (tmp/'samples.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
        (tmp/'report.html').write_text(report(data),encoding='utf8')
        tmp.rename(target)
    except Exception:
        shutil.rmtree(tmp,ignore_errors=True)
        raise
    return target

def report(data):
    gap=data['diagnostic_snapshot'].get('gap_mm')
    gap='暂无同步读数' if gap is None else f'{gap:.2f} mm'
    html="""<!doctype html><html lang="zh"><meta charset="utf-8"><title>星澜 · 静态采样</title>
    <style>body{max-width:1100px;margin:4% auto;background:#091321;color:#bed0de;
    font:16px/1.65 system-ui,sans-serif;padding:0 3%}h1,h2{color:white}b,a{color:#69ecda}
    aside{border:1px solid #75543a;padding:16px;color:#ffd494;border-radius:12px}
    section{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:15px}
    article{background:#122339;border-radius:14px;padding:15px}img{width:100%;border-radius:8px}
    @media print{section{break-inside:avoid}body,h1,h2,aside,b,a{color:black}}</style>
    <b>RUA　 /　 XINGLAN　　 3.5</b><h1>FR3　静态标定采集报告</h1>"""
    html+=f"""{data['created']}　 ·　单姿态　 /　3 组　 /　9 份 RGB-D　 ·　<a href="samples.json">查看数据索引</a>
    <p>固定机位桌面高度差　<b>{gap}</b>　 ·　来自独立的滚动诊断窗口，仅用于排查。</p>
    <aside>通过静态采样筛查。单个姿态不能验收相机外参或指尖 TCP。02 为腕部视角。
    时间差按主机接收时间计算，未进行曝光级同步。数据不可用于真机执行。</aside>"""
    for j,row in enumerate(data['frames'],1):
        html+=f"<h2>0{j}　·　三路时间跨度 {row['span_ms']} ms</h2><section>"
        for cam,m in row['views'].items():
            html+=f"""<article><img alt="机位 {cam}" src="{m['preview']}"><br><b>机位 {cam}</b>　{m['serial']}
            <br>深度有效率　{m['valid_pct']}%<br>反馈时间差　{m['offset_ms']:+.1f} ms
            <br><a href="{m['file']}">RGB-D 数据包 ↗</a></article>"""
        html+='</section>'
    return html+'<p>三路时间跨度 ≤ 100 ms，最近反馈差 ≤ 110 ms，深度有效率 ≥ 15%。完整阈值与关节记录见数据索引。</p></html>'
