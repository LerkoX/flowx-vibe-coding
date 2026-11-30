# pi-vibe-coding 节点改造实施说明（exec-2151 / 实施）

> 依据：`docs/plans/pi-node-ui-probe.md` + `docs/plans/pi-node-model-probe.md`（行号已逐条
> 以代码复核，两报告基本准确；唯一修正见下「对探查报告的修正」）。
> 需求 A（工具调用块弹窗化）/ B（实际模型显示）/ C（pi 错误回合判失败）/ D（放宽截断）
> 四项全部实现；`ui/node-widget.js` 已重建。

## 0. 对探查报告的修正（以代码 + pi 1.3.0 文档为准）

- **耗时字段不需要手工计时**：ui-probe §5.5 建议在 `tool_execution_start` 记 `t0`。
  实查 pi 文档 `json.md:107`：`tool_execution_end` 事件**自带 `durationMs`**（单调钟计时，
  工具未真正执行时缺失）。直接读事件字段即可，比手工 `time.time()` 差值更准。
- tool 结果的 `result` 是 `{content:[{type:"text",text}], details}` 对象（json.md:114），
  旧代码直接 `json.dumps` 把结构噪声算进截断预算——本次顺带提取纯文本（见 §D）。

## 1. 改动清单（带行号）

### nodes/pi-vibe-coding/main.py

| 位置 | 改动 |
|---|---|
| 模块 docstring（13-21 行） | 补充错误回合判失败、实际模型上报两条行为说明 |
| 常量区（67-71） | `OUT_CHARS` 400_000→**800_000**；新增 `MAX_TOOL_ARGS=1200`、`MAX_TOOL_TEXT=4000`（预算核算见 §3） |
| `tool_calls_of()`（~165） | assistant 工具 chips 的 args 截断 300→MAX_TOOL_ARGS |
| **`tool_result_text()`（175-190，新增）** | tool_execution_end 的 result 提取可读文本：content 文本块拼接，无文本块回退整体 JSON dump |
| **`pi_error_of()`（192-199，新增）** | 错误回合判定：`stopReason=='error'` 或 `errorMessage` 非空 → 返回错误摘要（截 500 字符） |
| `State.__init__`（~205-216） | 新增 `model_actual` / `model_name` / `pi_errors`（错误摘要→次数，去重累计） |
| `State.add()`（228-254） | 新增 `duration` 参数 → `entry["durationMs"]`；args 截断 300→MAX_TOOL_ARGS |
| `State.add_tool_call()`（~256） | args 截断 300→MAX_TOOL_ARGS |
| **`note_pi_error()` / `pi_error_summary()`（265-274，新增）** | 同类错误合并计数（多轮 429 只报一次汇总）+ 汇总串（`msg ×n`） |
| `State.snapshot()`（315-316） | 新增 `model_actual` / `model_name` 字段（保留 `model` 参数原值字段，向后兼容） |
| **`maybe_auto_finish()`（462-477）** | settle 时若 `pi_errors` 非空 → `state.error="pi 回合失败: <汇总>"` + log_error，**不再置 finished**；无错误路径不变 |
| `handle_event` get_state 分支（487-497） | 解析 `data.model`（完整 Model 对象）→ `model_actual="provider/id"`、`model_name`；日志附模型 |
| `handle_event` tool_execution_start（~519-523） | args 截断 300→MAX_TOOL_ARGS |
| `handle_event` tool_execution_end（525-536） | 读事件自带 `durationMs` 传入 `state.add`；预览走 `tool_result_text` + MAX_TOOL_TEXT（500→4000） |
| `handle_event` message_end assistant（549-560） | ① `provider`+`model` 非空回填 `model_actual`（get_state 无 model 兜底 + 运行中切模型刷新）② `pi_error_of` 命中 → `note_pi_error` + log_error |
| **`emit_outputs()`（563-…）** | 新增输出字段 `model`（= provider/id）；conclusion 前缀 `pi 回合失败: <汇总>`（不得吞掉） |
| 主循环（685-687） | `AUTO_FINISH_EVENT` 置位时 `status = "error" if state.error else "success"`（原硬编码 success，**C 的真 bug 修点**） |
| 主循环 rc 检查（~688-693） | 不覆盖已记录的 pi 回合失败（错误回合后进程又崩溃时两条信息都在 conclusion） |

### nodes/pi-vibe-coding/ui/src/widget.js（bundle 同步重建）

