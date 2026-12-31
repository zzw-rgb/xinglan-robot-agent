"""Local simulation shortcuts. Only a read-only, live-to-twin snapshot is supported."""
import re

def local_intent(text):
    s=re.sub(r'[\s。！？,.，、?!：:]+','',text.lower())
    s=re.sub(r'^(?:星澜|星蓝|星兰|千跃)?(?:麻烦你|请你|请|帮我|给我|你能不能|你可以|能不能|能否|能|可以)*','',s)
    if s in ('对齐真机','同步真机到仿真','同步到真机的位置','用真机姿态','取真机姿态','同步一下真机姿态','仿真对齐真机','把仿真对齐真机'):return 'sync'
    if not s or re.search(r'不要|别|不想|不需要|先不|是否|有没|如何|怎么|为什么|原因|讲解|解释|如果|假设|支持|教程|取消|禁止|能做什么|能干什么|不同步',s):return ''
    if s in ('开始仿真','启动仿真','打开仿真','开启仿真','启用仿真','开启预演','打开数字孪生','进入仿真','启动模拟器','启动预演','打开skydive','打开skydrive','打开仿真机械臂'):return 'open'
    if re.fullmatch(r'(?:现在|直接)?(?:取姿态|一键同步|同步一下|同步姿态|同步真机姿态|对齐真机|同步到仿真|取一下姿态|同步当前姿态|同步当前位置|同步仿真|同步到真机位置)(?:吧|吗|了)?',s):return 'sync'
    real=r'(?:真机|实体(?:机械臂)?|实机|真实(?:的)?机械臂|实际(?:的)?机械臂|fr3|franka)'
    twin=r'(?:仿真|数字孪生|虚拟|模拟|预演|模型|skydive|skydrive)'
    # Never reverse source and destination or swallow a second instruction.
    if re.search(r'再|然后|接着|之后|并且|画|毫米|厘米|旋转|夹爪|执行|手控|一直|持续|跟随|实时跟|开启控制',s):return ''
    if re.search(r'(?:让|把|使|控制|移动|驱动|操作|命令)'+real+r'(?:机械臂)?(?:运动|移|运行|跟|去|到|照|模仿|对齐)',s):return ''
    if re.search(twin+r'.*(?:复制|发送|下发|写入|同步|传输|推送)(?:给|至|到)'+real+r'(?:上|里|端|中|去)?(?:吗|吧)?$',s):return ''
    if re.search(r'(?:同步|对齐|读取|拷贝|复制|获取|用|按照|采用|取)(?:一下|当前|现在)?'+real+r'(?:机械臂)?(?:现在|当前|的|实时)*(?:位置|关节角|角度|姿态|位姿|坐标|状态).*(?:仿真|孪生|起点|初始|模拟)',s):return 'sync'
    if re.search(twin+r'.*(?:同步|对齐|移动|运动|回|调|去|到|跟|和|与|一样|一致|匹配|复现|复制|模仿|摆|照着).*'+real+r'.*(?:姿态|位置|坐标|角度|位姿|状态|一样|一致|相同|对齐|同步|重合|模样)',s):return 'sync'
    if re.search(twin+r'.*(?:跟|和|与|像).*'+real+r'.*(?:重合|一样|一致|相同|同步|对齐)',s):return 'sync'
    if re.search(real+r'.*(?:同步|复制|拷贝|读入|导入|映射|作为|设为|当作|带入).*'+twin,s):return 'sync'
    if re.fullmatch(r'(?:把|将)?(?:同步|对齐|复制|取)(?:一下)?'+real+r'(?:当前|现在|的|实时)*(?:位置|姿态|坐标|位姿)(?:吧|吗)?',s):return 'sync'
    if re.fullmatch(r'(?:控制|让|使|把)?'+twin+r'(?:中的|里的|的)?(?:机械臂|机器人)?(?:对齐|同步到|同步|跟上|移到)'+real+r'(?:吗|吧)?',s):return 'sync'
    return ''

