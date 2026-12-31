"""Run the installed, read-only libfranka reader without acquiring a camera."""
import fcntl, os, select, signal, subprocess, sys, time, json
from pathlib import Path

def failure(detail):
    """Only send known categories to the UI. Never forward raw shell output."""
    detail=detail.lower()
    if b'connection to fci refused' in detail:
        return 'FR3 拒绝 FCI 连接（172.16.0.2:1337）。未收到关节反馈。请核对 Desk 的设备地址、模式及提示。'
    if b'already connected' in detail:
        return '已有其他连接占用 FR3，未启动第二个读取端。'
    if b'socket inspection failed' in detail:
        return '未能检查 FR3 的连接占用，未启动读取。'
    if b'timeout' in detail or b'timed out' in detail:
        return '连接 FR3 超时，请核对控制器和网络状态。'
    if b'incompatible' in detail:
        return 'FR3 与 libfranka 版本不兼容，未建立反馈连接。'
    if b'docker:' in detail:
        return 'FR3 只读容器启动失败，请检查 robot-pc 上的 Docker 状态。'
    return '未收到 FR3 反馈，请检查设备日志。'

def main():
    os.umask(0o077)
    lock=open(Path(__file__).with_name('.capture.lock'),'a+')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        print('!已有控制台正在读取 FR3，未建立第二个连接。',flush=True);return
    reader=Path(__file__).with_name('read35.sh')
    p=subprocess.Popen(['/bin/bash',str(reader)],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,bufsize=0)
    def end(*_):raise SystemExit()
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):signal.signal(sig,end)
    try:
        start=time.monotonic();buf=b'';received=False;detail=b''
        while time.monotonic()-start<300:
            ready,_,_=select.select([sys.stdin,p.stdout],[],[],.3)
            if sys.stdin in ready:break
            if p.stdout in ready:
                chunk=os.read(p.stdout.fileno(),16384)
                if not chunk:
                    if not received:print('!'+failure(detail+buf),flush=True)
                    break
                buf+=chunk
                while b'\n' in buf:
                    data,buf=buf.split(b'\n',1)
                    if data.startswith(b'{'):
                        packet=json.loads(data)
                        packet['observed_at']=time.monotonic()
                        sys.stdout.buffer.write(b'J'+json.dumps(packet,allow_nan=False).encode()+b'\n')
                        sys.stdout.buffer.flush();received=True
                    elif not received:detail=(detail+data+b'\n')[-4096:]
                if len(buf)>65536:buf=buf[-4096:]
            if not received and time.monotonic()-start>14:
                print('!等待 FR3 反馈超时。',flush=True);break
    except BrokenPipeError:pass
    finally:
        if p.poll() is None:
            p.terminate()
            try:p.wait(9)
            except subprocess.TimeoutExpired:p.kill();p.wait()
if __name__=='__main__':main()
