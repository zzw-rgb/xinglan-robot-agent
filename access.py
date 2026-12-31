"""Operator connection settings and explicit endpoint test."""
from PyQt5.QtWidgets import QLabel,QComboBox,QPushButton,QLineEdit,QHBoxLayout,QPlainTextEdit
from PyQt5.QtCore import QProcess
from voice import Talk
import sys
from qwen import SSH
from speech_brief import VOICES
def start_model(ui):
    if getattr(ui,'starter',None):return
    p=ui.starter=QProcess(ui)
    def done(*_):
        if ui.starter!=p:return
        msg=bytes(p.readAllStandardOutput()).decode('utf8','ignore').strip().splitlines()
        ui.notify({'READY':'千跃已在线，可以开始对话。','BOOT':'正在加载模型，请等待推理上线。','DOWNLOADING':'权重正在下载，校验完成后自动加载。','START':'已提交启动请求，请查看模型进度。','BUSY':'已有启动请求。','BROKEN':'03 上的推理环境不完整。'}.get(msg[-1] if msg else '','未能启动，请检查 gpu-server 的 SSH 连接。'))
        ui.starter=None;p.deleteLater()
    p.finished.connect(done);p.errorOccurred.connect(lambda e:done() if e==QProcess.FailedToStart else None)
    p.start(SSH[0],SSH[1:]+['bash "$HOME/xinglan-robot-agent/start_model.sh"'])
    ui.notify('正在检查 03 的千跃服务…')
from PyQt5.QtCore import QTimer,Qt
from PyQt5.QtWidgets import QTabWidget,QVBoxLayout,QWidget,QCheckBox
from qwen import QwenTalk
from compatible import CompatibleTalk,endpoint

