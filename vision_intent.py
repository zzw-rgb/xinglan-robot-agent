"""Read-only camera intents, deliberately separate from trajectory generation."""
import re
import unicodedata
from rua_actions import strip_greeting

NOUNS={'马克杯':'mug','水杯':'cup','杯子':'cup','杯':'cup','水瓶':'water bottle','瓶子':'bottle','瓶':'bottle',
       '方块':'block','积木':'block','盒子':'box','手机':'cell phone','鼠标':'mouse','键盘':'keyboard',
       '螺丝刀':'screwdriver','遥控器':'remote control','笔':'pen','球':'ball','夹爪':'robot gripper',
       '机械臂':'robotic arm','剪刀':'scissors','苹果':'apple','胶带':'tape','碗':'bowl','盘子':'plate'}
COLORS=dict(zip('绿红蓝黄橙黑白紫粉灰',['green','red','blue','yellow','orange','black','white','purple','pink','gray']))

def target_prompt(name):
    name=name.strip().lower()
    if re.fullmatch('[a-z][a-z0-9 -]{0,62}',name):return name
    m=re.fullmatch('([绿红蓝黄橙黑白紫粉灰])?色?的?(?:塑料)?('+'|'.join(NOUNS)+')',name)
    if not m:return ''
    return (COLORS.get(m[1],'')+' '+NOUNS[m[2]]).strip()

DUAL=r'(?:双|两|二|2)(?:个|台|路)?(?:机位|视角|摄像头|相机|画面|镜头|路)'
ALL=r'(?:多|三|3|全部|所有)(?:个|台|路)?(?:机位|视角|摄像头|相机|画面|镜头|路)'
CAM=r'(?:机位|相机|摄像头|镜头)'
NUM=r'(?:第|'+CAM+r')?(?:0|零)?[123一二三两](?:号)?(?:'+CAM+r')?'
LIST=NUM+r'(?:(?:加上|加|和|跟|以及|与|、|,|\+|/|还有)'+NUM+r'){0,2}'
def camera_group(s):
    s=unicodedata.normalize('NFKC',s)
    if s in ('左右互换','交换左右','交换左右机位','交换机位','左右对调','调换左右机位'):return ('swap','')
    m=re.fullmatch(r'(?P<verb>(?:现在|同时|一起|并排|只|选中|选择|选|切换到|切到|切换成|切换|查看|打开|开启|开|看|用|显示|把|放大|调出|一下){0,6})(?P<ids>'+LIST+r')(?:的|一起|同时|并排|画面|显示|打开|组合|都|分别|并|,){0,6}(?P<tail>看图|有什么|看看有什么|能看到什么|看到了什么|跟踪.+|追踪.+|盯着.+|识别.+|检测.+)?',s)
    if not m:return
    ids=tuple('123一二三'.index(n.replace('两','二'))%3 for n in re.findall('[123一二三两]',m['ids']))
    if len(set(ids))!=len(ids):return
    # 三机位 means three views. 三号机位 / 机位三 / 03 explicitly address camera 03.
    if len(ids)==1 and re.fullmatch(r'(?:三|两|二|2|3)'+CAM,m['ids']):return
    if len(ids)==1 and not re.search(CAM+'|号|^0[123]$',m['ids']) and not re.search('选|切到|切换到',m['verb']):return
    if not m['verb'] and not re.search(CAM+r'|^0[123](?:加|\+)',s):return
    tail=m['tail']
    if len(ids)==1 and not tail:return ('select',str(ids[0]))
    if not tail:return ('group',ids)
    if tail in ('看图','有什么','看看有什么','能看到什么','看到了什么'):return ('group_scene',(ids,''))
    sub=intent(tail)
    if sub and sub[0]=='track':return ('group_track',(ids,sub[1]))

