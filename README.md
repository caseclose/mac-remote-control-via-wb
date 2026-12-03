# Mac Remote Control via WB

[English](#english)

在手机端通过 **WorkBuddy 远程会话** 向一台 Mac 下发指令，让 Agent 读取本机桌面应用（Cursor / Grok Build、ChatGPT / Codex、OpenCode、Chrome 等）的最新输出并以文字回传，或把指令输入到应用输入框并执行，待结果稳定后结构化回报。

## 解决什么问题

远程用户看不到本机屏幕。本 skill 把「界面上到底输出了什么」转成可阅读的文字，并规定了一套从窗口发现、截图转录、指令投递、状态轮询到结果回报的完整协议。常见场景：

- 人在外面，想知道本机 Grok Build / ChatGPT 的任务跑完了没有、结果是什么；
- 需要把一段指令远程送进这些应用并触发执行；
- 需要在一次长任务中把最新进展回报到手机。

## 工作原理

| 环节 | 做法 |
| --- | --- |
| 窗口发现 | 通过 WorkBuddy computer-use 的目标列表按应用名匹配，多窗口按标题文字选定 |
| 输出读取 | 按窗口号截取单窗口截图并做视觉转录；AX 树文本作补充。Electron / WebArea 应用的 AX 树通常不含对话正文 |
| 指令执行 | 走 computer-use 的「取状态 → 取动作建议 → 原样执行」循环，指令原文不改写 |
| 结果等待 | `scripts/watch_window.py` 用灰度像素差轮询画面，稳定后输出最终截图 |
| 结果回报 | 固定模板：目标 / 动作 / 状态 / 采样时间 / 最新输出 / 待确认 |

通信通道由 WorkBuddy 远程控制提供，本仓库只实现会话内的执行协议，不包含任何消息收发或常驻服务。

## 安装

```bash
git clone https://github.com/caseclose/mac-remote-control-via-wb.git
cp -R mac-remote-control-via-wb/skills/mac-remote-control-via-wb ~/.workbuddy/skills/
```

新会话中即可按触发语句调用；也可直接点名「用 Mac Remote Control via WB」。

## 依赖

- WorkBuddy + `workbuddy-computer-use` 插件（需 macOS 辅助功能与屏幕录制授权）
- macOS `screencapture`
- Python 3 + Pillow（仅 `scripts/watch_window.py` 的像素差检测需要）

应用名映射表来自一台 macOS 实测环境；窗口号、会话标题与应用清单均需按实际环境由实时目标列表取得，不要写死。

## 用法示例

```
看看 Grok Build 现在最新的输出，把最后一段发我
把「重构这个函数并补单测」发给 Cursor 执行，跑完把结果给我
ChatGPT 那边跑完了吗？把最新回复发我
```

自检脚本（窗口号需由实时目标列表取得）：

```bash
python3 scripts/watch_window.py <window_id> --once --out /tmp/wb_capture.png
python3 scripts/watch_window.py <window_id> --interval 5 --stable 2 --max 12
```

## 安全边界

- 只读查看无需确认；删除数据、外发消息、改设置、覆盖剪贴板等需先在手机端确认。
- 支付、账号核心信息变更、公开发布、游戏代打等一律拒绝执行。
- 优先按窗口号截单窗口，避免全屏截图带入其他应用；不回显凭据。
- 界面文本确实不可读时如实说明，不编造输出。

## 目录结构

```
skills/mac-remote-control-via-wb/
├── SKILL.md
├── references/
│   ├── app_playbook.md
│   └── remote_protocol.md
└── scripts/
    └── watch_window.py
```

## English

**Mac Remote Control via WB** lets a WorkBuddy remote session on a phone drive desktop apps on a Mac: read the latest output from Cursor / Grok Build, ChatGPT / Codex and similar apps, send instructions into their input boxes, and report results back as plain text. It orchestrates WorkBuddy's computer-use plugin for window discovery and input, captures a single window via `screencapture` for visual transcription, and uses a Pillow-based pixel-diff loop in `scripts/watch_window.py` to wait until a streaming response stabilizes. Requires WorkBuddy + computer-use (Accessibility and Screen Recording), macOS, Python 3 and Pillow. See `SKILL.md` for the full protocol.
