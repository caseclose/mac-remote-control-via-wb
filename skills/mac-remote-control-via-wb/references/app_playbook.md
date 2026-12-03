# 本机应用操作手册

本文件记录在 macOS + WorkBuddy computer-use 环境下的实测事实，供操作目标应用前加载。所有窗口号均为**运行时值**，仅用于说明格式，不得写死。

## 应用名映射（实测环境）

| 用户说法 | `app_name`（list_apps） | `bundle_id` | 窗口标题样例 | 输入框提示 | 发送键 |
| --- | --- | --- | --- | --- | --- |
| Cursor / Cursor 里的 Grok / Grok Build | `Grok Build` | `com.todesktop.230313mzl4w4u92` | `Grok Build 3.32.25` | `Send follow-up` | Return |
| ChatGPT / Codex / OpenAI 桌面端 | `ChatGPT` | `com.openai.codex` | 当前会话标题 | `向 Codex 一起工作` | Return |
| OpenCode | `OpenCode` | `ai.opencode.desktop` | `<会话名> · OpenCode` | 底部输入区 | Return |
| 网页版 AI / 其他网页 | `Google Chrome` | `com.google.Chrome` | 页面标题 | 网页输入框 | Return |
| 企业微信 / 微信等 | 对应 app_name | — | — | — | — |

要点：

- 进程列表里存在 `Cursor`，但 `list_apps` 中**没有独立可操作的 Cursor 窗口目标**；用户说「操作 Cursor」时优先匹配 `Grok Build`。若存在歧义，先回报候选名让用户确认，不要猜。
- `/Applications` 中另有 `Grok Bot.app`；`list_apps` 返回的 `Grok Build` 与它是同一套 todesktop 壳的不同命名，按 `list_apps` 名称为准。
- 每次任务重新 `list_apps`，以实时返回为准。

## 输出区域与状态识别

- **Grok Build**：主面板中部为对话/执行流，含耗时（`Worked for 46m 6s`）、阶段性结论、交付路径、tar 包清单；下方是文件变更块（`N files changed`、文件名与 `+行数`）；底部 `Send follow-up` 输入框与模型选择（如 `Gemini 4 Neon Extra High`）。
- **ChatGPT / Codex**：左侧项目/会话列表，中部对话气泡（含 `用时 X s`、来源标注），底部输入框与模型选择（如 `GPT-6.2 Sol`），右侧可能有输出内容面板。
- **状态词**：`用时 …`、`Finished … background tasks`、`生成中` / `Stop` / `Regenerate`、进度条、旋转指示器。判断「仍在生成」优先看是否有 Stop 按钮或持续变化的文本。
- 转录时按「最新一段」优先：取主面板最靠下的完整回复块，附带紧邻的文件变更与报错，忽略侧栏菜单与历史会话标题。

## 文本可读性实测结论

| 通道 | Grok Build | ChatGPT | 原生控件应用 |
| --- | --- | --- | --- |
| `get_app_state` 的 `ax_text` | 仅 AXGroup / AXWebArea 骨架，唯一静态文本如 `Keep your local and cloud agents together` | 仅骨架，无对话正文 | 通常可读到 AXStaticText |
| `windows[].summary` | 常为空数组 | 常为空数组 | 常有短文本 |
| 窗口截图 + 图像读取 | **可读到完整输出** | **可读到完整输出** | 可读 |
| `get_next_action` 的 `note` | 只返回动作建议与等待提示，**不提供屏幕转录** | 同左 | 同左 |

结论：Electron / WebArea 类 AI 应用**必须**走窗口截图 + 视觉转录；不要试图让 advisor 口述屏幕内容，也不要把 `ax_text` 骨架当作「应用没有输出」。

## 输入与发送要点

1. Electron / Chromium 应用：`type_text` 前必须由同一轮 `actions` 的 `click` 建立输入框焦点，否则字符被静默丢弃。
2. 中文与 emoji 可直接 `type_text`，无需剪贴板粘贴通道（该插件不存在剪贴板粘贴通道，也没有 `verified` 字段）。
3. 指令含换行时，提示 advisor 使用 `shift+return` 插入换行；`return` 会直接发送，导致指令被截断。
4. 用户原文一字不改，不做润色、不补前缀、不加引号。
5. 发送后取新状态确认：输入框清空 + 出现该指令 / 生成中状态，才算「已发送」。
6. `type_text` 的 `ok=true` 只表示事件已投递；必须结合 `effect` / `readback` 判断文本是否落地。

## 剪贴板降级通道

仅在窗口截图不可读或需要完整长文时使用，且**先取得用户同意**（会覆盖系统剪贴板）：

1. 通过 computer-use 强制循环让 advisor 在目标窗口执行 `cmd+a`、`cmd+c`。
2. `pbpaste | head -c 20000` 读取文本（限制长度，避免超大输出）。
3. 回报中注明「已临时使用系统剪贴板」。

后台按键可能因焦点预检返回 `effect=refused`；此时不要重复按键，回到循环让 advisor 改用点击控件。

## 已知坑

- `target_id` 代表整个 app，`window_id` 代表单个窗口，不可互相代入；切换窗口只给 `get_app_state` 传 `window_id`。
- `screencapture -l` 使用 `windows[].window_id`（CGWindowNumber），本机实测可直接截取单窗口；`-x` 关闭快门音并静默执行。全屏截图会带入其他应用内容，非必要不用。
- 连续两张 PNG 的字节哈希**不相等**（动态渲染 / 元数据），不能用 md5/shasum 判断画面稳定；用 `scripts/watch_window.py` 的像素差阈值。
- `~/Library/Application Support/cursor-computer-use/` 与 `~/Library/Application Support/grok-bot-computer-use/` 下的 `*-debug.log` 是 computer-use 插件自身日志，**不是应用输出**，不要当作对话内容读取。
- 权限：`list_apps` 顶层 `permission` 需 `all_granted=true`（实测环境为 true）。缺失时 `get_app_state` 会直接报错而不是返回黑图。
