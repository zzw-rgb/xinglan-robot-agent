"""Take the key sentence for playback, retaining complete chat text. No remote TTS."""
import re,time,threading
from collections import OrderedDict
from twin import BASE
import numpy as np

def brief(text):
    text=re.sub(r'(?s)'+chr(96)*3+r'.*?'+chr(96)*3,' ',str(text))
    text=re.sub(r'https?://\S+|\[([^\]]+)\]\([^)]+\)',lambda m:m.group(1) or '',text)
    text=re.sub('[*#_>|~'+chr(96)+']','',text)
    sentences=[re.sub(r'^\s*(?:[-•]|[0-9]+[、.])\s*','',v).strip() for v in re.split(r'(?<=[。！？!?])|\n+',text)]
    sentences=[s for s in sentences if len(s)>=3 and not s.endswith(('：',':'))]
    if not sentences:return '详细内容已显示在对话里。'
    alerts=('紧急','急停','危险','无法确认','不能移动','未验证','断流','未连接','碰撞','已锁定','禁止','未接通','故障','停止操作')
    def rank(s):
        return (10*any(w in s for w in alerts)+4*any(w in s for w in ('结论','重点','建议','在线','坐标','完成','已保存'))
            -4*any(s.startswith(x) for x in ('你好','好的','当然','很高兴','没问题','以下是'))-1*(len(s)<7))
    main=max(sentences,key=rank)
    if len(main)<=62:return main
    chunks=[s for s in re.split('[，；;]',main) if s.strip()]
    if len(chunks)>1:
        best=max(chunks,key=rank)
        if len(best)<=56:return best+'。'
    return '这条回复较长，请查看屏幕上的完整内容。'

def envelope(pcm):
    a=np.frombuffer(pcm,dtype='<i2').astype('f')
    if len(a)<3:return (time.monotonic(),0.,0.)
    rms=np.mean(a*a)**.5
    level=max(0.,min(1.,(float(rms)-115)/2890))**.67
    brightness=min(1.,float(np.mean(np.abs(np.diff(a))))/max(1.,rms)*2.9)
    return (time.monotonic(),level,brightness)

import os,sys,subprocess as sp,struct,json,atexit,wave,tempfile
VOICES={4:'D  ·  清冷沉稳',1:'A  ·  清爽青年',3:'C  ·  阳光轻快',2:'B  ·  低声温柔'}
_lock=threading.Lock()
_worker=None
_idle=None
_closing=False
_ready=None

def model_status():
    child=_worker
    if child and child.poll() is None:return '已就绪' if child is _ready else '预热中'
    if _active and _active.error:return '加载失败'
    return '待机'

def close_worker(expected=None):
    global _worker
    child=_worker
    if child is None or (expected is not None and expected!=child):return
    _worker=None
    if child.poll() is None:
        try:child.terminate()
        except OSError:pass

def shutdown():
    global _closing
    _closing=True
    close_worker()
atexit.register(shutdown)

LOG=os.path.join(tempfile.gettempdir(),'rua_voice.log')
def why(exc):
    try:
        with open(LOG,'rb') as f:tail=f.read()[-6000:].decode('utf8','replace')
    except OSError:tail=''
    if '1455' in tail or 'paging file' in tail:return '系统内存不够，语音模型加载不了。请清出 C 盘空间或关掉占内存的程序，再点一次播放。'
    if 'out of memory' in tail:return '显存不够，语音模型加载不了。请关掉占显存的程序，再点一次播放。'
    if 'FileNotFoundError' in tail:return '没有找到语音模型文件，请检查 D 盘的 tts_local 目录。'
    return '语音播报失败，文字已保留。请检查语音模型和输出设备。'+type(exc).__name__

def voice_process():
    global _worker
    if _closing:raise RuntimeError('closing')
    if _worker is None or _worker.poll() is not None:
        env=os.environ.copy()
        env['PYTHONUTF8']='1'
        py=BASE/'XinglanEngine/Scripts/python.exe'
        try:log=open(LOG,'wb')
        except OSError:log=sp.DEVNULL
        _worker=sp.Popen([str(py),'-I','-u',str(BASE/'xinglan_voice.py')],cwd=BASE,
            stdin=sp.PIPE,stdout=sp.PIPE,stderr=log,env=env,creationflags=sp.CREATE_NO_WINDOW)
        if log is not sp.DEVNULL:log.close()
    return _worker

def warmup(sid=4):
    if _closing or (_worker and _worker.poll() is None):return
    request('我在。',sid,background=True,refresh=True)

def spoken_text(line):
    line=re.sub(r'(?i)(?<=\d)\s*mm\b','毫米',line)
    line=re.sub(r'(?i)\bFR3\b','艾弗阿尔三',line)
    line=re.sub(r'(?i)SkyDive','仿真预演',line)
    line=line.replace('×','倍').replace('·','，').replace('「','').replace('」','')
    line=re.sub(r'(?<=\d)\s*°','度',line)
    return line.strip()

# Only the current utterance uses the GPU. Playback and synthesis use separate
# threads so blocking writes to the sound device never stall the decoder.
_jobs=threading.Lock()
_active=None
_cache=OrderedDict()
RATE=48000  # mono, signed int16, 24 kHz, bytes per second
IDLE_SECONDS=900

