"""["grip", mm]: the Franka Hand moves to one width and stops there.

The pinned bridge only knows fully open and fully closed. rua_hand (hand_width.cpp) asks the
hand for a width through libfranka. The arm has no motion session at that time and stands still.
"""
import json,os,select,shutil,subprocess,time
from uuid import uuid4

SPEED=.03         # m/s
CLOSE_ENOUGH=1.5  # mm

def move(command,alive,show,limit=15.):
    """Runs rua_hand. Returns its last line plus the last width. Stops as soon as alive() is false."""
    p=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,bufsize=0)
    buf=b'';last=None;end=None;until=time.monotonic()+limit;asked=False
    try:
        while time.monotonic()<until:
            if not asked and not alive():p.stdin.close();asked=True
            if not select.select([p.stdout],[],[],.01)[0]:continue
            chunk=os.read(p.stdout.fileno(),8192)
            if not chunk:break
            buf+=chunk
            while b'\n' in buf:
                line,buf=buf.split(b'\n',1)
                try:d=json.loads(line)
                except ValueError:continue
                if d.get('done'):end=d
                elif 'width' in d:last=d;show(d)
    finally:
        if not asked:p.stdin.close()          # EOF stops the hand
        try:p.wait(3)
        except subprocess.TimeoutExpired:p.kill();p.wait()
        p.stdout.close()
    return dict(end or dict(ok=False,stopped=asked,error='夹爪程序没有回执'),hand=last)

def grip(robot,mm,hold,alive):
    """Same checks as fr3_control.execute() for a hand action."""
    c=robot.control;site=hold.site;Refused=c.Refused;before=robot.sample
    if not before or not hold.ok() or not (site.permits('OPEN') and site.permits('CLOSE')):
        raise Refused('需要本次现场授权、有效配置及未过期的动作')
    if not robot.mock and (not robot.token or c.Site.read(site.path)!=site):raise Refused('需要本次现场授权和有效配置')
    # Right after a move the arm has just told where it stands. The next move reads it again.
    from live_drive import reading,FRESH
    sample=before if before.get('after_motion') and time.monotonic()-robot.read_at<FRESH else reading(robot)
    start=sample['hand']['width']*1000
    if robot.mock:command,ip=robot.hand_command,'127.0.0.1'
    else:
        if shutil.disk_usage(robot.folder).free<100*1024**2:raise Refused('轨迹记录盘空间不足')
        command,ip=[str(robot.here/'rua_hand')],c.endpoint()
    if not hold.ok() or not alive():raise Refused('执行前控制信号已失效')
    hold.started=True;begin=time.monotonic();rows=[]
    def show(h):
        rows.append([round(time.monotonic()-begin,3),round(h['width']*1000,2)]);robot.show_hand(sample,h)
    r=move([*command,ip,f'{mm/1000:.5f}',str(SPEED)],lambda:alive() and hold.ok(),show)
    (robot.folder/('grip_'+uuid4().hex[:12]+'.json')).write_text(json.dumps(dict(target_mm=mm,start_mm=start,rows=rows,result=r)),encoding='utf8')
    if robot.mock and r['hand']:robot.arm.snapshot['hand']=dict(r['hand'])
    if r['hand']:post=dict(sample,hand=dict(sample['hand'],**{k:r['hand'][k] for k in ('width','max_width','is_grasped')}),modes=None,after_motion=True)
    else:post=robot.arm.sample();site.check_read(post)
    now=post['hand']['width']*1000
    out=dict(sample=post,width_mm=now,duration_s=time.monotonic()-begin,reason=None)
    if r['error']:return dict(out,status='FAILED',reason='夹爪没有完成：'+r['error'][:80])
    if r['stopped']:return dict(out,status='CANCELLED',reason='已停止')
    if abs(now-mm)<=CLOSE_ENOUGH:return dict(out,status='COMPLETED')
    if mm<now<start-1:return dict(out,status='COMPLETED',blocked=True)   # something firm is between the fingers
    return dict(out,status='FAILED',reason=f'夹爪停在 {now:.1f} mm，没有到 {mm:g} mm')
