# 星澜 XingLan · 用说话指挥机械臂的智能体

**XingLan is a robot-use agent for the Franka FR3: say the goal, and it looks, plans, acts and checks the result.**

星澜是一套桌面控制台，界面里也叫 RUA（Robot-Use Agent）。你说出想要的结果，例如「把红色杯子放到绿色杯子上面」，AI 搭档星澜就会看相机、定目标、拆步骤、控制机械臂去做，再对照现场检查做成了没有。中途可以随时打断或改口。

![仿真预演界面](docs/rehearsal.png)

## 特点

- **只说目标，不写任务技能。** 程序里没有「叠杯子」「对调」这类写好的流程，只有移动、对准、开合夹爪、观察几个基本工具，步骤由大模型现场决定。
- **边动边想。** 机械臂执行这一批动作时，模型已经在想下一批，减少停顿。
- **做完会核对。** 目标写成最终状态，由程序拿相机看到的位置逐条比较，还差什么就继续做。
- **三台深度相机配合。** 01、03 固定在桌边负责全局定位，挪动后能照着机械臂重新对位置。02 装在手上，抓之前近看一眼再修正。
- **能说话的搭档。** 语音识别在本机运行，可以插话。星澜有在听、在想、在干活、做好了、停下了五种动画状态。
- **先排练再上真机。** 仿真预演页用同一个大脑和同一套工具控制模拟机械臂，不连接设备。

## 怎么工作

```
你说话或打字
   → 千问（Qwen4）定目标、选动作
   → 基本工具：算路线、绕开障碍、对准
   → Physical-Skydive 检查并执行 → Franka FR3
   → 相机更新现场，程序核对，没做完就继续
「停」单独走一条线，不经过大模型
```

主要代码：

| 文件 | 作用 |
|---|---|
| `agent.py` | 智能体循环：定目标、想动作、核对、改口和停止 |
| `tools.py` | 基本工具和桌面状态，含路线和防碰撞 |
| `wrist.py`、`camera_pose.py` | 腕部相机近看对准，固定相机自己找位置 |
| `rehearsal.py`、`fake_table.py` | 仿真预演：模拟机械臂和相机 |
| `live_control.py`、`live_drive.py` | 真机执行，在连接机械臂的电脑上运行 |
| `vision_node.py`、`sam3_worker.py` | 物体识别和深度测量 |
| `console.py` | 桌面控制台 |

| 部分 | 用到的东西 |
|---|---|
| 机械臂 | Franka Research 3，原装夹爪 |
| 相机 | 3 台 RealSense D435i |
| 大脑 | Qwen4-35B-A3B-FP8，vLLM 部署在 GPU 服务器 |
| 物体识别 | SAM3 加对齐深度，在连接机械臂的电脑上运行 |
| 界面 | Python 3.11、PyQt5、ModernGL |
| 语音 | SenseVoice、Silero 识别，Qwen3-TTS 播报 |

## 目前进度（4.3）

| 功能 | 状态 |
|---|---|
| 抓取、叠放、对调、挪到指定位置 | 仿真通过，真机待验证 |
| 相机挪动后重新对位置 | 用存下的真实画面和模拟挪动测过，真机待验证 |
| 抓之前用腕部相机对准 | 仿真通过，真机待验证 |
| 写字、插拔 USB | 还做不到。目前手的朝向固定，也没有力控制 |

固定相机一起偏 14 毫米的模拟里，不用腕部相机时 122 局有 20 局发生碰撞，用了之后 158 局没有碰撞。

## 运行

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python console.py
```

仓库只有代码和界面素材，直接克隆不能完整运行，还需要：

- 自己部署的千问服务，以及名为 `gpu-server`（模型服务器）和 `robot-pc`（机械臂电脑）的 SSH 别名。打开程序要先登录，由 `robot-pc` 上的 `rua_gate.py` 验证。服务器部署脚本没有公开。
- 语音模型和语音运行环境（`QwenDive/client/models`、`QwenEdge`、`RuaMic`、`XinglanEngine`）。
- 控制真机还要有 Physical-Skydive（不在本仓库里）、libfranka 和相机驱动。
- 自己的相机序列号和标定。代码里的序列号是占位的，`assets/cup/review.json` 只适合示例场景，**不能直接用在你的机械臂上**。

运行测试：`python -m unittest discover -p "test_*.py"`。缺少现场数据或真机环境的测试会自动跳过。

> **安全：** 这是会让真实机械臂运动的实验程序。上真机时人要守在硬件急停旁边，软件里的「停止」不能代替急停。

## 来源

- `QwenDive/` 是 [QwenDive（千跃）](https://github.com/SSS-Sunshine/QwenDive) 的源码副本，MIT 许可，RUA 用它的语音识别和打断规则。
- FR3 模型来自 Franka Robotics 的 franka_description，Apache 2.0，见 `assets/FRANKA-LICENSE`。
- 星澜的形象、动画和声音由 AI 生成。

## 许可

本项目自己的代码采用 [MIT 许可证](LICENSE)。第三方部分按各自的许可：`QwenDive/` 见 `QwenDive/LICENSE`（MIT，版权归 SSS-Sunshine），FR3 模型见 `assets/FRANKA-LICENSE`（Apache 2.0）。界面用到的 PyQt5 为 GPL v3，打包分发程序时要遵守它的条款。
