---
name: mac-remote-control-via-wb
description: Remotely inspect and control almost any macOS desktop app with a visible window — AI chat apps (Cursor / Grok Build, ChatGPT / Codex, OpenCode), browsers (Safari / Chrome / Firefox / Arc), terminals (Terminal / iTerm2 / Warp), editors and IDEs, Finder, Mail, Notes, System Settings, IM (WeChat / WeCom / Feishu) and other native or Electron apps — from a mobile WorkBuddy remote session, with a sub-second local read path, single-window capture, OCR and stability polling. Use when the user asks to check an app's live output or status, read a terminal or browser window, type and run instructions in an app, click through a GUI flow, or wait until output settles and report concise plain-text results back to the phone (e.g. 「看看 Grok Build 最新输出」「看 grok」「终端跑完没有」「发 cursor：重构这个函数」「把这段话发给 ChatGPT 执行」「在浏览器里打开 X」「远程控制本机 / Mac Remote Control via WB」). Not for pure local file, shell, or web-search tasks that need no GUI.
agent_created: true
version: 1.3.0
---

# Mac Remote Control via WB：手机远程操控本机 macOS 应用

## 目标

把手机端 WorkBuddy 远程会话里的一句话，变成对本机**任意带可见窗口的 macOS 应用**的后台操作，并用**手机上一屏能读完的文字**回传结果。三条体验标准按优先级排列：

1. **快**：只读查询 5 秒内回复；发送指令 15 秒内确认已发出；需要等待的任务 90 秒内必有回复（未完成就回报进度，不让用户干等）。
2. **准**：回报内容来自本次实时采样，状态按应用类型的真实完成信号判定；读不到就直说，绝不编造。
3. **省事**：少追问、少确认、短指令可用；不确定目标时按会话上下文推断，只有真正有歧义时才问。

通信通道由 WorkBuddy 远程控制提供，本技能只定义会话内的执行协议；GUI 执行引擎是 `workbuddy-computer-use`（后台投递，不抢前台焦点、不移动真实光标）。

## 耗时基线（本机实测，决定了下面的路径选择）

| 操作 | 耗时 | 结论 |
| --- | --- | --- |
| `watch_window.py --app X --once`（本地解析窗口 + 截图 + 裁剪） | **约 0.45 s**（首次解析约 0.6 s，之后命中缓存） | 只读首选 |
| 追加 `--ocr`（Apple Vision） | +0.5–0.7 s | 便宜，需要精确文本时直接加 |
| `list_apps` | 约 1.8–2.2 s | 只读路径不调用 |
| `get_app_state` | 约 2.2–2.9 s | 仅在需要动作前调用 |
| `get_next_action`（advisor 一轮） | 约 1.2 s | 尽量一轮完成多个动作 |

因此：**读走本地快速路径，写才进 computer-use 循环，且要压缩循环轮数。**

## 第 0 步 · 解析指令（零工具调用）

### 短指令速记

手机打字不便，以下写法与完整句等价：

| 速记 | 含义 |
| --- | --- |
| `看 <应用>` / `<应用> 怎么样了` | READ：读取该应用最新输出 |
| `等 <应用>` / `<应用> 跑完告诉我` | READ+WAIT：等待输出稳定后回报 |
| `发 <应用>：<内容>` / `<应用>：<内容>` | SEND：把冒号后的原文输入并提交 |
| `发等 <应用>：<内容>` | SEND+WAIT：发送并等结果 |
| `终端：<命令>` | 在终端窗口执行命令 |
| `开 <应用或网址>` | CONTROL：打开应用或网页 |
| `列窗口` | 列出当前可操作的窗口 |
| `继续等` / `再看看` | 对上一个目标重新采样 |

### 目标推断（减少追问）

按以下顺序确定目标，**命中即用，不再询问**：

1. 指令中明确的应用名、别名或窗口标题片段（别名见 [references/app_playbook.md](references/app_playbook.md)，如「cursor」「grok」→ `Grok Build`）。
2. 指令未点名时，沿用本会话**上一次操作的目标**（「跑完了吗」「继续等」「再发一句」）。
3. 会话中没有先例时，取 `watch_window.py --list` 中最前面的 AI 客户端或终端窗口，并在回报首行写明「默认读取了 X」。
4. 只有存在多个同等可能的候选、且选错会造成写操作时，才列出候选让用户回复编号选择。

### 意图路由

| 意图 | 路径 | 用时预算 |
| --- | --- | --- |
| READ | 快速读取 → 回传 | ≤ 5 s |
| READ+WAIT | 快速读取 → 稳定轮询 → 回传 | ≤ 90 s |
| SEND | 安全预检 → 一轮式发送 → 快速确认 → 回传 | ≤ 15 s |
| SEND+WAIT | SEND → 稳定轮询 → 回传 | ≤ 90 s |
| CONTROL | 安全预检 → computer-use 循环 → 回传 | 视步骤数 |
| MONITOR | 创建 automation 定时检查，本轮只回复已设置 | ≤ 10 s |