| 位置 | 改动 |
|---|---|
| 头部功能注释 | 补工具弹窗、模型行说明 |
| `WIDGET_CSS`（74-75） | 新增 `.vibe-tool-row`（cursor:pointer + hover 背景高亮 + 过渡） |
| 模块顶部（86-87） | `let toolDetailEl / toolDetailEsc`（与 modalEl/taskModalEl 并列） |
| infoBox（358-359, 382） | 新增 `modelLine`（🧠 模型行，位于 🌿 分支与 🔑 会话之间） |
| **`modelDisplay()`（457-477，新增）** | 展示优先级 live.model_actual > outputs.model（回放）> 参数原值 > 占位；参数留空标「pi 默认 ·」前缀；title=显示名 |
| `render()`（593-596） | 填充 modelLine（**始终显示**，分支/会话行仍是有数据才显示） |
| **`fmtDuration()` / `toolArgsSummary()` / `prettyArgs()`（837-868，新增）** | 耗时格式化（<1s→ms，否则 1 位小数 s）；摘要入参提炼（JSON 可解析取 command/path/file_path/query/pattern/url 主字段，否则原文；空白折叠 + 60 字 ellipsis）；入参 JSON 美化（截断过的 JSON 解析失败回退原文） |
| **`closeToolDetail()` / `openToolDetail(m)`（870-957，新增）** | 工具详情弹窗：overlay z-index **10001**（>任务弹窗 10000 >聊天弹窗 9999）；head=状态色点+工具名（等宽）+⏱耗时（无→`—`）+✕；body=「入参」（JSON 美化/原文）+「输出」（纯文本 pre-wrap，**不走 marked**）；foot=「内容经截断（入参 ≤1200 / 输出 ≤4000 字符）」；三种关闭：遮罩点击（`e.target===overlay`）/ ✕ / **ESC**（keydown 监听，关闭时移除）；单例守卫 |
| `renderModalMessages()` tool 分支（1041-1101） | **删除 `<details>/<summary>/<pre>` 内联展开**，改单行可点击摘要：`✓/✗ 名字 · 入参摘要 ⏱ 1.2s ▸`（失败 ✗ + `--status-error` 配色；工具名等宽；title=「点击查看完整入参与输出」；onclick→openToolDetail）。消息列表 gap 8px 不变，连续多工具块保持单行密度 |
| `unmount()`（1137-1146） | 追加 `closeToolDetail()`（同时清 ESC 监听） |

**未破坏项自查**：assistant markdown 渲染（renderMarkdown 未动）、卡片迷你预览（renderMini 的 tool
分支未动）、回放态（openToolDetail 只读 transcript 条目同构字段，旧数据无 durationMs 显示 `—`）、
`<details>` 删除无回归面（`.vibe-md summary` 选择器属 markdown 容器，保留）。

### nodes/pi-vibe-coding/flowx.json

- `version` 1.2.0 → **1.3.0**（第 5 行）
- params.model description（31 行）：补「留空使用 pi 默认模型（运行后画布显示实际值）」
- outputs 新增 `model` 声明（115-118 行，type string）——不声明则回放态 widget 拿不到

### nodes/pi-vibe-coding/mock.py

- fields 新增 `"model": "kimi-coding/k3-256k"`（55 行）——不跑 pi 可预览 🧠 模型行与回放态
- transcript 工具条目补 `args` / `durationMs`，并新增 grep（path 主字段）与 web_fetch
  **isError** 条目（预览 ✓/✗ 两态 + 弹窗内容）；`tool_calls` 1→3，tool_stats 同步

## 2. C 项实现要点（错误回合判失败）

- 判定：`message_end` 的 assistant 消息 `stopReason=='error'` **或** `errorMessage` 非空
  （pi 1.3.0 `message-types.md:134-136` 实证字段；`aborted`/`toolUse`/`stop` 不误报，已测）。
- 失败路径：错误只**累计**（note_pi_error 去重计数，逐次 log_error）；`agent_settled` 时
  `maybe_auto_finish` 统一判 `state.error` → 主循环 `status="error"` → exit 1（红灯）。
  「settle = pi 不再自动重试」语义上正确：错误未被恢复。
- 汇总进 conclusion（emit_outputs 前缀 `pi 回合失败: <429 … ×n>`）与 summary 输出——
  流水线下游与画布都能看到失败原因，不吞掉。
- 正常完成（零错误消息）仍 success；超时/崩溃路径不经过 AUTO_FINISH 分支，不受影响。

## 3. 截断预算核算（D）

| 常量 | 旧值 | 新值 | 说明 |
|---|---|---|---|
| `MAX_TOOL_TEXT`（tool 输出预览） | 500（内联 magic number） | **4000** | 弹窗「输出」段的内容上限 |
| `MAX_TOOL_ARGS`（tool 入参） | 300（4 处内联 magic number） | **1200** | 弹窗「入参」段的内容上限；摘要行仍 60 字 |
| `MAX_MSG_CHARS` | 5000 | 5000 不变 | 单条消息文本总上限（tool text 4000+截断后缀 < 5000，不冲突） |
| `MAX_MESSAGES` | 1000 | 1000 不变 | 桥内存最坏 1000×(1200+4000+~100)≈6.3MB，可接受 |
| `MAX_TOOL_LOG` | 500 | 500 不变 | tool_log 内存最坏 ≈0.7MB |
| `OUT_CHARS` | 400_000 | **800_000** | 见下 |
| `OUT_MSGS` | 100 | 100 不变 | 回放条数上限 |

