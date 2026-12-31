# QwenDive（千跃）完整技术栈与架构白皮书

> **项目定位**：基于开源 **Qwen4-35B-A3B-FP8** 的**全双工端云协同桌面副驾驶（Full-Duplex Voice & Vision Desktop Co-Pilot）**，1:1 复刻极简桌面交互美学，融合 MiniSkydive、OpenSkydive、FlashCUA 与 Agent S2 / StructAgent 的工程实践。  
> **版本**：`QwenDive v1.0`（网关 `v5.0`）

---

## 1. 端云协同整体架构

QwenDive 采用 **「端侧极速感知与执行（Windows PC） + 云端轻量化 2 卡多模态大脑（Linux GPU 服务器）」** 的解耦架构，**仅需单公网端口（`8151/TCP`）** 即可跨网流畅运行。

```mermaid
flowchart LR
    subgraph Laptop["Windows 客户端 (client/)"]
        Tray["托盘待机入口\n默认关麦·关屏·静音回复"]
        Mic["16kHz WASAPI 麦克风\nSilero VAD v5 (629KB)\n连续喂帧不中断"]
        EdgeASR["端侧语音引擎 (CPU)\nSenseVoice-Small int8 (228MB)\n仅中英·AED事件·同音纠偏"]
        VP["自适应 3 区间声纹锁\n3D-Speaker CAM++ (27MB)\n前2条真实指令免录入自动锁定"]
        SC["零大模型本地快捷键\nlocal_shortcuts.py\n<20ms 秒执行"]
        Vid["FFmpeg gdigrab\n1920x1080 H.264 AUD\n8~15 KB/s 零破帧"]
        UIA["原生 C++ COM UIA\nFindAll 穿透 13+ 层 DOM\n提取 28 个精确控件坐标"]
        UI["PyQt5 极简桌面层\n7瓣云朵球·0漂移·WDA隐身\nAlt+D 双向红笔·就近 Callout 卡片"]
        Exec["原生 Win32 执行层\nSendInput·focus_window\n异步后台子任务·SQLite 记忆"]
    end

    subgraph Cloud["Linux GPU 服务器 (server/)"]
        GW["CPU 网关 :8151 (0 MiB 显存)\nFastAPI + Uvicorn\nPyAV H.264 解码 (err=0)\nL2 快滤·状态账本·实时纠偏/排队"]
        VLM["多模态视觉语言大脑 :8145\nQwen4-35B-A3B-FP8 (vLLM TP=2)\nPrefix Cache + FP8 KV Cache\nXGrammar json_schema"]
    end

    Mic --> EdgeASR --> VP
    VP -->|"高频本地指令"| SC
    VP -->|"~150B UTF-8 文本 + UIA + 记忆\n(0 音频上传!)"| GW
    Vid -->|"独立 WSS 视频通道\n0x05 + AUD 整帧"| GW
    UIA --> GW
    GW -->|"1080p 画布 + UIA + 账本"| VLM
    VLM -->|"100% 合法 JSON\n动作 / 卡片 / 子任务"| GW
    GW -->|"exec_batch / callout\nsteering_ack / queued"| Exec
    GW --> UI
```

---

## 2. 推荐硬件与显存拓扑

| 节点 / 资源 | 运行服务与模型 | 显存占用 | 说明 |
| :--- | :--- | :---: | :--- |
| **云端 2× 48 GB GPU（TP=2）** | `:8145` **`Qwen4-35B-A3B-FP8`**（`vLLM`） | `~42.7 GiB` ×2 | MoE 35B 总参 / 3B 激活，开启 FP8 KV Cache 与 Prefix Caching |
| **云端 CPU（0 显卡）** | `:8151` **`QwenDive-Gateway v5.0`**（`QWENDIVE_CPU_GATEWAY=1`） | **`0 MiB`** | 端侧完成 ASR 与声纹后，网关彻底无需 GPU |
| **Windows 客户端 CPU** | `Silero VAD v5` + `SenseVoice-Small int8` + `CAM++` | **`0 MiB`** | 纯本地 ONNX CPU 推理，零音频公网上传 |

---

## 3. 端侧技术栈详解（`client/`）

### 3.1 端侧全双工语音与自适应声纹（`client/edge_audio.py`）
- **音频采集**：`sounddevice`（WASAPI 16 kHz 单声道 `int16`，`blocksize=512` = 32 ms 帧），默认启动在托盘待机时**不打开系统麦克风句柄**，彻底零隐私占用；唤醒后采用有序 `_asr_q` 队列，**执行动作中途继续说话 100% 持续记录不丢句**。
- **端侧 VAD**：`sherpa-onnx` + **`silero_vad.onnx`（629 KB）**，每帧持续喂入防止 RNN 状态饥饿，停顿 `280 ms` 即刻切句，同时每 `350 ms` 输出流式部分字幕支持话音未落中途喊“停”。
- **端侧 ASR + 声学事件检测**：`sherpa-onnx` + **`SenseVoice-Small int8`（228 MB，4 线程 CPU）**：
  - 锁定 **`language="zh"`**（原生支持中英混说）+ 日韩假名字符硬过滤，消除日语误识别；
  - 一次前向同时产出 **文本 + 情绪（SER）+ 声学事件（AED：`BGM / Laughter / Cough / Applause`）**，音乐、笑声与咳嗽在端侧直接过滤；
  - 内置高频中英技术词同音纠偏（如 `sky代 → Skydive`、`ge他 hub → GitHub`、`anti gravity → Antigravity`、`qwen代 → QwenDive`、`vs扣的 → VS Code`）。
