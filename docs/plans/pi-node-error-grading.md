# pi-vibe-coding 错误分级（瞬时错误恢复判 success + 警告）说明

> 背景：1.4.0 上线「错误回合判失败」后，真机暴露误伤——exec-2152（429 配额耗尽，无任何
> 成功回复）判失败是正确行为；但 exec-2151 Verify3（deepseek 中途 `Connection error.` 两次，
> 之后自动重试成功、任务完整完成、验证结论全部 ✅）仍被判失败，瞬时网络错误不该让已完成的
> 任务红灯。
>
> 本批只改 `nodes/pi-vibe-coding/main.py`（**不动 UI**，`widget.js` 未变更，故不跑
> `ui/build.py`），不 import 节点、不 push（实施节点纪律）。

## 1. 规则表（错误位置 × 是否有后续成功回复 → status）

| 最后一个错误之后是否出现成功助手回复 | 典型场景 | status | conclusion / summary | 进程退出码 |
|---|---|---|---|---|
| **无**（错误是回合末尾状态） | 429 配额耗尽、上下文超限，pi 放弃后 settle | `error` | `pi 回合失败: <去重摘要>` 前缀 | 1 |
| **有**（错误后又被自动重试成功） | `Connection error.` 两次后重试成功、任务完成 | `success` | 末尾追加 `⚠️ 运行中曾出现 N 次瞬时错误（已自动重试成功）：<去重消息>` | 0 |
| （无任何错误） | 正常完成 | `success` | 现状不变 | 0 |
| （超时 / 崩溃） | 现状不变 | `timeout` / `error` | 现状不变 | 1 |

判定以 transcript 条目序号 `i`（`State.add` 单调递增分配的 `_next_i`）为准，**不用时间戳相等
判断**：收尾时对比 `last_error_i` 与 `last_success_i`，`last_error_i > last_success_i`（含从未
有成功回复，即 `last_success_i == -1`）即为终止性错误。

## 2. 改动清单（均在 `nodes/pi-vibe-coding/main.py`）

| 位置 | 改动 |
|---|---|
| `State.__init__`（228-230） | 新增 `self.warnings = []`（瞬时错误警告数组，可空）、`self.last_error_i = -1`、`self.last_success_i = -1` |
| `State.add`（254） | 返回值增加 `return entry["i"]`，让调用方拿到本条消息的 transcript 序号 |
| `State.pi_error_total`（285-287） | 新增：`pi_errors` 计数求和（瞬时警告文案前缀用） |
| `State.mark_error`（289-293） | 新增：记录最近一次错误回合序号（取 max 兜底） |
| `State.mark_success`（295-299） | 新增：记录最近一次成功助手回复（非空 text 或 tools）序号 |
| `State.has_terminal_error`（301-307） | 新增：`last_error_i >= 0 and last_error_i > last_success_i` 判定终止性错误 |
| `State.transient_warning`（309-315） | 新增：`⚠️ 运行中曾出现 N 次瞬时错误（已自动重试成功）：<去重消息>` 文案（去重沿用 `pi_errors` dict，次数放前缀） |
| `State.snapshot`（351） | 新增 `"warnings": list(self.warnings)`——与 `error`（终止性）区分，UI 可据 warning 提示但不标红 |
| `maybe_auto_finish`（505-524） | 错误分级：`has_terminal_error()` → 置 `state.error` 判失败；否则置 `finished`，若有瞬时错误则追加 warning |
| `handle_event` message_end assistant 分支（600-617） | `pi_error_of` 命中 → `mark_error(i)`；否则 `text.strip() or tools` → `mark_success(i)`（`add` 已返回 `i`） |
| `emit_outputs`（658-665） | `pi 回合失败:` 前缀改为 `err_summary and status != "success"` 才加；`status == "success" and state.warnings` 时 conclusion 末尾追加警告 |

## 3. 语义关键点

- `State.error` 字段语义保持「终止性错误 + 崩溃/超时原因」不变——瞬时错误恢复后**不**写
  `error`，画布不会显示红色失败态；警告单独走 `warnings` 数组（快照 + conclusion/summary 末尾）。
- 成功助手回复判定 = assistant 消息 `pi_error_of` 为空 **且**（`text` 非空 **或** `tools` 非空）。
- 错误消息本身即使带 text 也只按错误计（`if err: mark_error` 优先于 `elif text/tools`）。
- 正常成功、超时、崩溃三条路径行为不变：超时/崩溃时 `state.error` 由主循环写入，与 pi 错误
  去重摘要无耦合；`emit_outputs` 对 `status != "success"` 仍加 `pi 回合失败:` 前缀（当有 pi 错误时），
  与旧版一致。

## 4. 自检输出

```
$ python3 -m py_compile nodes/pi-vibe-coding/main.py
（无输出 = 通过）

$ python3 /data/data/com.termux/files/home/.flowx-probe/errtest/test_error_grading.py
=== 场景 a) 只有错误消息（429 配额耗尽）→ expect error ===
  state.error    = 'pi 回合失败: 429 quota exceeded ×2'
  state.warnings = []
  has_terminal   = True
  status         = error
  ✅ PASS：终止性错误 → error

=== 场景 b) 错误 + 之后成功助手回复（Connection error 重试成功）→ expect success + warning ===
  state.error    = None
  state.warnings = ['⚠️ 运行中曾出现 2 次瞬时错误（已自动重试成功）：Connection error.']
  has_terminal   = False
  status         = success
  ✅ PASS：瞬时错误已恢复 → success + warning

=== 场景 c) 正常成功（无错误）→ expect success、无 warning ===
  ✅ PASS

=== 场景 d) 错误→成功→又错误（末尾错误）→ expect error（终止性）===
  state.error    = 'pi 回合失败: boom; quota again'
  status         = error
  ✅ PASS

=== emit_outputs conclusion 文本检查 ===
  success 场景：conclusion 含警告、不含『pi 回合失败』✓
  error 场景：conclusion 含『pi 回合失败』✓

全部离线验证通过 ✅
```

- 离线脚本：`/data/data/com.termux/files/home/.flowx-probe/errtest/test_error_grading.py`
  （import `main` 里的真实 `State`/`handle_event`/`maybe_auto_finish`/`emit_outputs`，不跑真 pi，
  用离线构造的假事件序列验证 a/b/c/d 四种场景）。
- `ui/build.py` **未运行**：本批只改 `main.py`，未动 `ui/src/widget.js`，bundle 无需重建。
  画布运行态已通过 `snapshot().warnings` 拿到警告字段（widget.js 未消费该字段，不影响渲染，
  属可选的后续 UI 增强，不在本批范围）。

## 5. 对 UI 的影响

- 运行态桥快照新增 `warnings` 数组（可空），`error` 字段语义不变（仍仅终止性错误/崩溃/超时）。
  现有 widget 只读 `error`/`outputs.status` 判失败，不读 `warnings`，因此**无 UI 改动**，
  瞬时错误恢复的节点仍显示绿色成功态，warning 仅落在 conclusion/summary 文本中供用户知情。
- 后续若要在画布显示 warning 提示条，可在 `errorInfo()`/`errorBanner()` 一带扩展读取
  `warnings`，本批刻意不做（最小改动原则）。
