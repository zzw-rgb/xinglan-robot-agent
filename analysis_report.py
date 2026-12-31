"""Portable, self-contained local diagnostics. No photographs or external dependencies."""
from html import escape
from pathlib import Path
import json,datetime,uuid,shutil
from calibration_analysis import summarize

def tint(v):
    if v is None:return '#142338'
    t=min(abs(v)/25,1)
    hi=(197,93,50) if v>=0 else (44,97,202)
    return '#%02x%02x%02x'%tuple(round(a+(b-a)*t) for a,b in zip((19,57,69),hi))

def render(d):
    tcp=d['tcp']
    html="""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>星澜 · 空间一致性分析</title><style>
    body{background:#07111f;color:#cad8ea;font:16px/1.7 system-ui,sans-serif;margin:4% auto;max-width:1060px;padding:0 3%}
    h1,h2,strong{color:#f1f7ff}h3,b,a{color:#6df5de}small{color:#adbed4}section{padding:1.4em;background:#0e1d32;margin:1em 0;border-radius:18px}
    aside{padding:1em;background:#2c2626;color:#ffdba7;border-radius:10px}table{width:100%;border-spacing:5px;text-align:center;table-layout:fixed}
    td{padding:7px 0;border-radius:5px;font:600 15px/1.5 monospace;color:white}th{font-size:14px;color:#abbed4}
    .cards{display:flex;gap:12px;flex-wrap:wrap}.cards span{flex:1;background:#142940;padding:.7em;border-radius:10px;min-width:134px}
    strong{display:block;font-size:22px}section,aside{overflow-wrap:anywhere}@media print{section{break-inside:avoid}*{color:black!important}}
    </style><b>RUA 　 3.5　　 /　　 XINGLAN　 ·　 OFFLINE</b><h1>空间一致性分析</h1>"""
    html+=f"""共 {len(d['batches'])} 批　 ·　 {tcp['distinct']} 个独立姿态　 ·　 排除 {len(d['excluded'])} 批　 ·　 <a href="analysis.json">查看数据索引</a>
    <p>以近似基座坐标下的 X 500、Y 0 毫米为参考点。所有高度差均为 03 减 01，正数表示 03 更高。
    腕部相机 02 仅检查数据与时序。</p><aside>本报告不能判断哪台相机更准确，不能作为抓取误差、外参补偿或真机运行依据。未写入任何标定参数。</aside>"""
    for r in d['batches']:
        html+=f"""<section><h2>{escape(r['created'])}　·　{escape(r['name'])}</h2>
        <div class="cards"><span>参考点差值<strong>{r['probe_mm']:+.2f} mm</strong></span>
        <span>旧基准差值<strong>{r['baseline_mm']:+.2f} mm</strong></span><span>相对旧基准变化<strong>{r['change_mm']:+.2f} mm</strong></span>
        <span>平面夹角<strong>{r['angle_deg']:.3f}°</strong></span></div>
        <p>01 与 03 拟合高度分别为 {r['heights_mm'][0]}、{r['heights_mm'][1]} mm。三组分别复算为 {' / '.join(map(str,r['group_gaps_mm']))} mm。
        三路最大跨度 {r['span_ms']} ms，画面到最近反馈最大时间差 {r['offset_ms']} ms。</p>
        <h3>桌面分区　 /　 {r['cells']} 格可比　 ·　 中位数 {r['median_mm']:+.2f} mm</h3>
        <table><tr><th>Y ＼ X</th>"""+''.join(f'<th>{x}</th>' for x in d['grid_x_mm'])+'</tr>'
        for y,row in zip(d['grid_y_mm'],r['grid']):
            html+=f'<tr><th>{y:+}</th>'
            for v in row:
                html+=f'<td style="background:{tint(v)}">'+('—' if v is None else f'{v:+.2f}')+'</td>'
            html+='</tr>'
        html+='</table><small>每格 100 × 100 mm。使用各平面附近 10 mm 内的点，按平面斜率折算到格心后比较中位高度。每侧少于 30 点的格子留空。橙色为正，蓝色为负。</small></section>'
    html+=f"""<section><h2>姿态覆盖与指尖 TCP</h2>最大末端位置跨度 {d['max_shift_mm']:.2f} mm　 ·　 最大旋转跨度 {d['max_rotation_deg']:.2f}°
    <p>{escape(tcp['status'])}</p>"""
    if 'rms_mm' in tcp:
        html+=f"相对 EE 的拟合偏移（毫米） {tcp['ee_offset_mm']}<br>逐姿态留一验证 RMS {tcp['rms_mm']} mm　 ·　 最大 {tcp['max_mm']} mm　 ·　 条件数 {tcp['condition']}"
    html+='</section><small>每批用三组深度的逐像素中位数拟合，独立于实时诊断的 13 帧窗口。位姿按 5 mm 或 2° 去重，至少 5 个同点姿态才尝试求解。此处筛查参数仅供离线分析。</small>'
    if d['excluded']:
        html+='<h3>已排除的批次</h3>'+''.join(f'<p>{escape(name)}　{escape(why)}</p>' for name,why in d['excluded'])
    return html+'</html>'

def export(folder,items,excluded,same_point=False):
    data=summarize(items,same_point)
    data['excluded']=excluded
    name=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]
    out=Path(folder)/name
    stage=out.with_name('.'+name+'.writing')
    stage.mkdir(parents=True,mode=0o700)
    try:
        (stage/'analysis.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
        (stage/'report.html').write_text(render(data),encoding='utf8')
        stage.rename(out)
    except Exception:
        shutil.rmtree(stage,ignore_errors=True)
        raise
    return out
