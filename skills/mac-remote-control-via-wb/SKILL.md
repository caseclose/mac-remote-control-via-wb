---
name: mac-remote-control-via-wb
description: >-
  Remotely inspect and control macOS desktop applications (Cursor / Grok Build, ChatGPT / Codex,
  OpenCode, Chrome, WeChat, WeCom, Feishu, etc.) from a mobile WorkBuddy remote session via
  workbuddy-computer-use and single-window stability polling. Use when a remote WorkBuddy user
  asks to check live output or status of a Mac desktop app, send and execute instructions into an
  app's input box, wait until streaming output stabilizes, and report structured plain-text results
  back to the phone (e.g., 「看看 Grok Build 最新输出」「把这段话发给 Cursor 执行」「ChatGPT 跑完了吗」
  「远程控制本机 / Mac Remote Control via WB」). Not for pure local file, shell, or web-search tasks.
agent_created: true
version: 1.1.0
---

# Mac Remote Control via WB：手机远程操控本机 Mac 桌面应用

## 目的与通道边界

把手机端 WorkBuddy 远程会话里的自然语言指令，转换为对本机 macOS 桌面 GUI 应用的可靠后台操作，并把界面实际内容以**自包含纯文字**回传手机。远程用户看不到本机屏幕，因此「已完成」「已发送」这类无内容回复一律不合格：必须附带目标、动作、状态和界面上的实际输出。

通信通道由 WorkBuddy 远程控制提供，本技能**不建立连接、不实现消息收发**，只定义本机会话内的操作协议。GUI 执行引擎是 `workbuddy-computer-use`（后台 CGEvent 注入，不抢前台焦点、不移动真实光标）。

## 前置动作

1. 加载 `workbuddy-computer-use` 技能，严格遵守其**强制循环**：`get_app_state` → `get_next_action` → 原样按序执行 `actions` → 回到 `get_app_state`。不得自行猜坐标、不得跳过 advisor、不得在终态（`done` / `failed` / `call_user`）后追加 `get_app_state` 或任何动作调用。
2. 调用 `list_apps` 读取实时目标列表与 `permission.all_granted`。只对 `operable=true` 且未被标记 `compliance.blocked` 的目标操作。
3. 以 `list_apps` 实时返回为准，**绝不硬编码 `target_id` / `window_id`**。应用名映射与界面特征见 [references/app_playbook.md](references/app_playbook.md)。

## 意图路由

| 意图 | 典型说法 | 执行路径 |
| --- | --- | --- |
| **READ** | 「看看 / 最新输出 / 跑完了吗 / 现在什么状态」 | 步骤 1 → 3 → 5（可选短轮询）→ 6，不执行任何写入/点击 |
| **SEND** | 「把 XX 发给 YY / 输入并执行」 | 步骤 1 → **2（安全预检）** → 3 → 4 → 5（快确截图）→ 6 |
| **SEND+WAIT** | 「发过去并把结果给我」 | 步骤 1 → **2（安全预检）** → 3 → 4 → 5（稳定轮询）→ 6 |
| **CONTROL** | 其他 GUI 操作（打开、切换、点击、滚动） | 步骤 1 → **2（安全预检）** → 3 → 4 → 6 |
| **MONITOR** | 「每隔 10 分钟看一次，跑完告诉我」 | 创建 automation 定时检查，不在本轮常驻死等 |

## 标准流程

### 步骤 1 · 定位目标与窗口

调用 `list_apps`，按 `app_name` 匹配用户说法：
- 若目标应用未启动或无可见窗口，先用 `open_app` 在后台启动（或按 `workbuddy-computer-use` 规范以应用名作为 `target_id` 触发 `auto_opened`），不要直接报错放弃。
- 多窗口应用按 `windows[].title` / `get_app_state` 返回的 `summary` **文字**选定 `window_id`，不要靠截图挑窗口。
- 严格区分 `target_id`（整个应用）与 `window_id`（单个窗口），不可混用；调用 `get_app_state` 时只在首次指定或切换窗口时传 `window_id`，其余轮次不传以保持焦点跟随。

### 步骤 2 · 安全与确认边界预检（执行写操作前必做）

在执行任何 `SEND` / `CONTROL` 前，按 [references/remote_protocol.md](references/remote_protocol.md) 的三级确认策略过滤：
- **禁止项**（支付转账、改密码/账号核心绑定、游戏代打、公开发布/群发）：直接拒绝并简述原因，不绕行。
- **需手机端确认项**（删除文件/数据、外发私聊或邮件、修改非核心设置、导出分享文件、使用系统剪贴板）：先向手机端清晰说明待执行操作，收到明确肯定后再执行。
- 遇 `APP_BLOCKED`：立即停止、不重试、不换网页版或同类应用绕行，按返回体的 `reply_template` 自然回复，不暴露内部错误码或名单。

### 步骤 3 · 读取当前界面状态

调用 `get_app_state(target_id, window_id?)` 获取 `view_id`、`windows`、`focus_window` 与 `ax_text`。按以下顺序取得「最新输出」文本，取到即可停止：

1. **单窗口无阴影截图 + 视觉转录（主通道，Electron / WebArea 应用必用）**：
   ```bash
   python3 scripts/watch_window.py <window_id> --once
   ```
   用图像查看能力读取返回的 `path`（PNG），转录主面板最新一段回复、日志、文件变更与报错，并判断是否仍在生成。若小字代码、文件路径或数字表格看不清，追加 `--ocr`（Apple Vision 本地精确识别）辅助校对，无需触碰剪贴板。