def camera_intent(s):
    # Imperatives only. A capability question must not cause capture or sharing.
    if re.search('不要|不想|不用|别|禁止|如何|怎么|为什么|如果|假设|不准|不能|录制|录像|移动到|抓取|预演|仿真|然后|接着|并且',s):return
    if re.fullmatch(r'(?:现在|目前|当前|能|可以|一共|总共|同时|看|到|看见|收到|有|上|这里){0,8}(?:几个|几路|多少个|多少路|多少)(?:相机|机位|摄像头|视角|图像|画面|图片)(?:的画面|在线)?',s):return ('count_views','')
    group=camera_group(s)
    if group:return group
    if re.fullmatch(r'(?:关|关闭|关掉|停止)(?:全部|所有的?)?(?:多机位|双机位|三路相机|相机|摄像头|三台深度相机|多路相机)',s):return ('close','')
    if re.fullmatch(r'(?:现在|当前)?(?:有几台相机|有几个机位|机位状态|相机状态|哪些机位在线|多机位状态|双机位状态|机位都在线|相机都在线)',s):return ('views','')
    if s in ('切回单视角','切回单机位','返回单机位','单机位模式','退出双机位','退出双视角'):return ('single','')
    prefix=r'(?:我想|我要|想|现在|同时|一起|并排|都|把|切到|切换到|切换成|切换|切回|返回|展示|显示|查看|打开|开启|启动|开|看|用|让|调出|一下|下|也|能|再|回到){0,8}'
    suffix=r'(?:的|模式|总览|画面|预览|视图|一起|同时|并排|显示|打开|开启|看看|一下|都|开){0,6}'
    for view,pattern in [('split',DUAL),('grid',ALL)]:
        if re.fullmatch(prefix+pattern+suffix,s):return (view,'')
        if re.fullmatch(r'(?:用|从|通过|让千问看|看看|看一下)?'+pattern+r'(?:一起|同时|分别|都|的|里|画面|中|看|一下|能|可以|到|见|上|各自){0,12}(?:有什么|什么东西|什么|有哪些东西|看图|描述场景)',s):
            return (view+'_scene','')
    if s in ('三路总览','返回三路总览','打开三台深度相机','显示全部机位','打开所有摄像头'):return ('grid','')
    m=re.fullmatch(prefix+r'(?:第|机位)?0?([123一二三])(?:号)?(?:机位|相机|摄像头|镜头|号画面|画面)?(?:的)?(深度图|彩色图|画面)?',s)
    if m and re.search('机位|相机|摄像头|镜头|画面|深度图|彩色图',s):
        return ('select',str('123一二三'.index(m[1])%3)+(m[2] or ''))
    m=re.fullmatch(r'(?:用|开启|打开|通过|让)?('+DUAL+'|'+ALL+r')(?:一起|同时|持续|帮我|，|,)*(盯着|跟踪|追踪|检测|识别|找找|找)(.+)',s)
    if m:
        sub=intent(m[2]+m[3])
        if sub and sub[0]=='track':return ('pair_track' if re.fullmatch(DUAL,m[1]) else 'grid_track',sub[1])

