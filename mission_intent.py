"""Translate a user request to a constrained visual simulation goal, never joints."""
import json,re,unicodedata
from dataclasses import dataclass
from vision_intent import NOUNS,target_prompt
from rua_actions import strip_greeting

@dataclass(frozen=True)
class Goal:
    name:str
    height:float=150
    radius:float=0
    clockwise:bool=True
    grasp:bool=False
    record:bool=False
    lock:bool=False
    selector:str=''

PROMPT="""你是仿真预演的视觉任务分解器。根据本轮指令选择一个可见物体和动作步骤。
只输出 JSON，如 {"target":"蓝色水瓶","steps":["observe","hover","orbit"]}。
target 必须是用户原话中连续出现的物品名（含颜色），用户使用代词时写“它”。步骤必须先 observe 再 hover，明确要求绕一圈才加 orbit。
不生成坐标、数值、控制指令或解释。不能确定、多个任务、真实运动、夹取、条件或否定句返回 {}。"""

def clean(text):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',strip_greeting(text))).strip('，。！,.?!？ ')

def field_command(text):
    """Strip explicit physical wording from a goal meant for the real arm."""
    s=clean(text)
    if re.search(r'[?？]|不要|先别|不|禁止|取消|假设|如果|能否|可否|吗|怎么|如何|为何|为什么|成功|失败|教程|支持|是否|之前|上次|了没',text):return ''
    if not re.search(r'真机|实体机械臂|现场机械臂|FR3',s,re.I):return ''
    s=re.sub(r'(?:使用|操控|控制|切到|用|让|在)?(?:真机|实体机械臂|现场机械臂|FR3)(?:模式下|模式|来|上)?[,，]?', '',s,flags=re.I)
    return s if route(s) in ('goal','lock') else ''

def route(text):
    s=clean(text)
    s=re.sub(r'^(?:星澜|千跃)?[,，]?(?:请|麻烦|你|帮我|给我)*','',s)
    if len(s)>240 or re.search('如果|不要|别|不想|禁止|不用|不许|能否介绍|为什么|怎么|如何|解释|假如|不能|取消|是不是|假设',s):return
    if re.fullmatch(r'(?:进入|打开|切到|切换到|启动|查看|显示)?(?:自主任务工作台|自主工作台|视觉规划|自主任务|空间规划)(?:界面|页面|模式)?',s):return 'open'
    if s in ('重新规划','重新定位并规划','再规划一次','重算路径'):return 'retry'
    if s in ('确认预演','确认播放','执行这条路径','开始自主预演','播放路径','开始预演','执行预演'):return 'play'
    if s in ('返回手动预演','退出自主任务','关闭自主任务','退出视觉规划'):return 'exit'
    if s in ('在仿真中控制','切换到仿真界面','进入仿真模式'):return 'open'
    if re.search('不|停止|怎么|是否|可以做什么|教程|成功了|了吗|能做|失败|介绍|原理|支持|能抓吗|什么是|举例|真机|真实|实体|实际机械臂|物理机械臂|现实中|成功率|方法|区别|步骤|历史|查看|演示过|刚才.*了|完成了|什么颜色|能否抓取|可行吗',s):return
    if re.fullmatch(r'(?:就|选|要|换成|换到|是|改成|选中)?(?:[红绿蓝]色?|左边|右边|中间)(?:的|那个|的那个)?(?:杯子|杯)?',s):return 'choice'
    if re.fullmatch(r'我电[红蓝绿]色(?:这|的)?',s):return 'unclear'
    if re.search('抓取|抓住|夹取|夹住|拿起|抓一下|抓起|(?:抓|拿)(?:这个|那个|它|[红绿蓝黄橙黑白紫粉灰]|杯子)',s):return 'goal'
    if re.search('预演.+(?:杯子|水杯|塑料杯)',s) and not re.search('回放|视频|历史|记住',s):return 'goal'
    if re.match(r'(?:帮忙|可以|能|帮我|给我|请你|重新|先)*(?:锁定|所定|选定|瞄准).+',s) and not re.search('上方|绕|上面',s):return 'lock'
    if re.search('上方|上空|悬停|绕着|环绕|围绕|绕.+一圈|上面',s) and re.search('移动|移到|到|悬停|规划|停在|停到|靠近|环绕|绕着|围绕|绕.+一圈|预演|去|飞到|靠到|抬到',s):
        if not re.search('画圆|正方形|三角形|起点|原点|基座',s):return 'goal'

