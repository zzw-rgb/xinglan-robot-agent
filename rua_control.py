"""Apply whitelisted RUA operations on the Qt GUI thread."""
import time
from PyQt5.QtWidgets import QApplication
from rua_actions import PAGES,PANELS

HELP="""可以直接说以下指令，也可以在仿真预演页输入。
页面  ·  切到深度相机界面、回到千跃中枢、进入机械臂、打开仿真预演、返回上一页
设备  ·  连接真机、断开 FR3、真机状态、对齐真机到仿真
视觉  ·  选 02 号机位、选 01+02、用三个机位跟踪绿色杯子、切换到深度图、关闭相机
空间  ·  打开空间工作台、检查标定、记住绿色杯子的位置、它移动了吗、查看空间记忆
桌面  ·  打开虚拟桌面、导入桌面、按蓝红绿排列、交换红杯和蓝杯、撤销上一步、回放上次任务
自主  ·  切换到相机定位、锁定蓝色的、抓取它、确认预演、重新规划、停止预演
真机  ·  在机械臂页点「开启真机控制」并确认一次，之后直接说。抓红色杯子、移动到绿杯上方 15 厘米、绕着它转一圈、向上 5 厘米、画一个直径 10 厘米的圆、张开夹爪、合拢夹爪、放下、回家、暂停、继续、停
记录  ·  开始录制、停止录制、打开录像目录、查看任务记录、打开设备日志
对话  ·  打开完整对话、收起头像、开启自动播报、关闭动效、进入全屏
模型  ·  打开 GPT 接口设置、打开千问设置、启动千跃模型
组合  ·  切到深度相机界面，然后连接真机。"""

