"""Where cups really stand, for 仿真预演: from saved photos of the real table, or from the live cameras when the person has them on.

The photos went through SAM3 once and its answer is stored next to them. From there on everything is computed again by
the same code as on the real arm. Nothing here opens a camera or reaches the robot.
"""
import base64,json,time
import numpy as np
from PyQt5.QtGui import QImage
from art import BASE
from candidate import options,tint
from dual_view import Review
from tools import Tools

FOLDER=BASE/'assets/scene'
CUT={0:180,2:172}        # rows left out at the top of the saved photos, only the table is kept
EDGE=35.                 # mm the cups must stand inside the workspace

class RealScene:
    """Collects detector results of cameras 01 and 03 until the cups are known."""
    def __init__(self,low,high,review=None):
        self.t=Tools(low,high);self.t.tip=np.array([0.,0.,900.]);self.review=review or Review();self.low,self.high=low,high
        self.shots={};self.boxes={};self.epoch=None;self.since=time.monotonic();self.live=False;self.count={0:0,2:0};self.taken=''
    def packet(self,camera,data,now):
        if camera not in (0,2):return
        rows=options(self.review,camera,data,'',now);self.count[camera]+=1
        self.t.see(camera,now,'杯子',[(tint(o),v[2]) for o,_,_,v in rows])
        self.boxes[camera]=[(o['box'],tint(o)) for o,mid,_,_ in rows if self.inside(mid,-15.)]
        if data.get('image'):
            im=QImage.fromData(base64.b64decode(data['image']))
            if not im.isNull():self.shots[camera]=(im,0)
    def inside(self,p,edge=EDGE):return bool(np.all(np.asarray(p[:2])>=self.low[:2]+edge) and np.all(np.asarray(p[:2])<=self.high[:2]-edge))
    def cups(self):
        """{name: (x, y, height of the lower edge or None on the table)}, lowest first in a pile."""
        b=self.t.board;out={}
        for n,t in sorted(b.things.items(),key=lambda r:r[1].top):
            if t.pos is None or not self.inside(t.xy) or not n.startswith(('红','绿','蓝')):continue
            u=b.under(t);k=0
            while u is not None and k<5:k+=1;u=b.under(u)
            out[n]=(float(t.xy[0]),float(t.xy[1]),k)
        return out
    @property
    def ready(self):return min(self.count.values())>=4 and bool(self.cups()) and not any(self.inside(t.pos) for t in self.t.board.new.values() if t.pos is not None)

def stored(low,high):
    """The saved photos, seen by the same code as live pictures."""
    d=json.loads((FOLDER/'cups.json').read_text(encoding='utf8'));s=RealScene(low,high);s.taken=d['taken'];now=0.
    for _ in range(2):
        for r in d['rows']:now+=.12;s.packet(r['camera'],r,now)
    for i,name in ((0,'cam01.jpg'),(2,'cam03.jpg')):s.shots[i]=(QImage(str(FOLDER/name)),CUT[i])
    return s
