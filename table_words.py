"""Constrained tabletop language. No coordinates, shell or tool calls from a model."""
import json,re,math
from mission_intent import clean,numeral,parse
from table_plan import COLORS,DIRECTIONS,PLACES,Op,distribute

RECORD=r'录下|录像|录制|录屏|并记录|记录(?:整个|全|一下|这)'
BLOCK=r'真机|真实|实体|物理机械臂|现场机械臂|如果|假设|别|不要|不许|停止|取消|不想|不能|禁止|不需要|是不是|为何|如何|解释|能否介绍|为什么|怎么|教程|支持|成功了|了吗|举例|假如|什么是|会怎样'
ACTION=r'放|拿|抓|移|排|摆|换位|交换|互换|换个|换一下|挪|搬|调整|对调|调换|夹|环绕|上方|悬停|绕着|锁定|归位|排序|左区|右区|中区|先.*再'
def simple(text):
    return re.sub(r'^(?:星澜|千跃|你好|好|请|帮我|给我|麻烦|你|可以|能不能|[,，、])*','',clean(text)).strip('，, 。！?？')

def dispatch(text):
    s=simple(text)
    if s in ('打开虚拟桌面','虚拟桌面','进入虚拟桌面','回到虚拟桌面','切换到虚拟桌面','打开仿真桌面','虚拟工作台','进入沙盘'):return 'table'
    if s in ('实景预演','切换到实景预演','切换到相机定位','相机定位','打开相机定位'):return 'camera'
    if s in ('导入桌面','导入相机布局','扫描桌面布局','从相机导入桌面','导入现场布局'):return 'import'
    if s in ('重置桌面','恢复初始布局','桌面复位','重置场景','重置虚拟桌面'):return 'reset'
    if s in ('撤销','撤销上一步','撤回上一步','撤销上次任务','回到上一步'):return 'undo'
    if s in ('重播','回放上次任务','重播上次任务','回放本次任务','回放路径'):return 'replay'
    if s in ('查看布局','现在的布局','当前布局','桌面布局','查看虚拟桌面','现在拿着什么','拿着什么','有哪些杯子','虚拟桌面上有什么'):return 'layout'
    if s in ('下一步','只走一步','单步预演','执行下一步'):return 'step'
    if s in ('自动预演','开启自动预演','打开自动预演','直接预演','直接执行','开启直接预演','不用确认','不用再确认','以后不用确认','不用我确认','不要让我确认','直接执行仿真'):return 'on'
    if s in ('关闭自动预演','关闭自动播放预演','关闭直接预演','先确认','恢复确认','先问我','执行前先确认','开启手动确认'):return 'off'
    if len(s)>220 or re.search(BLOCK,s) or re.search('不要|禁止|并非|不是|可不可以介绍|物理|真实|没让|不执行|假如|假设|支持|说明|比如|不用|别|建议|方案吗|步骤是什么',s):return
    if re.match('改成|改为|换成|改到|放到|放在|放回|放下|接着放|再放|追加|那就放|右边的$|左边的$|中间的$',s):return 'run'
    if re.search(r'杯|[红绿蓝].*[红绿蓝]|它|那个|它们|[左中右]区',s) and re.search(ACTION,s) and not re.search('相机|摄像头|机位|深度图|镜头|连接|记录里|打开.*界面|视频回放|播放.*回放|识别|跟踪|追踪|记住|是否|了吗|刚才|在哪里|位置吗|移动了吗|状态|有没有',s):
        return 'run'

class Clarify(ValueError):pass
class Unparsed(ValueError):pass

def order(state):
    return sorted(state.cups,key=lambda k:state.cups[k][1])
def describe(state):
    parts=[]
    for c in order(state):
        if c==state.held:parts.append(c+'杯在夹爪中');continue
        if c in state.on:parts.append(c+'杯在'+state.on[c]+'杯上');continue
        x,y=state.cups[c]
        loc=next((k+'区' for k,p in PLACES.items() if math.dist((x,y),p)<1),f'X {x:.0f}、Y {y:.0f} 毫米')
        parts.append(c+'杯在'+loc)
    return '虚拟桌面，'+'，'.join(parts)+'。'

