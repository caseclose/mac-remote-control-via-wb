---
name: mac-remote-control-via-wb
description: 当用户在手机端通过 WorkBuddy 远程会话向这台 Mac 下发指令、要求查看或操作本机桌面应用（Cursor / Grok Build、ChatGPT / Codex、OpenCode、Chrome 等）时，应使用本技能，技能名 Mac Remote Control via WB（WB 即 WorkBuddy）。典型触发语句：「看看 Grok Build 现在最新的输出是什么」「把这段话发给 Cursor 并执行」「ChatGPT 跑完了吗，把结果发我」「在我的 Mac 上打开/输入/查看 XX」「远程控制本机」「用 Mac Remote Control via WB」。本技能负责编排 workbuddy-computer-use 完成窗口发现、把界面最新输出转成文字回传手机、把用户指令输入到目标应用并执行、等待结果稳定后结构化回报。不适用于纯本地文件、命令行或网页资料检索任务。
agent_created: true
version: 1.0.0
---

# Mac Remote Control via WB：手机远程操控本机 Mac 桌面应用

## 目的与通道边界

把手机端远程会话里的自然语言指令，转换为对本机桌面 GUI 应用的可靠操作，并把结果以**纯文字**回传。用户看不到本机屏幕，因此「已完成」「已发送」这类无内容回复一律不合格：必须附带目标、动作、状态和界面上的实际输出。

通信通道由 WorkBuddy 远程控制提供，本技能**不建立连接、不实现消息收发**，只定义本机会话内的操作协议。执行引擎是 `workbuddy-computer-use`（后台 CGEvent 注入，不抢焦点、不移动真实光标）。

## 前置动作

1. 加载 `workbuddy-computer-use` 技能并严格遵守其**强制循环**：`get_app_state` → `get_next_action` → 原样按序执行 `actions` → 回到 `get_app_state`。不得自行猜坐标、不得跳过 advisor、不得在终态后追加验证。
2. 调用 `list_apps` 读取实时目标列表与 `permission.all_granted`。只对 `operable=true` 且未被标记 `compliance.blocked` 的目标操作。
3. 以 `list_apps` 的实时返回为准，**不硬编码 `target_id` / `window_id`**（窗口号随重启变化）。应用名映射与界面特征见 `references/app_playbook.md`。

## 意图路由

| 意图 | 判定 | 执行路径 |
| --- | --- | --- |
| READ | 「看看 / 最新输出 / 跑完了吗 / 现在什么状态」 | 步骤 1 → 2 → 3 → 6，不执行任何动作 |
| SEND | 「把 XX 发给 YY / 输入并执行」 | 步骤 1 → 2 → 4 → 5 → 6 |
| SEND+WAIT | 「发过去并把结果给我」 | 步骤 1 → 2 → 4 → 5 → 3 → 6 |
| CONTROL | 其他 GUI 操作（打开、切换、点击、滚动） | 步骤 1 → 2 → 4 → 6，按确认策略过滤 |

## 标准流程

### 步骤 1 · 定位目标与窗口

调用 `list_apps`，按 `app_name` 匹配用户说法；多窗口应用按 `windows[].title` / `get_app_state` 返回的 `summary` **文字**选定 `window_id`，不要靠截图选窗口。记录 `target_id`（代表整个 app）与 `window_id`（代表单个窗口），二者不得混用。

### 步骤 2 · 读取当前界面状态

调用 `get_app_state(target_id, window_id?)`，取得 `view_id`、`ax_text`、`windows`、`focus_window`。

按以下顺序取得「最新输出」文本，取到即可停止：

1. **窗口截图 + 视觉转录（主通道，Electron/WebArea 应用必用）**：
   ```bash
   screencapture -x -l <window_id> /tmp/wb_remote_capture.png
   ```
   随后用图像查看能力读取该 PNG，转录主面板中最新一段回复 / 日志 / 文件变更 / 报错，并识别是否在生成中。`window_id` 可直接作为 `screencapture -l` 的窗口号（本机实测通过）。
2. **`ax_text` 与 `windows[].summary`**：对原生控件应用（Finder、Terminal、系统设置等）更精确；对 Grok Build、ChatGPT 等 WebArea 应用只返回骨架节点，**不含对话正文**，不可当作输出（实测结论）。
3. **剪贴板通道（需先征得同意）**：由 advisor 在应用内执行 `cmd+a` / `cmd+c`，再用 `pbpaste` 读取。会覆盖系统剪贴板，仅在截图不可读或需要完整长文时使用。
4. 以上均失败：如实回报「界面文本当前不可读」，并给出窗口标题与状态，**禁止编造输出内容**。