class Control:
    def __init__(self,ui):
        self.u=ui
        self.previous=None
        self.pending=None
        self.receipt=''
    def state(self):
        u=self.u
        return dict(page=PAGES.get(u.page,u.page),previous=PAGES.get(self.previous),
                    feedback='断开中' if u.stopping else '在线' if u.fresh('J') else '等待反馈' if u.proc else '未连接',
                    fullscreen=u.isFullScreen(),effects=u.effects,auto_speech=u.autoEnabled(),
                    avatar_visible=not u.fold,receipt=self.receipt)
    def say(self,msg):
        u=self.u
        self.receipt=msg[:180]
        u.msgs.append(('星澜',msg));u.log(msg);u.update()
        if u.bot and u.provider=='千跃':u.bot.state=u.summary()
    def not_executed(self):
        now=self.state()
        self.u.partial=''
        self.say('这次没有执行操作。当前在'+now['page']+'，FR3 '+now['feedback']+'。可以说“切到深度相机界面，然后连接真机”。')
    def feedback(self,connect):
        u=self.u
        if u.stopping:
            self.say('FR3 正在断开，请等连接释放。');return
        if connect:
            if u.fresh('J'):
                self.say('FR3 已在线，正在读取七轴关节和末端姿态。');return
            if not u.proc:u.connectDevice(True)
            if not u.proc:
                self.say('未能发起 FR3 连接，请查看设备日志。');return
            self.pending=('connect',u.proc,time.monotonic()+20)
            self.say('正在连接 FR3，等待实时反馈。')
        else:
            if not u.proc:self.say('FR3 已断开。');return
            if u.sky.syncPending or u.sky.flow.active:
                self.say('当前任务正在使用反馈，请先结束任务。');return
            self.pending=('disconnect',u.proc,time.monotonic()+20)
            u.connectDevice(True)
            self.say('正在断开 FR3。')
    def tick(self):
        if not self.pending:return
        op,pr,until=self.pending
        u=self.u
        if pr is not u.proc:
            self.pending=None;return
        if op=='connect' and u.fresh('J'):
            self.pending=None
            self.say('FR3 已连接，已收到七轴关节和末端姿态。点「开启真机控制」后，就可以直接说动作。')
        elif time.monotonic()>until:
            self.pending=None
            self.say('暂未收到 FR3 的新反馈。' if op=='connect' else '仍在等待 FR3 连接释放。')
    def ended(self,pr,reason):
        if not self.pending or self.pending[1] is not pr:return
        op=self.pending[0];self.pending=None
        self.say('FR3 已断开。' if op=='disconnect' else reason)
    def run(self,steps):
        u=self.u;s=u.sky
        if not steps:return
        if QApplication.activeModalWidget():
            u.notify('请先处理当前弹窗。');return
        u.waiting=None
        if u.bot and u.provider=='千跃':
            u.bot.cut();u.partial=''
        if s.bot:s.bot.cut()
        # Leaving the simulator via pageTo normally cancels its task. Never do that silently.
        busy=s.flow.active or s.playing or s.paused or s.syncPending or s.proposal or s.control.proc or getattr(getattr(s,'mission',None),'active',False)
        if busy and any(a.startswith('group:') or a in set(PAGES)|set(PANELS)|{'back','depth','rgb','twin','reset_view','capture','grid','split','zoom_in','zoom_out','voice'} for a in steps):
            self.say('仿真预演里还有没做完的动作或任务，已保留当前页面。可先说“停止预演”。');return
        for action in steps:
            if action=='help':self.say(HELP)
            elif action=='live':
                if u.page!='robot':u.pageTo('robot')
                u.field.activate();return
            elif action=='live_off':
                if u.field.reader is not None:u.field.close()
                else:self.say('真机控制没有开启。')
                return
            elif action=='where':self.say('当前页面是'+PAGES.get(u.page,u.page)+'。')
            elif action in PAGES or action in ('back','twin','reset_view','zoom_in','zoom_out','depth','rgb'):
                page=action if action in PAGES else self.previous if action=='back' else 'cams' if action in ('depth','rgb') else 'robot'
                if page not in PAGES:self.say('还没有上一个页面。');return
                if page=='sky':
                    u.enterSimulation()
                    if u.page=='sky':self.say('已进入仿真预演。')
                    continue
                if page!=u.page:u.pageTo(page)
                if u.page!=page:self.not_executed();return
                msg='已切换到'+PAGES[page]+'。'
                if action in ('twin','reset_view','zoom_in','zoom_out'):
                    if not u.studio:self.say('三维视图不可用。');return
                    if action=='reset_view':u.reset()
                    u.setMode('3D');msg='三维视角已重置。' if action=='reset_view' else '已显示数字孪生。'
                    if action.startswith('zoom_'):
                        u.zoom=max(.56,min(1.8,u.zoom*(1.16 if action=='zoom_in' else 1/1.16)))
                        msg=f'三维视图缩放至 {u.zoom:.0%}。'
                if action in ('depth','rgb'):
                    m=u.multi
                    if m.stopping:self.say('相机正在关闭。');return
                    if not m.proc:m.switch()
                    m.depth[m.active]=action=='depth'
                    msg=f'机位 0{m.active+1} 已选择'+('深度图' if action=='depth' else '彩色图')+'。'
                    if m.current() is None:msg+='正在等待画面。'
                elif page=='cams' and not u.multi.proc and len(steps)==1:msg+='说“开多机位”即可开始采集。'
                self.say(msg)
            elif action in ('grid','split','capture'):u.multi.sight.handle('open' if action=='capture' else action)
            elif action.startswith('group:'):u.multi.sight.handle('group',tuple(map(int,action[6:])))
            elif action in ('connect','disconnect'):self.feedback(action=='connect')
            elif action in ('record','end_record'):
                r=u.recorder
                if s.flow.active or s.control.proc:
                    self.say('当前任务正在管理录制，请先查看任务进度。');return
                if action=='record':
                    if r.active:self.say('已在录制。');return
                    if r.sinks:self.say('上一段录像还在保存。');return
                    r.start()
                    self.say(('已开始录制控制台和相机画面。' if r.cams else '已开始录制控制台，当前没有相机画面。') if r.active else u.status)
                elif r.active:r.stop();self.say('已停止录制，正在保存。')
                else:self.say('当前没有录制。')
            elif action in PANELS:
                if action=='tasks':s.flow.show_history()
                elif action=='logs':u.history(True)
                elif action=='history':u.history()
                elif action=='chat':u.readChat()
                else:u.settings({'gpt':1,'qwen':0,'custom':2}.get(action))
                self.receipt='已打开'+PANELS[action]
            elif action in ('fullscreen','windowed'):
                if u.isFullScreen()!=(action=='fullscreen'):u.fullscreen()
                self.say('已进入全屏。' if u.isFullScreen() else '已退出全屏。')
            elif action in ('fold','unfold'):
                if u.fold!=(action=='fold'):u.foldFace()
                self.say('已收起头像。' if u.fold else '已显示头像。')
            elif action in ('effects_on','effects_off'):
                if u.effects!=(action=='effects_on'):u.toggleEffects()
                self.say('动效已开启。' if u.effects else '动效已关闭。')
            elif action in ('speech_on','speech_off'):
                if u.autoEnabled()!=(action=='speech_on'):u.toggleAutoSpeech()
                self.say('自动播报已开启。' if u.autoEnabled() else '自动播报已关闭。')
            elif action=='latest':u.transcript.latest()
            elif action=='speak':u.speakLast()
            elif action=='voice':
                if u.bot and u.bot.speech:self.say('语音对话已开启。')
                else:u.toggleVoice()
            elif action=='mute':
                if u.bot and u.bot.speech:u.off()
                self.say('麦克风已关闭。')
            elif action=='save_frame':
                if u.page=='robot':u.snap()
                else:u.multi.save()
            elif action=='folder':u.recorder.openFolder()
            elif action=='model':u.startModel()