def space_intent(s):
    if re.fullmatch(r'(?:重新|再)?(?:把)?(?:标定|校准|对准|对|定位)(?:一下|一次)?(?:相机|摄像头|机位|深度相机)(?:的?位置|位姿|外参)?|(?:重新|再|自动)(?:标定|校准|对位)(?:一下|一次)?|(?:相机|摄像头|机位)(?:的?位置)?(?:重新|自动)?(?:标定|校准|对准|对)(?:一下|一次)|(?:我)?(?:把)?(?:相机|摄像头|机位)(?:的?位置)?(?:刚才|刚刚|刚|已经|被|被人|被我|都)*(?:挪动|移动|挪|动|碰|换|变)(?:过|了|一下|位置|地方)+|(?:我)?(?:刚才|刚刚|刚|已经)?(?:挪动|移动|挪|动|碰|换)(?:过|了)(?:一下)?(?:相机|摄像头|机位)(?:的?位置)?',s):return 'space_fix',''
    if re.fullmatch(r'(?:打开|查看|进入|启动|运行)?(?:空间分析|标定分析|空间误差分析|标定误差分析)(?:工作台|页面|界面)?',s):return 'space_analysis',''
    if re.fullmatch('(?:打开|查看|进入|启动|运行)?(?:相机|双机位|深度)?标定采集(?:工作台)?',s):return 'space_capture',''
    if re.fullmatch('(?:打开|查看|进入|启动|运行)?(?:相机|双机位|深度)?标定(?:诊断|状态|自检)',s):return 'space_check',''
    s=re.sub(r'^(?:先)?(?:打开空间工作台|检查(?:一下)?(?:相机)?标定|重建桌面)[，, ]*(?:然后|再|并且|并|接着)?[，, ]*(?=(?:帮我)?(?:重新)?(?:记住|保存|记下|记录))','',s)
    if re.search('不要|不用|禁止|别|怎么|如何|如果|不想|不能|然后|再把|接着|抓取|移动到|移到|真机|预演|仿真|录像|录制',s):return
    s=re.sub(r'^(?:现在|我想|想要|帮我|先|再|把)*','',s)
    if re.fullmatch(r'(?:查看|复核|检查|检测|重新检查|校验)(?:一下)?(?:双机位|相机|桌面|固定机位)?标定(?:结果|状态|情况)?|标定复核',s):return 'space_check',''
    if re.fullmatch(r'(?:打开|开启|显示|查看|进入|切到|切换到|启动|看一下|回到)?(?:空间工作台|空间视图|三维场景|空间地图|桌面点云|3[Dd]场景|场景重建|三维重建)(?:界面|页面)?|(?:重建|扫描)(?:一下)?(?:三维)?(?:桌面|工作台|场景)',s):return 'space_open',''
    if s in ('清空空间记忆','清除位置记忆','清除空间记忆','清空位置记忆'):return 'space_clear',''
    if s in ('退出空间工作台','关闭空间工作台','停止重建','关闭场景重建'):return 'space_exit',''
    if s in ('空间记忆','查看空间记忆','记住了什么','记住了哪些位置'):return 'space_list',''
    if re.search('仿真|末端|手臂|机械臂|机器人|关节|夹爪|[Ff][Rr]3|起点|回零|复位|文件|窗口|鼠标指针',s):return
    def target(name):
        name=re.sub(r'(?:当前|现在|目前|初始|参考)$','',name.strip(' 的')).strip(' 的')
        return '' if name in ('','它','当前','现在','目标','这个目标','当前位置','当前目标','它现在','这个物体','物体') else name
    m=re.fullmatch(r'(?:在空间工作台)?(?:重新)?(?:记住|记录|保存|记下)(?:一下)?(.{0,28}?)(?:的)?(?:当前|现在|目前|初始|参考)?(?:位置|坐标)',s)
    if m:return 'space_save',target(m[1])
    m=re.fullmatch(r'(?:重新)?(?:记住|记下)(.{1,24})',s)
    if m and target_prompt(m[1]):return 'space_save',m[1]
    m=re.fullmatch(r'(.{0,20}?)(?:上次|原来|之前|刚才|最初)(?:的?位置)?(?:是)?(?:在)?哪(?:儿|里)?',s)
    if m and target(m[1]) not in ('我','你','他'):return 'space_recall',target(m[1])
    m=re.fullmatch(r'(.{0,20}?)(?:的?位置)?(?:有没有|有没|是否|有|发生了|发生|刚才|现在)*(?:挪动|移动|挪|动|变|变化)(?:了|过|没有|没|多少|多远|距离)*',s)
    if m and s not in ('移动','动','挪','挪动','变','变化') and (not target(m[1]) or target_prompt(target(m[1]))):return 'space_diff',target(m[1])
    if s in ('对比位置','对比变化','比较位置变化','和上次比呢'):return 'space_diff',''