def target(s,st):
    cs=re.findall('[红绿蓝]',s)
    if cs:return cs[0]
    pos=re.search('(左|中|右)(?:边|侧|间|面)?的?(?:那个|杯|那只|那一个|这个|那一个|的)',s)
    if pos:return order(st)['左中右'.index(pos[1])]
    if re.search('它|这个|那个|当前|刚才|拿着的|手里|锁定的|上一个',s) and st.focus:return st.focus
    if st.focus and s.startswith(('放','摆','移','挪')):return st.held or st.focus
    raise Clarify('选哪只杯子？说“红色的”“绿色的”或“蓝色的”。')

def distance(s):
    matches=re.findall(r'(\d+(?:\.\d+)?|[零一二三四五六七八九十百两]+)(毫米|厘米|公分|米|mm|cm|m)',s,re.I)
    if not matches:
        if re.search(r'\d',s):raise ValueError('请给出距离单位。')
        return None
    if len(matches)>1 or re.search('负|[-−]',s):raise ValueError('一个方向只指定一个正距离。')
    n,u=matches[0]
    val=numeral(n)*dict(毫米=1,厘米=10,公分=10,米=1000,mm=1,cm=10,m=1000)[u.lower()]
    if not 1<=val<=500:raise ValueError('桌面位移请用 1 到 500 毫米。')
    return val

def actions(text,initial):
    s=simple(text)
    if not s or re.search(BLOCK,s) or re.search(r'不|[;{}<>]|代码|指令|假装|删除|脚本|循环|重复|两次|三次|两圈|多圈|反复|条件|坐标|旋转|倒水|叠放|叠在|堆叠',s):
        raise ValueError('只接受明确的虚拟桌面动作。没有执行。')
    s=re.sub(r'(?:并且|并|全程|同时|帮我|开始|,|，)*(?:录制|录下|录像|录屏|记录)(?:下|整个|一下|全程|全过程|过程|视频|预演|这一段|整个过程)*','',s)
    s=re.sub(r'^(?:在仿真中|在虚拟桌面上|预演|仿真|模拟|让机械臂|控制机械臂|请|先|帮我|把|将|给我|追加|执行|并且|并|,|，)+','',s).strip(',.，。')
    s=re.sub(r'(杯子?|它)[,，](?=放|摆|移|挪)',r'\1',s)
    st=initial.copy();ops=[]
    def add(op):
        ops.append(op)
        if op.cup:st.focus=op.cup
        if op.dest:st.cups[op.cup]=op.dest;st.held=''
        elif op.kind=='pick':st.held=op.cup
    # Split only at action boundaries, keeping ordinal/color lists intact.
    parts=re.split(r'(?:[,，。]*然后再?|[,，。]*接着|[,，。]*最后|[,，。]*再(?!次)|[,，。]+(?=把|将|抓|拿|放|移|交换|回到|返回|夹|挪|摆))',s)
    for raw in filter(None,parts):
        clause=raw.strip('，。,.').lstrip('把将')
        if not clause:continue
        if clause in ('回到起点','返回起点','回原点','复位','回到初始姿态','归位'):
            add(Op('home',''));continue
        cs=re.findall('[红绿蓝]',clause)
        if re.search('交换|互换|换位|对调|调换|换一下位置|换个位置',clause):
            if not cs and '左' in clause and '右' in clause:cs=[order(st)[0],order(st)[2]]
            if len(set(cs))!=2 or len(cs)!=2:raise Unparsed('请指定要交换的两种颜色。')
            a,b=cs
            for op in distribute(st.cups,{a:st.cups[b],b:st.cups[a]}):add(op)
            continue
        if re.search('排|一行|一字|顺序|从左到右|从右到左',clause):
            if re.search('三角|正方|两排|圆形|一圈|斜线|竖排|纵向|前后|圆圈',clause):raise ValueError('当前排序按左右横排，请说明颜色顺序。')
            if not cs:cs=order(st)
            if len(cs)!=3 or set(cs)!=set(COLORS):raise Unparsed('请指定三个不同的颜色。')
            if '从右到左' in clause:cs=cs[::-1]
            gap=distance(re.sub('三个|3个','',clause))
            if gap is not None and not 112<=gap<=290:raise ValueError('排序间距请选择 112 至 290 毫米。')
            targets=dict(zip(cs,[(510.,k*(gap or 185.)) for k in (-1,0,1)]))
            for op in distribute(st.cups,targets):add(op)
            continue
        if re.search('上方|悬停|上空|绕|上面',clause) and not re.search('放到|叠|放在',clause):
            c=target(clause,st)
            g=parse('移动到'+clause)
            add(Op('hover',c,(),g.height,g.radius,g.clockwise));continue
        if re.search('锁定|选定|所定|瞄准',clause) and not re.search('放|挪|搬|抓|夹|拿',clause):
            if len(cs)>1:raise Clarify('请只选一种颜色。')
            c=target(clause,st);st.focus=c
            if not ops:initial.focus=c
            continue
        if re.search('手机|方块|瓶|盒|球|积木|苹果|笔|盘子|碗|螺丝',clause):raise ValueError('虚拟桌面当前支持三只杯子。其他物品可切到相机定位。')
        relative_ref=bool(len(cs)==1 and re.match(r'^(?:它|这个|拿着的杯子)?(?:放到|放在|放至|移到|搬到|摆到|挪到)[红绿蓝]',clause))
        if relative_ref:
            if not st.focus:raise ValueError('请先指明要移动哪只杯子。')
            c=st.held or st.focus
            cs.insert(0,c)
        else:c=target(clause,st)
        if re.fullmatch('[红绿蓝]色?的?(塑料)?(杯子|水杯|杯)',clause):add(Op('hover',c));continue
        if not re.search('放|摆|挪|移动|移到|搬|移至|移向|左区|右区|中区|往[左右前后]|向[左右前后]',clause):
            if re.search('抓|拿|夹|提起',clause) and len(cs)<=1:add(Op('pick',c));continue
            raise Unparsed('需要明确的动作和目标区。')
        if '放回原位' in clause or clause=='放下' or re.fullmatch(r'放下它',clause):
            if c!=st.held:raise ValueError('夹爪中没有这只杯子。')
            dest=st.cups[c]
        else:
            d=distance(clause)
            tail=re.split(r'放到|放在|放至|移到|移至|搬到|挪到|摆到|摆在|移动到|往|向',clause)[-1]
            side=re.findall('[左右前后中]',tail)
            if len(side)!=1 or len(cs)>2:raise Unparsed('请说明放到左区、中区或右区，或相对另一只杯子的方向。')
            k=side[0]
            if len(cs)==2 or d is not None or k in '前后':
                ref=cs[-1] if len(cs)>1 else c
                if k=='中' or (len(cs)>1 and c==ref):raise ValueError('请指定另一个参照杯和方向。')
                dest=tuple(v+(d or 150)*delta for v,delta in zip(st.cups[ref],DIRECTIONS[k]))
            else:dest=PLACES[k]
        add(Op('move',c,dest))
    if not ops and not re.search('锁定|选定|所定|瞄准',s):raise ValueError('杯子已经在指定位置。')
    return ops

