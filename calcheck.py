"""Passive depth consistency check for this station. Never authorizes robot motion."""
from pathlib import Path
import numpy as np
class DepthCheck:
    def __init__(self,i):
        self.i=i;self.hist=[];self.count=0;self.ref=None
        try:
            with np.load(Path(__file__).parent/'assets/cup'/f'train{i}.npz') as f:
                self.ref=f['depth'].astype('f')*f['sc']*1000
        except (OSError,ValueError,KeyError):pass
    def update(self,frame):
        if self.ref is None or frame.shape!=self.ref.shape:return '缺基准'
        self.count+=1
        if self.count>13 and self.count%6!=0:return
        self.hist.append(frame[::4,::4].copy())
        if len(self.hist)<13:return
        d=np.median(self.hist,axis=0)
        self.hist=self.hist[-10:]
        r=self.ref[::4,::4]
        y,x=np.mgrid[0:480:4,0:640:4]
        if self.i==1:areas=[(r>155)&(r<230)]
        # Only the table defines the base-frame height. The room behind it may change.
        elif self.i==0:areas=[(x>325)&(x<505)&(y>242)&(y<430)]
        else:areas=[(y>248)&(y<425)&(x>355)&(x<541)]
        errs=[]
        for roi in areas:
            use=roi&(r>0)&(d>0)
            if use.sum()<150 or use.sum()<.60*(roi&(r>0)).sum():return '深度不足'
            e=np.abs(r[use]-d[use]);errs.append(np.median(e))
            if np.mean(e>20)>.25 or np.median(e)>10:return '场景变化'
        return ('腕部局部' if self.i==1 else '参考差')+f' {max(errs):.0f} mm'

