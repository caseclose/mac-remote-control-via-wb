# Mac Remote Control via WB

[English](#english)

在手机端通过 **WorkBuddy 远程会话** 向一台 Mac 下发指令，让 Agent 在不打扰本机前台的情况下读取或操作**几乎任何带窗口的桌面应用**——AI 客户端（Cursor / Grok Build、ChatGPT / Codex、OpenCode）、浏览器、终端、编辑器、Finder、邮件、IM 等——把最新输出以**手机上一屏读完的纯文字**回传，或把指令原样输入到应用并执行。

## 解决什么问题

远程用户看不到本机屏幕。本 skill 定义了一套从窗口解析、安全预检、快速读屏、后台指令投递、完成判定到手机端回报的完整协议，并针对速度做了取舍：**纯本机读取约 0.45 秒**，不必每次等待 2 秒以上的远程 GUI 接口。常见场景：

- 人在外面，想知道本机 Grok Build / ChatGPT / 终端里的任务跑完了没有、具体输出了什么；
- 需要把一段中英文或多行指令远程送进这些应用并触发执行；
- 需要等待长任务稳定后再回报，或创建 automation 定期汇报进展。

## 关键设计：读走本地，写才进 GUI 循环

| 操作 | 实测耗时 | 用途 |
| --- | --- | --- |
| `watch_window.py --app X --once`（本地解析 + 截图 + 裁剪） | **约 0.45 s** | 只读首选 |
| 追加 `--ocr`（Apple Vision） | +0.5–0.7 s | 精确文本 |
| `list_apps` | 1.8–2.2 s | 仅动作前需要 |
| `get_app_state` | 2.2–2.9 s | 仅动作前需要 |
| `get_next_action` | 约 1.2 s | 每轮循环 |

因此只读查询走本地截图快速路径；需要点击或输入时才进入 `workbuddy-computer-use` 的强制循环，并用模板把多步压成一轮。

## 工作原理

| 环节 | 做法 |
| --- | --- |
| 窗口解析 | `watch_window.py --app "<名称>"` 本地解析（结果缓存在临时目录，进程退出或窗口号失效自动重建）；`--list` 列出候选；`list_apps` 仅在需要 GUI 动作时使用 |
| 应用适配 | 按运行时可观察特征归为 `browser` / `terminal` / `ai-chat` / `native` / `document` / `im` 六类，各类型选用不同读取通道与完成判定；无法归类时按 `native` 兜底 |
| 安全预检 | 写操作前按三级策略过滤（直接执行 / 手机端确认 / 拒绝），终端破坏性命令与外发消息单独加权 |
| 输出读取 | 单窗口无阴影截图 + 视觉转录；小字加 `--ocr`；终端用 `terminal_buffer.sh` 读滚动缓冲区全文；浏览器优先读 DOM |
| 指令执行 | 严格走 `workbuddy-computer-use` 后台强制循环，`type_text` 前先建立输入焦点，发送后快速截图确认 |
| 结果等待 | `--preset fast\|normal\|long` 递增间隔轮询（Pillow 像素差，无 Pillow 回退 Quartz）；终端用文本级 `--wait --require-prompt` |
| 结果回报 | **首行即结论**，默认 8 行以内，状态按类型的真实完成信号判定 |

通信通道由 WorkBuddy 远程控制提供，本仓库只实现会话内的执行协议与辅助脚本，不包含任何消息收发或常驻服务。

## 安装

```bash
git clone https://github.com/caseclose/mac-remote-control-via-wb.git
cp -R mac-remote-control-via-wb/skills/mac-remote-control-via-wb ~/.workbuddy/skills/
```

新会话中即可按自然语言触发；也可直接点名「用 Mac Remote Control via WB」。

## 依赖

- macOS + **WorkBuddy** + `workbuddy-computer-use` 插件（需开启「辅助功能」与「屏幕录制」授权）
- macOS 自带 `screencapture`、`/usr/bin/python3`（自带 PyObjC，脚本会在需要时自动切换过去）
- **零强制第三方依赖**：像素差优先 Pillow，缺失时回退 macOS Quartz；`--ocr` 使用 Apple Vision

## 用法示例

手机端短指令与完整句等价：

```text
看 grok                      # 读取 Grok Build 最新输出
等 chatgpt                   # 等它跑完再回报
发 cursor：重构这个函数并补单测   # 输入并提交
终端：git status              # 在终端执行
列窗口                        # 看当前可操作窗口
继续等                        # 对上次目标再看一次
```

自检脚本：

```bash
# 列出可操作窗口（本地，约 0.2 s）
python3 scripts/watch_window.py --list

# 只读快速路径：解析应用 + 截图 + 裁剪，约 0.45 s
python3 scripts/watch_window.py --app "Grok Build" --once --crop bottom --max-width 1400

# 精确文本
python3 scripts/watch_window.py --app "Grok Build" --once --ocr

# 等待输出稳定
python3 scripts/watch_window.py --app "Grok Build" --preset normal --crop bottom

# 终端缓冲区（含屏幕外历史）+ 文本级完成判定
bash scripts/terminal_buffer.sh --wait --require-prompt --timeout 80
```

## 与 `mac-remote-control-via-opencode` 的区别

- **`mac-remote-control-via-wb`**（本仓库）：面向 **WorkBuddy** 远程会话，编排 `workbuddy-computer-use`，以本地快速截图 + 视觉转录为主，覆盖任意窗口型应用。
- **[`mac-remote-control-via-opencode`](https://github.com/caseclose/mac-remote-control-via-opencode)**：面向 **OpenCode** 远程会话，自带零依赖 `mac_cu.py`，以 `AXUIElement` 辅助功能直读为主、截图与 OCR 为辅。

## 安全边界

- 只读查看无需确认；删除数据、外发私聊/邮件、改设置、导出文件、覆盖剪贴板、终端破坏性命令等需先在手机端确认。
- 金融支付、密码与账号核心安全变更、公开发布、游戏代打等一律拒绝执行。
- 「支持几乎所有应用」指机制通用，不绕过系统限制：无窗口应用、被系统禁止自动化的应用、锁屏、权限缺失都不操作。
- 只截目标单窗口，避免带入其他应用；不回显凭据；临时截图自动清理。界面不可读时如实说明，绝不编造输出。

## 目录结构

```text
mac-remote-control-via-wb/
├── README.md
├── LICENSE
├── .gitignore
└── skills/
    └── mac-remote-control-via-wb/
        ├── SKILL.md
        ├── references/
        │   ├── app_adapters.md
        │   ├── app_playbook.md
        │   └── remote_protocol.md
        └── scripts/
            ├── watch_window.py
            └── terminal_buffer.sh
```

## English

**Mac Remote Control via WB** lets a mobile **WorkBuddy** remote session inspect and control almost any macOS app with a visible window — AI clients (Cursor / Grok Build, ChatGPT / Codex, OpenCode), browsers, terminals, editors, Finder, Mail and IM — without stealing focus, and reports back in concise plain text that fits one phone screen.

Key points:
- **Local-first reads**: `watch_window.py --app X --once` resolves the window locally (cached mapping) and returns a cropped capture in ~0.45 s, versus 2–3 s for each remote GUI call. Remote GUI tools are used only right before an actual click or keystroke.
- **App adapter layer**: six runtime-detected classes (browser / terminal / ai-chat / native / document / im) each with their own read channel, input method and completion signal, falling back to `native` for anything unclassified.
- **Adaptive waiting**: `--preset fast|normal|long` with growing intervals and a hard budget, so short replies return quickly and long jobs do not cause endless screenshotting. Terminals use text-level `--wait --require-prompt` settling instead.
- **Mobile-first reporting**: conclusion on the first line, 8 lines by default, status derived from the app type real completion signal, never a fabricated summary.

Requires macOS, WorkBuddy with `workbuddy-computer-use` (Accessibility & Screen Recording), and system Python 3. See `skills/mac-remote-control-via-wb/SKILL.md` for the full protocol.
