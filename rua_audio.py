"""RUA-only Windows input routing. Never changes a Windows default."""
import re

NO_MIC='没有麦克风输入。未找到 W820NB 通话通道，请断开手机蓝牙、连接电脑后再开启语音。'
OPEN_FAILED='没有麦克风输入。W820NB 通话通道无法打开，请重新连接耳机再试。'
DISCONNECTED='W820NB 输入已中断。请检查耳机连接，再重新开启语音。'

class MicError(ValueError):pass

def candidates(sd,rate):
    # Enumerate on every worker launch. A2DP renderers and phantom KS pins
    # are not usable capture endpoints, even if the friendly names match.
    hosts=sd.query_hostapis()
    order={'Windows WASAPI':0,'MME':1,'Windows DirectSound':2}
    choices=[]
    for i,d in enumerate(sd.query_devices()):
        api=hosts[d['hostapi']]['name']
        if d['max_input_channels']<1 or api not in order:continue
        if not re.search(r'(?<![A-Za-z0-9])W820NB(?![A-Za-z0-9])',d['name'],re.I):continue
        choices.append((order[api],i,api))
    return sorted(choices)

def open_mic(sd,rate=16000,raw=False,callback=None):
    opts=candidates(sd,rate)
    for _,idx,api in opts:
        stream=None
        try:
            kw=dict(device=idx,samplerate=rate,channels=1,dtype='int16' if raw else 'float32',
                    blocksize=960 if raw else 512,callback=callback)
            if api=='Windows WASAPI':kw['extra_settings']=sd.WasapiSettings(auto_convert=True)
            stream=(sd.RawInputStream if raw else sd.InputStream)(**kw)
            stream.start()
            return stream,api
        except (sd.PortAudioError,ValueError,TypeError,OSError):
            if stream is not None:stream.close()
    raise MicError(OPEN_FAILED if opts else NO_MIC)
