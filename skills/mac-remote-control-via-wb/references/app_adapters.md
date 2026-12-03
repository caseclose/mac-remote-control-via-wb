# 应用适配层：按类型而不是按应用名操作

本文件是通用化的核心。任何带可见窗口的应用先归入六类之一，再套用对应策略；**归不进任何一类时按 `native` 处理**（通用 GUI + 截图转录），不要因为「不在清单里」就放弃或乱试。

判定只依据运行时可观察特征，不依赖应用名气。

**读取优先级（省时）**：本地解析窗口并截图（约 0.45 s）优于任何 MCP 调用；只有 `terminal` 与 `browser` 有更精确的专用通道时先走专用通道；`get_app_state` 留给需要动作或多窗口歧义的场景。

## 类型判定总表

| 类型 | 识别信号（满足其一即可） | 首选读取通道 | 首选输入通道 |
| --- | --- | --- | --- |
| `browser` | bundle_id 为 `com.apple.Safari` / `com.google.Chrome` / `org.mozilla.firefox` / `company.thebrowser.Browser`(Arc) / `com.microsoft.edgemac` / `com.brave.Browser`；窗口标题为网页标题且带标签页 | `workbuddy-browser-use` 读 DOM | browser-use 导航/填表，GUI 兜底 |
| `terminal` | app_name ∈ `Terminal` / `iTerm2` / `Warp` / `Alacritty` / `kitty` / `Hyper`；或窗口标题含 shell 名、主机名、`— bash/zsh`，内容为等宽字符 | `terminal_buffer.sh` 读缓冲区 | computer-use 输入 + Return |
| `ai-chat` | 已知 AI 客户端（Grok Build / Cursor、ChatGPT / Codex、OpenCode、Claude、DeepSeek 等）；或 `AXWebArea` + 对话输入框 + `Stop` 按钮 | 单窗口截图 + 视觉转录 | computer-use 强制循环 |
| `native` | `ax_text` 含丰富 `AXStaticText` / `AXButton` / `AXMenu` / `AXTable` 等原生控件（Finder、系统设置、备忘录、邮件、预览、Xcode、日历） | `ax_text` + 截图核对 | computer-use 强制循环 |
| `document` | `get_app_state` 的 `windows[].document` 非空（Pages / Word / Excel / PDF / 代码文件）；或窗口标题含文件扩展名 | 源文件读取（仅要内容时） | computer-use；**改文件前需确认** |
| `im` | 微信 / 企业微信 / 飞书 / Slack / QQ / 钉钉；含会话列表与聊天输入框 | 截图 + 视觉转录 | computer-use；**外发前必须确认** |

判定顺序建议：先 `browser` 与 `terminal`（有专用通道，收益最大），再 `document` 与 `native`（有结构化文本），最后 `ai-chat` 与 `im`（通用 GUI）。

## browser

- **读取**：优先 `workbuddy-browser-use` 的标签页列表、DOM 文本与页面截图；可直接拿到正文、链接、表单与加载状态，比 GUI 截图精确且不受视口限制。只在读取浏览器原生界面（下载窗口、权限弹窗、扩展页面、打印预览）时用 `watch_window.py`。
- **输入与执行**：导航、填表、点击一律优先 browser-use；浏览器原生对话框（如「允许通知」「打开方式」）才走 computer-use 强制循环。
- **完成判定**：页面加载完成 / 目标元素出现；流式网页（AI 网页版）再用画面稳定轮询。
- **坑**：浏览器有多个标签页时，GUI 只能看到当前标签页，先用 browser-use 选中目标标签页；不要把「浏览器应用」与「浏览器里某个网页」混为一谈；涉及登录态、支付、发布的页面遵守三级确认策略。

## terminal

- **读取**：`bash scripts/terminal_buffer.sh --app <Terminal|iTerm2|tmux>` 直接拿滚动缓冲区文本，**包含屏幕外的历史输出**，适合长日志、构建输出、报错堆栈。脚本输出 JSON：`status`（`ok` / `stable` / `timeout` / `no_window` / `unsupported` / `error`）、`backend`、`text`、`truncated`、`rounds`、`prompt_detected`。
- **等待**：加 `--wait --require-prompt --timeout 80`，脚本在文本级判稳并要求末行为 shell 提示符，比截图判稳更快更准；提示符识别只看最后一个非空行，`Building... 45%` 之类的进度输出不会被误判。
  - 前提：Terminal / iTerm2 的 AppleScript 后端要求应用**有打开的窗口**，并可能需要一次「自动化」授权；tmux 后端要求已安装且有运行中的会话。本机实测覆盖了无 tmux、无窗口等降级分支，缓冲区成功读取路径需在有窗口的环境自检。
  - 缓冲区不可用（无窗口、未授权、无 tmux 会话）时回退 `watch_window.py --once --ocr`，终端等宽小字用 OCR 校对效果通常较好。
