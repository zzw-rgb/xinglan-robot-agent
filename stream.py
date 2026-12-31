"""Runs on the Linux robot workstation only. Never publishes a robot command."""
import os,sys,subprocess,signal,select,time,json,base64,fcntl
from pathlib import Path
ROOT=Path.home()/'openrua-franka'
if __name__=='__main__':
    os.umask(0o077)
    lock=open(Path(__file__).with_name('.capture.lock'),'a+')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError: print('!设备已被另一控制台使用',flush=True);sys.exit(2)
    import cv2, numpy as np, rclpy
    from sensor_msgs.msg import Image
    from std_msgs.msg import String
    from rclpy.qos import qos_profile_sensor_data
    rclpy.init(); node=rclpy.create_node('xinglan_console',start_parameter_services=False)
    def emit(k,data):
        sys.stdout.buffer.write(k+data+b'\n')
        sys.stdout.buffer.flush()
    from calcheck import DepthCheck
    check=DepthCheck(0)
    last={}
    def frame(k,m):
        t=time.monotonic()
        if t-last.get(k,0)<(.082 if k==b'C' else .19):return
        last[k]=t
        if k==b'C':
            pix=np.frombuffer(m.data,np.uint8).reshape(m.height,m.step)[:,:m.width*3].reshape(m.height,m.width,3)
            if m.encoding=='rgb8':pix=pix[:,:,::-1]
        else:
            a=np.frombuffer(m.data,np.uint16).reshape(m.height,m.step//2)[:,:m.width]
            pix=cv2.applyColorMap(np.clip(255-(a.astype(float)-180)*.16,0,255).astype('uint8'),cv2.COLORMAP_TURBO)
            pix[a==0]=0
            crop=a[m.height//2-4:m.height//2+5,m.width//2-4:m.width//2+5]
            emit(b'M',str(int(np.median(crop[crop>0])) if crop.any() else 0).encode())
            status=check.update(a)
            if status:emit(b'K',status.encode())
        emit(k,base64.b64encode(cv2.imencode('.jpg',pix,[1,82])[1]))
    for k,name in [(b'C','color'),(b'D','aligned_depth_to_color')]:
        node.create_subscription(Image,'/openrua/d435i/'+name+'/image_raw',lambda m,k=k:frame(k,m),qos_profile_sensor_data)
    node.create_subscription(String,'/openrua/fr3/state',lambda m:emit(b'J',m.data.strip().encode()),qos_profile_sensor_data)
    p=None
    try:
        # Attach to the existing read-only observer if active, otherwise run our own.
        sharing=subprocess.run(['docker','inspect','--format={{.State.Running}}','openrua-ro-fr3-reader'],capture_output=True).stdout.strip()==b'true'
        if not sharing:
            with open(Path(__file__).with_name('observer.log'),'wb') as log:
                p=subprocess.Popen([str(ROOT/'observe.sh')],stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
        start=time.monotonic()
        while rclpy.ok() and time.monotonic()-start<300:
            if select.select([sys.stdin],[],[],0)[0]:break
            if p and p.poll()!=None:
                print('!观测已结束，请检查相机占用和 FR3 连接。',flush=True);break
            rclpy.spin_once(node,timeout_sec=.12)
    except (BrokenPipeError,KeyboardInterrupt):pass
    finally:
        if p and p.poll() is None:
            p.send_signal(signal.SIGINT);p.wait(timeout=32)
        node.destroy_node();rclpy.try_shutdown()

