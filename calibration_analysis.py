"""Offline spatial consistency checks. No camera handles, control channels or site configuration writes."""
import datetime, hashlib, json, math, zipfile
from pathlib import Path
import numpy as np
from calibration_capture import Batch, CAMERAS, COUNT, LIMITS, Reject, check, vector
from depth_audit import DepthAudit, depth_packet
from spatial import PROBE, VIEWS, X, Y, decode
from dual_view import Review

def angle(r):
    return float(np.degrees(np.arccos(np.clip((np.trace(r)-1)/2,-1,1))))

def rotation(t):
    u,_,v=np.linalg.svd(t[:3,:3])
    return u@v

def distinct(poses):
    out=[]
    for pose in poses:
        if all(np.linalg.norm(pose[:3,3]-t[:3,3])>=5 or angle(rotation(pose)@rotation(t).T)>=2 for t in out):
            out.append(pose)
    return out

def pivot(poses,same_point=False):
    """EE-frame point observed at a common stationary base-frame point. Units in mm."""
    unique=distinct(poses)
    result=dict(distinct=len(unique),tcp_verified=False,valid_for_motion=False)
    if not same_point:
        return dict(result,status='未指定同一指尖、同一开度与同一固定点，未计算 TCP')
    if len(unique)<5:
        return dict(result,status='同点数据需至少 5 个独立姿态，当前不足')
    def solve(items):
        m=np.vstack([np.column_stack((t[:3,:3],-np.eye(3))) for t in items])
        y=-np.concatenate([t[:3,3] for t in items])
        fit,_,rank,s=np.linalg.lstsq(m,y,rcond=None)
        check(rank==6 and s[0]/s[-1]<100,'姿态方向过于接近，无法稳定区分指尖偏移和固定点')
        return fit,float(s[0]/s[-1])
    try:
        fit,cond=solve(unique)
        errors=[]
        for i,t in enumerate(unique):
            other,_=solve(unique[:i]+unique[i+1:])
            errors.append(float(np.linalg.norm(t[:3,:3]@other[:3]+t[:3,3]-other[3:])))
    except Reject as exc:return dict(result,status=str(exc))
    return dict(result,status='同点拟合完成，仍需独立测量验证',ee_offset_mm=fit[:3].round(4).tolist(),
                condition=round(cond,2),held_out_mm=np.round(errors,3).tolist(),
                rms_mm=round(float(np.sqrt(np.mean(np.square(errors)))),3),max_mm=round(max(errors),3))

def read_file(folder,m,j,i,cal):
    name=f'frame{j}-cam0{i+1}.npz'
    p=folder/name
    check(m['file']==name and not p.is_symlink() and p.is_file() and p.stat().st_size<3_000_000,'相机数据包缺失或路径异常')
    check(m['serial']==CAMERAS[i],'相机序列号与机位不符')
    fx,fy,cx,cy=vector(m['K'],4)
    check(0<fx<2000 and 0<fy<2000 and 0<cx<640 and 0<cy<480 and 0<m['unit_mm']<100,'深度单位或内参异常')
    if i in VIEWS:
        check(np.allclose(vector(m['coeffs'],5),0),'请先处理彩色相机畸变')
        k=np.array(cal[CAMERAS[i]]['camera_K'])
        check(np.allclose(k[[0,1,0,1],[0,1,2,2]],m['K'],rtol=0,atol=.05),'固定机位内参不符')
    with zipfile.ZipFile(p) as z:
        check(len(z.infolist())==2 and set(z.namelist())=={'rgb.npy','depth_z16.npy'} and
              all(a.file_size<=930000 for a in z.infolist()),'数据包内容异常')
    with np.load(p,allow_pickle=False) as arr:
        rgb=arr['rgb'];depth=arr['depth_z16']
        check(rgb.shape==(480,640,3) and rgb.dtype==np.uint8 and np.ptp(rgb[::5,::5])>=10,'彩色图异常')
        check(depth.shape==(480,640) and depth.dtype==np.uint16,'深度图异常')
        check(((depth>0)&(depth<65535)).mean()*100>=LIMITS['min_depth_pct'],'有效深度不足')
        return depth[Y,X].astype(float)*m['unit_mm']

