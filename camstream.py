"""Linux camera-only worker. No robot connection. stdout carries tagged JPEG frames."""
import time,sys,threading,os,select,base64,signal,json
from pathlib import Path
import numpy as np,cv2
import pyrealsense2 as rs
from calcheck import DepthCheck
cv2.setNumThreads(1)
stop=threading.Event()
recording=set()
mutex=threading.Lock()
def output(tag,data):
    try:
        with mutex:
            sys.stdout.buffer.write(tag.encode()+data+b'\n')
            sys.stdout.buffer.flush()
    except (BrokenPipeError,OSError):stop.set()
def encode(tag,a):
    ok,b=cv2.imencode('.jpg',a,[cv2.IMWRITE_JPEG_QUALITY,76])
    if ok:output(tag,base64.b64encode(b))
vision=None
spatial=threading.Event()
requests={}
def capture(i,key,serial,intr,stamp,frames,img,scale):
    # One frame per stream per request. Preserve aligned Z16 units and RGB losslessly.
    import zlib
    depth=frames.get_depth_frame()
    color=frames.get_color_frame()
    buf=np.asanyarray(depth.get_data()).astype('<u2',copy=False).tobytes()+img[:,:,::-1].tobytes()
    meta=dict(key=key,serial=serial,stamp=round(stamp*1000),K=[intr.fx,intr.fy,intr.ppx,intr.ppy],
              distortion=str(intr.model),coeffs=list(intr.coeffs),unit_mm=scale,
              color_number=color.get_frame_number(),color_ms=color.get_timestamp(),
              depth_number=depth.get_frame_number(),depth_ms=depth.get_timestamp(),
              data=base64.b64encode(zlib.compress(buf,1)).decode('ascii'))
    output(str(i)+'R',json.dumps(meta,separators=(',',':')).encode())
def sample(i,spec,intr,stamp,img,depth):
    # 640 x 480 aligned optical frame. 160 x 120 samples, no hole filling.
    z=np.clip(np.rint(depth[2::4,2::4]),0,65535).astype('<u2')
    rgb=img[2::4,2::4,::-1].tobytes()
    packet=dict(serial=spec,stamp=round(stamp*1000),K=[intr.fx,intr.fy,intr.ppx,intr.ppy],
                pixels=base64.b64encode(z.tobytes()+rgb).decode('ascii'))
    output(str(i)+'P',json.dumps(packet,separators=(',',':')).encode())

def feed(i,spec):
    pipe=None
    try:
        pipe=rs.pipeline();cfg=rs.config();cfg.enable_device(spec)
        cfg.enable_stream(rs.stream.color,640,480,rs.format.bgr8,15)
        cfg.enable_stream(rs.stream.depth,640,480,rs.format.z16,15)
        pro=pipe.start(cfg)
        scale=pro.get_device().first_depth_sensor().get_depth_scale()*1000
        align=rs.align(rs.stream.color)
        check=DepthCheck(i);last=last_preview=last_space=0;first=None
        serial=pro.get_device().get_info(rs.camera_info.serial_number)
        intr=pro.get_stream(rs.stream.color).as_video_stream_profile().get_intrinsics()
        while not stop.is_set():
            frames=pipe.wait_for_frames(3500)
            stamp=time.monotonic()
            if first is None:first=stamp
            detect=vision and vision.wants(i)
            if i not in requests and stamp-last<(.05 if detect else .17):
                if i in recording and frames.get_color_frame():
                    encode(str(i)+'C',np.asanyarray(frames.get_color_frame().get_data()))
                continue
            last=time.monotonic()
            if pipe:
                frames=align.process(frames)
                if not frames.get_color_frame() or not frames.get_depth_frame():continue
                img=np.asanyarray(frames.get_color_frame().get_data())
                a=np.asanyarray(frames.get_depth_frame().get_data()).astype('f')*scale
                if stamp-first>.85 and i in requests:
                    key,issued=requests.get(i,(None,0))
                    if key and 0<=stamp-issued<3 and requests.pop(i,None)==(key,issued):
                        capture(i,key,serial,intr,stamp,frames,img,scale)
                if detect:
                    # Keep immediate RGB detection while exposure and depth settle.
                    vision.frame(i,img,a if stamp-first>=.85 else np.zeros_like(a),intr,stamp)
                    if stamp-last_preview<.17:
                        if i in recording:encode(str(i)+'C',img)
                        continue
                last_preview=stamp
                h,w=a.shape;v=a[h//2-4:h//2+5,w//2-4:w//2+5]
                valid=v[(v>0)&(v<65535)]
                mm=int(np.median(valid)) if valid.size and stamp-first>=.85 else 0
                output(str(i)+'M',str(mm).encode())
                status=check.update(a)
                if status:output(str(i)+'K',status.encode())
                if i in (0,2) and spatial.is_set() and stamp-first>.85 and stamp-last_space>=.35:
                    sample(i,serial,intr,stamp,img,a)
                    last_space=stamp
                depth=cv2.applyColorMap(np.clip(255-(a-180)*.16,0,255).astype('uint8'),cv2.COLORMAP_TURBO)
                depth[a==0]=0;encode(str(i)+'D',depth)
            if img.shape[1]>960:img=cv2.resize(img,(960,int(960*img.shape[0]/img.shape[1])))
            encode(str(i)+'C',img)
    except Exception as e:output(str(i)+'!',type(e).__name__.encode())
    finally:
        if pipe:
            try:pipe.stop()
            except Exception:pass
def main():
    import fcntl
    f=open(Path(__file__).with_name('.multicam.lock'),'a+')
    try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return
    specs=['000000000001','000000000002','000000000003']
    global vision
    if '--vision' in sys.argv:
        from vision_node import Vision
        vision=Vision(output)
    packet=None
    threads=[]
    for i,s in enumerate(specs):
        if i==0 and '--shared' in sys.argv:continue
        th=threading.Thread(target=feed,args=(i,s),daemon=True);threads.append(th);th.start();time.sleep(.24)
    start=time.monotonic()
    while not stop.is_set() and time.monotonic()-start<300:
        if select.select([sys.stdin],[],[],.25)[0]:
            command=os.read(0,128)
            if not command:break
            for flag in command:
                if packet is not None:
                    if flag==10:
                        try:vision.configure(packet)
                        except (ValueError,TypeError,IndexError):pass
                        packet=None
                    elif len(packet)<256:packet.append(flag)
                    else:packet=None
                elif flag==86 and vision:packet=bytearray()
                elif 48<=flag<=55:
                    recording.clear()
                    recording.update(i for i in range(3) if (flag-48)&(1<<i))
    stop.set()
    if vision:vision.close()
    for th in threads:th.join(4)
if __name__=='__main__':main()
