"""Realtime speech, text and two explicitly read-only observation functions."""
import sys,json,base64,threading,queue,subprocess,time,os,math
from urllib.parse import quote
import numpy as np
from speech_brief import envelope
from PyQt5.QtCore import QObject,pyqtSignal

WINDOWS=sys.platform=='win32'
class Audio:
    def __init__(self):
        self.devices=[];self.ended=False; self.play=queue.Queue();self.epoch=0;self.played={}
    def open(self):
        if WINDOWS:
            import sounddevice as sd
            from rua_audio import open_mic
            self.mic,_=open_mic(sd,24000,raw=True)
            self.devices.append(self.mic)
            self.out=sd.RawOutputStream(samplerate=24000,channels=1,dtype='int16',blocksize=960)
            self.devices.append(self.out)
            self.out.start()
        else:
            lines=subprocess.check_output(['pactl','list','short','sources'],text=True).splitlines()
            mic=next((s.split()[1] for s in lines if len(s.split())>1 and '.monitor' not in s.split()[1]),None)
            if not mic:raise ValueError('没有麦克风输入。可在 Windows 端使用语音，或切换文字对话。')
            args=['--raw','--format=s16le','--rate=24000','--channels=1','--latency-msec=60']
            self.mic=subprocess.Popen(['parec','--device='+mic]+args,stdout=subprocess.PIPE)
            self.devices.append(self.mic)
            self.out=subprocess.Popen(['paplay']+args,stdin=subprocess.PIPE)
            self.devices.append(self.out)
    def cut(self):
        self.lip=(0,0.,0.);self.epoch+=1
        while True:
            try:self.play.get_nowait()
            except queue.Empty:break
    def close(self):
        self.ended=True;self.cut()
        for d in self.devices:
            try:
                if WINDOWS:d.abort();d.close()
                else:d.terminate();d.wait(timeout=1)
            except Exception:pass
    def read(self):
        return bytes(self.mic.read(960)[0]) if WINDOWS else self.mic.stdout.read(1920)
    def pump(self):
        while not self.ended:
            try:epoch,uid,data=self.play.get(timeout=.15)
            except queue.Empty:continue
            for i in range(0,len(data),1920):
                if self.ended or epoch!=self.epoch:break
                part=data[i:i+1920]
                if WINDOWS:self.out.write(part)
                else:self.out.stdin.write(part);self.out.stdin.flush()
                self.lip=envelope(part)
                self.played[uid]=self.played.get(uid,0)+len(part)

