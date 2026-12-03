# macOS 应用操作手册

本文件记录 macOS + `workbuddy-computer-use` 环境下的常见应用特征与实测坑，供定位窗口与操作应用前参考。所有 `target_id` 与 `window_id` 均为**运行时值**，必须实时获取，绝不写死。

定位窗口的优先顺序：`watch_window.py --app "<名称>"`（本地解析并缓存映射，约 0.45 s 完成解析 + 截图）→ `watch_window.py --list` → `list_apps`（仅在需要动作前需要 `target_id` 时调用）。

**本文件只记录具体应用的实测差异与别名**；通用的类型判定、读取通道、输入方式与完成判定以 [app_adapters.md](app_adapters.md) 为准。未列出的应用按适配层归类处理，无需先在此登记，也不要因「不在表里」而判定为不支持。

## 0. 口语别名速查（手机端常见输入）

| 用户可能说 | 解析为 `--app` 参数 | 备注 |
| --- | --- | --- |
| cursor、grok、grok build | `Grok Build` | 同一 todesktop 壳；`list_apps` 中通常没有独立 `Cursor` 窗口 |
| chatgpt、gpt、codex | `ChatGPT` | bundle `com.openai.codex` |
| opencode、oc | `OpenCode` | — |
| 终端、命令行、shell、terminal | `Terminal` | 优先 `terminal_buffer.sh` 读取 |
| 浏览器、chrome、网页 | `Google Chrome` / `Safari` | 优先 browser-use 读 DOM |
| 微信、企微、飞书 | `微信` / `企业微信` / `飞书` | 外发前必须确认 |

`--app` 支持大小写不敏感的应用名片段，匹配不到应用名时会再匹配窗口标题。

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
| Safari / Firefox / Arc / Edge | `Safari` / `Firefox` / `Arc` / `Microsoft Edge` | `com.apple.Safari` / `org.mozilla.firefox` / `company.thebrowser.Browser` / `com.microsoft.edgemac` | 当前标签页标题 | 优先 browser-use 读 DOM / 填表 | — |
| Terminal / iTerm2 / Warp | `Terminal` / `iTerm2` / `Warp` | `com.apple.Terminal` / `com.googlecode.iterm2` / `dev.warp.Warp-Stable` | shell 名 / 主机名 / 当前目录 | 命令行（优先 `terminal_buffer.sh` 读缓冲区） | Return |
| 未列出的其他应用 | 以 `list_apps` 实时返回为准 | — | — | 按 [app_adapters.md](app_adapters.md) 归类，默认 `native` | — |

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

## 5.5 computer-use 调用实测缺陷（2026-12-03，Claude 实机验证）

以下三条都会导致「看起来执行了、实际没生效」，必须先按此处理：

1. **背景模式必须用数字窗口号**：`scroll` / `click` 等动作传应用名（如 `target_id="Claude"`）会返回 `invalidArgument: background mode requires valid 'pid' field`。动作工具一律传 `list_apps` / `get_app_state` 返回的**数字** `target_id`；应用名只适合 `get_app_state` 的首轮解析。
2. **返回类型不固定**：同一次会话里，`get_app_state` 可能返回对象，`get_next_action` 可能返回 JSON 字符串。统一用 `typeof v === "string" ? JSON.parse(v) : v` 处理，否则字段全为 `undefined`，会误判成「没有动作」。
3. **滚动方向与直觉相反**：`direction="down"`（`wire_pixels=-1000`）实际是把内容**往上翻、露出更早的内容**（等同于 PageUp）。要露出最新输出或翻到输入框，用 `direction="up"`。判断依据是执行后画面里出现的是更早还是更晚的内容，不要只看动作是否 `ok=true`。

另：单次滚动后画面灰度差异可能高达 200+（整屏换页），远大于判稳阈值 2.0；不要把这种大差异当作渲染异常，直接看截图确认内容位置即可。

## 5.6 OCR 精度：先 OCR、后缩放

早期版本先把截图缩到 1400px 再 OCR，Retina 原图 5120px 被压到不足 1/3，小号中英文笔画糊掉，出现「Claude → Glsude」「同版本 → 网版本」「小螃蟹 → 小努盤」等误识。

同一张 Claude 窗口裁剪图的对照（10 个参考词）：

| 管线 | 命中 | OCR 耗时 |
| --- | --- | --- |
| 缩到 1400px 后 OCR（旧） | 3/10 | 约 0.7 s |
| 原分辨率裁剪后 OCR（新） | **10/10** | 约 0.5–0.9 s |

现行做法：OCR 在原分辨率裁剪图上运行，并通过 `setCustomWords_` 注入应用名与常见术语（Claude、Grok Build、worktree 等）；缩放只作用于交给视觉转录的图片。自定义词在本次样本上未带来额外提升，作用是降低专有名词在更小字号或低对比度界面上的漂移风险。

## 6. 已知坑


- **`target_id` ≠ `window_id`**：前者标识整个应用，后者标识单个窗口，绝不可混用。
- **单窗口去阴影截图**：`screencapture -x -o -l <window_id>` 使用 `windows[].window_id`（`CGWindowNumber`），`-x` 静音、`-o` 去除窗口阴影边，可后台直接截取，不抢焦点；非必要绝不截全屏。
- **禁止用文件哈希判稳**：连续两张 PNG 即使画面静止，文件字节哈希也常因元数据/抗锯齿不同而不一致，必须用 `watch_window.py` 的灰度像素差阈值。
- **区分插件日志与应用输出**：`~/Library/Application Support/*-computer-use/` 下的 `*-debug.log` 是插件自身调试日志，**不是目标应用的对话输出**。
- **权限与更新重签**：`list_apps` 需 `permission.all_granted=true`；应用自动更新重启后若权限异常，需在系统设置中将辅助功能与屏幕录制开关先关再开以刷新 macOS TCC 信任。
- **OCR 与解释器（实测）**：默认 `python3` 未安装 PyObjC（无 `Quartz` / `Vision`），而 `/usr/bin/python3` 自带；`watch_window.py --ocr` 会自动重 exec 到系统解释器，仍不可用时返回 `ocr_status=ocr_unavailable` 且保留截图结果，**不会因此判定读取失败**。
- **frontmatter 写法**：`description` 必须写成单行；YAML 折叠写法 `>-` 会导致 skill 结构校验报「Description cannot contain angle brackets」。
- **终端缓冲区**：本机无 tmux，Terminal 进程可在无窗口状态下运行，此时 `terminal_buffer.sh` 返回 `no_window`，应回退截图 + OCR。