def numeral(raw):
    if re.fullmatch(r'\d+(?:\.\d+)?',raw):return float(raw)
    digits='零一二三四五六七八九'
    raw=raw.replace('两','二')
    if not re.fullmatch('[零一二三四五六七八九十百]+',raw):raise ValueError('请用数字指定高度')
    total=val=0
    for c in raw:
        if c in digits:val=digits.index(c)
        else:total+=(val or 1)*(10 if c=='十' else 100);val=0
    return total+val

def parse(text,model=None):
    s=clean(text)
    command=route(text)
    grasp=bool(re.search('抓|夹取|夹住|拿起|拿[红蓝绿]|拿它',s))
    record=bool(re.search('记录|录下|录像|录制|录屏',s))
    if command not in ('goal','lock') or re.search('真机|实体|真实控制|放下|下降到|接触|碰触|回到起点|放到|放回|来回|反复|多圈|[两二三四五六七八九十2-9]圈',s):
        raise ValueError('请一次只说一个目标和动作。支持锁定、悬停、环绕和抓取。')
    if grasp and re.search('绕|上方|上面|毫米|厘米|公分|半径|米|度|然后|再抓',s):
        raise ValueError('请单独说“抓取红色杯子”，会自动接近、合爪并提起。')
    orbit=bool(re.search('环绕|围绕|绕着|绕一圈|绕.{0,16}(?:观察|一圈|1圈)|转一圈|巡视一圈',s))
    if re.search('负|[-−]\\s*\\d|直径|[零一二三四五六七八九十百0-9]+(?:秒|分钟|度)',s):raise ValueError('请用正数描述悬停高度和环绕半径')
    values={}
    for m in re.finditer(r'(半径(?:为|是)?|高度(?:为|是)?)?(\d+(?:\.\d+)?|[零一二三四五六七八九十百两]+)(毫米|厘米|公分|米|mm|cm|m)',s,re.I):
        k='radius' if (m[1] or '').startswith('半径') else 'height'
        if k in values:raise ValueError('请只指定一个高度和一个半径')
        values[k]=numeral(m[2])*{'毫米':1,'厘米':10,'公分':10,'米':1000,'mm':1,'cm':10,'m':1000}[m[3].lower()]
    if re.search(r'\d',re.sub(r'\d+(?:\.\d+)?(?:毫米|厘米|公分|米|mm|cm|m|圈|号机位)', '',s,flags=re.I)):raise ValueError('请明确距离单位，如 15 厘米')
    height=values.get('height',150)
    radius=values.get('radius',35 if orbit else 0)
    if not 85<=height<=400 or (orbit and not 25<=radius<=180) or ('radius' in values and not orbit):
        raise ValueError('悬停高度范围为 85–400 毫米，环绕半径范围为 25–180 毫米')
    found=re.findall(r'(?:[绿红蓝黄橙黑白紫粉灰]色?的?)?(?:塑料)?(?:'+'|'.join(sorted((x for x in NOUNS if x not in ('机械臂','夹爪')),key=len,reverse=True))+')',s)
    if len({target_prompt(v) for v in found})>1:raise ValueError('一次只能选择一个物品')
    name=found[0] if found else '它' if re.search('它|这个目标|当前目标|刚才的目标',s) else ''
    if model is not None:
        obj=json.loads(model)
        steps=['observe','hover']+(['orbit'] if orbit else [])
        if not isinstance(obj,dict) or set(obj)!={'steps','target'} or obj['steps']!=steps:
            raise ValueError('模型步骤与原话不一致')
        choice=obj['target']
        if (not isinstance(choice,str) or not re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9-]{1,20}',choice)
            or (choice not in s and not (name=='它' and choice=='它')) or choice in ('机械臂','夹爪','仿真','桌面')):
            raise ValueError('目标缺少原话依据')
        if found and name not in choice and target_prompt(choice)!=target_prompt(name):
            raise ValueError('模型更换了目标')
        name=choice
    selector=s if re.search('左边|右边|左侧|右侧|最左|最右|中间|靠近.+的|最前|最后面|前面|后面',s) else ''
    return Goal(name,height,radius,'逆时针' not in s,grasp,record,command=='lock',selector)