- **免手动录入「3 区间自适应声纹锁」**：`sherpa-onnx` + **`3dspeaker_campplus.onnx`（27 MB，~50 ms CPU）**：
  - **零配置自学习**：无需人工录 5 秒音频，后台仅从确认执行的真实指令中提取声纹，前 2 条真实指令自动建立主人声纹并持久化至 `~/.qwendive/owner_voiceprint.npy`，后续通过 `EMA (0.90/0.10)` 缓慢自适应；
  - **柔性 3 区间门控**：`score ≥ 0.48`（主人放行并微调）、`0.30 ≤ score < 0.48`（模糊区间带提示交由大脑严审，绝不误锁主人）、`score < 0.30`（明显他人/电视外放直接端侧拦截）。

### 3.2 零大模型本地毫秒级快捷动作（`client/local_shortcuts.py`）
- 借鉴 **OpenSkydive Everyday Shortcuts**：对高频确定性操作（单开记事本/计算器/浏览器/设置/终端、音量调节与静音、上下滚屏、复制/粘贴/撤销/保存/全选/刷新、回桌面/切窗口/关标签页、百度/B 站直接搜索）通过 Win32 `SendInput` 与 `os.startfile` 在本地 **`< 20 ms`** 秒级完成，**0 公网延迟、0 大模型消耗**。

### 3.3 原生 C++ COM Windows UI Automation 控件树（`client/uia_inspector.py`）
- 使用独立常驻 STA 线程保持 COM 预热（消除每次 ~400 ms 初始化开销），直接调用底层 C++ 接口 `IUIAutomationElement.FindAll(TreeScope_Subtree, OrCondition(...))`，**单次 COM 调用穿透 Electron / Chrome / VS Code 13+ 层深 DOM**，约 `70–95 ms` 提取前台窗口最多 `28` 个可见可交互控件及其归一化 `[0..1000]` 中心坐标，与 1080p 画面融合送给 `Qwen4-35B`。

### 3.4 桌面视觉采集与 H.264 AUD 零破帧传输（`client/qwendive_app.py`）
- **编码端**：`FFmpeg` (`gdigrab`, `2 fps`, `scale=1920:1080`, `libx264 -preset ultrafast -tune zerolatency -crf 27 -maxrate 130k -bufsize 130k -x264-params repeat-headers=1:annexb=1:aud=1 -bf 0`)。
- **AUD 边界整帧切片**：客户端严格按 H.264 Annex-B **Access Unit Delimiter (`00 00 00 01 09`)** 切分完整帧（首帧 IDR 仅 ~14 KB，P 帧仅 4–10 KB，总码率 `8–15 KB/s`），根治跨网截断破包与长冻结。

### 3.5 原生 Win32 执行、1:1 极简 UI、双向画笔与就近卡片（`client/qwendive_app.py`）
- **键鼠操控与秒切窗口**：64 位安全 `ctypes` 封装 `SendInput`（批量 `KEYEVENTF_UNICODE` UTF-16 直打中英文 `< 10 ms` 零剪贴板乱码；左上角 `(≤4, ≤4)` 急停 Failsafe）；通过 `EnumWindows` + `QueryFullProcessImageNameW` 提供 `ProcessName.exe | WindowTitle` 进程级窗口清单，配合原生 `focus_window` 在 `~5 ms` 内切到任意后台/最小化软件。
- **默认静音执行**：`voice_reply_enabled = False`（默认不外放语音，零回声干扰）；可选在托盘菜单开启本地 `SAPI.SpVoice`。
- **隐私隐身 & 0 漂移悬浮球**：所有窗口调用 `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`，AI 截图完全看不到悬浮球、蓝光边框与卡片；`340 px` 固定透明外框彻底消除 High-DPI 右移。
- **双向红笔（`Alt+D`）& 就近悬浮卡片（`callout`）**：按 `Alt+D` 直接在屏幕上用红笔圈选问题区域叠加进当前 1080p 画面（`Esc` 清屏）；AI 可在屏幕任意 `(x, y)` 处画珊瑚红圈 + 蓝弯箭头 + 毛玻璃多行说明卡片，100% 鼠标穿透。

