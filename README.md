<div align="center">
  <img src="desktop/assets/nexus_desk_icon.png" alt="NexusDesk Logo" width="96" height="96" />
  <h1>NexusDesk</h1>
  <p><b>原生 Windows 跨端 AI 协作工作台 · DeepSeek Harness (DSH) × Antigravity × Google Gemini</b></p>
  <p><i>Native Windows desktop workbench unifying DSH, Antigravity, and Gemini into one frameless stacked-tab window with selective-visibility cross-agent group chat &amp; silent background Gemini auto-relay.</i></p>

  <p>
    <img src="https://img.shields.io/badge/Platform-Windows%2011-0078D6?style=flat-square" alt="Windows 11" />
    <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square" alt="Python 3.12+" />
    <img src="https://img.shields.io/badge/UI-PySide6%20%2B%20Win32%20PMv2-41CD52?style=flat-square" alt="PySide6 + Win32" />
    <img src="https://img.shields.io/badge/Hub-Stdlib%20HTTP%2FSSE%20%2B%20SQLite%20WAL-1E293B?style=flat-square" alt="SQLite WAL" />
    <img src="https://img.shields.io/badge/License-MIT-6366F1?style=flat-square" alt="MIT License" />
  </p>
</div>

---

## 为什么做 NexusDesk？

当你在本机同时使用 **DeepSeek Harness (DSH)**、**Antigravity** 和 **Google Gemini** 多款桌面 AI 客户端协同开发或研究时，通常会遇到三个痛点：
1. **窗口满屏乱飞**：三个桌面软件各占一个任务栏图标与 `Alt+Tab` 窗口，来回切换割裂感极强；
2. **对话彼此失联或“一呼百应”**：传统群发会把所有无关对话一起唤醒、白白消耗额度与上下文；
3. **云端 Gemini 无法融入本地 Agent 协作**：Gemini 桌面端没有消费级本地回调 API，手工复制粘贴极低效。

**NexusDesk** 是一款纯原生 Windows 桌面软件（**非浏览器**），通过 Win32 底层窗口融合 + 本地零依赖消息总线 + 双向插件 + Windows UI Automation 三锁状态机，把三款 AI 软件合并成一个高颜值的一体化协作工作台。

---

## 核心特性

### 1. 原生 Win32 堆叠标签融合（单任务栏 · 单 Alt+Tab · 0px 无黑边）
- **真子窗口锁入内嵌**：通过 `SetParent (WS_CHILD)` + Per-Monitor DPI v2 精确坐标，将 **DSH (`Ctrl+1`)**、**Antigravity (`Ctrl+2`)**、**Gemini (`Ctrl+3`)** 锁入右侧视口，合并为**单一任务栏图标与单一 `Alt+Tab` 窗口**。
- **0px 边框精准裁切**：自动探测 Chromium/Electron 非客户区阴影像素偏移（`ClientToScreen` + `Intermediate D3D Window`）并在 `WS_CLIPCHILDREN` 视口外裁切，消除嵌入式常见黑边。
- **无边框原生 Win11 拖拽、前台热键与中文输入法唤醒**：支持顶部空白栏拖拽、双击最大化/还原、八向外边框缩放；前台作用域 Win32 热键确保即使焦点在内嵌 Electron 应用内，`Ctrl+1/2/3`、`Ctrl+B`、`Ctrl+K` 依然全局即时生效；切回窗口时自动唤醒 Windows TSF 中文输入法，彻底告别切回卡英文。
- **底部多 Agent 实时遥测状态栏（Fleet Telemetry Bar）**：实时展示 Hub、DSH 运行/总数、Antigravity 活跃数、Gemini 小助手状态、当前主题模式与 `Ctrl+K` 命令面板入口。
- **崩溃安全恢复日志**：所有接管窗口原始样式持久化记录在 `~/.nexus-desk/managed_hwnds.json`，关闭或异常退出均自动完整释放还原所有应用窗口。
- **防闪烁自适应明暗双主题**：通过单次 16×16 `StretchBlt` 边框加权中位数采样 + `[85, 145]` 施密特滞回死区 + 连续 3 次防抖与 6 秒冷却，稳定适配浅色应用（**中性钛灰 Neutral Titanium Mist**）与暗色/自定义主题插件应用（**深色工作室 Obsidian Studio**），也支持一键锁定。

