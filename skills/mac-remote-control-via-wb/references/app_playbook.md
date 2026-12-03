# macOS 应用操作手册

本文件记录 macOS + `workbuddy-computer-use` 环境下的常见应用特征与实测坑，供定位窗口与操作应用前参考。所有 `target_id` 与 `window_id` 均为**运行时值**，必须从实时 `list_apps` / `get_app_state` 获取，绝不写死。

## 1. 常见应用名映射

| 用户说法 | `app_name`（`list_apps`） | `bundle_id` | 窗口标题特征 | 输入框提示特征 | 发送键 |
| --- | --- | --- | --- | --- | --- |
| Cursor / Grok Build | `Grok Build` / `Cursor` | `com.todesktop.230313mzl4w4u92` | `Grok Build …` 或工程/会话名 | `Send follow-up` / `Prompt` / `Ask anything` | Return |
| ChatGPT / Codex 桌面端 | `ChatGPT` / `Codex` | `com.openai.codex`, `com.openai.chat` | 当前会话标题 | `和 Codex 一起工作` / `Ask anything` / `Message` | Return |
| OpenCode | `OpenCode` | `ai.opencode.desktop` | `<会话名> · OpenCode` | 底部输入区（`提示词`） | Return |
| Grok Bot | `Grok Bot` | `com.anysphere.sand` | 会话窗口标题 | 底部输入框 | Return |
| DeepSeek Harness | `DeepSeek Harness` | `com.deepseek.dsh` | `DeepSeek Harness` | 底部输入框 | Return |
| Claude 桌面端 | `Claude` | `com.anthropic.claudefordesktop` | 会话标题 | 底部输入框 | Return |
| Google Chrome / 网页版 AI | `Google Chrome` | `com.google.Chrome` | 当前标签页标题 | 网页输入框 | Return |
| 微信 / 企业微信 / 飞书 | `微信` / `企业微信` / `飞书` | `com.tencent.xinWeChat` / `com.tencent.WeWorkMac` / `com.bytedance.macos.feishu` | 应用名或独立聊天窗 | 聊天输入框（**外发前必须手机确认**） | Return |

要点：
- 部分环境下 Cursor 客户端在 `list_apps` 中显示为 `Grok Build`（同一 `bundle_id`: `com.todesktop.230313mzl4w4u92`）；而 `Grok Bot`（`com.anysphere.sand`）是**另一个独立应用**，切勿混淆。
- 若存在多个同名或近似目标，优先按 `list_apps` 的 `app_name` 与 `windows[].title` 消歧；仍有歧义时先回报候选名让用户确认，不猜测。

## 2. 输出区域与状态识别

- **Grok Build (Cursor)**：中部主面板为对话与执行流（含 `Worked for …`、阶段结论、交付路径、命令输出）；下方常见文件变更摘要块（`N files changed` 与文件名 `+行数`）及 `Review` 按钮；底部是输入框与模型选择。
- **ChatGPT / Codex**：左侧项目与历史会话栏，中部对话流（含 `用时 …` / `Thought for …` 耗时按钮），右侧可能有输出/来源侧栏，底部是输入框。
- **OpenCode**：顶部标签与会话标题，中部对话与工具调用折叠块，底部输入框和 `停止` 按钮。
- **生成中判定**：优先看是否存在可点击的 `Stop` / `停止` / `Cancel` 按钮、旋转指示器、进度条，或通过 `watch_window.py` 检测画面是否在持续变化。
- **转录范围**：聚焦主面板最靠下的最新完整回复、报错堆栈、关键数字与文件变更；忽略左侧导航栏和无关历史标题。

## 3. 文本可读性通道对比