- **输入与执行**：把命令作为一行输入后按 `return`；多行命令提示 advisor 用 `shift+return` 或逐行发送，避免被 shell 提前执行。
- **完成判定**：shell 提示符（`$` / `%` / `❯` / `#`）重新出现，或缓冲区不再增长；长任务可多次读取缓冲区对比末尾。
- **安全**：删除、提权（`sudo`）、对外写入（`curl | sh`、`git push`、部署）、修改系统配置的命令一律先在手机端确认；命中 `high_risk_text` 拦截时停止并如实回报，**不要改写命令绕过拦截**。
- **边界**：用户只想执行一条命令、并不关心那个窗口时，直接用本机 shell 更可靠，并在回报里说明；GUI 终端通道用于「必须看到或接管那个正在运行的会话」。

## ai-chat

- **读取**：Electron / WebArea 应用的 `ax_text` 只有骨架节点，**不含对话正文**，必须用单窗口截图 + 视觉转录；小字代码与长路径叠加 `--ocr`。
- **输入与执行**：computer-use 强制循环，`type_text` 前先由同一轮 `click` 建立输入框焦点；多行用 `shift+return`，末尾 `return` 发送，原文不改写。
- **完成判定**：`Stop` / `停止` 按钮消失、出现耗时或结束语，且画面稳定。
- **坑**：`get_next_action` 的 `note` 只给动作建议与等待提示，不负责屏幕转录；发送后在 advisor 终态退出循环，用只读截图核验，不得再取状态。

## native

- **读取**：`ax_text` 通常直接包含 `AXStaticText` 与控件值，最精确；配合截图核对布局与图表。
- **输入与执行**：computer-use 强制循环；菜单项可通过 AXPress 在后台触发，优先于坐标点击；`click` 被 clamp 或后台 `press_key` 返回 `effect=refused` 时，让 advisor 改用界面控件而不是重复按键。
- **完成判定**：目标状态变化出现且画面稳定；保存类操作要核验真实结果（读文件或控件值），不能只看「已存储」之类窗口标题。
- **坑**：系统设置、钥匙串、隐私权限等界面涉及核心账号与安全设置，按三级确认策略处理，多数应拒绝或要求确认。

## document

- **读取**：只要内容时优先读取 `windows[].document` 指向的源文件（文本、表格、PDF 各有更合适的读取方式），比截图完整且不受分页限制。
- **输入与执行**：编辑、保存、导出都属于写操作，**修改磁盘文件前需手机端确认**；保存后必须独立核验文件内容，不能用窗口标题或「已存储」当证据。
- **完成判定**：目标内容已写入且画面稳定；导出类任务核验产物文件是否存在与可读。
- **坑**：表格应用里的名称框不是文本输入目标；`type_text` 的 `effect` / `readback` 必须一起读，`ok=true` 不代表文字落地。

## im

- **读取**：截图 + 视觉转录；多窗口（独立聊天窗）按 `windows[].title` 文字选定。
- **输入与执行**：**任何外发（私聊、群聊、邮件）都必须先在手机端明确确认**；公开或群渠道代为发帖、评论、回复属于禁止项，直接拒绝。
- **完成判定**：消息出现在会话流中且画面稳定。
- **坑**：不要把「读到了聊天记录」当成「可以替用户回复」；回传内容注意他人隐私，必要时脱敏。

## 通用兜底与失败处理

- 无法判定类型：按 `native` 走「`ax_text` → 截图转录 → OCR → 剪贴板（需确认）」的通道链。
- 任一通道失败：回退到下一通道，不要在同一通道上反复重试。
- 全部失败：如实回报「界面文本当前不可读」与窗口标题、状态，**严禁编造输出**。
- 所有类型共享的前提：未锁屏、`permission.all_granted=true`、目标 `operable=true` 且未被系统禁止。