### 3.6 本地持久化记忆与异步后台子任务
- **情景记忆**（`client/memory_store.py`）：SQLite（`~/.qwendive/memory.db`）+ 低清关键帧缩略图（`~/.qwendive/thumbs/`，自动滚动保留 220 张），支持按时间段与关键词跨应用回溯。
- **后台异步子任务**（`client/subtask_runner.py`）：文件/代码/Git/日志诊断以 `bg_subtask` 在独立后台线程跑 PowerShell，不抢占用户鼠标；默认智能模式下，网关会保留模型的敏感标记，并检查混合动作中的每条后台命令。命中风险规则时需确认。规则只覆盖已知模式，不能替代系统权限隔离。

---

## 4. 云端技术栈详解（`server/`）

### 4.1 推理引擎：`vLLM` + `Qwen4-35B-A3B-FP8`（`:8145`）
- `--tensor-parallel-size 2` + `--enable-prefix-caching`（静态系统提示词常驻显存，热首字延迟低至 **`42–61 ms`**）
- `--kv-cache-dtype fp8 --attention-config.indexer_kv_dtype fp8`
- **XGrammar 硬件级结构化解码**：每次规划请求同时传入 **`chat_template_kwargs: {"enable_thinking": False}`** 与 **`response_format: {"type": "json_schema", ...}`**，在采样 Logit 层强制约束输出 100% 合法 JSON，杜绝 CoT 泄漏与解析失败。

### 4.2 网关与编排大脑（`server/gateway.py` + `server/voice_pipeline.py`）
- **零延迟 H.264 解码**：`PyAV` (`thread_count=1` 禁用多帧缓冲)，按 AUD 整帧 `decode(av.Packet(au))`，长跑 90+ 帧 **`err=0`**。
- **动作后新鲜帧同步**：Step 1 零等待复用热画布；Step ≥ 2 自动等待动作完成时间戳之后的新 H.264 帧 + 新 UIA 树，杜绝多步任务看旧图误点。
- **StructAgent 风格状态账本**：Schema 强制维护 `plan / completed / next_step`，最多 10 步自主闭环，附带**未完硬门控**与**卡死检测器（`STUCK_WARNING`）**。
- **反敷衍真讲解兜底**：用户请求“讲解/总结/解释/介绍”而模型输出空壳敷衍文本时，自动触发纯视觉干货总结补全，确保悬浮卡片输出 80–200 字屏幕真实干货。

---

## 5. 网络传输与“只听我的话”全双工交互

1. **单公网端口双并发 WSS**（均走 `8151/TCP`）：`/ws/skydive-native`（极小 JSON 控制与文本指令，`~150 B/句`）与 `/ws/skydive-video`（1080p H.264 AUD 视频流，`8–15 KB/s`），互不阻塞、无队头阻塞，即使跨网单流 `40–50 KB/s` 下依然流畅。
2. **四层选择性执行（Addressee Detection）**：
   - **L0**：`CAM++` 3 区间自适应声纹过滤；
   - **L1**：声压门控 + `SenseVoice AED`（音乐/笑声/咳嗽）端侧过滤；
   - **L2**：`< 0.2 ms` 快滤（日常寒暄忽略）与快通（明确指令/纠错词/15 秒主人连续对话窗口直通）；
   - **L3**：`Qwen4-35B` 多模态上下文判断 `addressed: true|false`（结合画面及会议软件状态）。
3. **执行中全双工分流**：
   - 喊停词 → 立刻急停 `barge_in`；
   - 实时纠偏提醒 → 注入 `live_steering`，下一步（`< 1s`）立刻掉头修正；
   - 串联下一任务（“然后/顺便/再打开…”）→ 入 `turn_queue`，当前任务结束后无缝接续执行。

---

## 6. 实测性能参考

| 模块 / 指标 | 实测数值 | 测试条件 |
| :--- | :---: | :--- |
| **`Qwen4-35B-A3B-FP8` 纯文本解码** | **`163.6 tok/s`**（`TTFT 42.5 ms`） | 双 48 GB RTX 4090 TP=2，关思考 |
| **`Qwen4-35B-A3B-FP8` 4 路并发总吞吐** | **`492.2 tok/s`**（单路 `131.2 tok/s`） | 双 48 GB RTX 4090 TP=2 |
| **1080p 原图 + XGrammar JSON 规划** | **`162.5 tok/s`**，热单步 **`550–1,100 ms`**，合法率 **`100%`** | Full-HD + Prefix Cache |
| **端侧 `SenseVoice-Small int8`（仅中英）** | **`80–240 ms`**（CPU 4 线程），日语误出 **`0`** | Windows 笔记本，**0 音频公网上传** |
| **端侧 `CAM++` 自适应声纹锁** | **`~50 ms`**（主人 `0.72–0.91` vs 他人 `0.03–0.28`） | 前 2 条指令免录入自动锁定 |
| **端侧本地零大模型快捷键** | **`< 20 ms`** | 0 公网 RTT，0 GPU 占用 |
| **原生 C++ Windows UIA 提取** | **`76–91 ms`**（单次抓取 28~227 个深层控件） | Electron / Edge / Win32 通用 |
| **1080p H.264 AUD 实时解码** | **`10–18 ms`**，`90+` 帧 **`err=0`** | 公网单端口 `8151/TCP`，`8–15 KB/s` |
