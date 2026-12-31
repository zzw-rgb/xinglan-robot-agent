"""Named RUA actions. No generated clicks, commands, Python evaluation or hardware writes."""
import re,unicodedata

PAGES={'dive':'千跃中枢','robot':'机械臂','cams':'深度相机','sky':'仿真预演'}
PANELS={'settings':'模型与语音设置','gpt':'GPT 接口设置','qwen':'千问设置','custom':'其他 API 设置',
        'logs':'设备日志','history':'会话记录','chat':'完整对话','tasks':'任务记录'}
DEST={
    'dive':'首页 主页 主界面 主页面 中枢 千跃中枢 千问中枢 千跃主页 千跃首页 控制台首页 rua首页 仪表盘 qwendive',
    'robot':'机械臂 机械臂状态 机器人 机械臂监控 fr3 franka 真机状态 机械臂控制',
    'twin':'数字孪生 三维模型 三维视图 机械臂模型 3d 3d模型 机器人模型',
    'cams':'深度相机 相机 深度摄像头 摄像头 相机预览 视觉 视觉监控 d435i 相机监控',
    'sky':'skydive skydrive sky 仿真 仿真台 仿真工作台 动作预演 仿真预演 预演工作区 预演 工作台 机器人工作台 skydive工作台 skydrive工作台',
    'settings':'设置 配置 模型 模型设置 模型配置 模型与语音 语音设置 音色设置 模型与语音设置 模型/api 模型和api 模型与api api api设置 接口设置 模型接口',
    'gpt':'gpt设置 gpt接口 gpt配置 gpt接口设置 gpt接口配置 openai设置 openai接口',
    'qwen':'千问设置 千跃设置 千问配置 千跃配置 千问模型设置',
    'custom':'其他api 其他ai 其他ai/api 自定义api 其他api设置',
    'logs':'日志 设备日志 系统日志 运行日志','history':'历史对话 会话记录 对话历史 聊天记录 历史记录 本次会话',
    'chat':'完整对话 全部对话 完整聊天 对话详情 完整聊天记录',
    'tasks':'任务记录 任务历史 星澜任务记录','folder':'录像目录 录制目录 录像文件夹 视频目录',
    'back':'上一页 上一个页面 上个页面 上一个界面 上个界面 刚才的页面 上一界面',
}
BY_NAME={n:k for k,names in DEST.items() for n in names.split()}
ALIASES={
    'help':'控制台指令 有哪些控制台指令 控制台能做什么 你能操作哪些按钮 你可以控制哪些界面 操作帮助 工作台指令 工作台能做什么 工作台操作 操作整个工作台 控制整个工作台 操作整个控制台',
    'where':'当前页面 当前界面 现在是什么界面 我在哪个页面 现在在哪个界面 当前在哪个页面',
    'back':'返回 返回上一页 退回去 回到刚才 返回上一级',
    'reset_view':'重置视角 复位视角 恢复默认视角 恢复三维视角',
    'record':'开始录制 开始录屏 开始录像 启动录制 开启录制',
    'end_record':'停止录制 结束录制 停止录像 结束录像 停止录屏 结束录屏',
    'fold':'隐藏头像 收起头像 收起数字人 隐藏数字人 收起星澜',
    'unfold':'展开头像 显示头像 展开数字人 显示数字人 展开星澜',
    'fullscreen':'进入全屏 全屏 全屏显示 打开全屏 开启全屏 切到全屏 切换到全屏',
    'windowed':'退出全屏 关闭全屏 取消全屏 恢复窗口 窗口模式',
    'latest':'回到最新消息 回到最新对话 滚动到底部 查看最新消息',
    'model':'启动千跃模型 启动千问模型 启动推理服务 启动模型',
    'speak':'重播上一条回复 再说一遍 播报重点 播放上一次回复 朗读上一条回复',
    'voice':'开启语音对话 打开实时语音 开启实时语音 打开语音对话 启动语音对话',
    'mute':'关闭语音对话 关闭实时语音 停止语音对话 关闭麦克风 关麦',
    'zoom_in':'放大数字孪生 放大三维模型 放大机械臂视图',
    'zoom_out':'缩小数字孪生 缩小三维模型 缩小机械臂视图',
    'save_frame':'保存当前帧 保存当前相机画面 保存当前画面 保存相机截图',
}
SHORT={n:k for k,names in ALIASES.items() for n in names.split()}
DEV=r'(?:franka(?:fr3)?|fr3|弗兰卡|真机|机械臂|机器人|实体机械臂|真实机械臂)(?:的)?(?:只读)?(?:反馈|连接|状态反馈)?'
NEGATIVE=r'不要|先别|不用|不能|别去|别帮|不会|无需|不想|禁止|如何|怎么|为什么|如果|假设|解释|能否介绍|教程|示例|告诉我怎么|没法|无法|失败|不了|不行|别点|不要点'
PREFIX=r'^(?:(?:星澜|星蓝|星兰|千跃|skydive|skydrive|rua)[，,、]?)?(?:(?:请你|请|能不能|能否|可以|能|你|帮我|帮助我|麻烦你|麻烦|给我|我想要|我想|我要|现在|直接|先|去|再|一下|劳烦|帮忙|替我|让你)[，,]?){0,9}'
NAV=r'(?:切换至|切换到|切换成|切换|切到|切至|前往|转到|换到|进入|进到|打开|调出|展示|显示|查看|看看|看一下|看|跳转到|跳到|去到|到|回到|回|返回到|返回|切回到|切回|回去|转至|换成|点开|跳转至)'
def strip_greeting(text):
    s=unicodedata.normalize('NFKC',text).strip()
    return re.sub(r'^(?:(?:星澜|星蓝|星兰|星岚|千跃|你好呀?|您好|嗨|哈喽|hello|hi|早上好|下午好|晚上好)[\s,、。!?~:！]*){1,4}','',s,flags=re.I)

