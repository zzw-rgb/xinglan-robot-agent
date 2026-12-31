"""Capture the Qt surface and already available RGB frames. No camera or mic handles."""
import datetime,queue,threading,shutil,time,os,sys,subprocess as sp
from PyQt5.QtCore import QTimer,QUrl,Qt,QRectF
from PyQt5.QtGui import QDesktopServices,QImage,QPainter,QColor
from art import BASE,box,label,mid,photo,TXT,MUT,C,BLUE,LINE,PANEL,BG
FPS=15
class Sink:
    def __init__(self,path,exe,w,h):
        self.path=path;self.frames=0;self.error='';self.end=None
        self.temp=path.with_suffix('.partial.mp4')
        self.proc=sp.Popen([exe,'-nostdin','-loglevel','error','-f','rawvideo','-pix_fmt','bgra','-s',f'{w}x{h}','-r',str(FPS),'-i','pipe:0','-an','-c:v','libx264','-threads','3','-preset','veryfast','-crf','18','-pix_fmt','yuv420p','-movflags','+frag_keyframe+empty_moov+default_base_moof','-g',str(FPS*2),'-n',str(self.temp)],stdin=sp.PIPE,stdout=sp.DEVNULL,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW if sys.platform=='win32' else 0)
        self.q=queue.Queue(5);self.thread=threading.Thread(target=self.encode,daemon=True);self.thread.start()
    def put(self,index,im):
        if self.q.full():return
        self.q.put_nowait((index,im))
    def encode(self):
        buf=None
        try:
            while True:
                try:n,img=self.q.get(timeout=.08)
                except queue.Empty:
                    if self.end is not None and self.q.empty():break
                    continue
                if n<self.frames:continue
                while buf and self.frames<n:self.proc.stdin.write(buf);self.frames+=1
                buf=img.constBits().asstring(img.byteCount())
                self.proc.stdin.write(buf);self.frames+=1
            while buf and self.frames<self.end:self.proc.stdin.write(buf);self.frames+=1
            self.proc.stdin.close()
            if self.proc.wait(12)!=0 or not self.frames:raise OSError()
            os.replace(self.temp,self.path)
        except Exception:
            self.error='视频保存失败，请检查磁盘空间和 FFmpeg 编码器。'
            if self.proc.poll() is None:self.proc.kill()
            self.proc.wait()