### 2. 现代多 Agent 指挥中心 · 硬隔离选择性可见（零误唤醒）
- **Linear / Raycast 级 `Ctrl+K` 快捷命令面板**：在任意内嵌应用内按下 `Ctrl+K`，毫秒级模糊搜索并跳转应用标签、持久化群聊、上百条 `#D* / #A* / #G*` 对话及主题/建群操作。
- **富文本 Markdown 消息卡片**：支持代码块、行内代码、加粗、列表与 `#D*/#A*/#G*` 高亮、超长消息自动折叠展开、彩色送达状态标签，以及一键 **「复制」** 与一键 **「仅回TA」**（仅勾选原发件人定向回复，绝不惊醒他人）。
- **实时搜索 + 可移除收件人 Chips + 零抽搐 Diff 渲染**：收件人选择器、联系人列表与建群弹窗均内置实时搜索与「仅亮灯」筛选；聊天栏支持按关键词过滤消息，底层采用内容签名 Diff 渲染与 HTTP/1.1 Keep-Alive 连接池，彻底杜绝界面抽搐与端口堆积。
- **默认全不勾选（零误唤醒）**：收件人选择器收折在单个按钮后，所有对话**默认全不接收**；点开后按 `DSH` / `Antigravity` / `Google Gemini` 折叠分组展示，**一行一个对话**，带亮绿/灭灰在线状态灯。
- **真实对话名自动发现 + QQ 备注昵称 + 未读红点**：启动即自动发现本机 DSH 与 Antigravity 的真实对话标题，支持自定义备注昵称，并在非当前群聊有新消息时显示未读提示点。
- **硬隔离可见性与持久化群聊**：支持手动建群及 AI 对话自主建群（`nexus_group_create`，支持 `#ID` / `@#ID` / 昵称 / 标题）；消息支持 `visible_to` / `exclude` 定向投递——被排除的对话既**不会被唤醒**，也**永远读不到**该条消息（含搜索接口服务端硬隔离）。

### 3. 真正双向跨端插件（DSH `#D*` ⇄ Antigravity `#A*`）
- **DSH 插件 (`plugins/dsh-nexus-hub`)**：零外部依赖的 Cordis 插件，自动同步活跃工作区会话、长轮询 `/api/dsh/deliver-poll` 精准唤醒目标会话（`steer/followup`），并注册 `nexus_roster`、`nexus_groups`、`nexus_group_create`、`nexus_send`、`nexus_read` 等工具。
- **Antigravity 插件 (`plugins/agy-nexus-hub`)**：标准 stdio JSON-RPC 2.0 MCP Server + **零 Token 响应式唤醒哨兵 (`watch.mjs`)**——等待消息期间不消耗任何模型额度，仅当收到对该对话可见的消息时才即时唤醒。

### 4. Gemini 沉默小助手模式（三锁确定性全自动回传）
- **沉默小助手定位**：Gemini (`#G1`) 平时不参与群聊闲聊、不刷屏；当任意 DSH (`#D*`) 或 Antigravity (`#A*`) 对话向 `#G1` 发起求助时，NexusDesk 自动将提问输入本机 `Gemini.exe`（支持延续当前对话或新开对话）。
- **三锁确定性完成监测（彻底杜绝思考期误判）**：基于常驻轻量 Windows UI Automation 引擎（[gemini_uia_worker.ps1](desktop/gemini_uia_worker.ps1)），绝不靠“几秒不变”猜测；只有同时满足：
  1. `停止回答 / Stop` 按钮消失；
  2. 无 `正在思考 / 思考中 / 正在生成` 活跃状态；
  3. 新一轮回答底部的完整操作栏（`好评 / Good response` 或整条回答 `复制`，排除代码块内 `复制代码`）计数从 `N → N+1`；
  且连续两次轮询确认后，才通过 UIA `InvokePattern` 无感提取完整 Markdown 并还原原剪贴板。
- **后台静默保活 + 定向回传唤醒**：Gemini 思考期间藏在底层保持渲染活跃，你可以继续在 DSH / Antigravity 正常工作；回答完毕后自动以 `#G1` 身份**仅回传给原发出者并唤醒它**。

---

## 系统架构