class Talk(QObject):
    event=pyqtSignal(str,str)
    def __init__(self,key,model,voice,persona,speech):
        super().__init__()
        self.key,self.model,self.voice,self.persona,self.speech=key,model,voice,persona,speech
        self.stop=threading.Event();self.queue=queue.Queue(); self.ready=False; self.audio=Audio()
        self.state='未连接，无法读取实时状态'; self.image=None
        self.busy=False; self.uid=None;self.skipped=set()
    def start(self):
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def request(self,text,image=None):self.queue.put(('text',text,image))
    def interrupt(self):self.queue.put(('cut','',''))
    def send(self,t,**kw): self.ws.send(json.dumps(dict(type=t,**kw),ensure_ascii=False))
    def capture(self):
        try:
            while not self.stop.is_set():
                b=self.audio.read()
                if not b:raise RuntimeError()
                level=np.abs(np.frombuffer(b,np.int16).astype(float)).mean()
                self.event.emit('level',str(min(1.,level/2000)))
                self.send('input_audio_buffer.append',audio=base64.b64encode(b).decode())
        except Exception:
            if not self.stop.is_set():self.event.emit('err','录音通道已断开。');self.stop.set()
    def respond(self,text,img):
        content=[dict(type='input_text',text=text)]
        if img:content.append(dict(type='input_image',image_url='data:image/jpeg;base64,'+img))
        self.send('conversation.item.create',item=dict(type='message',role='user',content=content))
        self.send('response.create')
    def cut(self,manual=False):
        if manual and self.busy:self.send('response.cancel')
        self.audio.cut()
        if self.uid and self.speech:
            self.skipped.add(self.uid)
            self.send('conversation.item.truncate',item_id=self.uid,content_index=0,audio_end_ms=self.audio.played.get(self.uid,0)//48)
        self.uid=None
    def run(self):
        try:
            from websockets.sync.client import connect
            if self.speech:self.audio.open()
            url='wss://api.openai.com/v1/realtime?model='+quote(self.model,safe='-.')
            with connect(url,additional_headers={'Authorization':'Bearer '+self.key},open_timeout=8,close_timeout=1,max_size=2**23) as self.ws:
                inst=self.persona+'。用简短自然的中文交流。你在 FR3 只读观测台，不能移动机械臂或夹爪，也不能声称执行动作。实测数据务必调用工具确认。图像仅来自用户明确附图，不能推测最新画面。'
                if self.speech:inst+="语音只播报最重要的结论和必要的风险提示，最多两句、约四十个汉字。"
                tools=[dict(type='function',name='read_fr3',description='获取 FR3 实时状态、末端位置、七个关节角和中心深度。',parameters={'type':'object','properties':{},'additionalProperties':False})]
                cfg=dict(type='realtime',instructions=inst,tools=tools,output_modalities=['audio' if self.speech else 'text'])
                if self.speech:
                    fmt=dict(type='audio/pcm',rate=24000)
                    cfg['audio']={'input':dict(format=fmt,transcription={'model':'gpt-4o-mini-transcribe','language':'zh'},turn_detection=dict(type='server_vad',threshold=.55,silence_duration_ms=560,create_response=True,interrupt_response=True)),'output':dict(voice=self.voice,format=fmt)}
                self.send('session.update',session=cfg)
                started=time.monotonic()
                while not self.stop.is_set():
                    if self.ready:
                        try:
                            op,msg,img=self.queue.get_nowait()
                            if op=='cut':self.cut(True)
                            else:
                                if self.busy:self.cut(True)
                                self.respond(msg,img)
                        except queue.Empty:pass
                    elif time.monotonic()-started>16:raise TimeoutError()
                    try:e=json.loads(self.ws.recv(timeout=.06))
                    except TimeoutError:continue
                    t=e.get('type','')
                    if t=='session.updated' and not self.ready:
                        self.ready=True
                        if self.speech:
                            for fn in (self.capture,self.audio.pump):threading.Thread(target=fn,daemon=True).start()
                        self.event.emit('ready',('W820NB · 语音已连接' if WINDOWS else '语音已连接') if self.speech else '文字已连接')
                    elif t=='input_audio_buffer.speech_started':
                        self.cut();self.event.emit('listen','正在聆听')
                    elif t=='conversation.item.input_audio_transcription.completed':self.event.emit('user',e.get('transcript',''))
                    elif t=='response.created':self.busy=True
                    elif t=='response.output_audio.delta':
                        if e['item_id'] in self.skipped:continue
                        self.uid=e['item_id'];self.audio.play.put((self.audio.epoch,self.uid,base64.b64decode(e['delta'])))
                    elif t in ('response.output_audio_transcript.done','response.output_text.done'):
                        if e.get('item_id') not in self.skipped:self.event.emit('answer',e.get('transcript') or e.get('text',''))
                    elif t=='response.done':
                        self.busy=False
                        if e['response'].get('status')=='failed':self.event.emit('warn','本轮请求失败，请检查所选模型和额度。')
                        for item in e['response'].get('output',[]):
                            if item.get('type')=='function_call':
                                self.send('conversation.item.create',item=dict(type='function_call_output',call_id=item['call_id'],output=self.state if item['name']=='read_fr3' else '工具不可用'))
                                self.send('response.create')
                    elif t=='error':
                        code=str(e.get('error',{}).get('code') or '请求失败')
                        if code in ['response_cancel_not_active','invalid_value'] and self.ready:continue
                        self.event.emit('err','Realtime 接口错误 · '+code[:64]);break
        except ValueError as er:
            self.event.emit('err',str(er) if str(er).startswith('没有麦克风') else '音频初始化失败，请确认系统输入设备。')
        except Exception as er:
            if not self.stop.is_set():self.event.emit('err','连接失败 · '+type(er).__name__+'。请检查音频设备、网络、API 密钥和模型权限。')
        finally:
            self.stop.set();self.ready=False;self.audio.close();self.event.emit('end','')