| 通道 | Electron / WebArea 应用（Grok Build / ChatGPT / OpenCode / Chrome） | 原生控件应用（Finder / Terminal / 系统设置） |
| --- | --- | --- |
| `get_app_state` 的 `ax_text` | 仅返回 `AXGroup` / `AXWebArea` 骨架，**不含对话正文** | 通常可直接读取 `AXStaticText` |
| `windows[].summary` | 常为空数组 | 常含短摘要文本 |
| `watch_window.py` 单窗口无阴影截图 + 视觉转录 | **主通道**：完整看到回复、状态按钮、图表与报错 | 同样可用 |
| `watch_window.py --ocr`（Apple Vision） | **精确校对补充**：无损核对小字代码、长路径、表格数字，不触碰剪贴板 | 同样可用 |
| `get_next_action` 的 `note` | 仅返回动作建议与等待提示，**不负责屏幕文本转录** | 同左 |

结论：Electron / WebArea 应用一律以「单窗口无阴影截图 + 视觉转录」为主，小字/长路径可叠加 `--ocr` 精确校对；不要把 `ax_text` 骨架当成“应用无输出”。

## 4. 输入与发送要点

1. **焦点建立**：Electron / Chromium 应用在 `type_text` 前，必须由同一轮 `actions` 中的 `click` 或 `coordinate` 参数建立输入焦点，否则字符会被静默丢弃。
2. **直输中文与 emoji**：`workbuddy-computer-use`（`input-receipt-v2`）通过纯后台 Unicode 事件输入，中文与 emoji 可直接 `type_text`；该插件**不存在剪贴板粘贴通道，也没有 `verified` 字段**。
3. **多行文本**：在 `instruction` 中明确提示 advisor 用 `shift+return` 换行、仅在末尾用 `return` 发送，避免提前触发提交。
4. **原文保真**：用户指令一字不改，不做润色、不加引号或额外前缀。
5. **回执解读**：`type_text` 的 `ok=true` 只代表事件已投递；需结合 `effect`（`confirmed` / `failed` / `unverifiable`）与 `readback` 判断是否落地。若出现 `partial_input` / `wrong_target`（输入域冻结），先调用 `get_app_state` 解冻并只补缺失字符，绝不整串重发。
6. **发送后确认**：在 advisor 返回 `done` 退出循环后，通过步骤 5 的只读 `watch_window.py` 截图核验输入框已清空且出现新指令或生成中状态，**不要**在 `done` 后违背循环规则再调 `get_app_state`。

## 5. 剪贴板降级通道（最后手段）

仅在单窗口截图与 `--ocr` 均无法读清，或需要超出单屏视口的超长完整原文时使用，且**必须先在手机端征得用户明确同意**（会覆盖本机系统剪贴板）：

1. 通过 computer-use 强制循环让 advisor 在目标应用内点击正文区域并执行 `cmd+a`、`cmd+c`。
2. `pbpaste | head -c 20000` 读取文本并控制回传长度。
3. 在回报备注中明确注明「已临时使用系统剪贴板」。

注意：后台 `press_key` 若焦点预检未通过，可能返回 `effect=refused`（`nothing_sent=true`）；此时不要重复按键，回到循环提示 advisor 改用点击界面上的「复制」按钮。

## 6. 已知坑

- **`target_id` ≠ `window_id`**：前者标识整个应用，后者标识单个窗口，绝不可混用。
- **单窗口去阴影截图**：`screencapture -x -o -l <window_id>` 使用 `windows[].window_id`（`CGWindowNumber`），`-x` 静音、`-o` 去除窗口阴影边，可后台直接截取，不抢焦点；非必要绝不截全屏。
- **禁止用文件哈希判稳**：连续两张 PNG 即使画面静止，文件字节哈希也常因元数据/抗锯齿不同而不一致，必须用 `watch_window.py` 的灰度像素差阈值。
- **区分插件日志与应用输出**：`~/Library/Application Support/*-computer-use/` 下的 `*-debug.log` 是插件自身调试日志，**不是目标应用的对话输出**。
- **权限与更新重签**：`list_apps` 需 `permission.all_granted=true`；应用自动更新重启后若权限异常，需在系统设置中将辅助功能与屏幕录制开关先关再开以刷新 macOS TCC 信任。
