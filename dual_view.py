"""Visual comparison only. Never exports a fused coordinate or feeds movement."""
import json,time
from pathlib import Path
from art import *

SERIALS={0:'000000000001',2:'000000000003'}
INK={0:'#56efd7',2:'#ffbb73'}

class Review:
    def __init__(self):
        try:self.cal=json.loads((BASE/'assets/cup/review.json').read_text(encoding='utf8'))['cameras']
        except (OSError,ValueError,KeyError):self.cal={}
        self.views={}
        self.reason='等待两路观测'

    def put(self,i,packet):
        if i not in SERIALS:return
        self.views.pop(i,None)
        obs=packet.get('objects',[])
        if len(obs)!=1:
            self.reason=f'0{i+1} 目标不唯一' if obs else f'0{i+1} 未找到目标'
            return
        obj=obs[0]
        if obj.get('valid',0)<65 or len(obj.get('cloud',[]))<50:
            self.reason=f'0{i+1} 深度不足';return
        try:
            meta=self.cal[SERIALS[i]]
            K=np.array(meta['camera_K'])
            if not np.allclose([K[0,0],K[1,1],K[0,2],K[1,2]],packet['K'],atol=.05,rtol=0):raise ValueError()
            T=np.array(meta['T_base_color_approx'])
            cloud=np.asarray(obj['cloud'],dtype=float)@T[:3,:3].T+T[:3,3]*1000
            if not np.isfinite(cloud).all():raise ValueError()
            self.views[i]=(time.monotonic(),packet['stamp'],cloud)
        except (ValueError,KeyError,TypeError,IndexError):
            self.reason='相机参数不匹配'

    def pair(self,checks):
        self.views={i:v for i,v in self.views.items() if time.monotonic()-v[0]<.85}
        for i in SERIALS:
            if not checks.get(i,'').startswith('参考差'):
                self.reason=f'0{i+1} '+(checks.get(i) or '复核中')
                return
        if len(self.views)!=2:
            if self.reason.startswith('0') and '参考差' in self.reason:self.reason='等待两路观测'
            return
        # Delivery timestamps on one workstation, not synchronized exposures.
        if abs(self.views[0][1]-self.views[2][1])>440:
            self.reason='两路时间差过大';return
        clouds={i:v[2] for i,v in self.views.items()}
        centers={i:np.median(v,axis=0) for i,v in clouds.items()}
        gap=np.linalg.norm(centers[0]-centers[2])
        if gap>150:self.reason='视角差异过大';return
        self.reason='等待两路观测'
        return clouds,centers,gap

    def draw(self,p,checks,base,scale,az,el,small=False):
        pair=self.pair(checks)
        p.save()
        x,y,w,h=(474,250,461,308) if small else (290,170,611,431)
        clip(p,x,y,w,h,7)
        msg=self.reason
        if pair:
            clouds,centers,gap=pair
            # Same orthographic view axes as Studio.render, with its projected origin.
            right=np.array([-sin(az),cos(az),0])
            up=np.array([-sin(el)*cos(az),-sin(el)*sin(az),cos(el)])
            projection=np.stack([right,-up]).T*(scale/1000)
            marks={}
            for i,cloud in clouds.items():
                points=cloud@projection+base
                marks[i]=centers[i]@projection+base
                p.setPen(pen(color(INK[i],155),2 if small else 3))
                for a,b in points:p.drawPoint(QPointF(a,b))
            line(p,*marks[0],*marks[2],'#ffefce',1)
            for i,(a,b) in marks.items():
                dot(p,a,b,4,INK[i])
            msg=f'表面中值差 {gap:.0f} mm'
            if any(not (x<a<x+w and y<b<y+h) for a,b in marks.values()):msg='点云超出视图'
        p.restore()
        if small:px,py=x+122,y+5
        else:px,py=326,125
        box(p,px,py,300,32,'#091725','#304961',8)
        label(p,px+10,py+16,'01',13,INK[0],True,True)
        label(p,px+39,py+16,'03',13,INK[2],True,True)
        label(p,px+69,py+16,'外参未验证  ·  '+msg,13,'#ffcf91',True,False,225)
