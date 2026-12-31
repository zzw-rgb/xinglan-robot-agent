"""Isolated QwenDive client / offline speech recognition process."""
import sys,os,json,time
from rua_audio import open_mic,MicError,DISCONNECTED
from pathlib import Path
ROOT=Path(sys.executable).resolve().parent.parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
os.environ['QWENDIVE_MODELS_DIR']=str(ROOT/'QwenDive/client/models')
sys.path.insert(0,str(ROOT/'QwenDive'))
from client.edge_audio import LocalSileroVAD,LocalSenseVoiceEngine
def emit(*args):
    print(json.dumps(args,ensure_ascii=True),flush=True)

def listen():
    import numpy as np
    import sounddevice as sd
    from collections import deque
    import queue
    from contextlib import closing
    # Local level test. No recognition, transcript, network or audio file.
    if '--meter' in sys.argv:
        values=[]
        def meter(data,*_):values.append(float(np.max(np.abs(data))))
        stream,api=open_mic(sd,callback=meter)
        with closing(stream):
            emit('meter','W820NB',api)
            for n in range(6):
                time.sleep(1);emit('level',round(max(values,default=0),5),len(values));values.clear()
        return
    a=LocalSenseVoiceEngine();v=LocalSileroVAD()
    if not a.ready or not v.ready:raise RuntimeError("model")
    if '--test' in sys.argv:
        emit('models',a.ready,v.ready,a.voiceprint.model_ready)
        if len(sys.argv)>2:
            import wave
            with wave.open(sys.argv[2],'rb') as f:
                assert f.getframerate()==16000 and f.getnchannels()==1
                data=np.frombuffer(f.readframes(f.getnframes()),np.int16).astype(np.float32)/32768
            r=a.transcribe_and_verify(data);emit('test',r.text,r.asr_ms)
        return
    pre=deque(maxlen=10);frames=[];silence=0
    blocks=queue.Queue(70)
    def audio(data,*_):
        try:blocks.put_nowait(data[:,0].copy())
        except queue.Full:pass
    stream,api=open_mic(sd,callback=audio)
    with closing(stream):
        emit('ready','W820NB · 语音已连接')
        while True:
            try:x=blocks.get(timeout=3.)
            except queue.Empty:raise MicError(DISCONNECTED)
            emit('level',min(1,float(np.sqrt(np.mean(x*x)))*13))
            talk=v.is_speech_frame(x)
            if not frames:
                pre.append(x)
                if not talk:continue
                frames=list(pre);pre.clear();emit('speaking','正在听…')
            else:frames.append(x)
            silence=0 if talk else silence+1
            if silence>=6 or len(frames)>=470:
                r=a.transcribe_and_verify(np.concatenate(frames))
                if r.text and not r.is_non_speech_event and r.voiceprint_pass:
                    emit('text',r.text,round(r.asr_ms))
                else:emit('listen','等待语音')
                frames=[];silence=0;v.reset()
def desktop(test=False):
    import subprocess as sp,socket,ssl,atexit
    opts=dict(creationflags=sp.CREATE_NO_WINDOW,stderr=sp.DEVNULL)
    cfg=sp.check_output(['ssh.exe','-G','gpu-server'],**opts).decode()
    val=lambda k:next(x[len(k)+1:] for x in cfg.splitlines() if x.startswith(k+' '))
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    route=f'127.0.0.1:{port}:127.0.0.1:8151'
    cmd=['ssh.exe','-F','NUL','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ExitOnForwardFailure=yes','-o','ConnectTimeout=7','-o','ServerAliveInterval=8','-o','ServerAliveCountMax=2','-T','-L',route,'-i',os.path.expanduser(val('identityfile')),'-p',val('port'),val('user')+'@'+val('hostname'),
        'cd ~/xinglan-robot-agent/QwenDive && . ./.env && echo "$QWENDIVE_TOKEN" && cat >/dev/null']
    p=sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,**opts)
    try:
        token=p.stdout.readline().decode().strip()
        if not token or p.poll() is not None:raise ConnectionError()
        url=f'wss://127.0.0.1:{port}/ws/skydive-native'
        os.environ.update(QWENDIVE_SERVER=url,QWENDIVE_TOKEN=token,NO_PROXY='localhost,127.0.0.1')
        from client.qwendive_app import main
        if test:
            from websockets.sync.client import connect
            with connect(url+'?token='+token,ssl=ssl._create_unverified_context(),open_timeout=8,proxy=None) as ws:
                ready=json.loads(ws.recv(timeout=6))
                assert ready['type']=='ready'
                emit('gateway',ready['type'],ready['asr_model'])
        else:main()
    finally:
        p.stdin.close()
        if p.poll() is None:p.terminate()
if __name__=='__main__':
    if '--desktop' in sys.argv or '--probe' in sys.argv:
        test='--probe' in sys.argv
        sys.argv=sys.argv[:1]
        try:desktop(test)
        except Exception as exc:
            emit('error',type(exc).__name__)
            if not test:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0,'请检查 gpu-server 的 SSH 连接与千跃网关。','QwenDive',16)
            sys.exit(1)
    else:
        try:listen()
        except MicError as exc:
            emit('error',str(exc));sys.exit(1)
        except Exception as exc:
            emit('error',type(exc).__name__);sys.exit(1)