def intent(text):
    if len(text)>160:return None
    text=strip_greeting(text)
    s=re.sub(r'^[\s，,]*(?:星澜|星兰|千跃)?[\s，,]*(?:可以|能不能|麻烦你|请你|请|你|帮我|给我|一下子)*','',text.strip()).strip('，。！？,.?! ')
    s=re.sub(r'(?:一下|吧|呢|吗|呀|好吗)+$','',s)
    mode=space_intent(s) or camera_intent(''.join(s.split()))
    if mode:return mode
    if s in ('双视角复核','双机位复核','切换双视角模式'):return ('compare','')
    if s=='切换单双视角':return ('toggle_view','')
    if s in ('孪生叠加','显示双机位点云','在数字孪生里显示目标','在数字孪生中显示目标'):return ('twin','')
    if re.fullmatch(r'(?:停止|关闭|取消|结束|退出)(?:视觉|目标|物体|实时|相机)?(?:追踪|跟踪|识别|检测|盯着|监测)',s):
        return ('stop','')
    if re.fullmatch(r'(?:打开|开启|启动)(?:深度相机|相机|摄像头|视觉系统)',s):return ('open','')
    if re.fullmatch(r'(?:关闭|关掉)(?:深度相机|相机|摄像头|视觉系统)',s):return ('close','')
    if re.search('不要|不用|别再|不想|不必|先别|如何|怎么|为什么|如果|假设|是否可以|取消|别看|不准|禁止|别开|不能|帮我把|抓取|抓起|拿起|夹住|移动到|移到|上方|靠近|预演|仿真|录制|录像|回放|对齐|真机|末端',s):return None
    if re.fullmatch(r'(?:刚才|现在|我|刚刚|目标|它|画面|有|什么|哪个|物体|发生|了|东西|位置|的|桌上|被|谁|杯子|绿色|绿)*(?:移动|挪动|变化|动了|变了)(?:了|什么|东西|物体|过|没有|没|吗|了什么东西|了什么|了吗)*',s):
        return ('movement','')
    s=s.replace('离相机有多远','离相机多远').replace('距离相机有多远','离相机多远').replace('距离摄像头多远','离相机多远')
    if re.fullmatch(r'(?:测量|看一下|查看|报告|告诉我)?(?:它|当前目标|目标|物体|这个|这个目标)(?:的)?(?:深度|位置|三维坐标|坐标|离相机多远|在哪里|有多远|距离|距离是多少|跟踪状态)(?:是多少|多少)?',s):
        return ('status','')
    if re.fullmatch(r'(?:看看|看一下|观察一下|观察|描述一下|描述|查看|识别一下|看|帮我看看)?(?:现在|当前|实时|相机|摄像头|镜头|画面|这里|眼前|里|中|桌面|桌子|工作台|场景|上|的|都|可以|能|看|到|见|有|摆着|放着|了)*(?:什么|哪些)(?:东西|物体|物品|目标)?',s) and re.search('看|桌|相机|画面|镜头|工作台|场景',s):
        return ('scene',s)
    if s in ('看看桌面','看一下桌面','描述当前画面','看看工作台','观察工作台','描述场景','看看相机画面'):return ('scene',s)
    s=re.sub(r'^(?:在)?(?:画面里|场景中|工作台上|桌子上|桌面上|桌上)','',s)
    m=re.fullmatch(r'(?:持续|一直|实时)?(?:盯住|盯着|追踪|跟踪|检测|搜索|识别|寻找|找到|找找|找|定位|监测|标出|标记)(?:一下|下)?(.+)',s)
    if not m:m=re.fullmatch(r'(.+?)(?:在哪儿|在哪里|在哪|有多远|离相机多远|的深度是多少|的深度|距离相机多远)',s)
    if not m:return None
    name=re.sub(r'^(?:(?:画面|镜头|工作台|桌子|桌面|桌)(?:上|里)?的?|那个|这个|一个|所有的|所有|那只|那一个)+','',m[1]).strip('，,。 ')
    if name in ('它','目标','当前目标'):return ('status','')
    if not name or len(name)>36 or name in ('起点','当前姿态','上一条指令','模型','文件','错误','任务','状态','中心点') or re.search(r'[，,。；;]|然后|接着|执行|先把|并且|不要|[多少]+毫米',name):return None
    return ('track',name)