def clean(text):
    return ''.join(strip_greeting(text).lower().split()).strip('。!?,、~')
def single(s):
    if s in SHORT:return SHORT[s]
    s=re.sub(PREFIX,'',s).strip('，,。!?')
    s=re.sub(r'(?:一下|好吗|好不好|吧|吗|呀|呢|一下子|可以吗|行吗|好么|呗){1,3}$','',s)
    s=s.replace('「','').replace('」','').replace('“','').replace('”','').replace('"','')
    s=re.sub(r'^(?:点击|按下|按|点|点开)(?:一下|下)?(?:那个|这个)?(?:上面|顶部|右上角|左下角|下方|底部)?(?:的)?','',s)
    s=re.sub(r'(?:这个|那个|的)?(?:按钮|按键|选项卡|标签页|图标)$','',s)
    s=s.removesuffix('(只读)')
    s=re.sub(r'^(?:把|将)(?:右上角|左下角|顶部)?(?:的)?(.+?)(?:按钮|按键)?(?:按下|点一下|点击一下|按一下|点开)$',r'\1',s)
    s=re.sub(r'^(?:切换到|切到|打开|进入)?(?:模型/api|设置)(?:里|里面|下)的?','打开',s)
    s=re.sub(r'^(?:把|将)(?:rua|控制台|当前|主)?(?:的)?(?:界面|页面|画面|视图)?(?=切|换|调|转|跳|回)','',s)
    if s in SHORT:return SHORT[s]
    if re.fullmatch('(?:切换到|切到|进入|打开|开启)(?:真机|fr3)(?:模式)?',s):return 'connect'
    if re.fullmatch('(?:打开|开启|启动|进入|启用)(?:真机|fr3|机械臂)(?:的)?(?:控制|操控|手控|控制模式)',s):return 'live'
    if re.fullmatch('(?:关闭|退出|结束|停用)(?:真机|fr3|机械臂)(?:的)?(?:控制|操控|手控|控制模式)',s):return 'live_off'
    if re.fullmatch('(?:切换到|切到|进入|打开|开启)仿真模式',s):return 'sky'
    if re.fullmatch(r'(?:打开|开启|建立|启动)?(?:只读)?(?:连接|连上|连|接入)(?:一下|下|到|上)?(?:我的|这台)?'+DEV,s) or re.fullmatch(r'(?:把|将)?'+DEV+r'(?:连上|接上|连接起来|连起来|连接上|连接一下)',s) or s=='打开真机连接':
        return 'connect'
    if re.fullmatch(r'(?:断开|断掉|断开与|停止读取)'+DEV,s) or re.fullmatch(r'(?:把|将)?'+DEV+r'(?:断开|断掉)',s):return 'disconnect'
    flag=re.fullmatch(r'(打开|开启|启用|关闭|关掉|禁用|关)(?:界面|语音|回复)?(动效|动画效果|自动播放|自动播报|自动朗读)',s)
    if flag:return ('effects' if flag[2] in ('动效','动画效果') else 'speech')+('_off' if flag[1] in ('关闭','关掉','禁用','关') else '_on')
    dest=re.sub('^'+NAV+r'(?:一下|下)?(?:rua|控制台)?(?:的)?','',s)
    if dest in ('三路总览','多机位','多机位总览'):return 'grid'
    if dest in ('双机位','双机位并排'):return 'split'
    key=re.sub(r'(?:的)?(?:界面|页面|面板|窗口|工作区|页|模块|选项)$','',dest)
    if key in ('深度图','深度视图','深度画面','彩色图','彩色画面','rgb图','rgb画面') and dest!=s:
        return 'depth' if '深度' in key else 'rgb'
    # Opening a device is distinct from navigating to its tab.
    if re.fullmatch(r'(?:打开|开启|启动)(?:相机|摄像头|深度相机|深度摄像头)',s):return 'capture'
    if s in ('打开多机位','开启多机位','开多机位'):return 'grid'
    if s in ('打开双机位','开启双机位','开双机位'):return 'split'
    if dest in ('设备状态','机械臂状态','真机状态') and key==dest:return
    action=BY_NAME.get(dest) or BY_NAME.get(key)
    if action and (dest!=s or key!=dest or dest in ('主页','首页','主界面','中枢','千跃中枢','skydive','设备日志','完整对话','任务记录','录像目录','模型/api','设置','模型设置','深度相机','机械臂')):return action