def setup(ui,gpt=False,tab=None):
    d,v=ui.dialog('模型与语音');d.resize(720,700);v.setSpacing(10)
    d.setStyleSheet("""
    QDialog{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #122f49,stop:.48 #071324,stop:1 #151c38)}
    QTabWidget::pane{background:#0a1729;border:1px solid #325675;border-radius:14px}
    QDialog QLineEdit,QDialog QComboBox,QDialog QPlainTextEdit{background:#10263a;border:1px solid #31516b;border-radius:10px}
    QDialog QLineEdit:focus,QDialog QComboBox:focus,QDialog QPlainTextEdit:focus{border:1px solid #63e7d4}
    QTabBar::tab{background:#142235;color:#98adc9;padding:12px 20px;margin-right:4px;border-top-left-radius:8px;border-top-right-radius:8px;font-weight:bold}
    QTabBar::tab:selected{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #194652,stop:1 #19355a);color:#73ffdf;border-bottom:2px solid #63e7d4}
    QCheckBox{color:#c8d8ed;font-size:14px}
    QCheckBox::indicator{background:#142235;border:1px solid #537795;border-radius:4px;width:16px;height:16px}
    QCheckBox::indicator:checked{background:#53dcca;border:1px solid #68f0df}
    """)
    tabs=QTabWidget();tabs.setAccessibleName('模型与 API 类型');v.addWidget(tabs)
    names=['千跃','GPT','其他','本地'];layouts=[]
    for title in ['千问  ·  千跃','GPT','其他 AI / API','本地']:
        w=QWidget();a=QVBoxLayout(w);a.setContentsMargins(20,15,20,16);a.setSpacing(9);layouts.append(a);tabs.addTab(w,title)
    q,g,c,l=layouts
    def note(a,s,tone='#b8cde3',size=14):
        w=QLabel(s);w.setWordWrap(True);w.setStyleSheet('color:'+tone+';font-size:'+str(size)+'px;');a.addWidget(w);return w
    def field(a,name,hint,value='',secret=False):
        w=QLineEdit(value);w.setAccessibleName(name);w.setPlaceholderText(hint)
        if secret:w.setEchoMode(QLineEdit.Password)
        a.addWidget(w);return w
    def row(a,*widgets):
        h=QHBoxLayout()
        for w in widgets:h.addWidget(w)
        a.addLayout(h)
    def button(text,fn):
        b=QPushButton(text);b.clicked.connect(lambda _=False:fn());return b
    note(q,'Qwen4-35B-A3B-FP8','#e6f6ff',20)
    note(q,'gpu-server    /    2 x GPU    /    本机语音识别','#8ab8f9')
    service=note(q,'正在检查服务','#6febda',16)
    def refresh():
        x=ui.probe.data
        if getattr(ui,'starter',None):service.setText('正在请求 03 启动服务…');return
        service.setText(('网关在线' if x.get('gateway') else '网关待连接')+'     ·     '+x.get('stage','正在查询'))
    timer=QTimer(d);timer.timeout.connect(refresh);timer.start(1800);refresh()
    note(q,'说“打开真机反馈”查看实测数据。运动操作由现场人员完成。')
    note(q,'图像问答会向 gpu-server 发送所选机位的画面。')
    def request_start():
        start_model(ui);refresh()
        status.setText('已请求启动。服务在线时无需重新加载，首次启动需要几分钟。')
    qtest=button('测试千问回复',lambda:test(0));row(q,button('启动模型',request_start),qtest)
    q.addSpacing(4);note(q,'星澜男声    /    Qwen3-TTS 1.7B   ·   本机生成','#e6f6ff',16)
    male=QComboBox();male.setAccessibleName('星澜本地男声')
    for sid,title in VOICES.items():male.addItem(title,sid)
    male.setCurrentIndex(male.findData(ui.voice_id))
    trial=button('试听',lambda:ui.audition(male.currentData()))
    row(q,male,trial,button('停止试听',ui.stopBrief))
    voiceWarm=QCheckBox('启动时预热语音');voiceWarm.setChecked(ui.preheatVoice)
    visionWarm=QCheckBox('启动时预热 SAM3');visionWarm.setChecked(ui.multi.preheat)
    row(q,voiceWarm,visionWarm)
    note(q,'预热不采集音视频。语音和视觉空闲约 15 / 10 分钟后释放显存。','#8daac6',13);q.addStretch()
    note(g,'OpenAI Realtime','#e6f6ff',19)
    note(g,'wss://api.openai.com/v1/realtime    ·    支持实时语音、文字和附图。','#8ab8f9')
    note(g,'01    OpenAI API Key    ·    仅本次运行使用')
    key=field(g,'OpenAI API Key','已配置，留空继续使用' if ui.key else '粘贴 OpenAI API Key',secret=True)
    note(g,'02    模型名称                                         音色    ·    auto 跟随星澜')
    model=QComboBox();model.setEditable(True);model.addItems(['gpt-realtime','gpt-realtime-mini']);model.setCurrentText(ui.model)
    model.setAccessibleName('Realtime 模型名称')
    voice=QComboBox();voice.addItems(['auto','marin','cedar','coral','sage','alloy','ash','verse']);voice.setCurrentText(ui.voice)
    voice.setAccessibleName('GPT 语音音色');row(g,model,voice)
    note(g,'测试只建立文字会话。开启 GPT 语音后，音频会发送到 OpenAI。API 使用可能产生费用。')
    gtest=button('测试 GPT 连接',lambda:test(1))
    row(g,gtest,button('清除 GPT 密钥',lambda:ui.clearKey(d)));g.addStretch()
    note(c,'OpenAI 兼容接口    /    Chat Completions','#d4e9ff',16)
    address=field(c,'服务地址','服务地址，如 https://example.com/v1',ui.prefs.value('customUrl',''))
    custom=field(c,'模型名称','填写服务商提供的模型名',ui.prefs.value('customModel',''))
    other=field(c,'独立 API Key','独立 API Key，本机服务可留空',secret=True)
    def changed():
        old=ui.external and address.text().strip()==ui.external[0]
        other.setPlaceholderText('当前地址已配置独立密钥，留空沿用' if old and ui.external[2] else '独立 API Key，本机服务可留空')
    address.textEdited.connect(lambda *_:(other.clear(),changed()));changed()
    share=QCheckBox('发送只读机械臂与深度数据');share.setChecked(ui.shareState)
    vision=QCheckBox('允许手动附图');vision.setChecked(ui.customVision);row(c,share,vision)
    note(c,'自动补全 /chat/completions。远程使用 HTTPS，本机可以填 http://127.0.0.1:端口/v1。测试将向所填服务发送一条简短消息，可能计费。',size=13)
    ctest=button('测试其他 API',lambda:test(2))
    def erase():
        if ui.provider=='其他':ui.off()
        ui.external=None;other.clear();changed();status.setText('已清除其他 API 的会话密钥。')
    row(c,ctest,button('清除独立密钥',erase));c.addStretch()
    note(l,'本地查询','#e6f6ff',20)
    note(l,'无需模型或 API Key。点击「连接 FR3」后，在右侧输入以下内容。\n\n    查看关节角度\n    查看末端坐标\n    查看中心深度\n    切换到深度图')
    note(l,'只查看相机时，在「深度相机」页面开启三台 RealSense 即可。')
    l.addWidget(button('查看本地连接状态',lambda:status.setText(('FR3 已连接' if ui.fresh('J') else 'FR3 未连接')+'    ·    深度相机 '+str(sum(ui.multi.get(i,'D') is not None for i in range(3)))+' / 3')));l.addStretch()
    status=note(v,'','#f2c992',13);status.setMinimumHeight(22)
    note(v,'个性提示    ·    保存在本机，随对话发送给所选引擎')
    memo=QPlainTextEdit();memo.setPlainText(ui.memo);memo.setMaximumHeight(61);memo.setPlaceholderText('例如，先说结论，距离用毫米。');v.addWidget(memo)
    check=[None];tests=[qtest,gtest,ctest]
    def stop():
        if check[0]:check[0].stop.set();check[0].audio.cut();check[0]=None
        for b in tests:b.setEnabled(True)
    def config():
        target=address.text().strip()
        try:endpoint(target)
        except ValueError:status.setText('请填写有效的 HTTPS 地址，或使用本机 HTTP 地址。');return
        if not custom.text().strip():status.setText('请填写模型名。');return
        token=other.text().strip() or (ui.external[2] if ui.external and ui.external[0]==target else '')
        return (target,custom.text().strip(),token)
    def test(i):
        stop()
        if i==0:
            if not ui.probe.data.get('vlm'):status.setText('请启动千问并等待推理上线。');return
            bot=QwenTalk('简短回复。',False)
        elif i==1:
            k=key.text().strip() or ui.key
            if not k or not model.currentText().strip():status.setText('请填写 GPT 密钥和模型。');return
            bot=Talk(k,model.currentText().strip(),'marin','连接测试',False)
        else:
            params=config()
            if not params:return
            from types import SimpleNamespace
            bot=CompatibleTalk(SimpleNamespace(external=params,shareState=False),'连接测试',False)
        check[0]=bot;tests[i].setEnabled(False);status.setText('正在测试，请稍候…')
        def event(kind,text):
            if check[0]!=bot:return
            if kind==('ready' if i==1 else 'answer'):
                status.setText('测试成功，可以保存并使用。');stop()
            elif kind in ('err','end'):
                status.setText(text or '未建立会话，请检查配置。');stop()
        bot.event.connect(event);bot.start()
        if i!=1:bot.request('只回答 OK',None)
    def apply():
        i=tabs.currentIndex()
        if i==1:
            if not (key.text().strip() or ui.key) or not model.currentText().strip():status.setText('请输入密钥和模型名，或选择其他标签。');return
            ui.key=key.text().strip() or ui.key;ui.model=model.currentText().strip();ui.voice=voice.currentText()
        if i==2:
            params=config()
            if not params:return
            ui.external=params;ui.shareState=share.isChecked();ui.customVision=vision.isChecked()
            ui.prefs.setValue('customUrl',params[0]);ui.prefs.setValue('customModel',params[1])
        if i==0:
            ui.voice_id=male.currentData();ui.prefs.setValue('qwenSpeaker',ui.voice_id)
            ui.preheatVoice=voiceWarm.isChecked();ui.prefs.setValue('preheatVoice',ui.preheatVoice)
            if ui.preheatVoice and sys.platform=='win32':
                from speech_brief import warmup
                warmup(ui.voice_id)
            if visionWarm.isChecked()!=ui.multi.preheat:ui.multi.toggle_warm()
        ui.off();ui.attached=None;ui.provider=names[i];ui.memo=memo.toPlainText().strip()[:700]
        for k in ('provider','model','voice','memo'):ui.prefs.setValue(k,getattr(ui,k))
        ui.notify('已切换到 '+tabs.tabText(i)+'，可以使用右侧对话区。');d.accept()
    save=button('保存并使用',apply);save.setObjectName('ok');row(v,button('取消',d.reject),save)
    def choose(i):
        stop();status.setText(['测试只发送一条文字，不包含现场信息。','密钥仅用于 GPT。切换不会自动发送上一段对话。','使用独立密钥，不会读取 GPT 密钥。密钥仅本次运行有效。','本地模式不发送消息到 AI 服务。'][i])
        save.setText('保存并使用 '+tabs.tabText(i))
    tabs.currentChanged.connect(choose);tabs.setCurrentIndex(tab if tab is not None else 1 if gpt else names.index(ui.provider));choose(tabs.currentIndex())
    d.exec_();timer.stop();stop();ui.stopBrief();d.deleteLater()