class AudioBuffer:
    def __init__(self,key,data=b''):
        self.key=key
        self.cv=threading.Condition()
        self.pcm=bytearray(data)
        self.done=bool(data)
        self.error=None
        self.cancelled=False
        self.threshold=int(.46*RATE)
        self.started=False
        self.silence=0
        self.quiet=bytearray()
        self.bytes_in=0

    def feed(self,data,elapsed):
        # Remove leading and trailing silence, but keep natural breaths. The
        # silence counter spans packets, including completely silent packets.
        block=480
        levels=np.max(abs(np.frombuffer(data,dtype='<i2').astype('i4').reshape(-1,block//2)),axis=1)
        out=bytearray()
        for i,level in enumerate(levels):
            if level<135:
                self.silence+=1
                self.quiet.extend(data[i*block:(i+1)*block])
                continue
            if self.silence:
                keep=min(self.silence,6) if not self.started else (30 if self.silence>42 else self.silence)
                if self.silence==keep:
                    out.extend(self.quiet)
                else:
                    out.extend(self.quiet[-keep*block:])
                self.silence=0
                self.quiet.clear()
            self.started=True
            out.extend(data[i*block:(i+1)*block])
        self.bytes_in+=len(data)
        with self.cv:
            if len(self.pcm)<self.threshold:
                ratio=elapsed/(self.bytes_in/RATE)
                self.threshold=int(RATE*(1.28 if ratio>.90 else .70 if ratio>.74 else .46))
            self.pcm.extend(out)
            self.cv.notify_all()

    def run(self):
        global _idle,_ready
        line,sid=self.key
        try:
            with _lock:
                if self.cancelled:return
                if _idle:_idle.cancel()
                p=voice_process()
                watchdog=threading.Timer(65,close_worker,(p,));watchdog.daemon=True;watchdog.start()
                try:
                    start=time.monotonic()
                    p.stdin.write(json.dumps([sid,line],ensure_ascii=False).encode()+b'\n');p.stdin.flush()
                    while True:
                        size,=struct.unpack('<I',p.stdout.read(4))
                        if size==0:break
                        if size==0xffffffff:raise RuntimeError('Qwen3-TTS')
                        if size>RATE*2 or size%480:raise ValueError('invalid speech frame')
                        chunk=p.stdout.read(size)
                        if len(chunk)!=size:raise EOFError()
                        _ready=p
                        p.stdin.write(b'-' if self.cancelled else b'+');p.stdin.flush()
                        if not self.cancelled:self.feed(chunk,time.monotonic()-start)
                except Exception:
                    close_worker(p);raise
                finally:
                    watchdog.cancel()
                    _idle=threading.Timer(IDLE_SECONDS,close_worker,(p,));_idle.daemon=True;_idle.start()
            if self.cancelled:return
            if len(self.pcm)<2400:raise ValueError('empty audio')
            with self.cv:
                self.pcm.extend(self.quiet[:13*480])
            with _jobs:
                _cache[self.key]=bytes(self.pcm)
                while len(_cache)>32:_cache.popitem(last=False)
        except Exception as exc:self.error=exc
        finally:
            with self.cv:
                self.done=True
                self.cv.notify_all()

    def blocks(self,live=lambda:True):
        pos=0
        while live() and not self.cancelled:
            with self.cv:
                if self.error:raise self.error
                if self.done and pos==len(self.pcm):return
                needed=1920 if pos else self.threshold
                if not self.done and len(self.pcm)-pos<needed:
                    self.cv.wait(.04)
                    continue
                block=bytes(self.pcm[pos:pos+1920])
            pos+=len(block)
            if block:yield block

def request(line,sid,background=False,refresh=False):
    global _active
    key=(line,sid)
    with _jobs:
        if key in _cache and not refresh:
            _cache.move_to_end(key)
            return AudioBuffer(key,_cache[key])
        if _active and not _active.done and not _active.cancelled:
            if _active.key==key:return _active
            if background:return None
            _active.cancelled=True
        job=_active=AudioBuffer(key)
        threading.Thread(target=job.run,daemon=True).start()
        return job

def prepare(text,sid):
    # Speculatively synthesize one complete sentence, never speak partial text.
    # The final summary still chooses what actually gets played.
    if not text.rstrip().endswith(('。','！','？','!','?')) or len(text)>100:return False
    line=brief(text)
    if len(line)<7 or line not in text or line.startswith(('你好','当然','好的','很高兴')):return False
    return request(spoken_text(line),sid,background=True) is not None

def audio_for(line,owner):
    sid=getattr(owner,'voice_id',4)
    if sid not in VOICES:sid=4
    if getattr(owner,'audition',False) or (sid==4 and line=='已经同步好了。'):
        filename=f'qwen-{sid}.wav' if getattr(owner,'audition',False) else 'synced-d.wav'
        with wave.open(str(BASE/'assets/xinglan'/filename),'rb') as f:
            return AudioBuffer(None,f.readframes(f.getnframes()))
    return request(spoken_text(line),sid)

def synth(line,owner):
    return b''.join(audio_for(line,owner).blocks())

def play(owner,n,text):
    def live():return not owner.stop.is_set() and n==owner.serial
    job=None
    try:
        import sounddevice as sd
        if not live():return
        owner.send('listen','星澜正在准备语音…')
        job=audio_for(brief(text),owner)
        stream=job.blocks(live)
        first=next(stream,None)
        if not first or not live():return
        owner.send('listen','正在播报重点')
        from itertools import chain
        with sd.RawOutputStream(samplerate=24000,channels=1,dtype='int16',blocksize=0,latency=.09) as speaker:
            for pos,block in enumerate(chain((first,),stream)):
                if not live():speaker.abort();return
                speaker.write(block)
                at=max(0,pos-2)*1920
                owner.lip=envelope(job.pcm[at:at+1920])
            if not live():speaker.abort()
    except Exception as exc:
        if live():owner.send('warn',why(exc))
    finally:
        # A new playback of the same line can share this job. A different
        # foreground request cancels the old decoder in request().
        if live():owner.lip=(0,0.,0.);owner.send('listen','等待语音')