class Recorder:
    def __init__(self,ui):
        self.ui=ui;self.folder=BASE/'recordings';self.sinks=[];self.last=[];self.active=False
        self.timer=QTimer(ui);self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick);self.startTime=0
    @property
    def elapsed(self):
        s=int(time.monotonic()-self.startTime) if self.active else 0
        return f'{s//60:02d}:{s%60:02d}'
    def openFolder(self):
        try:
            self.folder.mkdir(exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))):self.ui.notify(str(self.folder))
        except OSError:self.ui.notify('录像文件夹无法访问。')
    def source(self):
        m=self.ui.multi
        return [i for i in m.visible() if m.get(i,'C') is not None]
    def rate(self,cams):
        proc=self.ui.multi.proc
        if proc and not self.ui.multi.stopping:proc.write(str(sum(1<<i for i in cams)).encode())
    def toggle(self):
        if self.active:self.stop()
        else:self.start()
    def start(self):
        if self.sinks:return
        exe=shutil.which('ffmpeg')
        if not exe:
            self.ui.notify('未找到 FFmpeg，无法录制。');return
        try:
            self.folder.mkdir(exist_ok=True)
            if shutil.disk_usage(self.folder).free<512*1024**2:raise OSError()
            stamp=datetime.datetime.now().strftime('RUA_%Y%m%d_%H%M%S_%f')
            self.cams=self.source()
            self.sinks.append(Sink(self.folder/(stamp+'_UI.mp4'),exe,1500,930))
            if self.cams:self.sinks.append(Sink(self.folder/(stamp+'_RGB.mp4'),exe,640*len(self.cams),540))
        except Exception:
            for sink in self.sinks:sink.end=0
            self.sinks=[];self.ui.notify('无法开始录制，请确认磁盘可写且剩余空间不少于 512 MB。');return
        self.active=True;self.startTime=time.monotonic();self.prev=-1;self.hint=''
        self.rate(self.cams)
        self.ui.sky.recordState()
        self.ui.notify('录制中  ·  '+('控制台与相机 '+', '.join(str(i+1) for i in self.cams) if self.cams else '仅控制台，开始时没有实时相机')+'  ·  无声')
        self.tick();self.timer.start(40)
    def tick(self):
        if not self.active:
            if all(not s.thread.is_alive() for s in self.sinks):self.finish()
            return
        if any(s.error for s in self.sinks):self.stop();return
        n=int((time.monotonic()-self.startTime)*FPS)
        if n<=self.prev:return
        if n//FPS!=self.prev//FPS:
            try:low=shutil.disk_usage(self.folder).free<256*1024**2
            except OSError:low=True
            if low:self.hint='空间不足，已停止。';self.stop();return
            if self.cams and any(self.ui.multi.get(i,'C') is None for i in self.cams):
                if not self.hint:
                    self.hint='录像有相机断流。'
                    self.ui.notify('相机信号中断，请检查「深度相机」页面。')
        self.prev=n
        if not self.sinks[0].q.full():
            pic=self.ui.grab().toImage()
            rect=QRectF(0,0,self.ui.width(),self.ui.height())
            r=pic.width()/max(1,self.ui.width())
            out=QImage(1500,930,QImage.Format_RGB32)
            out.fill(QColor(BG))
            p=QPainter(out);p.setRenderHint(p.SmoothPixmapTransform)
            fit=min(1500/rect.width(),930/rect.height());ww=rect.width()*fit;hh=rect.height()*fit
            p.drawImage(QRectF((1500-ww)/2,(930-hh)/2,ww,hh),pic,QRectF(rect.x()*r,rect.y()*r,rect.width()*r,rect.height()*r));p.end()
            self.sinks[0].put(n,out)
        if self.cams and not self.sinks[1].q.full():
            canvas=QImage(640*len(self.cams),540,QImage.Format_RGB32);canvas.fill(QColor(BG))
            p=QPainter(canvas);p.setRenderHints(p.Antialiasing|p.SmoothPixmapTransform|p.TextAntialiasing)
            for j,i in enumerate(self.cams):
                x=j*640;im=self.ui.multi.get(i,'C')
                label(p,x+20,30,['01   D435i   ·   1703','02   D435   ·   5686','03   D435   ·   4728'][i],18,TXT,True)
                label(p,x+370,30,('RGB   /   ' if im is not None else '信号中断   /   ')+self.elapsed,16,C if im is not None else '#ff997c',True,False,250,Qt.AlignRight)
                if im is not None:photo(p,im,x,60,640,480,False)
                else:mid(p,x+320,285,'没有实时画面',19,MUT)
            p.end();self.sinks[1].put(n,canvas)
    def stop(self):
        if not self.active:return
        self.active=False;self.rate([])
        for sink in self.sinks:sink.end=max(self.prev+1,round((time.monotonic()-self.startTime)*FPS))
        self.ui.sky.recordState();self.timer.start(100)
    def finish(self):
        self.timer.stop()
        if not self.sinks:return
        self.last=[s.path for s in self.sinks if s.path.exists()]
        errors=[s.error for s in self.sinks if s.error]
        self.sinks=[];self.ui.sky.recordState()
        self.ui.notify(errors[0] if errors else self.hint+'已保存 '+str(len(self.last))+' 个 MP4  ·  点击「录像目录」查看')
        for path in self.last:self.ui.log('已保存 '+str(path))
    def close(self):
        self.stop()
        for s in self.sinks:s.thread.join(16)
        self.finish()