2. **`ax_text` 与 `windows[].summary`**：对原生控件应用（Finder、Terminal、系统设置等）更直接；对 Grok Build、ChatGPT 等 WebArea 应用仅含骨架，**不含对话正文**，切勿误判为空。
3. **剪贴板降级通道（最后手段，需先征得用户同意）**：仅在截图与 OCR 均不可读或需要超出视口的超长原文时，先在手机端确认，再由 advisor 执行 `cmd+a` / `cmd+c` 并用 `pbpaste` 读取。
4. 以上均失败或返回 `status=screen_locked`：如实回报原因与窗口状态，**严禁编造输出内容**。

### 步骤 4 · 输入指令并执行（SEND / CONTROL）

严格走 `workbuddy-computer-use` 强制循环。首次 `get_next_action`（**不传旧 `task_id`**）使用完整目标模板：

```text
把以下内容原样输入到 {app_name} 窗口的对话输入框并发送执行，不改写文字、不点击其他无关按钮：
{用户指令原文}
```

执行要点：
- Electron / Chromium 应用：`type_text` 必须先由同一轮 `actions` 的 `click` 或 `coordinate` 建立输入焦点，否则字符会被静默丢弃；中文与 emoji 可直接输入。
- 多行指令 / 代码块：在 `instruction` 中提示 advisor 使用 `shift+return` 换行、最终用 `return` 发送，用户原文一字不改。
- `type_text` 返回 `effect=failed`（`partial_input` / `wrong_target`）或 `unverifiable` 时，严格按恢复规则回到循环只补缺失字符，**绝不整串重发**，也不在未确认文本上按 Return；遇 `high_risk_text` 拦截时停止并如实回报。
- **终态硬停止**：advisor 返回 `done` / `failed` / `call_user` 时立即退出循环，**不再调用 `get_app_state` 或任何动作工具**；后续结果确认与内容转录一律在步骤 5 用只读 `watch_window.py` 完成。

### 步骤 5 · 等待输出稳定与只读核验

AI 输出是异步生成的，发送后或读取生成中界面时，用 `scripts/watch_window.py` 做后台无阴影单窗口画面稳定性轮询（自动检测锁屏；优先 Pillow，无 Pillow 时自动回退 macOS Quartz 像素差，零外部依赖）：

```bash
# SEND 后快速核验是否已发送（输入框清空 / 出现新消息或生成中）
python3 scripts/watch_window.py <window_id> --interval 2 --stable 1 --max 4

# SEND+WAIT 或 READ 等待回复稳定（可加 --ocr 同步输出精确文字）
python3 scripts/watch_window.py <window_id> --interval 5 --stable 2 --max 12 --threshold 2.0
```

读取返回 JSON 的 `status`（`stable` / `timeout` / `screen_locked` / `error`）、`path`、`rounds`、`elapsed_sec`、`sampled_at`：
- 只要 `path` 有效，读取图片做视觉转录；对于 SEND，必须确认界面已出现新指令或进入生成状态，否则回报「发送未确认」。
- 若 `status=timeout`：不是失败，直接转录最后一张截图并标注「仍在生成」，必要时建议稍后再查或创建 automation。
- 若 `status=screen_locked`：立刻回报本机已锁屏。参数矩阵见 [references/remote_protocol.md](references/remote_protocol.md)。

### 步骤 6 · 结构化文字回传

按 [references/remote_protocol.md](references/remote_protocol.md) 的手机回传模板输出，包含目标、动作、状态、采样时间、最新输出正文、待确认项与备注。长输出按规则截断并标注，报错原文置顶。

## 强制规则

1. **纯文字自包含交付**：所有回报必须包含界面实际内容；临时截图路径只是中间产物，不作为最终交付。
2. **只读严格只读**：READ 任务只使用 `list_apps`、`get_app_state`、`watch_window.py` 与图像读取，不触发任何动作工具。
3. **单窗口与隐私最小化**：始终按 `window_id` 截无阴影单窗口，避免全屏截图带入无关应用；不回显 token、密码、Cookie；脚本自动清理超时临时 PNG。
4. **后台不打扰**：依赖 computer-use 后台投递与单窗口后台截图，未触发前台回退时在备注注明「未抢占本机前台焦点」。
5. **严格的 `task_id` 边界**：`task_id` **仅在单条用户指令的多步 advisor 循环内复用**；每条新远程指令、切换应用、或上一任务到达终态/放弃时，必须**不传 `task_id`** 新建 advisor 会话。
6. **失败如实、不盲重试**：遇到锁屏、权限缺失（或应用更新重启导致 TCC 失效）、`APP_BLOCKED`、`high_risk_text` 时如实说明并停止。

## 参考资源

- `scripts/watch_window.py`：单窗口无阴影截图、锁屏检测、双引擎像素差稳定性轮询与可选 Apple Vision `--ocr`。
- [references/app_playbook.md](references/app_playbook.md)：应用名映射、Bundle ID、界面输出特征、输入要点与已知坑。
- [references/remote_protocol.md](references/remote_protocol.md)：手机端回传模板、轮询参数矩阵、三级确认策略与故障降级矩阵。