def overlap(frames):
    """Compare plane inlier heights in common 100 mm cells, with subcell slope compensation."""
    planes=np.array([f.plane for f in frames])
    normals=np.column_stack((planes[:,:2],-np.ones(2)))
    normals/=np.linalg.norm(normals,axis=1)[:,None]
    grid=[]
    for y in range(350,-400,-100):
        row=[]
        for x in range(200,800,100):
            heights=[]
            for f in frames:
                dx,dy,z=(f.points-[x,y,0]).T
                center=f.plane@[x,y,1]
                local=z-f.plane[0]*dx-f.plane[1]*dy
                samples=local[(dx>=-50)&(dx<50)&(dy>=-50)&(dy<50)&(abs(local-center)<10)]
                if len(samples)>=30:heights.append(np.median(samples))
            row.append(round(float(heights[1]-heights[0]),2) if len(heights)==2 else None)
        grid.append(row)
    values=[z for row in grid for z in row if z is not None]
    check(len(values)>=8,'固定视角共同覆盖的桌面区域不足')
    return dict(grid=grid,cells=len(values),median_mm=round(float(np.median(values)),2),
                range_mm=[min(values),max(values)],angle_deg=round(math.degrees(math.acos(np.clip(normals[0]@normals[1],-1,1))),3))