def normalize(text,reply):
    # The model may paraphrase a request only within this small, local vocabulary.
    fenced=re.fullmatch(r'\s*\x60{3}(?:json)?\s*(\{.*\})\s*\x60{3}\s*',reply,re.I|re.S)
    if fenced:reply=fenced[1]
    obj=json.loads(reply)
    if not isinstance(obj,dict) or set(obj)!={'command'} or not isinstance(obj['command'],str):raise ValueError()
    cmd=obj['command']
    if not 1<=len(cmd)<=120 or not re.fullmatch(r'[\u4e00-\u9fff，、,。]+',cmd):raise ValueError()
    if re.findall('[红绿蓝]',text)!=re.findall('[红绿蓝]',cmd) or not re.search('[红绿蓝]',cmd):raise ValueError()
    if re.search(r'\d|厘米|毫米|公分|米|录|真机|锁定|重置',cmd+text):raise ValueError()
    if re.findall('[左右前后中]',text)!=re.findall('[左右前后中]',cmd):raise ValueError()
    cup=r'[红绿蓝]色?的?杯子?'
    if re.search('换|对调',text):
        allowed=rf'(?:交换|互换|对调){cup}(?:和|跟|与|、){cup}(?:的位置|位置)?'
    elif re.search('排|顺序|一行',text):
        allowed=r'(?:把|将)?(?:杯子)?按[红蓝绿、，]{3,5}(?:从左到右|从右到左)?(?:排列|排序|排好|排成一排)'
    elif re.search('放|到|移|搬|挪|摆',text):
        allowed=rf'(?:把|将)?{cup}(?:放到|移到|摆到)(?:[左右中]区|中间|[左右]边)'
    else:raise ValueError()
    if not re.fullmatch(allowed,cmd.rstrip('。')):raise ValueError()
    return cmd
