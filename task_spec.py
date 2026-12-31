"""Interpret explicit local options separately from the model's numeric motion plan."""
import json, math, re

GUIDE = """
复合任务扩展（优先于前文）：本地调度器负责打开仿真、同步、录像、最后返回任务起点和保存。
若用户同时要求这些操作和仿真运动，只规划其中的运动，不重复添加同步、录像、最后返回起点，不因附带要求而回复chat。
不同种类或独立计时的多个动作输出 {"tool":"sequence","steps":[{"tool":"preview","seconds":2,"points":[[0,0,20]]},{"tool":"preview","mode":"circle","plane":"XY","diameter":50,"seconds":5}]}。每步以该步开始位置为原点。单个动作仍用preview。
正多边形和星形使用 {"tool":"preview","mode":"polygon","vertices":5,"skip":2,"plane":"XY","diameter":80,"seconds":6}。vertices是外顶点数，skip是每条边前进的顶点数（普通多边形为1，五角星为2），diameter是外接圆直径毫米，seconds为整图用时。
用户中途要求改变轨迹时只给出要替换的当前一步，保持其余步骤。不要输出任何其他工具。涉及真实物体的未知坐标或要求驱动实体时仍然只给chat。
"""

def options(text,real_arm=False):
    text=re.sub(r'\s+', '',text.lower())
    def asked(pattern):
        return any(re.search(pattern,c) and not re.search(
            '不要|不用|不必|无需|不想|不需要|别|禁止|取消|如何|怎么|为什么|能不能介绍|假设|如果|是否|先不|不录|不对齐|不同步|不回',c)
            for c in re.split(r'[，,。；;！!?？\n]|然后|并且', text))
    real=r'(?:真机|实机|实测|实体|fr3|franka)'
    sync=asked(r'(?:对齐|同步|读取|取|复制).{0,10}'+real+'|'+real+r'.{0,7}(?:姿态|关节角).{0,6}(?:复制到|同步到|对齐到)(?:仿真|数字孪生)|取姿态|同步姿态')
    record=asked(r'(?<!停止)(?<!结束)(?<!关闭)(?<!取消)(?<!查看)(?<!播放)(?<!打开)(?<!之前的)(?<!上次的)(?:录制|录像|录下|录屏|录个|录视频|录一段)(?!目录|文件|记录|在哪里|回放)')
    if re.search('不要录|不录|不必录|别录|无需录|禁止录|不用录|不需要录',text):record=False
    if re.search('不要同步|不同步|不要对齐|不对齐|别同步|不要连接|不要读取',text):sync=False
    back=asked(r'(?:回到|回归|回|返回|退回)(?:本次|任务|最初|原来|初始|刚才|开始|的|仿真)*(?:起点|原点|起始位置|原位|位置)|最后复位')
    if not real_arm and re.search(r'(?:让|使|驱动|操作|控制|移动|指挥)'+real+r'(?:机械臂)?(?:动|移|跟|去|到|执行|画|抓|对齐|同步)|'+real+r'(?:机械臂)?(?:移动|执行|画|抓|跟随|去)|(?:同步|下发|发送)到真机(?!的?位置|的?姿态)',text):
        raise ValueError('这是真机动作。请到「机械臂」页点「开启真机控制」，再说一次。')
    return dict(sync=sync,record=record,back=back)

def expand_step(d):
    if not isinstance(d,dict) or d.get('tool')!='preview':
        raise ValueError('任务中存在不支持的操作。')
    d=d.copy()
    if d.get('mode')!='polygon':return d
    from preview_plan import number
    n=d.pop('vertices',None)
    jump=d.pop('skip',1)
    plane=d.pop('plane','XY')
    diameter=number(d.pop('diameter',80),.1,5000)
    if (type(n)!=int or not 3<=n<=64 or type(jump)!=int or not 1<=jump<n or
        math.gcd(n,jump)!=1 or plane not in ('XY','XZ','YZ') or 'points' in d):
        raise ValueError('请检查多边形的顶点数、跨点数和绘制平面。')
    a,b=map('XYZ'.index,plane)
    pts=[]
    for i in range(1,n+1):
        theta=2*math.pi*(i*jump%n)/n
        row=[0.,0.,0.]
        row[a]=diameter*.5*(math.cos(theta)-1)
        row[b]=diameter*.5*math.sin(theta)
        pts.append(row)
    d.update(mode='path',points=pts,seconds=number(d.get('seconds',6),.1,86400)/n)
    return d

def parse(raw,text):
    flags=options(text)
    obj=json.loads(raw)
    if not isinstance(obj,dict):raise ValueError()
    if obj.get('tool')=='sequence' and set(obj)=={'tool','steps'}:
        items=obj['steps']
    else:
        if obj.pop('from_live',False) and not flags['sync']:raise ValueError('需要明确要求同步真机姿态。')
        items=[obj]
    if type(items)!=list or not 1<=len(items)<=12:raise ValueError('一次任务支持 1 至 12 步仿真轨迹。')
    for d in items:expand_step(d)
    return items,flags

def revising(text):
    return bool(re.search(r'改成|改为|换成|改一下|调成|改到|重新画|再高|再低|再抬高|再提高|再往上|再往下',text)
                and not re.search('怎么|如何|为什么|不要|不改|别改',text))