## 快速读取路径（READ，默认路径）

一条命令完成窗口解析、截图、裁剪，**不调用 `list_apps` / `get_app_state`**：

```bash
python3 scripts/watch_window.py --app "<应用名>" --once --crop bottom --max-width 1400
```

- `--crop bottom` 只保留窗口下 60%（对话与日志的最新内容所在），`--max-width 1400` 缩小图片；实测文字仍清晰，转录成本约降 40%。读侧栏、表单或页面顶部时改用 `--crop full`。
- 需要精确字符串（代码、路径、数字、报错原文）时追加 `--ocr`，结果中的 `ocr_text` 可直接引用。OCR 始终在**原分辨率裁剪图**上运行（`ocr_source_px` 可核对），`--max-width` 只缩小给视觉转录的图片，不会降低 OCR 精度。
- OCR 与视觉转录冲突时：专有名词、代码、路径、数字以 OCR 为准；断行、排版与上下文含义以视觉转录为准；关键结论两者都不确定时在回报中标注「原文待核对」。
- 返回 `status=error` 且提示无匹配窗口时：先 `watch_window.py --list` 看候选；应用确实未开启时，再走 computer-use 的 `open_app`。
- 已知 `window_id` 时直接传数字，省去解析。
- `--app` 的解析结果缓存在临时目录（`wb_remote_windows.json`），重复读取同一应用时跳过 Quartz 枚举；进程退出或窗口号失效会自动重建，无需手动清理。

按应用类型优先使用更精确的通道（详见 [references/app_adapters.md](references/app_adapters.md)）：

| 类型 | 首选 | 说明 |
| --- | --- | --- |
| terminal | `bash scripts/terminal_buffer.sh` | 文本全量、含屏幕外历史；不可用时回退截图 + `--ocr` |
| browser | `workbuddy-browser-use` 读 DOM | 可读非当前标签页与完整正文 |
| ai-chat / im / 其他 | 快速读取路径 | 读裁剪截图判断状态，必要时加 `--ocr` 取原文 |
| native | 快速读取路径 + 需要时 `get_app_state` 的 `ax_text` | 原生控件的 AX 文本最准确 |

## 发送路径（SEND，压缩为一轮）

1. **安全预检**：按下方「确认策略」判断；普通指令直接执行，不额外确认。
2. **取状态**：直接用应用名调 `get_app_state(target_id="<应用名>")`，跳过 `list_apps`（应用名会被自动解析，未运行则后台启动）。
3. **一轮式指令**：首次 `get_next_action`（不传旧 `task_id`）使用以下模板，让 advisor 在**同一轮**返回「点击输入框 → 输入 → 提交」：
   ```text
   在 {app_name} 窗口中：点击消息输入框，原样输入下面的内容，然后按回车提交。不改写文字，不点击其他按钮。
   内容：
   {用户原文}
   ```
   多行内容改为「用 shift+return 换行、最后按 return 提交」。
4. **原样执行** advisor 返回的 `actions`，遇错即停；advisor 终态（`done` / `failed` / `call_user`）后不再调用 `get_app_state`。
5. **快速确认**：`watch_window.py <window_id> --preset fast --crop bottom --max-width 1400`，确认新消息出现或已进入生成状态；未出现则回报「发送未确认」，不声称已执行。

终端发送同理；但如果用户只是想要命令结果、并不关心那个窗口，直接用本机 shell 执行更快更可靠，并在回报中说明。

## 等待路径（*+WAIT）

| 类型 | 命令 | 完成信号 |
| --- | --- | --- |
| terminal | `bash scripts/terminal_buffer.sh --wait --require-prompt --timeout 80` | 缓冲区文本不再变化且末行为 shell 提示符 |
| ai-chat / 其他 | `python3 scripts/watch_window.py <wid> --preset normal --crop bottom --max-width 1400` | 画面稳定，且截图中 `Stop` / `停止` 已消失 |
| 长任务（构建、批量测试） | `--preset long` | 同上 |

- 预设 `normal` 采用递增间隔（3 s 起，×1.45 增长，总预算 75 s），短回复很快返回，长回复不会频繁截图。
- 返回 `timeout` 不是失败：转录最后一帧，标注「仍在进行」，并在回报末尾给出「回复『继续等』再看一次」或「需要我每 N 分钟检查一次吗」。
- **画面稳定不等于完成**：AI 客户端出现「等待确认 / 需要批准」类提示时，状态应报「等待你的确认」，而非「已完成」。

## 确认策略

| 级别 | 范围 | 处理 |
| --- | --- | --- |
| 直接执行 | 一切只读；向 AI 客户端发送用户给出的原文；打开应用或网页；在终端执行只读命令（`ls`、`git status`、`tail` 等） | 不确认，直接做 |
| 先确认再执行 | 删除数据；外发私聊或邮件；修改设置；导出分享文件；覆盖剪贴板；终端中删除 / `sudo` / 对外写入（`git push`、部署、`curl \| sh`）；修改磁盘文档 | 一句话说明将做什么，用户回复「确认 / 好 / 1」即执行 |
| 拒绝 | 支付转账交易；改密码与账号绑定；游戏代打；在公开或群聊渠道代发 | 简短拒绝，不寻找替代路径 |

