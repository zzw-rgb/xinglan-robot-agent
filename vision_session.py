"""RUA 2.5 SSH session. No camera handles until an explicit G/H command."""
import os,sys,select,time,threading,fcntl
from pathlib import Path
import camstream as cam
from vision_node import Vision

def main():
    # The lock is shared with the legacy worker, including versioned installations.
    root=Path(__file__).resolve().parent
    if root.name in ('vision23','vision24','vision25','vision261','vision341'):root=root.parent
    lock=open(root/'.multicam.lock','a+')
    cam.vision=v=Vision(cam.output)
    specs=['000000000001','000000000002','000000000003']
    threads=[]
    opened=0
    last=time.monotonic()
    packet=None
    def end():
        nonlocal opened,last
        if not opened:return True
        cam.stop.set();cam.recording.clear();cam.spatial.clear();cam.requests.clear()
        v.configure('[0,0,""]')
        for th in threads:th.join(4)
        if any(th.is_alive() for th in threads):return False
        threads.clear();opened=0;last=time.monotonic()
        fcntl.flock(lock,fcntl.LOCK_UN)
        cam.output('X',b'closed')
        return True
    try:
        while True:
            if opened and time.monotonic()-opened>300 and not end():break
            if not opened and not v.worker and time.monotonic()-last>650:break
            if not select.select([sys.stdin],[],[],.25)[0]:continue
            chunk=os.read(0,4096)
            if not chunk:break
            last=time.monotonic()
            for c in chunk:
                if packet is not None:
                    if c==10:
                        if opened and packet[:1]==b'A':
                            key=packet[1:].decode('ascii',errors='ignore')
                            if len(key)==32 and key.isalnum():
                                cam.requests.update(dict.fromkeys(range(3),(key,time.monotonic())))
                        elif opened:
                            try:v.configure(packet)
                            except (ValueError,TypeError,IndexError):pass
                        packet=None
                    elif len(packet)<256:packet.append(c)
                    else:packet=None
                elif c==86:packet=bytearray()
                elif c==65:packet=bytearray(b'A')
                elif c==97:cam.requests.clear()
                elif c==80 and opened:cam.spatial.set()
                elif c==112:cam.spatial.clear()
                elif c==87:v.warm(True)
                elif c==70:v.warm(False)
                elif c in (71,72) and not opened:
                    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:
                        cam.output('X',b'busy');continue
                    cam.stop.clear()
                    opened=time.monotonic()
                    for i,spec in enumerate(specs):
                        if i==0 and c==72:continue
                        th=threading.Thread(target=cam.feed,args=(i,spec),daemon=True)
                        threads.append(th);th.start();time.sleep(.18)
                elif c==83 and not end():return
                elif 48<=c<=55 and opened:
                    cam.recording.clear()
                    cam.recording.update(i for i in range(3) if (c-48)&(1<<i))
    except (BrokenPipeError,EOFError):pass
    finally:
        cam.stop.set()
        v.close()
        for th in threads:th.join(4)

if __name__=='__main__':main()
