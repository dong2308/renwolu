# 任我录

[![最新版本](https://img.shields.io/github/v/release/dong2308/renwolu)](https://github.com/dong2308/renwolu/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> 抖音 / 快手 / 虎牙 直播自动录制 + 直播间实时语音转写（AI 本地识别 · 声纹锁定主播）

基于 PyQt5 的 Windows 桌面工具。开播自动录制、支持多任务并发与自动分段；内置本地 AI 语音识别，
可对直播间进行**实时转写**，并通过声纹识别只保留主播人声，过滤背景音乐与他人对话。
不依赖任何第三方 Cookie 下发服务器，Cookie 由使用者自行填写。

![主界面](docs/screenshots/main.png)
![实时转写](docs/screenshots/transcribe.png)
![设置](docs/screenshots/settings.png)

## 目录

- [功能特性](#功能特性)
- [下载与安装](#下载与安装)
- [快速上手](#快速上手)
- [实时转写说明](#实时转写说明)
- [模型准备（源码运行 / 自行打包）](#模型准备源码运行--自行打包)
- [Cookie 配置](#cookie-配置)
- [错词纠正表](#错词纠正表)
- [命令行：多直播间转写](#命令行多直播间转写)
- [从源码构建 EXE](#从源码构建-exe)
- [目录结构](#目录结构)
- [技术栈](#技术栈)
- [常见问题](#常见问题)
- [免责声明](#免责声明)
- [许可证](#许可证)

## 功能特性

### 录制

- **主播列表**：粘贴直播间、主播主页或 APP 分享链接即可添加，自动识别平台
- **开播监控**：按设定间隔轮询（默认 20 秒，最小 15 秒），开播后自动录制；可设置录制结束后继续等待下次开播
- **多任务并发**：同时录制数量可限制在 1~10
- **清晰度选择**：蓝光 / 超清 / 高清 / 标清，按平台实际提供的档位自动回退
- **自动分段**：不分段、按时间（分钟）或按大小（MB）切分，并可限制最大分段数
- **命名规则**：支持 `$nickname`、`$date`、`$time`、`$title` 变量
- **文件格式**：mp4（需 ffmpeg，缺失时自动回退为 flv）、flv、ts
- **日志与历史**：录制状态、大小、时长实时写入 SQLite
- **托盘常驻**：关闭窗口最小化到托盘，托盘菜单可一键停止全部任务
- **网络**：支持代理，各平台可独立配置 Cookie

### 实时转写

- **每个直播间独立分页**：同时转写多个直播间时文字互不混排
- **转写总开关**：默认关闭，点击「转写：开」才开始；录制中途打开会立即补启当前任务
- **双引擎可选**：
  - **本地**（默认）：SenseVoice 离线识别，模型内置，开箱即用
  - **Hex（更准）**：Qwen3-ASR，需安装 Hex 桌面应用；程序会自动检测并拉起 Hex
- **按句实时输出**：Silero VAD 自动切句，说完一句约 0.3 秒静音即出文字；长句于 10 秒内在安静处断开
- **边说边出草稿**（本地引擎）：说话过程中每 2.5 秒刷新一次预览
- **声纹锁定主播**：ERes2Net 声纹比对，自动过滤背景音乐、影视对白和其他说话人
- **自适应**：前 6 秒语音自动建立声纹基准；连续误判自动重置重新学习，换主播、断流重连均可适应
- **错词纠正**：`data/replace.txt` 自定义「错词=正词」替换表

## 下载与安装

1. 打开本仓库的 **Releases** 页面，下载最新版 `RenWoLu-<版本号>.exe`
2. 放到任意目录，双击运行（Windows 10 / 11 64 位，免安装）
3. 首次运行会在程序目录生成 `data/`（配置、数据库、录制文件、转写文本）

> EXE 约 340 MB，已内置语音识别、VAD、声纹模型与 ffmpeg，**无需额外安装任何依赖**。
>
> 因 PyInstaller 打包特征，个别安全软件可能误报，添加信任即可。

## 快速上手

### 录制

1. 「设置」中选择保存目录、清晰度、文件格式与并发数
2. 点击「添加主播」，粘贴直播间链接，或批量粘贴多行
3. 点击「全部开始」：正在直播的主播立即开录，未开播的主播进入监控

### 实时转写

1. 切到「实时转写」页，在工具栏选择引擎（`本地` 或 `Hex（更准）`）
2. 点击「转写：开」（状态会记住，下次启动沿用）
3. 开始录制后，主播每说完一句即输出一行文字；底部草稿区显示正在说的话

## 实时转写说明

转写流水线与关键参数（见 [`app/transcribe.py`](app/transcribe.py)）：

```
直播流 → ffmpeg 提取 16kHz 单声道 → Silero VAD 按句切分
       → ERes2Net 声纹比对（只保留主播）→ SenseVoice / Qwen3-ASR 识别
       → 错词替换 → 按直播间分页输出
```

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| 句尾静音判定 | 0.3 秒 | 静音超过该时长即认为一句话结束 |
| 单句最长时长 | 10 秒 | 超出后在声音最安静处切分 |
| 草稿刷新间隔 | 2.5 秒 | 本地引擎边说边出草稿的频率 |
| 声纹相似度阈值 | 0.45 | 达到才视为「主播」 |
| 声纹基准更新阈值 | 0.55 | 仅高相似度样本参与更新，避免污染 |
| 声纹引导期 | 前 6 秒语音 | 期间语音全部视为主播，用于建立基准 |
| 连续误判重置 | 2 段 | 连续判为非主播则重置声纹基准 |

### 两个引擎怎么选

| | 本地（SenseVoice） | Hex（Qwen3-ASR） |
| --- | --- | --- |
| 安装依赖 | 无，模型内置 | 需安装 Hex 并导入模型 |
| 准确率 | 好 | 更好（专有名词、口播数字更稳） |
| 延迟 | 说完一句 1~3 秒 | 说完一句 1~3 秒（Hex 常驻时） |
| 内存占用 | 约 300 MB | 约 1 GB |
| 草稿预览 | 支持 | 不支持（仅定稿） |

> Hex 引擎使用前需在 Hex 中导入一个转写模型（推荐 Qwen3-ASR 0.6B GGUF）。
> 程序会通过 `hex transcribe` 调用，模型 id 默认 `custom-f081b2d5e23bd669`，
> 可在 `data/hex_model.txt` 首行改成你自己的模型 id。

## 模型准备（源码运行 / 自行打包）

仓库**不分发**模型文件（体积大），运行源码或自行打包前需下载到 `models/`，目录名必须与下面完全一致：

| 用途 | 本地路径 | 大小 | 来源 |
| --- | --- | --- | --- |
| 语音识别 | `models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/`（`model.int8.onnx` + `tokens.txt`） | 228 MB | [sherpa-onnx asr-models](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) |
| 语音活动检测 | `models/silero-vad/silero_vad.onnx` | 2.2 MB | 同上（`silero_vad.onnx`） |
| 声纹识别 | `models/3dspeaker-speech-eres2net-base-sv-zh-cn-16k-common/model.onnx` | 37.8 MB | [speaker-recongition-models](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) |

Windows PowerShell 下载示例：

```powershell
# 1) SenseVoice 模型（解压后即为所需目录名）
curl.exe -L -o sensevoice.tar.bz2 https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17.tar.bz2
tar -xjf sensevoice.tar.bz2 -C models

# 2) Silero VAD
New-Item -ItemType Directory -Force models\silero-vad | Out-Null
curl.exe -L -o models\silero-vad\silero_vad.onnx https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx

# 3) ERes2Net 声纹模型（下载后重命名为 model.onnx）
New-Item -ItemType Directory -Force models\3dspeaker-speech-eres2net-base-sv-zh-cn-16k-common | Out-Null
curl.exe -L -o models\3dspeaker-speech-eres2net-base-sv-zh-cn-16k-common\model.onnx https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_16k_common.onnx
```

> 若链接失效，请在对应 Release 页面查找同名文件；GitHub 访问困难时可用 `https://hf-mirror.com` 镜像。

另外需要 **ffmpeg**：从源码运行请把 `ffmpeg.exe` 放入 `bin/`（或加入 PATH）；自行打包时 `bin/ffmpeg.exe` 会被内嵌进 EXE。

源码运行：

```bash
pip install -r requirements.txt
python main.py
```

要求 Python 3.10+（开发环境 3.10），Windows 桌面环境。

## Cookie 配置

打开「设置 → 高级」，分别填写抖音 / 快手 / 虎牙的 Cookie：

1. 浏览器登录对应平台网页版
2. 打开开发者工具 → Network → 任意请求 → 复制请求头中的 `Cookie`
3. 粘贴到对应输入框并保存

> 抖音未登录也可尝试解析，遇到风控时建议填写 Cookie。

## 错词纠正表

程序首次运行会自动生成 `data/replace.txt`。每行一条规则，格式 `错词=正词`，`#` 开头为注释：

```
# 错词=正词（保存后重新开始录制生效）
耐燥=耐造
幺六八=168
```

识别结果输出前会按表替换，适合纠正反复出现的专有名词、品牌名、口播话术。GUI 转写与命令行多房间转写共用同一张表。

## 命令行：多直播间转写

除 GUI 外，仓库提供命令行工具 [`hex_live_rooms.py`](hex_live_rooms.py)，适合无人值守、多直播间挂机转写（需已安装 Hex 并导入模型）：

```bash
# 指定直播间链接（可多个）
python hex_live_rooms.py "https://live.douyin.com/123456" "https://www.huya.com/xxxxxx"

# 直接把「任我录」里已保存的主播全部转写
python hex_live_rooms.py --db
```

| 参数 | 说明 |
| --- | --- |
| `--db` | 使用「任我录」数据库中保存的主播 |
| `--model <id>` | 指定 Hex 模型 id（默认读取 `data/hex_model.txt`） |
| `--language zh` | 识别语言（默认 zh） |
| `--no-filter` | 关闭声纹过滤，转写全部声音 |
| `--keep` | 保留临时 wav 文件 |

文本按房间保存到 `data/hex_rooms/<房间>.txt`，终端同时实时打印。该功能的打包版本为 `hex-multi-room-<版本号>.exe`（由 `hex转写.spec` 构建）。

## 从源码构建 EXE

```bash
pip install -r requirements.txt pyinstaller

# GUI 版（单文件，内嵌模型与 ffmpeg，约 340 MB）
python -m PyInstaller --noconfirm --clean 任我录.spec

# 命令行多房间版（依赖本机 Hex）
python -m PyInstaller --noconfirm --clean hex转写.spec
```

产物在 `dist/`。构建前请确认 `models/` 下三个模型目录、`bin/ffmpeg.exe` 均已就位。

> 提示：`任我录.spec` 已关闭 UPX 压缩，避免 Qt 程序在部分环境下出现静默崩溃。

## 目录结构

```
.
├── main.py                    # GUI 启动入口
├── hex_live_rooms.py          # 命令行多房间转写
├── 任我录.spec                # GUI 打包配置
├── hex转写.spec               # 命令行版打包配置
├── requirements.txt
├── assets/app.ico
├── bin/                       # ffmpeg（自行放置，不随仓库分发）
├── models/                    # AI 模型（自行下载，不随仓库分发）
│   ├── sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/
│   ├── silero-vad/
│   └── 3dspeaker-speech-eres2net-base-sv-zh-cn-16k-common/
└── app/
    ├── config.py              # 配置（YAML 持久化）
    ├── database.py            # SQLite 数据访问
    ├── recorder.py            # 监控与录制线程
    ├── transcribe.py          # 实时转写流水线（VAD · 声纹 · ASR · Hex）
    ├── utils.py               # 通用工具（ffmpeg、路径、JSON 提取等）
    ├── platforms/             # 抖音 / 快手 / 虎牙 解析
    └── ui/                    # 主窗口、对话框、主题
```

运行时自动生成 `data/`：`config.yml`、`records.db`、`replace.txt`、`hex_model.txt`、`downloads/`、`hex_rooms/`。

## 技术栈

- **界面**：PyQt5
- **语音识别**：[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) + SenseVoice（离线 int8）
- **语音切分**：Silero VAD
- **声纹识别**：3D-Speaker ERes2Net
- **可选高精度引擎**：Hex + Qwen3-ASR 0.6B（GGUF）
- **音视频处理**：ffmpeg
- **数据**：SQLite、PyYAML
- **打包**：PyInstaller

## 常见问题

**Q：转写一直不出字？**
A：确认「转写：开」已打开。选 Hex 引擎时，需已安装 Hex 并导入转写模型；程序会自动拉起 Hex，若状态栏提示启动失败，请先手动打开 Hex 再重试。

**Q：为什么偶尔有错别字或数字识别错误？**
A：本地 ASR 对连续数字（如价格、尺码）偶有误差，属于常见限制。把反复出错的词写进 `data/replace.txt` 即可长期纠正；对准确率要求高时改用 Hex 引擎。

**Q：虎牙录制很快就中断/文件很小？**
A：部分虎牙 CDN 的 flv 流会在数秒后被服务端主动断开，属已知限制；可尝试其他清晰度或线路。抖音、快手录制不受影响。

**Q：mp4 变成了 flv？**
A：未找到 ffmpeg。源码运行时请把 `ffmpeg.exe` 放入 `bin/` 或加入 PATH。

**Q：换主播后字幕变少 / 一直不输出？**
A：声纹基准需要重新适应。程序在前 6 秒语音内建立基准，连续误判会自动重置，通常在几句话后恢复正常。

**Q：EXE 被安全软件拦截？**
A：PyInstaller 打包程序的常见误报，添加信任或提交误报即可；对分发包做代码签名可进一步减少误报。

**Q：能转写直播间里的全部声音吗？**
A：GUI 默认只保留主播人声。命令行版加 `--no-filter` 可关闭声纹过滤。

## 免责声明

- 本项目仅供学习与个人备份使用，请**仅录制你有权录制的内容**
- 使用者应自行遵守各直播平台的服务条款及所在地法律法规
- 平台页面结构与接口随时可能调整，解析失败时需更新 `app/platforms/*.py`
- 因使用本工具产生的一切后果由使用者自行承担

## 许可证

本项目采用 [MIT 许可证](LICENSE)。你可以自由使用、修改、分发，包括商业用途，但需保留版权与许可声明。