def analyze(folder,audit=None):
    folder=Path(folder)
    audit=audit or DepthAudit(Review().cal)
    cal=audit.cal
    file=folder/'samples.json'
    check(not file.is_symlink() and file.stat().st_size<4000000,'索引文件异常')
    src=json.loads(file.read_text(encoding='utf8'))
    check(src['schema']=='rua.stationary.v1' and len(src['frames'])==COUNT and 4<=len(src['feedback'])<=600,'不是完整的静态批次')
    created=datetime.datetime.fromisoformat(src['created']).isoformat(timespec='seconds')
    b=Batch(cal)
    for s in src['feedback']:b.state(s)
    times=np.array([s['observed_at']*1000 for s in b.states])
    depths={i:[] for i in VIEWS}
    prev={}
    spans=[];offsets=[];pose_ids=[]
    for j,row in enumerate(src['frames'],1):
        views=row['views']
        check(set(views)=={'01','02','03'},'三路画面不完整')
        stamps=[v['stamp'] for v in views.values()]
        span=max(stamps)-min(stamps)
        check(all(type(t) is int for t in stamps) and span<=LIMITS['camera_span_ms'] and span==row['span_ms'],
              f'第 {j} 组三路时间跨度异常或超过 100 ms')
        spans.append(span)
        for i in range(3):
            m=views[f'0{i+1}']
            t=m['stamp']
            if i in prev:
                old=prev[i]
                check(all(m[k]>old[k] for k in ('stamp','color_number','depth_number')),'画面乱序或重复')
                check(all(m[k]==old[k] for k in ('K','unit_mm','distortion','coeffs')),'相机参数发生变化')
            prev[i]=m
            ix=int(np.argmin(abs(times-t)))
            offset=times[ix]-t
            check(times[0]<=t<=times[-1] and ix==m['state_index'] and abs(offset)<=LIMITS['nearest_ms']
                  and abs(offset-m['offset_ms'])<.001,'画面与反馈无法配对')
            offsets.append(abs(offset));pose_ids.append(ix)
            z=read_file(folder,m,j,i,cal)
            if i in depths:depths[i].append(z)
    pose=np.array(b.states[sorted(pose_ids)[len(pose_ids)//2]]['O_T_EE'],float).reshape(4,4).T.copy()
    pose[:3,3]*=1000
    frames=[];height=[];ref=[]
    for i in VIEWS:
        def fit(z):return decode(i,depth_packet(i,prev[i]['K'],z),cal,0.)
        f=fit(np.median(depths[i],axis=0))
        frames.append(f)
        height.append([float(fit(z).plane@PROBE) for z in depths[i]])
        ref.append(audit.reference(i)[1])
    g=overlap(frames)
    z1,z3=[float(f.plane@PROBE) for f in frames]
    diff=z3-z1
    gaps=np.subtract(height[1],height[0])
    signature=json.dumps([[v['stamp'],v['serial']] for r in src['frames'] for _,v in sorted(r['views'].items())])
    hands=[b.states[k].get('hand') for k in range(min(pose_ids),max(pose_ids)+1)]
    widths=[h['width_mm'] for h in hands if h and not h['grasped']]
    measured=(len(widths)==len(hands) and len(hands)>2 and max(widths)-min(widths)<=.5 and
              all(u['t_ms']<v['t_ms'] for u,v in zip(hands,hands[1:])) and
              all(s.get('contact') is False and s.get('collision') is False for s in b.states[min(pose_ids):max(pose_ids)+1]))
    return dict(g,id=hashlib.sha256(signature.encode()).hexdigest()[:16],created=created,
                jaw_mm=round(float(np.median(widths)),2) if measured else None,
                pose_mm=pose.tolist(),span_ms=max(spans),offset_ms=round(float(max(offsets)),2),
                probe_mm=round(diff,2),baseline_mm=round(ref[1]-ref[0],2),change_mm=round(diff-(ref[1]-ref[0]),2),
                group_gaps_mm=np.round(gaps,2).tolist(),heights_mm=np.round([z1,z3],2).tolist(),
                residual_mm=[round(float(f.noise),2) for f in frames],valid_for_motion=False,tcp_verified=False)

def scan(folder):
    root=Path(folder)
    check(root.is_dir(),'请选择采集批次目录或其上级目录')
    paths=[root] if (root/'samples.json').is_file() else sorted(
        (p for p in root.iterdir() if not p.name.startswith('.') and not p.is_symlink() and (p/'samples.json').is_file()),reverse=True)
    check(paths,'未找到 samples.json，请选择一个采集批次或其上级目录')
    check(len(paths)<=100,'批次超过 100，请选择更小的目录')
    good=[];excluded=[];seen=set()
    audit=DepthAudit(Review().cal)
    for p in paths:
        try:
            result=analyze(p,audit)
            check(result['id'] not in seen,'重复批次')
            seen.add(result['id'])
            good.append(dict(result,name=p.name))
        except Reject as exc:excluded.append((p.name,str(exc)))
        except Exception as exc:excluded.append((p.name,'数据或参考文件异常 · '+type(exc).__name__))
    return good,excluded

def summarize(items,same_point=False):
    check(items,'未选择有效批次')
    poses=[np.array(r['pose_mm']) for r in items]
    check(len(set(r['id'] for r in items))==len(items),'重复批次')
    rotations=[rotation(t) for t in poses]
    widths=[r.get('jaw_mm') for r in items]
    same_width=all(w is not None for w in widths) and max(widths)-min(widths)<=.5
    fit=pivot(poses,same_point and same_width)
    if not same_width:fit['status']='缺少连续空爪读数或开度不一致，未计算 TCP'
    return dict(schema='rua.analysis.v1',valid_for_motion=False,tcp_verified=False,
                scope='诊断专用。03 减 01，近似基座坐标，单位 mm。02 仅检查数据完整性与时间。',
                probe_xy_mm=[500,0],grid_x_mm=list(range(200,800,100)),grid_y_mm=list(range(350,-400,-100)),
                gap_range_mm=[min(r['probe_mm'] for r in items),max(r['probe_mm'] for r in items)],
                max_shift_mm=round(max(float(np.linalg.norm(t[:3,3]-r[:3,3])) for t in poses for r in poses),2),
                max_rotation_deg=round(max(angle(t@r.T) for t in rotations for r in rotations),2),
                same_point_declared=same_point,consistent_width=same_width,tcp=fit,batches=items)