单帧截图也可直接用脚本：`python3 scripts/watch_window.py <window_id> --once --out /tmp/wb_remote_capture.png`。

### 步骤 3 · 等待输出稳定（READ / SEND+WAIT）

AI 应用输出是异步生成的，发送后不要立刻回传中间态。用 `scripts/watch_window.py` 做画面稳定性轮询（PIL 像素差，容忍光标闪烁与动画）：

```bash
python3 scripts/watch_window.py <window_id> --interval 5 --stable 2 --max 12 --threshold 2.0
```

脚本输出单行 JSON：`status` = `stable` / `timeout` / `error`，`path` 为最终截图路径。读取 `path` 指向的图片做转录，并把 `rounds`、`elapsed_sec` 写进回报。参数矩阵与超时处理见 `references/remote_protocol.md`。

### 步骤 4 · 输入指令并执行（SEND / CONTROL）

走 `workbuddy-computer-use` 强制循环。首次 `get_next_action` 的 `instruction` 使用完整目标模板：

```
把以下内容原样输入到 {app_name} 窗口的对话输入框并发送执行，不改写文字、不点击其他按钮：
{用户指令原文}
```

要点：

- `type_text` 对 Electron / Chromium 应用需先由同一轮 `actions` 里的 `click` 建立输入焦点，否则字符会丢失；中文可直接输入。
- 多行指令或代码块：提示 advisor 用换行键（`shift+return`）而非 `return`，避免提前发送；用户原文一字不改。
- `type_text` 返回 `effect=failed` / `unverifiable` 时，按其恢复规则只补缺失字符，**绝不整串重发**，也不要在未确认的文本上按 Return。
- 发送后重新 `get_app_state`，确认输入框已清空、界面出现该指令或「生成中」状态；未确认则回报「发送未确认」，不得声称已执行。
- advisor 返回 `done` / `failed` / `call_user` 时立即停止，不再取状态、不追加验证动作。

### 步骤 5 · 确认无破坏性动作

远程用户不在机器前，无法即时纠正。执行前按 `references/remote_protocol.md` 的确认策略过滤：删除数据、外发消息/邮件、公开渠道发布、改设置、导出文件 → 先在手机端取得明确确认；computer-use 明令禁止的金融支付、账号核心信息变更、游戏代打、公开发布 → 直接拒绝，不寻找替代路径。遇 `APP_BLOCKED` 时按返回体的 `reply_template` 自然说明，停止、不重试、不换应用绕行。

### 步骤 6 · 结构化回传

使用 `references/remote_protocol.md` 的回传模板，包含目标、窗口、动作、状态、采样时间、最新输出正文、待确认项。长输出按规则截断并标注，不丢弃报错与关键结论。

## 强制规则

1. **文字回传**：所有结果必须自带界面实际内容；截图路径只是中间产物，不作为交付物。
2. **只读优先**：READ 类任务只调用 `list_apps` / `get_app_state` / `screencapture` / 图像读取，不触发任何动作工具。
3. **隐私最小化**：优先按 `window_id` 截单窗口，避免全屏截图带入其他应用；不回显 token、密码、Cookie 等凭据；截图属临时文件，回报后不长期保留。
4. **后台不打扰**：依赖 computer-use 的后台投递特性，回报中注明「未抢占本机前台焦点」。
5. **多轮会话**：同一会话内可复用 `task_id` 与已确定的 `window_id`，但每轮动作前必须重新 `get_app_state`；新意图或放弃旧任务时**不传 `task_id`** 重建 advisor 会话。
6. **失败如实**：权限缺失时说明需在本机完成一次「辅助功能 + 屏幕录制」授权，不要反复重试；不要为完成目标而伪造输出或绕过限制。
7. 需要周期性定时监控时，改为创建 automation，不要在本技能内实现常驻轮询。

## 资源

- `scripts/watch_window.py`：单窗口截图与画面稳定性轮询，输出 JSON + 最终截图路径。
- `references/app_playbook.md`：应用名映射（含 Cursor→Grok Build）、界面特征、输入输出要点、已知坑。
- `references/remote_protocol.md`：回传模板、轮询参数矩阵、确认策略、故障降级矩阵。
