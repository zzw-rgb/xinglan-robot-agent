"""One lazy SAM3 worker, consuming aligned frames from the existing RealSense owner."""
from pathlib import Path
import base64,json,struct,threading,time,subprocess as sp,os,re
import cv2,numpy as np

def measure(mask,depth):
    # Interior pixels only. Report an actual measured surface pixel near the
    # median Z, not the cup centre or gripper target.
    m=cv2.erode(mask.astype('uint8'),np.ones((5,5),np.uint8)).astype(bool)
    valid=m & np.isfinite(depth) & (depth>=100) & (depth<=5000)
    n=int(m.sum());good=int(valid.sum())
    result={'valid':round(100*good/max(1,n))}
    if good<max(30,n*.65):return result
    y,x=np.where(valid)
    z=depth[valid]
    median=np.median(z)
    if np.percentile(z,75)-np.percentile(z,25)>max(85,median*.14):return result
    near=np.abs(z-median)<=max(5,.015*median)
    if not near.any():return result
    j=np.argmin(np.where(near,(x-np.median(x))**2+(y-np.median(y))**2,np.inf))
    result.update(pixel=[int(x[j]),int(y[j])],z_mm=round(float(z[j])))
    return result

class Vision:
    def __init__(self,output):
        self.output=output
        self.event=threading.Event()
        self.worker=None;self.closed=False
        self.target=None;self.latest={}
        self.preload=False;self.until=0.;self.last_seen={}
        self.state='cold'
        self.thread=threading.Thread(target=self.loop,daemon=True)
        self.thread.start()

    def status(self,value):
        if value!=self.state:
            self.state=value
            self.output('W',value.encode())

    def warm(self,enabled):
        self.preload=enabled
        self.until=time.monotonic()+600 if enabled else 0.
        self.event.set()

    def configure(self,line):
        args=json.loads(line)
        i,epoch,prompt=args[:3]
        selected=args[3] if len(args)==4 else []
        if not isinstance(selected,list) or len(selected)>3 or any(type(c)!=int or c not in range(3) for c in selected):return
        extra=tuple(dict.fromkeys(c for c in selected if c!=i))
        if i not in (0,1,2) or type(epoch)!=int or not re.fullmatch('[a-zA-Z0-9 -]{0,64}',prompt):return
        self.latest.clear()
        if self.target and self.preload:self.until=time.monotonic()+600
        self.target=(i,epoch,prompt,extra) if prompt else None
        self.last_seen={}
        self.event.set()

    def wants(self,i):
        request=self.target
        return request and (request[0]==i or i in request[3])

    def frame(self,i,image,depth,intr,stamp):
        request=self.target
        if not request or not self.wants(i):return
        self.latest[i]=(request,image.copy(),depth,intr,stamp)
        self.event.set()

    def release(self):
        p=self.worker;self.worker=None
        if p is not None:
            if p.poll() is None:p.terminate()
            try:p.wait(2)
            except sp.TimeoutExpired:p.kill();p.wait()
            p.stdin.close();p.stdout.close()

    def close(self):
        self.closed=True;self.event.set()
        p=self.worker
        if p and p.poll() is None:p.terminate()
        self.thread.join(3)  # never wait for a cold model on window close

    def infer(self,img,prompt):
        p=self.worker
        h,w=img.shape[:2]
        p.stdin.write(json.dumps([prompt,w,h]).encode()+b'\n'+img.tobytes());p.stdin.flush()
        nh,nb=struct.unpack('<II',p.stdout.read(8))
        if nh>1024 or nb>w*h:raise ValueError()
        scores,ms=json.loads(p.stdout.read(nh))
        raw=p.stdout.read(nb)
        masks=np.unpackbits(np.frombuffer(raw,np.uint8),count=w*h*len(scores)).reshape(len(scores),h,w)
        return scores,masks,ms

    def send(self,request,**state):
        if request==self.target and not self.closed:
            self.output(str(request[0])+'V',json.dumps(dict(epoch=request[1],**state),separators=(',',':')).encode())

    def loop(self):
        import pyrealsense2 as rs
        try:
            while not self.closed:
                self.event.wait(.5);self.event.clear()
                if self.closed:break
                req=self.target
                now=time.monotonic()
                if not req and now>=self.until:
                    self.release()
                    if self.state not in ('busy','error') or not self.preload:self.status('cold')
                    continue
                try:
                    if self.worker is None:
                        if req:self.send(req,stage='loading')
                        self.status('loading')
                        if not req:
                            try:
                                free=sp.check_output(['nvidia-smi','--query-gpu=memory.free','--format=csv,noheader,nounits'],timeout=3)
                                if int(free.splitlines()[0])<7500:
                                    self.until=0.;self.status('busy');continue
                            except (ValueError,OSError,IndexError,sp.SubprocessError):
                                self.until=0.;self.status('busy');continue
                        engine=Path.home()/'miniconda3/envs/sam3/bin/python'
                        self.worker=sp.Popen([str(engine),'-I','-u',str(Path(__file__).with_name('sam3_worker.py'))],
                            stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL)
                        # Run a dummy frame to warm the CUDA kernels as well as load weights.
                        self.infer(np.zeros((480,640,3),np.uint8),'object')
                        self.status('ready')
                    if not req or req!=self.target:continue
                    primary=req[0]
                    # Serve the oldest available view first. Each queue holds its latest frame only.
                    ready=[c for c in (primary,)+req[3] if c in self.latest]
                    if not ready:continue
                    camera=min(ready,key=lambda c:self.last_seen.get(c,0))
                    frame=self.latest.pop(camera,None)
                    if not frame or frame[0]!=req:continue
                    self.last_seen[camera]=time.monotonic()
                    _,img,depth,intr,stamp=frame
                    if time.monotonic()-stamp>.35:continue
                    scores,masks,ms=self.infer(img,req[2])
                    if self.target!=req or time.monotonic()-stamp>.9:continue
                    objects=[]
                    hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV) if len(scores) else None
                    for score,m in zip(scores,masks):
                        x,y,w,h=cv2.boundingRect(m)
                        if w<7 or h<7 or m.sum()<90:continue
                        obj=dict(score=round(score,3),box=[x,y,w,h],**measure(m,depth))
                        hue,sat,val=hsv[m>0].T
                        vivid=(sat>=65)&(val>=38)
                        obj['colors']=[round(float((vivid&band).mean()),3) for band in
                                       ((hue<=12)|(hue>=165),(hue>=90)&(hue<=138),(hue>=35)&(hue<90))]
                        if 'pixel' in obj:
                            xyz=rs.rs2_deproject_pixel_to_point(intr,obj['pixel'],obj['z_mm']/1000.)
                            if np.isfinite(xyz).all():obj['xyz_mm']=[round(v*1000) for v in xyz]
                        if camera in (0,2) and {0,2}.issubset((primary,)+req[3]) and 'pixel' in obj:
                            # Compact sample of the visible surface. No grasp pose or motion target.
                            y,x=np.where((m>0)&(np.abs(depth-obj['z_mm'])<105)&(depth>100))
                            if len(x)>=50:
                                take=np.linspace(0,len(x)-1,min(220,len(x)),dtype=int)
                                pts=[rs.rs2_deproject_pixel_to_point(intr,[int(x[j]),int(y[j])],float(depth[y[j],x[j]])*.001) for j in take]
                                if np.isfinite(pts).all():obj['cloud']=np.rint(np.array(pts)*1000).astype(int).tolist()
                        if camera==1 and {0,2}.issubset((primary,)+req[3]):
                            # The hand stands close above it. Depth has holes there, the rim is still enough.
                            y,x=np.where((m>0)&(depth>=120)&(depth<=900))
                            if len(x)>=150:
                                z=depth[y,x];keep=z<np.percentile(z,3)+130;y,x=y[keep],x[keep]
                                take=np.linspace(0,len(x)-1,min(420,len(x)),dtype=int)
                                pts=[rs.rs2_deproject_pixel_to_point(intr,[int(x[j]),int(y[j])],float(depth[y[j],x[j]])*.001) for j in take]
                                if np.isfinite(pts).all():obj['cloud']=np.rint(np.array(pts)*1000).astype(int).tolist()
                        objects.append(obj)
                        color=(197,245,61) if len(objects)==1 else (255,186,105)
                        contours,_=cv2.findContours(m,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
                        fg=m.astype(bool)
                        img[fg]=img[fg]*.77+np.array(color)*.23
                        cv2.drawContours(img,contours,-1,color,2,cv2.LINE_AA)
                        if 'pixel' in obj:
                            cv2.circle(img,tuple(obj['pixel']),4,(15,27,41),-1)
                            cv2.circle(img,tuple(obj['pixel']),3,(255,255,255),-1)
                    ok,jpg=cv2.imencode('.jpg',img,[cv2.IMWRITE_JPEG_QUALITY,87])
                    if ok:self.send(req,stage='result',ms=ms,age_ms=round((time.monotonic()-stamp)*1000),
                                    camera=camera,stamp=round(stamp*1000),K=[intr.fx,intr.fy,intr.ppx,intr.ppy],
                                    objects=objects,image=base64.b64encode(jpg).decode())
                except Exception as exc:
                    self.send(req,stage='error',error=type(exc).__name__)
                    self.until=0.;self.status('error')
                    if req==self.target:self.target=None
                    self.release()
        finally:self.release()
