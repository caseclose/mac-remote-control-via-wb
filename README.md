# Mac Remote Control via WB

[English](#english)

在手机端通过 **WorkBuddy 远程会话** 向一台 Mac 下发指令，让 Agent 在不打扰本机前台的情况下读取桌面应用（Cursor / Grok Build、ChatGPT / Codex、OpenCode、Chrome 等）的最新输出并以结构化纯文字回传，或把指令原样输入到目标输入框并执行，待结果稳定后回报。

## 解决什么问题

远程用户看不到本机屏幕。本 skill 定义了一套从窗口发现、安全预检、单窗口无阴影截图转录（附可选 Apple Vision OCR 精确校对）、纯后台指令投递、画面稳定性轮询到手机端结构化文字回报的完整协议。常见场景：

- 人在外面，想知道本机 Grok Build / ChatGPT / OpenCode 的任务跑完了没有、具体输出了什么；
- 需要把一段中英文或多行指令远程送进这些应用并触发执行；
- 需要在长任务运行期间等待输出稳定或创建 automation 定期汇报进展。

## 工作原理

| 环节 | 做法 |
| --- | --- |
| 窗口发现 | 通过 `workbuddy-computer-use` 的 `list_apps` 实时匹配应用名，多窗口按标题文字选定，未启动应用支持后台唤起 |
| 安全预检 | 执行写操作前先按三级策略过滤（直接执行 / 手机端二次确认 / 严禁执行），不绕过限制 |
| 输出读取 | `watch_window.py` 后台截取无阴影单窗口（`screencapture -x -o -l`）做视觉转录；小字/长路径可加 `--ocr`（Apple Vision）精确校对；原生控件辅以 `ax_text` |
| 指令执行 | 严格走 `workbuddy-computer-use` 后台强制循环（`get_app_state` → `get_next_action` → 原样执行 `actions`），单指令内复用 `task_id`、新指令重建会话 |
| 结果等待 | `scripts/watch_window.py` 前置检测锁屏，用灰度像素差（优先 Pillow，无 Pillow 自动回退 macOS Quartz，**零外部依赖**）轮询画面直至稳定 |
| 结果回报 | 固定纯文字模板：目标 / 动作 / 状态 / 采样时间 / 最新输出 / 待确认 / 备注 |

通信通道由 WorkBuddy 远程控制提供，本仓库只实现会话内的执行协议与辅助脚本，不包含任何消息收发或常驻服务。

## 安装

```bash
git clone https://github.com/caseclose/mac-remote-control-via-wb.git
cp -R mac-remote-control-via-wb/skills/mac-remote-control-via-wb ~/.workbuddy/skills/
```

新会话中即可按自然语言触发；也可直接点名「用 Mac Remote Control via WB」。

## 依赖

- macOS + **WorkBuddy** + `workbuddy-computer-use` 插件（需系统设置开启「辅助功能」与「屏幕录制」授权）
- macOS 自带 `screencapture` 与 `/usr/bin/python3`
- **零强制第三方依赖**：`scripts/watch_window.py` 的像素差检测优先使用 Pillow，未安装 Pillow 时自动回退到 macOS 原生 Quartz；`--ocr` 直接使用 Apple Vision 框架

## 用法示例

```text
看看 Grok Build 现在最新的输出，把最后一段发我
把「重构这个函数并补单测」发给 Cursor 执行，跑完把结果给我
ChatGPT 那边跑完了吗？把最新回复和报错原样发我
```

自检脚本（`<window_id>` 从 `list_apps` 实时取得）：

```bash
# 单帧后台无阴影截图
python3 scripts/watch_window.py <window_id> --once

# 单帧截图 + Apple Vision 本地 OCR 精确校对
python3 scripts/watch_window.py <window_id> --once --ocr

# 轮询等待画面稳定（自动检测锁屏与清理过期临时图）
python3 scripts/watch_window.py <window_id> --interval 5 --stable 2 --max 12
```

## 与 `mac-remote-control-via-opencode` 的区别

- **`mac-remote-control-via-wb`**（本仓库）：面向 **WorkBuddy** 远程会话，编排 `workbuddy-computer-use` 纯后台动作引擎，以无阴影单窗口视觉转录 + `watch_window.py` 稳定性轮询为主。
- **[`mac-remote-control-via-opencode`](https://github.com/caseclose/mac-remote-control-via-opencode)**：面向 **OpenCode** 远程会话，自带零依赖 `mac_cu.py`，以 `AXUIElement` 辅助功能直读为主、截图与 OCR 为辅。

## 安全边界

- 只读查看无需确认；删除数据、外发私聊/邮件、改非核心设置、导出文件、覆盖剪贴板等需先在手机端确认。
- 金融支付、密码与账号核心安全变更、公开发布、游戏代打等一律拒绝执行。
- 优先按窗口号截无阴影单窗口，避免全屏截图带入无关应用；不回显凭据；自动清理过期临时截图。
- 锁屏或界面文本不可读时如实说明，绝不编造输出。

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
        │   ├── app_playbook.md
        │   └── remote_protocol.md
        └── scripts/
            └── watch_window.py
```

## English

**Mac Remote Control via WB** lets a mobile **WorkBuddy** remote session inspect and control macOS desktop apps—such as Cursor (`Grok Build`), ChatGPT (`Codex`), OpenCode, and Chrome—in the background without stealing focus, returning concise plain-text reports to the phone.

Key highlights:
- **Background GUI orchestration**: pairs with `workbuddy-computer-use` (strict action loop, safety pre-checks before writes, clean `task_id` boundaries per user instruction).
- **Zero-dependency stability watcher (`scripts/watch_window.py`)**: captures shadowless single windows (`screencapture -x -o -l`), detects macOS lock screen early, polls grayscale pixel diffs (Pillow with automatic macOS Quartz fallback), supports optional Apple Vision `--ocr` for fine-print verification, and auto-cleans stale temp captures.
- **Structured mobile reporting**: standardized plain-text template with target, status, sampling timestamp, latest output, and pending confirmations.

Requires macOS, WorkBuddy with `workbuddy-computer-use` (Accessibility & Screen Recording permissions), and system Python 3. See `skills/mac-remote-control-via-wb/SKILL.md` for the full protocol.