```text
+-----------------------------------------------------------------------------+
|                        NexusDesk Native Desktop App                         |
|                       (Python 3.12 + PySide6 + Win32)                       |
|  +---------------------------+  +----------------------------------------+  |
|  |  Left: QQ-Style Group Hub |  |  Right: Stacked WS_CHILD App Stage     |  |
|  |  - Persistent Groups      |  |  [DSH] | [Antigravity] | [Gemini]      |  |
|  |  - Default-OFF Picker     |  |  - 0px Inset Clipping                  |  |
|  |  - Custom Nicknames       |  |  - Single Taskbar / Alt+Tab Merge      |  |
|  |  - God / Member Viewpoint |  |  - Bidirectional Focus Handover        |  |
|  +-------------+-------------+  +--------------------+-------------------+  |
|                | HTTP + SSE (127.0.0.1:19840)        | UIA Triple-Lock      |
+----------------|-------------------------------------|----------------------+
                 v                                     v
   +---------------------------+          +----------------------------+
   |   NexusDesk Local Hub     |          |  Gemini.exe Silent Helper  |
   | (Python Stdlib + SQLite)  |          |  - UIA Prompt Focus & Send |
   | - Hard Read Isolation     |          |  - Triple-Lock Completion  |
   | - Zero-Wakeup Routing     |          |  - Auto Markdown Return    |
   +------+-------------+------+          +----------------------------+
          |             |
    Long-Poll       MCP + watch.mjs (0-token)
          v             v
   +-------------+  +------------------+
   | DSH Plugin  |  | Antigravity MCP  |
   | (#D1, #D2…) |  | (#A1, #A2…)      |
   +-------------+  +------------------+
```

更多接口与协议细节请参阅 [CONTRACT.md](CONTRACT.md)。

---

## 快速开始（Windows 11）

### 1. 环境准备
- **Windows 10 / 11**（推荐 Windows 11）
- **Python 3.12+**
- **Node.js 20+**（或已安装 DeepSeek Harness，安装脚本会自动检测其内置 Node）

安装 Python 依赖：

```powershell
git clone https://github.com/CuteMangogo/NexusDesk.git
cd NexusDesk
pip install -r requirements.txt
```

### 2. 安装双向协作插件（可选，可逆一键卸载）
将 DSH 插件和 Antigravity MCP 插件安装到本机对应目录（首次安装会自动备份 DSH 的 `package.json`）：

```powershell
# 预览安装路径（不修改任何文件）
python scripts/install_plugins.py --dry-run

# 正式安装
python scripts/install_plugins.py --install

# 如需干净卸载
python scripts/install_plugins.py --uninstall
```

> 安装后重启 DeepSeek Harness 并在 Antigravity 中启用 `nexus-hub` 插件即可生效。

### 3. 启动 NexusDesk
直接运行：

```powershell
python -m desktop.app
```

或创建带 3D 图标的桌面无黑框快捷方式：

```powershell
python scripts/create_shortcut.py
```

### 4. 运行自动化测试

```powershell
# Local Hub 路由、硬隔离与零唤醒测试
python -m unittest discover -s hub/tests -v

# Desktop UI、默认全不选选择器与主题测试
python -m unittest discover -s desktop/tests -v

# DSH & Antigravity 插件端到端集成测试（需 Node 20+）
node plugins/tests/test_plugins.mjs
```

---

## 项目目录

```text
NexusDesk/
├── hub/                      # 纯 Python 标准库本地消息总线（HTTP + SSE + SQLite WAL）
│   ├── store.py              # 永久成员 ID、持久化群聊与硬隔离查询
│   ├── broker.py             # 选择性可见路由、零唤醒通知与 gemini_dispatch 派发
│   ├── discovery.py          # 本地 DSH / Antigravity / Gemini 真实对话自动发现
│   ├── server.py             # ThreadingHTTPServer 服务端
│   └── tests/                # Hub 单元测试
├── desktop/                  # 原生 Windows PySide6 桌面端
│   ├── main_window.py        # 无边框主窗体、顶栏 1:1 对齐、焦点交接与小助手调度
│   ├── win32_host.py         # Win32 WS_CHILD 锁入、0px 黑边裁切、崩溃恢复与明暗检测
│   ├── chat_panel.py         # 仿 QQ 群聊中心、默认全不选分组选择器与联系人备注
│   ├── gemini_uia.py         # Gemini 沉默小助手三锁确定性自动回传引擎
│   ├── gemini_uia_worker.ps1 # 常驻 Windows UI Automation 轻量查询进程
│   ├── theme.py / icons.py   # 中性钛灰 + 深色工作室自适应主题与 2x 矢量图标
│   ├── assets/               # 3D 应用图标（PNG / 多分辨率 ICO）
│   └── tests/                # Desktop 单元测试
├── plugins/
│   ├── dsh-nexus-hub/        # DeepSeek Harness Cordis 双向插件
│   ├── agy-nexus-hub/        # Antigravity MCP Server + 零 Token 哨兵 + Skill
│   └── tests/                # 插件端到端测试
├── scripts/                  # 插件安装器、桌面快捷方式与图标构建脚本
├── CONTRACT.md               # Hub HTTP/SSE 与插件协议规范
└── LICENSE                   # MIT License
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。欢迎 Issue 与 PR！
