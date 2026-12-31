"""Turns a video (for example from 即梦) into an animation RUA can play.

    python make_clip.py done.mp4 done        星澜, state done: listen think work done fail talk idle nod
    python make_clip.py sky.mp4 background   the background of all pages

Needs ffmpeg. The previous file is kept next to it as .old
"""
import os,struct,subprocess,sys,tempfile
from pathlib import Path

ASSETS=Path(__file__).parent/'assets'
NAMES=dict(idle='stella',nod='nod',background='aurora',**{k:'xl-'+k for k in ('listen','think','work','done','fail','talk')})

def convert(source,kind,folder=ASSETS,seconds=12.):
    if kind not in NAMES:raise ValueError('名称只能是 '+' '.join(NAMES))
    if not Path(source).is_file():raise ValueError('找不到视频 '+str(source))
    w,h,fps=(1120,630,16) if kind=='background' else (720,540,20);out=Path(folder)/(NAMES[kind]+'.rua')
    with tempfile.TemporaryDirectory() as t:
        r=subprocess.run(['ffmpeg','-v','error','-nostdin','-i',str(source),'-t',str(seconds),'-an','-vf',f'fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}','-q:v','4',t+'/%04d.jpg'],capture_output=True,text=True,errors='replace')
        rows=[p.read_bytes() for p in sorted(Path(t).glob('*.jpg'))]
    if r.returncode or not rows:raise ValueError('视频读不出来：'+(r.stderr.strip()[-200:] or '没有画面'))
    rows=rows[:600]
    if max(map(len,rows))>4000000:raise ValueError('画面太大')
    new=out.with_suffix('.new');new.write_bytes(struct.pack('<4sII',b'RUA1',fps,len(rows))+struct.pack('<%dI'%len(rows),*map(len,rows))+b''.join(rows))
    if out.exists():os.replace(out,out.with_suffix('.rua.old'))
    os.replace(new,out);return out,len(rows),fps

if __name__=='__main__':
    if len(sys.argv)!=3:print(__doc__);sys.exit(1)
    try:out,n,fps=convert(*sys.argv[1:])
    except (ValueError,OSError) as e:print(e);sys.exit(1)
    print(f'{out.name}  {n} 帧  {n/fps:.1f} 秒  {out.stat().st_size/1e6:.1f} MB。重新打开 RUA 生效。')
    if sys.argv[2]=='idle':print('嘴型位置是按原来的动画标的，换了待机动画后说话时嘴会对不准。')