遇 `APP_BLOCKED`：立即停止，不重试、不换网页版或同类应用，按返回体 `reply_template` 自然回复，不提及内部错误码。

## 手机端回报格式

**首行就是结论**，手机通知栏与锁屏预览只显示开头：

```text
{状态词} · {应用} · {一句话结论}

{最新输出要点：3–8 行，原文引用关键数字、路径、报错}

{可选：下一步提示，例如「回复『继续等』再看一次」}
```

- 状态词固定为：`已完成` / `进行中` / `已发送` / `等待你的确认` / `报错` / `发送未确认` / `已锁屏` / `读不到`。
- **默认 8 行以内**；用户说「详细」「全文」时再给完整转录，长内容保留最新一段与全部报错，中间标注省略字数。
- 重复查询同一目标时，优先写「相较上次：新增 …」，不要整段重复已经报过的内容。
- 报错、命令、路径、数字原样保留；凭据（token、密码、Cookie）一律以 `[已脱敏]` 代替。
- 不写内部过程（调用了什么工具、截了几张图）；采样时间与轮数只在用户追问或状态为「进行中」时附上。

示例：

```text
已完成 · Grok Build · 7 个文件已修改，压测脚本全部就绪

最新回复：如需继续打包 .tar + .tar.sha256 分发归档，直接说即可。
变更：bench_prod_concurrency.py +287，run_p3_concurrency_arm.sh +111，另 5 个文件
状态：Finished 6 background tasks
```

## 质量底线

1. 每次回报都基于本轮实时采样，禁止复述上一轮结果冒充最新状态。
2. 状态按应用类型的完成信号判定（见 app_adapters），不只看画面是否静止。
3. 读不到就报「读不到」并给出原因（锁屏、窗口关闭、权限缺失），绝不编造输出。
4. 写操作必须有发送后确认；未确认就报「发送未确认」。
5. 只截目标单窗口，不截全屏；临时截图由脚本自动清理。

## computer-use 硬规则（只在写操作时适用）

- 循环顺序固定：`get_app_state` → `get_next_action` → 原样按序执行 `actions` → 回到 `get_app_state`；不自行猜坐标、不跳过 advisor、不改写 advisor 的参数。
- `task_id` 只在一条用户指令的多步循环内复用；新指令、换应用、上一任务终态或放弃时，不传 `task_id` 新建会话。
- `type_text` 前由同一轮的 `click` 建立焦点（Electron 应用尤其必要）；返回 `effect=failed` / `unverifiable` 时只补缺失字符，绝不整串重发。
- 动作工具（`click` / `scroll` / `type_text` 等）必须传**数字** `target_id`；传应用名会报 `background mode requires valid 'pid' field`。
- MCP 返回类型不固定：`get_app_state` 可能返回对象、`get_next_action` 可能返回 JSON 字符串，统一按 `typeof v === "string" ? JSON.parse(v) : v` 处理，否则字段全为 `undefined`。
- `direction="down"` 是把内容**往上翻**（露出更早内容）；要露出最新输出用 `"up"`。详见 app_playbook 第 5.5 节。

## 故障速查

| 现象 | 处理 | 回报 |
| --- | --- | --- |
| `screen_locked` | 停止一切操作 | 「已锁屏 · 请先在本机解锁」 |
| `--app` 找不到窗口 | `--list` 查候选；应用未开启则 `open_app` | 有候选时列出编号让用户选 |
| 权限缺失 | 引导一次授权，远程场景不反复重试 | 「需在本机授予辅助功能 + 屏幕录制权限」 |
| `ocr_unavailable` | 截图仍有效，改用视觉转录 | 正常回报 |
| `terminal_buffer.sh` 不可用 | 回退截图 + `--ocr` | 必要时说明「仅能读取可见部分」 |
| `high_risk_text` 拦截 | 停止，不改写命令绕过 | 说明被安全机制拦截 |

完整降级矩阵与参数说明见 [references/remote_protocol.md](references/remote_protocol.md)。

## 资源

- `scripts/watch_window.py`：`--list` / `--app` 本地窗口解析，`--once` 单帧，`--preset fast|normal|long|monitor` 稳定轮询，`--crop` / `--max-width` 降低转录成本，`--ocr` 精确文本，输出含 `timings_ms`。
- `scripts/terminal_buffer.sh`：终端缓冲区读取，`--wait --require-prompt` 做文本级完成判定。
- [references/app_adapters.md](references/app_adapters.md)：六类应用的识别信号、读取与输入通道、完成判定。
- [references/app_playbook.md](references/app_playbook.md)：具体应用的别名、Bundle ID 与实测坑。
- [references/remote_protocol.md](references/remote_protocol.md)：完整降级矩阵、轮询参数与多轮会话规则。