**OUT_CHARS 调整理由**：单条 tool 条目上限从 ~800（args 300+text 500）涨到 ~5300
（args 1200+text 4000+JSON 结构 ~100），JSON 转义（换行/引号翻倍）后单条最坏 ~6.4K；
OUT_MSGS=100 条即 ~640K，超过旧 400K 会触发既有的「减半丢弃」循环 → 回放只剩 50 条。
800K 覆盖现实上限并留余量；病态全转义（单条 ~12K×100=1.2M）仍由减半循环兜底（该机制
本就存在，行为不变）。800KB 输出串对执行快照存储的量级与旧 400K 同阶，风险可控。

**桥 `/state` 增量机制不受破坏**：`snapshot(since)` 增量游标逻辑零改动；轮询每 1.5s
只取新消息，单次响应增量 ≈ 新消息数 × ~5.3K，正常工具节奏（2-5s/次）下无压力；
`tool_stats.recent`（20 条）每轮 ~26KB，同阶。极 端场景（长时间断连后一次拉全量 1000
条 ≈ 6.3MB）在本地 127.0.0.1 HTTP 上可接受。

## 4. 自检（真实执行记录）

```bash
python3 nodes/pi-vibe-coding/ui/build.py
# → built .../ui/node-widget.js (119536 bytes)

python3 -m py_compile nodes/pi-vibe-coding/main.py nodes/pi-vibe-coding/mock.py   # 通过
python3 -c "import json; json.load(open('nodes/pi-vibe-coding/flowx.json'))"      # 通过
python3 nodes/pi-vibe-coding/mock.py   # 输出含 model: "kimi-coding/k3-256k" 与带
                                      # args/durationMs/isError 的 transcript
```

bundle 新符号 grep（node-widget.js）：

```
openToolDetail: 3   model_actual: 1   🧠: 4   内容经截断: 1
Escape: 1   keydown: 2   durationMs: 2   closeToolDetail: 6   toolArgsSummary: 2
```

src/bundle 一致性（防「改了 src 忘了 build」）：

```
openToolDetail: src=3 bundle=3 OK    closeToolDetail: src=6 bundle=6 OK
modelDisplay:   src=2 bundle=2 OK    fmtDuration:   src=3 bundle=3 OK
```

widget.js 结构平衡检查（剥字符串/注释后）：`{} 188/188`、`() 545/545`、`[] 52/52` 全配平
（Termux 无 node，无法跑真 parser，已逐段目检 + 平衡检查替代）。

**main.py 功能级测试**（模拟 pi 事件流驱动 State/handle_event/maybe_auto_finish/emit_outputs，
12 项断言全过）：

- B-1 get_state 带模型 → `model_actual="kimi-coding/k3-256k"` + `model_name="Kimi K3-256K"`，
  snapshot 含两字段且 `model` 参数原值字段不变
- B-2 get_state 无模型 + assistant 带 provider/model → 兜底回填 `zai-coding-cn/glm-5.3`
- D 工具事件：`durationMs` 透传入条目；result 对象提取纯文本（`a.py\nb.py`）；
  纯字符串 result 兼容；9000 字文本截到 4000+后缀；3000 字 args 截到 1200+后缀
- C-1 两轮同文 429 → `pi_errors` 计数 2；agent_settled → `state.error="pi 回合失败: 429 … ×2"`，
  finished 不置位
- C-2 无错误 → `maybe_auto_finish` 仍 finished/success
- C-3 `errorMessage` 非空（stopReason 非 error）也命中
- C-4 `aborted`/`toolUse` 不误报
- emit_outputs：`model:` 输出存在；错误前缀进 conclusion/summary；status 正确
  （error/success 两态都验）

## 5. 已知风险与遗留

1. **恢复型重试也会判失败（按需求字面实现）**：pi 对瞬时 API 错误自动重试成功后，
   之前那条错误 assistant 消息仍在 → 节点最终判失败。这是需求「不得吞掉」的字面语义；
   若后续认为「被后续成功回合恢复的错误应豁免」，可在 message_end 正常消息处清
   active-error 标志（改动点已集中在 `note_pi_error`/`maybe_auto_finish`，很小）。
2. **入参截断后的 JSON 无法美化**：args >1200 被截断的调用，弹窗「入参」段回退原文
   展示（截断 JSON 解析失败），属预期行为；foot 已提示截断上限。
3. **`model_name` 仅 live 态可得**：get_state 提供 name；回放态只有 `model` 输出
   （provider/id），title 回退显示 id 本身。assistant 兜底路径（provider/model）拿不到
   name——不额外加输出字段（需求 B 只要求 `model`）。
4. **弹窗内容是点击瞬间的快照**：桥轮询 1.5s 全量重渲消息列表，但弹窗持有旧 entry 引用
   不受影响；如需「弹窗随实时刷新」可按 `m.i` 回查最新条目（探查 §5.4.2，v2 优化，未做）。
5. **`durationMs` 旧数据缺失**：历史执行回放的 tool 条目无耗时 → 摘要行不显示 ⏱、弹窗
   head 显示 `⏱ —`（需求允许）。
6. **未部署**：按任务要求未执行 `flowx-studio node import`（部署由主编排负责）。
   ⚠️ 部署时注意：节点包内 ui/node-widget.js 已重建；mock.py 亦更新，导入后画布 F5 刷新。