def commands(text):
    if not text or len(text)>160:return ()
    s=clean(text)
    if re.search(NEGATIVE,s.replace('能不能','能否')):return ()
    s=re.sub(r'^(skydive|skydrive|rua)[,、]+',r'\1',s)
    s=re.sub(r'^(请你|麻烦你|请|可以|能不能|你能不能|你可以|请帮我|帮我)[,、]+',r'\1',s)
    cmd=single(s)
    if cmd:return (cmd,)
    s=re.sub(r'(?<=界面)(?=连接|连上|接入|开启|打开)|(?<=页面)(?=连接|连上|接入|开启|打开)|(?<=真机)(?=切换到|切到|打开)',',',s)
    parts=re.split(r'(?:[,、。;]+(?:然后|接着|再|并且|并|同时)?|然后|接着|并且|并|同时|再(?=帮我|打开|切|连接|进入|开启|断开|回到))',s)
    if not 2<=len(parts)<=4:return ()
    def parse_part(part):
        cmd=single(part)
        if cmd:return cmd
        from vision_intent import intent
        view=intent(part)
        if view and view[0] in ('grid','split'):return view[0]
        if view and view[0]=='group':return 'group:'+''.join(map(str,view[1]))
        if view and view[0]=='select' and len(view[1])==1:return 'group:'+view[1]
    steps=tuple(parse_part(part) for part in parts)
    # No partial execution of mixed movement, recording or configuration requests.
    allowed=set(PAGES)|{'twin','connect','capture','grid','split','depth','rgb','fold','unfold','fullscreen','windowed','reset_view'}
    if steps[-1] in PANELS and not any(a in PANELS for a in steps[:-1]):allowed.add(steps[-1])
    if not all(a in allowed or a and a.startswith('group:') for a in steps):return ()
    return steps

def control_request(text):
    s=clean(text)
    if re.search(NEGATIVE,s.replace('能不能','能否')) or re.search('说明|介绍|是什么|区别|原理|教程|是否支持|会怎样',s):return False
    return bool(re.search('切换|切到|打开|跳转|进入|点击|按下|开启|关闭|连接|连上|接入|断开|返回|调出|切回|换到|跳到',s)
                and re.search('机位|相机|界面|工作台|页面|控制台|真机|机械臂|fr3|skydive|千跃|预览|设置|三路|录像|录制|按钮',s))

def unverified_claim(reply,live=False):
    s=re.sub(r'[\s*#_]+','',reply.lower())
    if re.search(r'已(?:经)?(?:帮你|为你|成功)?(?:锁定|抓取|夹住)|目标锁定为|锁定成功|已完成抓取',s):return True
    if live:return False
    return bool(re.search(r'(?:页面|界面|机位|相机|真机|fr3|机械臂|控制台).{0,10}(?:已(?:经)?(?:完成)?(?:切换|打开|开启|连接|断开|关闭|跳转)|连接失败|切换成功)|(?:已(?:经)?(?:帮你|为你)?|成功|刚刚)(?:切换到|切到|打开了?|连接上?|断开了?|关闭了?|跳转到).{0,18}(?:深度相机|机位|页面|界面|fr3|真机|skydive|仿真预演|控制台)',s))

# The language model can suggest navigation only, never a device or a settings change.
MODEL_PAGES={**PAGES,'twin':'数字孪生',**PANELS}
NAV_GUIDE='用户明确希望跳转或查看控制台某个页面时，输出 {"tool":"navigate","page":"页面代号"}。仅限以下代号 '+str(MODEL_PAGES)+'。只询问能力、为什么、教学、条件句、否定句或要求设备操作时不得输出 navigate。'
def model_page(text,obj):
    if not isinstance(obj,dict) or set(obj)!={'tool','page'} or obj['tool']!='navigate':return
    s=clean(text)
    if not isinstance(obj['page'],str) or obj['page'] not in MODEL_PAGES:return
    if re.search(NEGATIVE+'|别|不|假如|比如|举例|连接|断开|录制|启动|移动|运动|轨迹|毫米|抓取|任务进度|点击确认|说说|介绍|给我讲|是什么|什么意思|哪一页|怎么用|在哪里|有什么|了吗|了没',s):return
    if re.search(r'切|跳|带我|换|回|打开|进入|调出|展示|显示|想看|去|查看|点开|拉出|看看|转到|看下|看一下',s):return obj['page']
